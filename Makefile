PYTHON ?= python
COMPOSE ?= docker compose
HOST ?= 127.0.0.1
PORT ?= 8000
OUT ?= report.json

.DEFAULT_GOAL := help
.PHONY: help install api cli rabbitmq rabbitmq-status worker docker-up docker-logs docker-down

help:
	@echo make install          Install Python dependencies and Chromium
	@echo make api              Run FastAPI on HOST and PORT
	@echo make cli URL=https://example.com OUT=report.json
	@echo make rabbitmq         Start the RabbitMQ broker in Docker
	@echo make rabbitmq-status  Check the broker using rabbitmqctl
	@echo make worker           Run the RabbitMQ worker locally
	@echo make docker-up        Build and start RabbitMQ, FastAPI, and the worker
	@echo make docker-logs      Follow the Compose service logs
	@echo make docker-down      Stop the Compose stack and keep RabbitMQ data

install:
	"$(PYTHON)" -m pip install -r requirements.txt
	"$(PYTHON)" -m playwright install chromium

api:
	"$(PYTHON)" -m uvicorn app.main:app --host "$(HOST)" --port "$(PORT)"

cli:
	$(if $(strip $(URL)),,$(error Usage: make cli URL=https://example.com [OUT=report.json]))
	"$(PYTHON)" -m app.cli "$(URL)" --out "$(OUT)"

rabbitmq:
	$(COMPOSE) up -d rabbitmq

rabbitmq-status:
	$(COMPOSE) exec rabbitmq rabbitmqctl status

worker:
	"$(PYTHON)" -m app.rabbitmq.worker

docker-up:
	$(COMPOSE) up --build -d

docker-logs:
	$(COMPOSE) logs -f

docker-down:
	$(COMPOSE) down
