"""Example app: receive Kapso WhatsApp webhooks with FastAPI.

This is an application, not part of the library: it reads its own config from .env,
saves each verified delivery to tests/fixtures/ (gitignored) for replay in tests,
and logs identifiers only.

    uv run fastapi dev examples/fastapi_receiver.py
"""

from fastapi import FastAPI, HTTPException, Request, status
import json
from datetime import datetime
from pathlib import Path
from kapso.webhooks import verify
from dotenv import load_dotenv
import logging
import os
from kapso.parse import parse

load_dotenv()

# Uvicorn only configures its own loggers; this gives ours a handler and a format.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Log identifiers only (IDs, types, counts): never message text, phone numbers, names or media URLs.
log = logging.getLogger("fastapi_receiver")

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
# Fail closed: refuse to start without a secret instead of accepting unsigned requests.
KAPSO_WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")
if not KAPSO_WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET is not set. Add it to .env (the secret configured on the Kapso webhook).")

app = FastAPI()

@app.get("/health")
def health_check():
    return {"ok": True}

@app.post("/webhooks/kapso")
async def reply(req: Request):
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
    for msg in messages:
        log.info(
            "  message id=%s conversation=%s type=%s media=%s",
            msg.message_id, msg.conversation_id, msg.type, msg.media.mime_type if msg.media else None,
        )

    FIXTURES.mkdir(parents=True, exist_ok=True)
    name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

    (FIXTURES / f"{name}.body").write_bytes(raw_bytes)
    (FIXTURES / f"{name}.headers.json").write_text(json.dumps(dict(req.headers), indent=2))

    return {"ok": True}
