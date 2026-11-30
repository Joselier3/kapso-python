"""Build the typed `Content` of a message from Kapso's wire `Message`.

One registry maps `message.type` (and `interactive.type` for interactive messages) to a
builder. A type with no builder, or a builder whose body is missing, gives `Unknown`:
a new WhatsApp type never raises.
"""

import json
from collections.abc import Callable

from kapso.types import (
    Contacts,
    Content,
    FlowReply,
    InteractiveReply,
    Location,
    Media,
    MediaMessage,
    QuickReply,
    Reaction,
    SharedContact,
    Text,
    Unknown,
)
from kapso.webhooks.payloads import MEDIA_TYPES, Message


def to_media(message: Message) -> Media | None:
    kapso = message.kapso
    stored = kapso.media_data if kapso else None  # Kapso's copy: same shape for every media type
    meta = message.media  # Meta's object under image/document/...: has the ID and checksum
    url = (stored.url if stored else None) or (kapso.media_url if kapso else None) or (meta.link if meta else None)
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


def _caption(message: Message) -> str | None:
    """Kapso's copy of the caption, else Meta's. Empty captions ("") become None."""
    type_data = message.kapso.message_type_data if message.kapso else None
    caption = (type_data.caption if type_data else None) or (message.media.caption if message.media else None)
    return caption or None


# Each builder returns None when the body its type promises is missing: the caller falls back to Unknown.


def _text(m: Message) -> Content | None:
    return Text(body=m.text.body) if m.text and m.text.body is not None else None


def _media(m: Message) -> Content | None:
    meta = m.media
    if meta is None and not (m.kapso and (m.kapso.media_data or m.kapso.media_url)):
        return None
    transcript = m.kapso.transcript if m.kapso else None
    return MediaMessage(
        kind=m.type,  # type: ignore[arg-type]  # registered only for MEDIA_TYPES
        media=to_media(m),
        caption=_caption(m),
        voice=meta.voice if meta else None,
        animated=meta.animated if meta else None,
        transcript=(transcript.text or None) if transcript else None,
    )


def _location(m: Message) -> Content | None:
    loc = m.location
    if loc is None:
        return None
    return Location(latitude=loc.latitude, longitude=loc.longitude, name=loc.name, address=loc.address, url=loc.url)


def _contacts(m: Message) -> Content | None:
    if m.contacts is None:
        return None
    return Contacts(
        contacts=[
            SharedContact(
                origin=c.origin,
                name=c.name.formatted_name if c.name else None,
                phones=[p.wa_id or p.phone for p in c.phones if p.wa_id or p.phone],
            )
            for c in m.contacts
        ]
    )


def _button_reply(m: Message) -> Content | None:
    option = m.interactive.button_reply if m.interactive else None
    if option is None or option.id is None:
        return None
    return InteractiveReply(kind="button_reply", id=option.id, title=option.title)


def _list_reply(m: Message) -> Content | None:
    option = m.interactive.list_reply if m.interactive else None
    if option is None or option.id is None:
        return None
    return InteractiveReply(kind="list_reply", id=option.id, title=option.title, description=option.description)


def _decode(response_json: str | None) -> dict:
    """Meta's raw Flow answers, when Kapso didn't decode them for us."""
    try:
        value = json.loads(response_json) if response_json else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _flow_reply(m: Message) -> Content | None:
    if not (m.interactive and m.interactive.nfm_reply):
        return None
    reply, kapso = m.interactive.nfm_reply, m.kapso
    response = (kapso.flow_response if kapso else None) or _decode(reply.response_json)
    return FlowReply(
        name=(kapso.flow_name if kapso else None) or reply.name,
        flow_token=(kapso.flow_token if kapso else None) or response.get("flow_token"),
        response=response,
    )


def _quick_reply(m: Message) -> Content | None:
    return QuickReply(text=m.button.text, payload=m.button.payload) if m.button else None


def _reaction(m: Message) -> Content | None:
    r = m.reaction
    return Reaction(message_id=r.message_id, emoji=r.emoji or None) if r and r.message_id else None


_INTERACTIVE: dict[str, Callable[[Message], Content | None]] = {
    "button_reply": _button_reply,
    "list_reply": _list_reply,
    "nfm_reply": _flow_reply,
}


def _interactive(m: Message) -> Content | None:
    builder = _INTERACTIVE.get(m.interactive.type or "") if m.interactive else None
    return builder(m) if builder else None


_BUILDERS: dict[str, Callable[[Message], Content | None]] = {
    "text": _text,
    **dict.fromkeys(MEDIA_TYPES, _media),
    "location": _location,
    "contacts": _contacts,
    "interactive": _interactive,
    "button": _quick_reply,
    "reaction": _reaction,
}


def _subtype(m: Message) -> str | None:
    if m.interactive:
        return m.interactive.type
    if m.unsupported:
        return m.unsupported.type
    return None


def to_content(message: Message) -> Content:
    builder = _BUILDERS.get(message.type)
    content = builder(message) if builder else None
    if content is not None:
        return content
    return Unknown(
        type=message.type,
        subtype=_subtype(message),
        raw=message.model_dump(mode="json", by_alias=True, exclude_none=True),
    )


def to_text(content: Content) -> str | None:
    """The text an agent should read: what the user typed or chose.

    text -> body; image, video, document -> caption; audio -> transcript;
    reply button or list row -> its title; template quick reply -> its text; anything else -> None.
    """
    match content:
        case Text(body=body):
            return body
        case MediaMessage(kind="audio", transcript=transcript):
            return transcript
        case MediaMessage(caption=caption):
            return caption
        case InteractiveReply(title=title) | QuickReply(text=title):
            return title or None
        case _:
            return None
