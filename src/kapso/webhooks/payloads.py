"""Wire models: Kapso's WhatsApp webhook payloads (`kind: kapso`, payload v2), as sent.

One model per event shape. `wire_model_for(event)` picks the model from the `X-Webhook-Event`
header, because a single delivery doesn't carry its event name in the body.

These models are lenient on purpose:
- They require only what Kapso always sends for an event. Everything else is optional,
  because Kapso's own examples omit fields its real deliveries include (and the reverse).
- `extra="allow"` keeps keys these models don't declare in `model_extra`, so a new Kapso or
  Meta field is never lost and never breaks validation.

Only the webhook code imports these. Apps work with the domain types that `parse()` and
`parse_event()` build (`kapso.InboundMessage`, `kapso.StatusUpdate`, ...).
"""

from datetime import datetime
from typing import Annotated, Any, Literal, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Discriminator, Field, Tag, TypeAdapter

# Validation errors must not echo the payload: it holds phone numbers and message text, and
# apps log exceptions. (`ValidationError.errors()` still includes each input; don't log that.)
_CONFIG = ConfigDict(extra="allow", populate_by_name=True, hide_input_in_errors=True)


class Wire(BaseModel):
    model_config = _CONFIG


def _none_to_empty(value: Any) -> Any:
    return [] if value is None else value


# A list Kapso may send as `null`: read it as empty instead of rejecting the whole delivery.
T = TypeVar("T")
ListOrNull = Annotated[list[T], BeforeValidator(_none_to_empty)]


# --- message content (Meta's object, under a key named after `message.type`) ----------


class TextContent(Wire):
    body: str | None = None


class MediaContent(Wire):
    """Meta's media object, under `image`, `video`, `audio`, `document` or `sticker`."""

    id: str | None = None  # Meta media ID: fetch a fresh URL via GET /meta/whatsapp/v24.0/{id}
    mime_type: str | None = None
    sha256: str | None = None  # base64 SHA-256 of the file
    url: str | None = None  # Meta's copy (lookaside.fbsbx.com): needs Meta's token, 401 otherwise
    link: str | None = None  # Kapso's copy: same as kapso.media_url
    filename: str | None = None  # documents only
    caption: str | None = None
    voice: bool | None = None  # audio: True for a voice note recorded in WhatsApp
    animated: bool | None = None  # sticker


class LocationContent(Wire):
    latitude: float | None = None
    longitude: float | None = None
    name: str | None = None
    address: str | None = None
    url: str | None = None


class ContactName(Wire):
    formatted_name: str | None = None
    first_name: str | None = None
    last_name: str | None = None


class ContactPhone(Wire):
    phone: str | None = None
    wa_id: str | None = None
    type: str | None = None


class ContactCard(Wire):
    origin: str | None = None  # "contact_request" (user tapped a request-contact CTA) or "other"
    name: ContactName | None = None
    phones: ListOrNull[ContactPhone] = []
    vcard: str | None = None


class ReplyOption(Wire):
    """The option a user tapped: a reply button or a list row."""

    id: str | None = None
    title: str | None = None
    description: str | None = None  # list rows only


class FlowResponse(Wire):
    name: str | None = None
    body: str | None = None
    response_json: str | None = None  # the Flow's answers, as a JSON string


class InteractiveContent(Wire):
    type: str | None = None  # "button_reply" | "list_reply" | "nfm_reply" | ... (open set)
    button_reply: ReplyOption | None = None
    list_reply: ReplyOption | None = None
    nfm_reply: FlowResponse | None = None


class ButtonContent(Wire):
    """A template quick-reply button tap (`type: button`). Not the same as `button_reply`."""

    text: str | None = None
    payload: str | None = None


class ReactionContent(Wire):
    message_id: str | None = None
    emoji: str | None = None  # missing or "" when the user removed the reaction


class UnsupportedContent(Wire):
    type: str | None = None  # what WhatsApp couldn't forward: "poll", "edit", ...


class Context(Wire):
    """Set on a reply (swipe) to a specific message, or on a forwarded message."""

    from_: str | None = Field(default=None, alias="from")
    id: str | None = None  # the WAMID being replied to
    forwarded: bool | None = None
    frequently_forwarded: bool | None = None


class Referral(Wire):
    """Set when the user came from a click-to-WhatsApp ad or post."""

    source_url: str | None = None
    source_id: str | None = None
    source_type: str | None = None  # "ad" | "post"
    headline: str | None = None
    body: str | None = None
    media_type: str | None = None
    ctwa_clid: str | None = None


class ErrorDetail(Wire):
    code: int | None = None  # Meta's error code, e.g. 131047 (24-hour window closed)
    title: str | None = None
    message: str | None = None
    error_data: dict[str, Any] | None = None
    href: str | None = None


# --- message.kapso ---------------------------------------------------------------------


class MediaData(Wire):
    """Kapso's stored copy of the file. Same shape for every media type."""

    url: str | None = None  # works without auth: treat it like a password, never log it
    content_type: str | None = None
    filename: str | None = None
    byte_size: int | None = None


