# kapso-python

[![CI](https://github.com/Joselier3/kapso-python/actions/workflows/ci.yml/badge.svg)](https://github.com/Joselier3/kapso-python/actions/workflows/ci.yml)

A Python SDK for [Kapso](https://kapso.ai) (WhatsApp Business), built from real webhook traffic.

> Unofficial, community-built: not affiliated with or endorsed by Kapso.
> Early and learning-driven (alpha): the API will change.

```bash
uv add "kapso-python @ git+https://github.com/Joselier3/kapso-python"   # until the first PyPI release
```

```python
import kapso

if not kapso.verify(raw_body, headers.get("x-webhook-signature"), secret):
    ...  # reject: 401

for msg in kapso.parse(raw_body, headers.get("x-webhook-event")):
    print(msg.message_id, msg.type, msg.text)

async with kapso.KapsoClient(api_key) as client:
    wamid = await client.messages.send_text(phone_number_id, to="15551234567", body="Hola!")
```

## What works today

- **`verify()`**: checks Kapso's `X-Webhook-Signature` (HMAC-SHA256 of the raw body) in constant time, without crashing on malformed headers.
- **Typed payloads**: Pydantic models for `whatsapp.message.*` webhooks, single and batched (buffering on), including media.
- **`parse()`**: turns a verified delivery into a flat `list[InboundMessage]`. Batches are flattened, status events and outbound or imported-history messages are ignored, and media comes back as a reference (URL hidden from `repr`).

- **`KapsoClient`**: async client (httpx). `client.messages.send_text(...)` returns the new message's WAMID; API errors raise `KapsoError` with `status_code`, `code` and Kapso's message, never the API key.

Works with any web framework: `verify` and `parse` take the raw body bytes and header values.

## Design

- **Small core.** Runtime dependencies are `pydantic` and `httpx` only. Framework integrations will be optional extras.
- **No hidden configuration.** The library never reads environment variables or `.env` files. Your app loads its secrets however it likes and passes them in.
- **Distribution vs import name.** The project is `kapso-python`; you `import kapso`.
- **Organized by API area.** `kapso/webhooks/` (receiving), `kapso/messages/` (sending), more as they're added; domain types in `kapso/types.py`. Import everything public from `kapso` itself: the internal layout may change.

## Example: FastAPI receiver

[`examples/fastapi_receiver.py`](examples/fastapi_receiver.py) is a minimal app that verifies, parses and logs deliveries, and replies "Hola, mundo!" to each inbound message (after answering the webhook, via a background task).

```bash
uv sync
cp .env.example .env          # fill in WEBHOOK_SECRET and KAPSO_API_KEY
uv run fastapi dev            # http://127.0.0.1:8000
ngrok http 8000               # public URL for Kapso
```

In Kapso, add a WhatsApp webhook on your phone number pointing at `https://<your-ngrok-url>/webhooks/kapso`, subscribed to `whatsapp.message.received`, with the same secret as `WEBHOOK_SECRET`.

The example saves each verified delivery to `tests/fixtures/` (gitignored) so real payloads can be replayed in tests.

## Development

```bash
uv sync
uv run pytest -q              # tests
uv run ruff check .           # lint
uv run ruff format .          # format
```

Tests that need real captured payloads skip when those files are missing. Captures contain phone numbers and message text, so they are never committed. CI runs lint and tests on Python 3.11 to 3.14 and checks that the built wheel imports.

Releases: bump `version` in `pyproject.toml`, update `CHANGELOG.md`, then publish a GitHub release tagged `v<version>`; the release workflow publishes to PyPI.

## License

[MIT](LICENSE): free to use, modify and ship, including commercially.
