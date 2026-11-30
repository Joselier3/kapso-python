"""Domain events: one typed object per Kapso WhatsApp webhook delivery.

`parse_event()` returns one of the `WebhookEvent` variants. Branch on the type:

    match event:
        case MessagesReceived(messages=messages): ...
        case StatusUpdate(status="failed", errors=errors): ...
        case UnknownEvent(): ...

Every variant has `name` (the event), `delivery_id` (X-Idempotency-Key) and `phone_number_id`.
`dedup_key` says what to remember so the app acts on each thing once; see each class.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from kapso.types import InboundMessage


class _Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str | None
    delivery_id: str | None  # the delivery, not the content: a batch fallback can resend under a new key
    phone_number_id: str | None
    raw: Any = Field(default=None, repr=False)  # the wire payload: every field Kapso sent, modeled or not

    @property
    def dedup_key(self) -> str | None:
        return self.delivery_id


class BatchInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    size: int | None = None
    window_ms: int | None = None
    first_sequence: int | None = None  # per conversation: a jump from the last batch means a gap
    last_sequence: int | None = None
    conversation_id: str | None = None


class MessagesReceived(_Event):
    """`whatsapp.message.received`, single or batched.

    `messages` holds only what a user just sent: outbound echoes, imported history and passive
    messages (handled by another app) are dropped. Dedup each message by its own `dedup_key`."""

    messages: list[InboundMessage]
    batch: bool = False
    batch_info: BatchInfo | None = None

    @property
    def dedup_key(self) -> None:
        return None


class StatusError(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: int | None = None  # Meta's code, e.g. 131047 (24-hour window closed)
    title: str | None = None
    message: str | None = None
    details: str | None = None


class StatusUpdate(_Event):
    """`whatsapp.message.sent | delivered | read | failed`: a step in an outbound message's delivery.

    Statuses arrive in no guaranteed order, and Meta skips `delivered` when the read happens at the
    same time. Never move a stored status backward (read -> delivered)."""

    status: str  # "sent" | "delivered" | "read" | "failed" (open set)
    message_id: str  # the WAMID of your outbound message
    message_type: str
    conversation_id: str
    timestamp: datetime | None  # when this status happened, else the message's timestamp
    recipient_phone: str | None = Field(default=None, repr=False)
    recipient_user_id: str | None = Field(default=None, repr=False)
    errors: list[StatusError] = []  # failed only
    billable: bool | None = None
    pricing_category: str | None = None  # "service", "marketing", "utility", ...

    @property
    def dedup_key(self) -> str:
        return f"{self.message_id}:{self.status}"


class ConversationEvent(_Event):
    """`whatsapp.conversation.created` or `whatsapp.conversation.ended`."""

    conversation_id: str
    status: str | None = None
    contact_name: str | None = Field(default=None, repr=False)
    phone: str | None = Field(default=None, repr=False)
    user_id: str | None = Field(default=None, repr=False)
    messages_count: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ConversationInactive(ConversationEvent):
    """`whatsapp.conversation.inactive`: no message for the webhook's `inactivity_minutes`.

    A subclass of ConversationEvent: in a `match`, put `case ConversationInactive()` first."""

    inactive_minutes: int | None = None
    since_message_id: str | None = None  # WAMID of the last message before the silence


class ContactIdentityChanged(_Event):
    """`whatsapp.contact.identity_changed`: the contact's business-scoped user ID changed."""

    contact_id: str
    phone: str | None = Field(default=None, repr=False)
    user_id: str | None = Field(default=None, repr=False)
    parent_user_id: str | None = Field(default=None, repr=False)
    username: str | None = Field(default=None, repr=False)
    previous_user_id: str | None = Field(default=None, repr=False)
    previous_parent_user_id: str | None = Field(default=None, repr=False)


class MarketingPreferenceChanged(_Event):
    """`whatsapp.contact.marketing_preference_changed`: the user stopped or resumed marketing messages."""

    contact_id: str
    phone: str | None = Field(default=None, repr=False)
    status: str | None = None  # "stopped" | "resumed"
    previous_status: str | None = None
    detail: str | None = Field(default=None, repr=False)  # why, in words
    occurred_at: datetime | None = None
    sequence: int | None = None  # apply only a sequence greater than the last one applied

    @property
    def dedup_key(self) -> str | None:
        return f"{self.contact_id}:{self.sequence}" if self.sequence is not None else self.delivery_id


class ThreadOwnershipChanged(_Event):
    """`whatsapp.thread.ownership_changed` (shared numbers): which app owns the conversation."""

    conversation_id: str
    thread_id: str | None = None
    event_id: str | None = None
    source: str | None = None
    ownership: str | None = None  # "this_app" | "other_app" | "idle" | "unknown"
    owner_role: str | None = None
    previous_ownership: str | None = None
    previous_owner_role: str | None = None
    observed_at: datetime | None = None

    @property
    def dedup_key(self) -> str | None:
        return self.event_id or self.delivery_id


class ThreadStandby(_Event):
    """`whatsapp.thread.standby` (shared numbers): a message or status another app handles.
    Don't reply to it."""

    kind: str | None  # "message_received" | "message_sent" | "status"
    status: str | None = None  # kind == "status" only
    message_id: str
    message_type: str
    conversation_id: str


class UnknownEvent(_Event):
    """An event this SDK doesn't model (or a delivery with no X-Webhook-Event). `body` is the
    decoded JSON, or None if the body wasn't JSON."""

    body: Any = Field(default=None, repr=False)


WebhookEvent = (
    MessagesReceived
    | StatusUpdate
    | ConversationEvent
    | ConversationInactive
    | ContactIdentityChanged
    | MarketingPreferenceChanged
    | ThreadOwnershipChanged
    | ThreadStandby
    | UnknownEvent
)
