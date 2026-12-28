import logging
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from threading import BoundedSemaphore, Event, Lock, Thread
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.engine.dag_executor import execute_persisted_workflow, reconcile_stale_executions

logger = logging.getLogger(__name__)
MAX_QUEUED_EXECUTIONS = 32
RECONCILE_INTERVAL_SECONDS = 30


@dataclass(frozen=True)
class ExecutionReservation:
    token: object


class LocalExecutionAdapter:
    def __init__(self) -> None:
        self._capacity = BoundedSemaphore(MAX_QUEUED_EXECUTIONS)
        self._lock = Lock()
        self._executor: ThreadPoolExecutor | None = None
        self._cancellations: dict[UUID, Event] = {}
        self._reservations: set[object] = set()
        self._watchdog_stop = Event()
        self._watchdog: Thread | None = None
        self._stopping = False

    def reserve(self) -> ExecutionReservation | None:
        with self._lock:
            if self._stopping or not self._capacity.acquire(blocking=False):
                return None
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=4,
                    thread_name_prefix="flowforge-local-execution",
                )
            token = object()
            self._reservations.add(token)
            return ExecutionReservation(token=token)

    def release(self, reservation: ExecutionReservation) -> None:
        with self._lock:
            if reservation.token in self._reservations:
                self._reservations.remove(reservation.token)
                self._capacity.release()

    def submit(
        self,
        reservation: ExecutionReservation,
        execution_id: UUID,
    ) -> None:
        cancellation = Event()
        with self._lock:
            if reservation.token not in self._reservations:
                raise RuntimeError("Execution reservation is no longer valid")
            self._reservations.remove(reservation.token)
            executor = self._executor
            if self._stopping or executor is None:
                self._capacity.release()
                raise RuntimeError("Local execution adapter is stopping")
            self._cancellations[execution_id] = cancellation
        try:
            future = executor.submit(
                execute_persisted_workflow,
                execution_id,
                cancellation,
            )
        except RuntimeError:
            with self._lock:
                self._cancellations.pop(execution_id, None)
            self._capacity.release()
            raise
        future.add_done_callback(
            lambda completed: self._finished(execution_id, completed)
        )

    def request_cancel(self, execution_id: UUID) -> None:
        with self._lock:
            cancellation = self._cancellations.get(execution_id)
        if cancellation is not None:
            cancellation.set()

    def start_watchdog(self) -> None:
        with self._lock:
            if self._watchdog is not None and self._watchdog.is_alive():
                return
            self._stopping = False
            self._watchdog_stop.clear()
            self._watchdog = Thread(
                target=self._watchdog_loop,
                name="flowforge-execution-reconciler",
                daemon=True,
            )
            self._watchdog.start()

    def stop_watchdog(self) -> None:
        with self._lock:
            self._stopping = True
            watchdog = self._watchdog
            self._watchdog_stop.set()
            executor = self._executor
            self._executor = None
            self._watchdog = None
        if watchdog is not None:
            watchdog.join(timeout=2)
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def _finished(self, execution_id: UUID, future: Future[None]) -> None:
        try:
            future.result()
        except (RuntimeError, ValueError, OSError, SQLAlchemyError) as exc:
            logger.error(
                "local_execution_task_failed",
                extra={
                    "execution_id": str(execution_id),
                    "exception_type": type(exc).__name__,
                },
            )
        finally:
            with self._lock:
                self._cancellations.pop(execution_id, None)
            self._capacity.release()

    def _watchdog_loop(self) -> None:
        try:
            reconcile_stale_executions()
        except (OSError, RuntimeError, ValueError, SQLAlchemyError) as exc:
            logger.error(
                "execution_reconciliation_failed",
                extra={"exception_type": type(exc).__name__},
            )
        while not self._watchdog_stop.wait(RECONCILE_INTERVAL_SECONDS):
            try:
                reconcile_stale_executions()
            except (OSError, RuntimeError, ValueError, SQLAlchemyError) as exc:
                logger.error(
                    "execution_reconciliation_failed",
                    extra={"exception_type": type(exc).__name__},
                )


execution_adapter = LocalExecutionAdapter()