class MessageTypeData(Wire):
    caption: str | None = None  # "" when the user typed nothing
    has_media: bool | None = None


class Transcript(Wire):
    text: str | None = None


class Pricing(Wire):
    billable: bool | None = None
    type: str | None = None  # e.g. "free_customer_service"
    category: str | None = None  # e.g. "service", "marketing", "utility"
    subtype: str | None = None
    pricing_model: str | None = None


class MessageStatus(Wire):
    """One raw Meta status event in an outbound message's history (sent -> delivered -> read)."""

    id: str | None = None  # same WAMID as the message
    status: str | None = None  # "sent" | "delivered" | "read" | "failed" | "played" (open set)
    timestamp: datetime | None = None
    recipient_id: str | None = None  # omitted when the message went to a BSUID
    recipient_user_id: str | None = None
    recipient_parent_user_id: str | None = None
    pricing: Pricing | None = None
    errors: ListOrNull[ErrorDetail] = []


class MessageKapso(Wire):
    direction: str | None = None  # "inbound" | "outbound"
    origin: str | None = None  # "cloud_api" | "business_app" | "history_sync" | "other_app" | ...
    status: str | None = None  # latest status: "received", "sent", "delivered", ...
    processing_status: str | None = None
    has_media: bool | None = None
    passive: bool | None = None  # handled by another app (Meta Business Agent numbers)
    content: str | None = None  # a text rendering of the whole message (includes media URLs)
    statuses: ListOrNull[MessageStatus] = []  # outbound only; missing on real "sent" deliveries
    transcript: Transcript | None = None  # audio only
    media_url: str | None = None  # Kapso's copy; same as media_data.url
    media_data: MediaData | None = None
    message_type_data: MessageTypeData | None = None
    flow_response: dict[str, Any] | None = None  # nfm_reply: response_json, already decoded
    flow_token: str | None = None
    flow_name: str | None = None


class Message(Wire):
    id: str  # the WAMID
    type: str  # "text", "image", ... (open set: WhatsApp keeps adding types)
    timestamp: datetime  # unix seconds in a string; Pydantic converts it
    # inbound messages have `from`, outbound ones have `to`; both can be missing (BSUID)
    from_: str | None = Field(default=None, alias="from")
    from_user_id: str | None = None
    from_parent_user_id: str | None = None
    to: str | None = None
    to_user_id: str | None = None
    to_parent_user_id: str | None = None
    username: str | None = None
    # the content sits under a key named after `type`
    text: TextContent | None = None
    image: MediaContent | None = None
    video: MediaContent | None = None
    audio: MediaContent | None = None
    document: MediaContent | None = None
    sticker: MediaContent | None = None
    location: LocationContent | None = None
    contacts: list[ContactCard] | None = None
    interactive: InteractiveContent | None = None
    button: ButtonContent | None = None
    reaction: ReactionContent | None = None
    unsupported: UnsupportedContent | None = None
    template: dict[str, Any] | None = None  # outbound only
    context: Context | None = None
    referral: Referral | None = None
    errors: ListOrNull[ErrorDetail] = []  # e.g. 131051 on `unsupported`
    kapso: MessageKapso | None = None

    @property
    def media(self) -> MediaContent | None:
        """The media object for this message's type, if it has one."""
        value = getattr(self, self.type, None) if self.type in MEDIA_TYPES else None
        return value if isinstance(value, MediaContent) else None


MEDIA_TYPES = ("image", "video", "audio", "document", "sticker")


# --- conversation ---------------------------------------------------------------------


class ThreadState(Wire):
    """Shared numbers only: which app currently owns the conversation."""

    ownership: str | None = None  # "this_app" | "other_app" | "idle" | "unknown"
    owner_role: str | None = None
    passive: bool | None = None


class ConversationKapso(Wire):
    messages_count: int | None = None
    last_message_id: str | None = None
    last_message_type: str | None = None
    last_message_timestamp: datetime | None = None
    last_message_text: str | None = None
    last_inbound_at: datetime | None = None
    last_outbound_at: datetime | None = None
    thread: ThreadState | None = None


class Conversation(Wire):
    id: str
    status: str | None = None  # "active" | "ended"
    phone_number_id: str | None = None
    phone_number: str | None = None  # the customer's number; can be missing (BSUID)
    contact_name: str | None = None
    business_scoped_user_id: str | None = None
    parent_business_scoped_user_id: str | None = None
    username: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    last_active_at: datetime | None = None
    metadata: dict[str, Any] | None = None
    kapso: ConversationKapso | None = None


# --- whatsapp.message.* ----------------------------------------------------------------


class MessageEvent(Wire):
    """Single delivery of any `whatsapp.message.*` event. Also the shape of each batch item."""

    message: Message
    conversation: Conversation
    phone_number_id: str
    is_new_conversation: bool | None = None


class BatchInfo(Wire):
    size: int | None = None
    window_ms: int | None = None
    first_sequence: int | None = None  # sequences are per conversation: use them to spot gaps
    last_sequence: int | None = None
    conversation_id: str | None = None


