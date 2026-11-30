# kapso-python

A Python SDK for [Kapso](https://kapso.ai) (WhatsApp Business), built from real webhook traffic.

> Early and learning-driven. Not on PyPI yet; the API will change.

## What works today

- **`verify()`**: checks Kapso's `X-Webhook-Signature` (HMAC-SHA256 of the raw body) in constant time, without crashing on malformed headers.
- **Typed payloads**: Pydantic models for `whatsapp.message.*` webhooks, single and batched (buffering on), including media.
- **`parse()`**: turns a verified delivery into a flat `list[InboundMessage]`. Batches are flattened, status events and outbound or imported-history messages are ignored, and media comes back as a reference (URL hidden from `repr`).
- A minimal FastAPI receiver (`src/kapso_python/main.py`) wiring the above together.

## Run it locally

```bash
uv sync
cp .env.example .env          # then fill in WEBHOOK_SECRET (and KAPSO_API_KEY)
uv run fastapi dev            # serves on http://127.0.0.1:8000
ngrok http 8000               # public URL for Kapso
```

In Kapso, add a WhatsApp webhook on your phone number pointing at `https://<your-ngrok-url>/webhooks/kapso`, subscribed to `whatsapp.message.received`, with the same secret as `WEBHOOK_SECRET`.

The receiver saves each verified delivery to `tests/fixtures/` (gitignored) so real payloads can be replayed in tests.

## Tests

```bash
uv run pytest -q
```

Tests that need real captured payloads skip when those files are missing. Captures contain phone numbers and message text, so they are never committed.
