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
