"""Domain types: what the app works with, independent of Kapso's wire format.

`parse()` and `parse_event()` build these from webhook payloads. Integrations (e.g. LangGraph)
consume them.

Privacy: fields that hold what a person wrote or who they are (text, phone numbers, names,
coordinates, media URLs) are left out of `repr()`, so logging one of these objects never
leaks them. They are still regular fields: `msg.text`, `msg.sender.phone`, `model_dump()`.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from kapso.webhooks.payloads import MessageEvent


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Media(_Frozen):
    """A reference to a file, not the file. Download it only when the agent needs it:
    `await client.media.download(media, phone_number_id=...)`."""

    url: str = Field(repr=False)  # Kapso's copy; works without auth, so keep it out of logs
    mime_type: str | None = None
    filename: str | None = Field(default=None, repr=False)
    size: int | None = None  # bytes
    media_id: str | None = None  # Meta's ID: fallback if Kapso's copy fails
    sha256: str | None = None  # base64 SHA-256, to check the download


class Sender(_Frozen):
    """Who wrote the message. During WhatsApp's BSUID rollout any field can be None:
    a user with a username may have no phone number in the payload."""

    phone: str | None = Field(default=None, repr=False)  # message.from
    user_id: str | None = Field(default=None, repr=False)  # business-scoped user ID (BSUID)
    parent_user_id: str | None = Field(default=None, repr=False)
    username: str | None = Field(default=None, repr=False)
    name: str | None = Field(default=None, repr=False)  # the WhatsApp profile name Kapso stores


# --- content: one variant per kind of message ----------------------------------------------


class Text(_Frozen):
    kind: Literal["text"] = "text"
    body: str = Field(repr=False)


class MediaMessage(_Frozen):
    """An image, video, audio file or voice note, document or sticker."""

    kind: Literal["image", "video", "audio", "document", "sticker"]
    media: Media | None  # None only if Kapso sent no URL at all
    caption: str | None = Field(default=None, repr=False)
    voice: bool | None = None  # audio: True for a voice note recorded in WhatsApp
    animated: bool | None = None  # sticker
    transcript: str | None = Field(default=None, repr=False)  # audio: Kapso's transcription


class Location(_Frozen):
    kind: Literal["location"] = "location"
    latitude: float | None = Field(default=None, repr=False)
    longitude: float | None = Field(default=None, repr=False)
    name: str | None = Field(default=None, repr=False)
    address: str | None = Field(default=None, repr=False)
    url: str | None = Field(default=None, repr=False)


class SharedContact(_Frozen):
    origin: str | None = None  # "contact_request" (tapped a request-contact CTA) or "other"
    name: str | None = Field(default=None, repr=False)
    phones: list[str] = Field(default=[], repr=False)  # wa_id when WhatsApp gives one, else phone


class Contacts(_Frozen):
    kind: Literal["contacts"] = "contacts"
    contacts: list[SharedContact]


class InteractiveReply(_Frozen):
    """The user tapped a reply button (`button_reply`) or picked a list row (`list_reply`)."""

    kind: Literal["button_reply", "list_reply"]
    id: str  # the id your app gave the button or row
    title: str | None = Field(default=None, repr=False)
    description: str | None = Field(default=None, repr=False)


class FlowReply(_Frozen):
    """The user submitted a WhatsApp Flow (`interactive.nfm_reply`)."""

    kind: Literal["flow_reply"] = "flow_reply"
    name: str | None = None
    flow_token: str | None = None
    response: dict[str, Any] = Field(default={}, repr=False)  # the Flow's answers


class QuickReply(_Frozen):
    """The user tapped a quick-reply button on a template (Meta's `type: button`)."""

    kind: Literal["quick_reply"] = "quick_reply"
    text: str | None = Field(default=None, repr=False)
    payload: str | None = None


class Reaction(_Frozen):
    kind: Literal["reaction"] = "reaction"
    message_id: str  # the WAMID reacted to
    emoji: str | None = None  # None when the reaction was removed

    @property
    def removed(self) -> bool:
        return not self.emoji


class Unknown(_Frozen):
    """A type this SDK doesn't model yet, or a known type with a missing body.

    `type` and `subtype` say what it is (e.g. "unsupported" / "poll", or "interactive" /
    "product"). `raw` is the whole message as Kapso sent it, so nothing is lost."""

    kind: Literal["unknown"] = "unknown"
    type: str
    subtype: str | None = None
    raw: dict[str, Any] = Field(repr=False)


Content = Annotated[
    Text | MediaMessage | Location | Contacts | InteractiveReply | FlowReply | QuickReply | Reaction | Unknown,
    Field(discriminator="kind"),
]


class Referral(_Frozen):
    """The user came from a click-to-WhatsApp ad or post."""

    source_type: str | None = None  # "ad" | "post"
    source_id: str | None = None
    source_url: str | None = Field(default=None, repr=False)
    headline: str | None = Field(default=None, repr=False)
    body: str | None = Field(default=None, repr=False)
    ctwa_clid: str | None = None  # click ID, for ad attribution


class InboundMessage(_Frozen):
    """One message a user sent to the business number, flattened from Kapso's payload."""

    message_id: str  # WAMID: stable across retries
    timestamp: datetime
    type: str  # Meta's type: "text", "image", "interactive", ... (open set)
    conversation_id: str  # Kapso's conversation; a new one opens after a closed one
    phone_number_id: str  # the business number that received it
    sender: Sender
    content: Content  # typed by kind: `match msg.content: case Text(body=b): ...`
    text: str | None = Field(repr=False)  # the text to act on; see parse.to_text for each kind
    media: Media | None  # same as content.media for media messages, else None
    reply_to: str | None = None  # the WAMID this message replies to (swipe-reply)
    forwarded: bool = False
    referral: Referral | None = None
    is_new_conversation: bool = False
    raw: MessageEvent = Field(repr=False)  # escape hatch to every field Kapso sent

    @computed_field(repr=False)
    @property
    def dedup_key(self) -> str:
        """Process a message once per key. Retries and batch fallbacks repeat the WAMID."""
        return self.message_id

    # Kept from 0.1.0a2 so existing code and model_dump() keep working.
    @computed_field(repr=False)
    @property
    def sender_phone(self) -> str | None:
        return self.sender.phone

    @computed_field(repr=False)
    @property
    def sender_user_id(self) -> str | None:
        return self.sender.user_id

    @computed_field(repr=False)
    @property
    def contact_name(self) -> str | None:
        return self.sender.name
