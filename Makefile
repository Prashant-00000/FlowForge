.PHONY: dev backend frontend test

dev:
	docker compose up --build

backend:
	cd backend && uvicorn app.main:app --reload

frontend:
	cd frontend && npm run dev

test:
	cd backend && python -m pytest
	cd frontend && npm test
