"""Domain types: what the app works with, independent of Kapso's wire format.

`parse()` builds these from webhook payloads. Integrations (e.g. LangGraph) consume them.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from kapso.webhooks.payloads import MessageEvent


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
