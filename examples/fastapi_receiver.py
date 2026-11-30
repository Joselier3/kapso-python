"""Example app: receive Kapso WhatsApp webhooks with FastAPI and reply to each message.

This is an application, not part of the library: it reads its own config from .env,
saves each verified delivery to tests/fixtures/ (gitignored) for replay in tests,
and logs identifiers only.

    uv run fastapi dev examples/fastapi_receiver.py
"""

import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, status

from kapso import InboundMessage, KapsoClient, KapsoError, parse, verify

load_dotenv()

# Uvicorn only configures its own loggers; this gives ours a handler and a format.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Log identifiers only (IDs, types, counts): never message text, phone numbers, names or media URLs.
log = logging.getLogger("fastapi_receiver")

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"

# Fail closed: refuse to start without config instead of misbehaving later.
KAPSO_WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")
if not KAPSO_WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET is not set. Add it to .env (the secret configured on the Kapso webhook).")

KAPSO_API_KEY = os.getenv("KAPSO_API_KEY")
if not KAPSO_API_KEY:
    raise RuntimeError("KAPSO_API_KEY is not set. Add it to .env (the Kapso project API key).")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One client (one connection pool) for the whole app, closed on shutdown/reload.
    async with KapsoClient(KAPSO_API_KEY) as client:
        app.state.kapso = client
        yield


app = FastAPI(lifespan=lifespan)


async def safe_send(client: KapsoClient, msg: InboundMessage, text: str) -> None:
    """Reply to `msg`. Runs after the 200 has gone out, so nobody would see an exception:
    log failures here instead (identifiers only)."""
    try:
        wamid = await client.messages.send_text(msg.phone_number_id, msg.sender_phone, text)
        log.info("  replied to=%s reply=%s", msg.message_id, wamid)
    except KapsoError as e:
        log.error("  reply failed to=%s status=%s code=%s: %s", msg.message_id, e.status_code, e.code, e.message)
    except Exception:
        log.exception("  reply failed to=%s: unexpected error", msg.message_id)


@app.get("/health")
def health_check():
    return {"ok": True}


@app.post("/webhooks/kapso")
async def reply(req: Request, background: BackgroundTasks):
    raw_bytes = await req.body()

    signature_header = req.headers.get("x-webhook-signature")
    event = req.headers.get("x-webhook-event")
    delivery_id = req.headers.get("x-idempotency-key")  # same value on Kapso's retries

    # Guard clause: reject anything not signed by Kapso before touching it.
    if not verify(raw_bytes, signature_header, KAPSO_WEBHOOK_SECRET):
        log.warning("rejected delivery=%s event=%s: invalid signature (%d bytes)", delivery_id, event, len(raw_bytes))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid signature")

    messages = parse(raw_bytes, event)
    log.info("delivery=%s event=%s messages=%d", delivery_id, event, len(messages))

    client: KapsoClient = req.app.state.kapso
    for msg in messages:
        log.info(
            "  message id=%s conversation=%s type=%s media=%s",
            msg.message_id,
            msg.conversation_id,
            msg.type,
            msg.media.mime_type if msg.media else None,
        )
        if msg.sender_phone is None:  # BSUID-only sender: send_text needs a phone number for now
            log.warning("  skipped id=%s: no sender phone", msg.message_id)
            continue
        # Runs after the response: Kapso gets its 200 right away and doesn't retry.
        # Still no dedup: if Kapso does retry a delivery, this replies twice (exercise 4).
        background.add_task(safe_send, client, msg, "Hola, mundo!")

    FIXTURES.mkdir(parents=True, exist_ok=True)
    name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    (FIXTURES / f"{name}.body").write_bytes(raw_bytes)
    (FIXTURES / f"{name}.headers.json").write_text(json.dumps(dict(req.headers), indent=2))

    return {"ok": True}
