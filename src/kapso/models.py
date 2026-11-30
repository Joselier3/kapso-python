"""Wire models: Kapso's `whatsapp.message.*` webhook payloads, exactly as sent.

Every message event (received, sent, delivered, read, failed) has the same single-delivery
body: `MessageEvent`. Only `whatsapp.message.received` can also arrive batched (buffering on).
The event name itself is only in the `x-webhook-event` header (and in a batch's `type`).

Only the adapter imports the wire models. The rest of the app works with `InboundMessage`
(bottom of this file), which `parse()` builds.
Unknown keys are ignored (Pydantic's default), so new Kapso fields don't break validation.
"""

from datetime import datetime
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, TypeAdapter


# --- message --------------------------------------------------------------------------


class TextContent(BaseModel):
    body: str


class MediaContent(BaseModel):
    """Meta's media object, under a key named after the type (`image`, `document`, ...)."""

    id: str  # Meta media ID: fetch a fresh URL via GET /meta/whatsapp/v24.0/{id}
    mime_type: str | None = None
    sha256: str | None = None  # base64 checksum of the file
    url: str | None = None  # Meta's copy (lookaside.fbsbx.com): needs Meta's token, 401 otherwise
    link: str | None = None  # Kapso's copy: same as kapso.media_url
    filename: str | None = None  # documents only
    caption: str | None = None


class MediaData(BaseModel):
    """Kapso's stored copy of the file. Same shape for every media type."""

    url: str  # works without auth: treat it like a password, never log it
    content_type: str | None = None
    filename: str | None = None
    byte_size: int | None = None


class MessageTypeData(BaseModel):
    caption: str | None = None  # "" when the user typed nothing
    has_media: bool | None = None


class Pricing(BaseModel):
    type: str  # e.g. "free_customer_service"
    billable: bool
    category: str | None = None  # e.g. "service", "marketing", "utility"
    subtype: str | None = None
    pricing_model: str | None = None


class MessageStatus(BaseModel):
    """One step in an outbound message's delivery history (sent -> delivered -> read)."""

    id: str  # same WAMID as the message
    status: str  # "sent" | "delivered" | "read" | "failed"
    timestamp: datetime
    recipient_id: str | None = None
    recipient_user_id: str | None = None
    pricing: Pricing | None = None


class MessageKapso(BaseModel):
    direction: Literal["inbound", "outbound"]
    origin: str  # "cloud_api" | "business_app" | "history_sync"
    status: str  # latest status: "delivered", "sent", "read", ...
    has_media: bool
    content: str | None = None
    processing_status: str | None = None
    statuses: list[MessageStatus] = []  # outbound only; absent on inbound and on "sent"
    # media messages only
    media_url: str | None = None  # Kapso's copy; same as media_data.url
    media_data: MediaData | None = None
    message_type_data: MessageTypeData | None = None


class Message(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str  # the WAMID: the dedup key
    type: str  # "text", "image", ... (open set: WhatsApp keeps adding types)
    timestamp: datetime  # sent as unix seconds in a string; Pydantic converts it
    # inbound messages have `from`, outbound ones have `to`
    from_: str | None = Field(default=None, alias="from")  # can be missing (BSUID)
    from_user_id: str | None = None
    to: str | None = None
    to_user_id: str | None = None
    username: str | None = None
    text: TextContent | None = None  # only when type == "text"
    # the media object sits under a key named after `type`
    image: MediaContent | None = None
    document: MediaContent | None = None
    audio: MediaContent | None = None
    video: MediaContent | None = None
    sticker: MediaContent | None = None
    context: dict[str, Any] | None = None  # set when replying to a specific message
    kapso: MessageKapso

    @property
    def media(self) -> MediaContent | None:
        """The media object for this message's type, if it has one."""
        value = getattr(self, self.type, None)
        return value if isinstance(value, MediaContent) else None


# --- conversation ---------------------------------------------------------------------


class ConversationKapso(BaseModel):
    messages_count: int
    last_message_id: str | None = None
    last_inbound_at: datetime | None = None
    last_outbound_at: datetime | None = None


class Conversation(BaseModel):
    id: str
    status: str
    phone_number_id: str
    phone_number: str | None = None
    contact_name: str | None = None
    business_scoped_user_id: str | None = None
    created_at: datetime
    updated_at: datetime
    last_active_at: datetime | None = None
    kapso: ConversationKapso


# --- payload shapes -------------------------------------------------------------------


class MessageEvent(BaseModel):
    """Single delivery of any `whatsapp.message.*` event. Also the shape of each batch item."""

    message: Message
    conversation: Conversation
    phone_number_id: str
    is_new_conversation: bool


class BatchInfo(BaseModel):
    size: int
    window_ms: int
    first_sequence: int  # sequences are per conversation: use them to spot gaps
    last_sequence: int
    conversation_id: str


class MessageReceivedBatch(BaseModel):
    """Batched delivery (buffering on). Sent even when the batch holds one message."""

    type: Literal["whatsapp.message.received"]
    batch: Literal[True]
    data: list[MessageEvent]
    batch_info: BatchInfo

# --- picking the right shape ----------------------------------------------------------


def _shape(payload: Any) -> str:
    """Tell the two shapes apart. The single shape has no field to discriminate on,
    so a plain `Field(discriminator=...)` can't work; a callable can."""
    if isinstance(payload, dict):
        return "batch" if payload.get("batch") is True else "single"
    return "batch" if isinstance(payload, MessageReceivedBatch) else "single"


MessagePayload = Annotated[
    Union[
        Annotated[MessageReceivedBatch, Tag("batch")],
        Annotated[MessageEvent, Tag("single")],
    ],
    Discriminator(_shape),
]

# `payload_adapter.validate_json(raw_bytes)` returns a MessageReceivedBatch or a MessageEvent.
payload_adapter: TypeAdapter[MessagePayload] = TypeAdapter(MessagePayload)


# --- send message response (POST /meta/whatsapp/v24.0/{phone_number_id}/messages) -------


class SentContact(BaseModel):
    input: str  # the `to` (or `recipient`) we sent
    wa_id: str | None = None  # normalized phone number; absent when sending to a BSUID
    user_id: str | None = None  # BSUID, when sending to one


class SentMessage(BaseModel):
    id: str  # the new message's WAMID
    message_status: str | None = None


class SendMessageResponse(BaseModel):
    messaging_product: str
    contacts: list[SentContact] = []
    messages: list[SentMessage]


# --- domain types: what the app works with ----------------------------------------------


class Media(BaseModel):
    """A reference to a file, not the file. Download it only when the agent needs it."""

    model_config = ConfigDict(frozen=True)

    url: str = Field(repr=False)  # Kapso's copy; works without auth, so keep it out of logs
    mime_type: str | None = None
    filename: str | None = None
    size: int | None = None  # bytes
    media_id: str | None = None  # Meta's ID: fallback if Kapso's copy fails
    sha256: str | None = None  # to check the download


class InboundMessage(BaseModel):
    """One message a user sent to the business number, flattened from Kapso's payload."""

    model_config = ConfigDict(frozen=True)

    message_id: str  # WAMID: stable across retries, use it to dedupe
    timestamp: datetime
    type: str  # "text", "image", "document", "audio", ...
    conversation_id: str  # Kapso's conversation; a new one opens after a closed one
    phone_number_id: str  # the business number that received it
    sender_phone: str | None  # can be missing (BSUID)
    sender_user_id: str | None  # business-scoped user ID
    contact_name: str | None
    text: str | None  # what the user typed: the text body, or the caption on media
    media: Media | None
    raw: MessageEvent = Field(repr=False)  # escape hatch to every field Kapso sent