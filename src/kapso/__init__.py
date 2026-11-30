"""Python SDK for Kapso (WhatsApp Business).

The library never reads environment variables or .env files: secrets and keys are
passed in explicitly by the application that uses it.
"""

from kapso._sync.client import KapsoSyncClient
from kapso.client import KapsoClient
from kapso.errors import KapsoError, MediaChecksumMismatch, MediaTooLarge
from kapso.messages.types import Button, ContactCard, ContactPhone, ListRow, ListSection, MediaHeader, SendResult
from kapso.types import (
    Contacts,
    Content,
    FlowReply,
    InboundMessage,
    InteractiveReply,
    Location,
    Media,
    MediaMessage,
    QuickReply,
    Reaction,
    Referral,
    Sender,
    SharedContact,
    Text,
    Unknown,
)
from kapso.webhooks.events import (
    BatchInfo,
    ContactIdentityChanged,
    ConversationEvent,
    ConversationInactive,
    MarketingPreferenceChanged,
    MessagesReceived,
    StatusError,
    StatusUpdate,
    ThreadOwnershipChanged,
    ThreadStandby,
    UnknownEvent,
    WebhookEvent,
)
from kapso.webhooks.headers import UnsupportedPayloadVersion, WebhookHeaders
from kapso.webhooks.parse import parse, parse_event
from kapso.webhooks.signature import verify

__all__ = [
    "BatchInfo",
    "Button",
    "ContactCard",
    "ContactIdentityChanged",
    "ContactPhone",
    "Contacts",
    "Content",
    "ConversationEvent",
    "ConversationInactive",
    "FlowReply",
    "InboundMessage",
    "InteractiveReply",
    "KapsoClient",
    "KapsoError",
    "KapsoSyncClient",
    "ListRow",
    "ListSection",
    "Location",
    "MarketingPreferenceChanged",
    "Media",
    "MediaChecksumMismatch",
    "MediaHeader",
    "MediaMessage",
    "MediaTooLarge",
    "MessagesReceived",
    "QuickReply",
    "Reaction",
    "Referral",
    "SendResult",
    "Sender",
    "SharedContact",
    "StatusError",
    "StatusUpdate",
    "Text",
    "ThreadOwnershipChanged",
    "ThreadStandby",
    "Unknown",
    "UnknownEvent",
    "UnsupportedPayloadVersion",
    "WebhookEvent",
    "WebhookHeaders",
    "parse",
    "parse_event",
    "verify",
]
