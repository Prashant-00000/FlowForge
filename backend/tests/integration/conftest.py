from collections.abc import Generator
from secrets import randbelow

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import engine, get_db
from app.main import app


@pytest.fixture
def integration_connection():
    connection = engine.connect()
    transaction = connection.begin()

    def override_get_db() -> Generator[Session, None, None]:
        db = Session(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield connection
    finally:
        app.dependency_overrides.pop(get_db, None)
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(integration_connection):
    address = f"127.0.0.{randbelow(200) + 20}"
    with TestClient(app, client=(address, randbelow(20000) + 30000)) as test_client:
        yield test_client
