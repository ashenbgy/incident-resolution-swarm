.PHONY: init test run compose

init:
	python -m scripts.init_db

test:
	python -m unittest discover -v

run:
	uvicorn app.api:app --reload

compose:
	docker compose up --build