class MessageReceivedBatch(Wire):
    """Batched delivery (buffering on). Sent even when the batch holds one message."""

    type: str  # "whatsapp.message.received"
    batch: Literal[True]
    data: ListOrNull[MessageEvent]
    batch_info: BatchInfo | None = None


def _shape(payload: Any) -> str:
    """Tell the two shapes apart. The single shape has no field to discriminate on,
    so a plain `Field(discriminator=...)` can't work; a callable can."""
    if isinstance(payload, dict):
        return "batch" if payload.get("batch") is True else "single"
    return "batch" if isinstance(payload, MessageReceivedBatch) else "single"


MessagePayload = Annotated[
    Annotated[MessageReceivedBatch, Tag("batch")] | Annotated[MessageEvent, Tag("single")],
    Discriminator(_shape),
]

# `payload_adapter.validate_json(raw_bytes)` returns a MessageReceivedBatch or a MessageEvent.
payload_adapter: TypeAdapter[MessagePayload] = TypeAdapter(MessagePayload, config=_CONFIG)


# --- whatsapp.conversation.* -------------------------------------------------------------


class ConversationPayload(Wire):
    """`whatsapp.conversation.created` and `whatsapp.conversation.ended`."""

    conversation: Conversation
    phone_number_id: str


class SinceMessage(Wire):
    id: str | None = None  # Kapso's message ID
    whatsapp_message_id: str | None = None  # the WAMID
    direction: str | None = None
    created_at: datetime | None = None


class Inactivity(Wire):
    minutes: int | None = None


class ConversationInactivePayload(ConversationPayload):
    since_message: SinceMessage | None = None
    inactivity: Inactivity | None = None


# --- whatsapp.contact.* ------------------------------------------------------------------


class Contact(Wire):
    id: str
    customer_id: str | None = None
    wa_id: str | None = None
    profile_name: str | None = None
    display_name: str | None = None
    business_scoped_user_id: str | None = None
    parent_business_scoped_user_id: str | None = None
    username: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    sandbox: bool | None = None
    metadata: dict[str, Any] | None = None


class PreviousIdentity(Wire):
    business_scoped_user_id: str | None = None
    parent_business_scoped_user_id: str | None = None


class ContactIdentityPayload(Wire):
    contact: Contact
    previous: PreviousIdentity | None = None
    phone_number_id: str


class MarketingPreference(Wire):
    status: str | None = None  # "stopped" | "resumed"
    previous_status: str | None = None
    detail: str | None = None
    occurred_at: datetime | None = None
    sequence: int | None = None  # apply only a sequence greater than the last one applied


class MarketingPreferencePayload(Wire):
    contact: Contact
    marketing_preference: MarketingPreference
    phone_number_id: str


# --- whatsapp.thread.* -------------------------------------------------------------------


class Thread(Wire):
    id: str | None = None
    event_id: str | None = None  # stable per ownership change: the dedup key
    source: str | None = None  # "handover", "owner_message", "thread_control_take", ...
    observed_at: datetime | None = None
    ownership: str | None = None
    owner_role: str | None = None
    previous_ownership: str | None = None
    previous_owner_role: str | None = None


class ThreadOwnershipPayload(Wire):
    thread: Thread
    conversation: Conversation
    phone_number_id: str


class Standby(Wire):
    kind: str | None = None  # "message_received" | "message_sent" | "status"
    status: str | None = None  # kind == "status" only


class ThreadStandbyPayload(Wire):
    standby: Standby
    message: Message
    conversation: Conversation
    phone_number_id: str
    is_new_conversation: bool | None = None


# --- registry: event name -> wire model ----------------------------------------------------

MESSAGE_RECEIVED = "whatsapp.message.received"
STATUS_EVENTS = tuple(f"whatsapp.message.{s}" for s in ("sent", "delivered", "read", "failed"))

_REGISTRY: dict[str, TypeAdapter[Any]] = {
    MESSAGE_RECEIVED: payload_adapter,
    **dict.fromkeys(STATUS_EVENTS, TypeAdapter(MessageEvent)),
    "whatsapp.conversation.created": TypeAdapter(ConversationPayload),
    "whatsapp.conversation.ended": TypeAdapter(ConversationPayload),
    "whatsapp.conversation.inactive": TypeAdapter(ConversationInactivePayload),
    "whatsapp.contact.identity_changed": TypeAdapter(ContactIdentityPayload),
    "whatsapp.contact.marketing_preference_changed": TypeAdapter(MarketingPreferencePayload),
    "whatsapp.thread.ownership_changed": TypeAdapter(ThreadOwnershipPayload),
    "whatsapp.thread.standby": TypeAdapter(ThreadStandbyPayload),
}


def wire_model_for(event: str | None) -> TypeAdapter[Any] | None:
    """The adapter that validates `event`'s body, or None for an event this SDK doesn't know.

    `wire_model_for(event).validate_json(raw_body)` returns the wire model.
    """
    return _REGISTRY.get(event) if event else None
