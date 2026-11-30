"""Example app: receive every Kapso WhatsApp webhook event with FastAPI.

- Verifies the signature, then parses the delivery into a typed event (`kapso.parse_event`).
- Replies to each inbound message with what the SDK understood ("Recibido: image, 71049 bytes").
- Downloads inbound media and checks its size and checksum.
- Logs statuses and conversation events by ID, and skips repeats by `dedup_key`.

This is an application, not part of the library: it reads its own config from .env, saves
each verified delivery to tests/fixtures/ (gitignored) for replay in tests, and logs
identifiers only.

    uv run fastapi dev examples/fastapi_receiver.py

Set CAPTURE_FAIL_BATCHES=1 to answer 500 to batched deliveries (to observe Kapso's retries
and its fallback to individual deliveries).
"""

import json
import logging
import os
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response, status

from kapso import (
    ContactIdentityChanged,
    ConversationEvent,
    ConversationInactive,
    InboundMessage,
    KapsoClient,
    KapsoError,
    MarketingPreferenceChanged,
    MediaMessage,
    MessagesReceived,
    Reaction,
    StatusUpdate,
    ThreadOwnershipChanged,
    ThreadStandby,
    Unknown,
    UnknownEvent,
    WebhookHeaders,
    parse_event,
    verify,
)

load_dotenv()

# Uvicorn only configures its own loggers; this gives ours a handler and a format.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Log identifiers only (IDs, types, counts): never message text, phone numbers, names or media URLs.
log = logging.getLogger("fastapi_receiver")

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
FAIL_BATCHES = os.getenv("CAPTURE_FAIL_BATCHES") == "1"

# Fail closed: refuse to start without config instead of misbehaving later.
KAPSO_WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")
if not KAPSO_WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET is not set. Add it to .env (the secret configured on the Kapso webhook).")

KAPSO_API_KEY = os.getenv("KAPSO_API_KEY")
if not KAPSO_API_KEY:
    raise RuntimeError("KAPSO_API_KEY is not set. Add it to .env (the Kapso project API key).")


class SeenKeys:
    """Remembers the last `limit` dedup keys. In-memory: fine for one process; use Redis or a
    database table (unique key) when the app runs on more than one worker."""

    def __init__(self, limit: int = 10_000):
        self._keys: OrderedDict[str, None] = OrderedDict()
        self._limit = limit

    def first_time(self, key: str | None) -> bool:
        if key is None:
            return True
        if key in self._keys:
            return False
        self._keys[key] = None
        if len(self._keys) > self._limit:
            self._keys.popitem(last=False)
        return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One client (one connection pool) for the whole app, closed on shutdown/reload.
    async with KapsoClient(KAPSO_API_KEY) as client:
        app.state.kapso = client
        app.state.seen = SeenKeys()
        yield


app = FastAPI(lifespan=lifespan)


def describe(msg: InboundMessage) -> str:
    """What the SDK understood, in a few words. Sent back to the user as the reply."""
    parts = [msg.content.kind]
    match msg.content:
        case Unknown(type=type_, subtype=subtype):
            parts.append(f"type={type_}" + (f"/{subtype}" if subtype else ""))
        case Reaction() as reaction:
            parts.append("reacción quitada" if reaction.removed else "reacción puesta")
        case MediaMessage(voice=True):
            parts.append("nota de voz")
    if msg.text is not None:
        parts.append(f"texto de {len(msg.text)} caracteres")
    if msg.reply_to:
        parts.append("responde a un mensaje")
    if msg.forwarded:
        parts.append("reenviado")
    return "Recibido: " + ", ".join(parts)


