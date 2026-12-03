# Website Analyzer (Python + Playwright + custom LLM)

A passive URL analyzer that loads a page in Chromium, extracts rendered DOM, form
controls, labels, CSS selectors, XPath, scripts and iframes, captures a screenshot,
runs deterministic indicators, and sends evidence to a configurable custom LLM.

## Setup

Requires Python 3.11+.

```bash
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

Set `LLM_BASE_URL`, `LLM_MODEL`, and optionally `LLM_API_KEY` in `.env`.
The endpoint is expected to accept an OpenAI-compatible `POST /chat/completions`
request. For vision, it must support image_url content parts; text-only endpoints
may reject screenshot input, in which case LLM status will show an error. You can
omit screenshots per request using `include_screenshot: false`.

## Make targets

Run `make help` from the repository root. Set up `.env` as described above.
For local development, activate your Python environment and run `make install`.

- Run `make api` to start FastAPI at `http://127.0.0.1:8000`. Set `HOST` or
  `PORT` on the Make command line to override the bind address or port.
- Run `make cli URL=https://example.com/login OUT=report.json` for one scan.
- Run `make rabbitmq` to start the broker in Docker, then run `make worker`
  in a terminal to start the local consumer. Use `make rabbitmq-status` to
  check the broker.
- Run `make docker-up` for the full Compose stack. Use `make docker-logs`
  to follow logs and `make docker-down` to stop the stack.

## CLI

```bash
python -m app.cli https://example.com/login --out report.json
```

## API

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
curl -X POST http://127.0.0.1:8000/analyze \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com/login","include_screenshot":true}'
```

Open `http://127.0.0.1:8000/docs`.

## RabbitMQ worker

Run the API, CLI, and worker independently. The worker consumes individual jobs
from the durable quorum queue `website_analysis` and awaits the same
`app.analyzer.analyze` function used by the API and CLI. Queue jobs run the scan
and log its outcome. Use the API or CLI to retrieve a report.

```json
{"url":"https://example.com/login"}
```

Send one absolute HTTP or HTTPS URL per message. An optional string
`message_id` identifies the job, for example
`{"message_id":"scan-12345","url":"https://example.com/login"}`.
The AMQP message ID is also accepted when the JSON field is absent. Reuse an ID
with the same URL only when resending the same job. The worker remembers its
most recent 4,096 successful ID/URL pairs in memory and acknowledges matching
duplicates without running another scan. RabbitMQ delivery is at least once.
Jobs can run again after a restart, after cache eviction, or on another worker.

| Environment variable | Sample value | Purpose |
| --- | --- | --- |
| `RABBITMQ_HOST` | `localhost` | Broker hostname |
| `RABBITMQ_PORT` | `5672` | AMQP port |
| `RABBITMQ_USER` | `guest` | Broker user, required for the worker |
| `RABBITMQ_PASSWORD` | `guest` | Broker password, required for the worker |
| `RABBITMQ_VHOST` | `/` | Broker virtual host |
| `RABBITMQ_QUEUE` | `website_analysis` | Durable input queue name |
| `RABBITMQ_PREFETCH_COUNT` | `1` | Maximum outstanding deliveries per worker |
| `RABBITMQ_RETRY_LIMIT` | `3` | Number of retries beyond the first attempt |
| `RABBITMQ_HEARTBEAT` | `60` | AMQP heartbeat interval in seconds |

With `.env` in place, start RabbitMQ 4.3 and run the worker locally from the
repository root. Start the API separately with the command in the API section.

```bash
docker compose up -d rabbitmq
python -m app.rabbitmq.worker
```

To run the containerized worker and API, use `docker compose up --build -d worker api`.
Compose starts the worker after RabbitMQ passes its health check and sets the
worker's AMQP address to `rabbitmq:5672`. The API can also start by itself with
`docker compose up --build -d api`. The broker persists data in the
`rabbitmq-data` volume and publishes the AMQP and management ports on localhost.

Once the worker logs `rabbitmq_queue_declared`, publish a persistent job. The
following bash example uses the Compose development credentials and the default
virtual host and queue. Substitute your configured credentials, URL-encoded
virtual host, and queue when they differ.

```bash
curl -u guest:guest -H 'Content-Type: application/json' \
  -X POST http://localhost:15672/api/exchanges/%2F/amq.default/publish \
  --data '{"properties":{"delivery_mode":2,"content_type":"application/json"},"routing_key":"website_analysis","payload":"{\"message_id\":\"scan-12345\",\"url\":\"https://example.com/login\"}","payload_encoding":"string"}'
```

A successful publish returns `{"routed":true}`. Publish with delivery mode 2
so messages also survive a broker restart after dead-lettering.
To run DOM and rule analysis without an LLM, clear `LLM_BASE_URL` and `LLM_MODEL`.

### Acknowledgements, retries, and dead letters

The worker analyzes one job at a time and acknowledges a delivery after a
successful scan. A failed scan, a failed LLM call, or a temporary DNS error
returns the delivery to RabbitMQ for retry. An intentionally skipped LLM stage
is valid. RabbitMQ records failed deliveries in `x-delivery-count` and delays
retries by one second per failed delivery, capped at ten seconds. With the
default limit, there are up to four attempts. A lost connection can also consume
a retry. After the limit, the worker rejects the job without requeue.

Malformed JSON and invalid or blocked URLs are rejected immediately. RabbitMQ
routes terminal rejections through the durable `website_analysis.dlx` exchange
to the durable quorum queue `website_analysis.dlq`. RabbitMQ keeps dead letters
in the input queue until the destination confirms receipt. SIGINT and SIGTERM
stop new analysis, let any current scan settle, and return prefetched work.
[RabbitMQ quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues)

### Troubleshooting

- Check `docker compose logs rabbitmq worker` and the management UI at
  `http://localhost:15672` for connectivity, consumer counts, retries, and dead letters.
- For login failures, verify the broker user, password, virtual host, and its
  configure/read/write permissions. The sample guest credentials are for local
  development. Compose allows guest access over its private network. Broker
  initialization variables apply when the data volume is first created.
- For a channel precondition failure, check the existing queue type and queue
  arguments. Use a fresh queue name or drain and migrate the old queue before
  replacing it with the worker's topology.
- For unrouted publishes, confirm the worker declared the input queue and the
  producer uses the same virtual host and routing key.
- Inspect the DLQ and worker logs before replaying a failed job. Fix the URL,
  Chromium setup, or LLM configuration as appropriate.

Run the broker-free unit tests with `pip install -r requirements-dev.txt`
and `python -m pytest`.

## Output

The JSON contains:
- page title/type and scan status
- CAPTCHA, anti-bot and cookie-consent detections with evidence/confidence
- forms, field roles, labels, attributes, CSS selectors and XPath
- custom LLM interpretation and limitations

## Important behavior

`detected` means an indicator was observed. `unknown` means the scan did not
establish presence or absence. The analyzer never claims that a missing marker
proves there is no CAPTCHA or consent manager. It does not submit forms, enter
credentials, click consent controls, solve CAPTCHA, or bypass anti-bot systems.

## Security

Private, loopback, link-local and reserved IP addresses are blocked by default.
Set `ALLOW_PRIVATE_NETWORKS=true` only for a trusted local development environment.
Do not expose this service publicly without authentication, rate limiting, network
egress controls, and a sandbox. DNS rebinding and proxy-level SSRF protections need
infrastructure controls beyond this sample. Avoid URLs containing private tokens.
