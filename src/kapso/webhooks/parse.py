"""Turn a verified Kapso webhook delivery into the inbound messages the app should act on.

parse(raw_body, event)
  1. event check   -> anything but `whatsapp.message.received` is ignored: []
  2. validate      -> Kapso's wire shape: MessageReceivedBatch | MessageEvent
  3. normalize     -> always a list[MessageEvent], whatever the shape
  4. filter        -> keep only messages a user just sent
  5. to_inbound    -> flatten each one into an InboundMessage
"""

from kapso.types import InboundMessage, Media
from kapso.webhooks.payloads import (
    MessageEvent,
    MessagePayload,
    MessageReceivedBatch,
    payload_adapter,
)

RECEIVED = "whatsapp.message.received"


def normalize(payload: MessagePayload) -> list[MessageEvent]:
    """Batch -> its items; single -> a list of one. Downstream never sees batching."""
    if isinstance(payload, MessageReceivedBatch):
        return payload.data
    return [payload]


def is_actionable(event: MessageEvent) -> bool:
    """Only messages a user just sent. Outbound echoes and imported history
    (`history_sync`: old chats copied in when a number connects) must not trigger a reply."""
    kapso = event.message.kapso
    return kapso.direction == "inbound" and kapso.origin != "history_sync"


def to_media(event: MessageEvent) -> Media | None:
    kapso = event.message.kapso
    stored = kapso.media_data  # Kapso's copy: same shape for every media type
    meta = event.message.media  # Meta's object under image/document/...: has the ID
    url = (stored.url if stored else None) or kapso.media_url or (meta.link if meta else None)
    if url is None:
        return None
    return Media(
        url=url,
        mime_type=(stored.content_type if stored else None) or (meta.mime_type if meta else None),
        filename=(stored.filename if stored else None) or (meta.filename if meta else None),
        size=stored.byte_size if stored else None,
        media_id=meta.id if meta else None,
        sha256=meta.sha256 if meta else None,
    )


def to_text(event: MessageEvent) -> str | None:
    """The text body, or the caption on media. Empty captions ("") become None."""
    message = event.message
    if message.text is not None:
        return message.text.body
    type_data = message.kapso.message_type_data
    caption = (type_data.caption if type_data else None) or (message.media.caption if message.media else None)
    return caption or None


def to_inbound(event: MessageEvent) -> InboundMessage:
    message, conversation = event.message, event.conversation
    return InboundMessage(
        message_id=message.id,
        timestamp=message.timestamp,
        type=message.type,
        conversation_id=conversation.id,
        phone_number_id=event.phone_number_id,
        sender_phone=message.from_,
        sender_user_id=message.from_user_id or conversation.business_scoped_user_id,
        contact_name=conversation.contact_name,
        text=to_text(event),
        media=to_media(event),
        raw=event,
    )


def parse(raw_body: bytes, event: str | None) -> list[InboundMessage]:
    """`raw_body` must already have passed `verify()`. `event` is the `x-webhook-event`
    header: a single delivery doesn't carry its event type in the body.

    Returns [] for deliveries to ignore. The route should still answer 200 for those,
    or Kapso retries them.
    """
    if event != RECEIVED:
        return []
    payload = payload_adapter.validate_json(raw_body)
    return [to_inbound(e) for e in normalize(payload) if is_actionable(e)]