async def handle_message(client: KapsoClient, msg: InboundMessage) -> None:
    """Runs after the 200 has gone out, so nobody would see an exception: log failures here
    instead (identifiers only)."""
    reply = describe(msg)
    try:  # blue ticks and "typing…" while we work; dismissed by the reply or after 25 s
        await client.messages.mark_read(msg.phone_number_id, msg.message_id, typing=True)
    except KapsoError as e:
        log.warning(
            "  mark_read failed id=%s status=%s code=%s request_id=%s",
            msg.message_id,
            e.status_code,
            e.code,
            e.request_id,
        )
    try:
        if isinstance(msg.content, MediaMessage) and msg.content.media is not None:
            media = msg.content.media
            data = await client.media.download(media, phone_number_id=msg.phone_number_id)
            log.info("  downloaded id=%s bytes=%d expected=%s", msg.message_id, len(data), media.size)
            reply += f", {len(data)} bytes descargados" + (" (checksum ok)" if media.sha256 else "")
    except KapsoError as e:
        log.error("  download failed id=%s status=%s code=%s", msg.message_id, e.status_code, e.code)
        reply += ", descarga falló"

    try:  # same number, same sender (phone, BSUID or both), quoted
        sent = await client.messages.reply_text(msg, reply, quote=True)
        log.info("  replied to=%s reply=%s status=%s", msg.message_id, sent.message_id, sent.status)
    except KapsoError as e:
        # status, code and request_id are enough to debug with Kapso, and never hold message text
        log.error(
            "  reply failed to=%s status=%s code=%s request_id=%s", msg.message_id, e.status_code, e.code, e.request_id
        )
    except Exception:
        log.exception("  reply failed to=%s: unexpected error", msg.message_id)


def save(raw_bytes: bytes, headers: dict[str, str]) -> None:
    """Keep the delivery for replay in tests. Before parsing: a body the SDK can't parse yet is
    exactly the one worth keeping."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    (FIXTURES / f"{name}.body").write_bytes(raw_bytes)
    (FIXTURES / f"{name}.headers.json").write_text(json.dumps(headers, indent=2))


@app.get("/health")
def health_check():
    return {"ok": True}


@app.post("/webhooks/kapso")
async def receive(req: Request, background: BackgroundTasks):
    raw_bytes = await req.body()
    headers = WebhookHeaders.from_mapping(req.headers)

    # Guard clause: reject anything not signed by Kapso before touching it.
    if not verify(raw_bytes, headers.signature, KAPSO_WEBHOOK_SECRET):
        log.warning("rejected delivery=%s event=%s: invalid signature", headers.delivery_id, headers.event)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid signature")

    save(raw_bytes, dict(req.headers))

    if FAIL_BATCHES and headers.batch:
        log.warning("delivery=%s: answering 500 to a batch (CAPTURE_FAIL_BATCHES=1)", headers.delivery_id)
        return Response(status_code=500)

    try:
        event = parse_event(raw_bytes, headers)
    except Exception:
        # The signature was valid, so this is Kapso's delivery and our bug. Answer 200 anyway:
        # a 500 makes Kapso retry, and a webhook that keeps failing gets paused.
        log.exception("delivery=%s event=%s: could not parse", headers.delivery_id, headers.event)
        return {"ok": True}

    seen: SeenKeys = req.app.state.seen
    client: KapsoClient = req.app.state.kapso
    log.info("delivery=%s event=%s -> %s", event.delivery_id, event.name, type(event).__name__)

    match event:
        case MessagesReceived(messages=messages):
            for msg in messages:
                if not seen.first_time(msg.dedup_key):
                    log.info("  duplicate id=%s: skipped", msg.message_id)
                    continue
                log.info(
                    "  message id=%s conversation=%s kind=%s new_conversation=%s",
                    msg.message_id,
                    msg.conversation_id,
                    msg.content.kind,
                    msg.is_new_conversation,
                )
                background.add_task(handle_message, client, msg)
        case StatusUpdate():
            if seen.first_time(event.dedup_key):
                errors = [e.code for e in event.errors]
                log.info("  status %s message=%s errors=%s", event.status, event.message_id, errors)
            else:
                log.info("  duplicate status %s: skipped", event.dedup_key)
        case ConversationInactive():
            log.info("  conversation=%s inactive for %s min", event.conversation_id, event.inactive_minutes)
        case ConversationEvent():
            log.info("  conversation=%s status=%s", event.conversation_id, event.status)
        case MarketingPreferenceChanged():
            log.info("  contact=%s marketing %s (sequence %s)", event.contact_id, event.status, event.sequence)
        case ContactIdentityChanged():
            log.info("  contact=%s identity changed", event.contact_id)
        case ThreadOwnershipChanged():
            log.info(
                "  conversation=%s owner %s -> %s", event.conversation_id, event.previous_ownership, event.ownership
            )
        case ThreadStandby():
            log.info("  standby %s message=%s", event.kind, event.message_id)
        case UnknownEvent():
            log.info("  unknown event, kept the body in tests/fixtures")

    return {"ok": True}
