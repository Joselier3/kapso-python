"""Payload builders: arguments in, the JSON Meta's `/messages` endpoint expects out. No I/O.

The async and sync clients both call these, so every rule (BSUID routing, limits, reply
context) lives in one place. Limits come from Meta's Cloud API reference. Errors are
`ValueError`s that state lengths, never the text itself.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from kapso.messages.types import Button, ContactCard, ListSection, MediaHeader
from kapso.types import Sender

# A business-scoped user ID: country code, ".", optional "ENT." (parent BSUID), then the ID.
# Phone numbers never contain a period or letters, so this can't catch one.
BSUID = re.compile(r"^[A-Z]{2}\.(?:ENT\.)?[A-Za-z0-9]{1,128}$")

Recipient = str | Sender  # a phone number, a BSUID, or the `sender` of an inbound message

TEXT_MAX = 4096
CAPTION_MAX = 1024
FILENAME_MAX = 240
INTERACTIVE_BODY_MAX = 1024
LIST_BODY_MAX = 4096  # Meta's list guide; Kapso's schema says 1024 for every interactive body
HEADER_MAX = 60
FOOTER_MAX = 60
BUTTON_LABEL_MAX = 20  # list button, CTA text
FLOW_CTA_MAX = 30
LIST_ROWS_MAX = 10
LOCATION_NAME_MAX = 100
LOCATION_ADDRESS_MAX = 300


def is_bsuid(value: str) -> bool:
    return bool(BSUID.match(value))


def check_text(name: str, value: str | None, limit: int, *, required: bool = True) -> None:
    if value is None or value == "":
        if required:
            raise ValueError(f"{name} is empty")
        return
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string, not {type(value).__name__}")
    if len(value) > limit:
        raise ValueError(f"{name} is {len(value)} characters; WhatsApp allows {limit}")


def address(to: Recipient) -> dict[str, str]:
    """Where a message goes. A BSUID goes in `recipient` (Kapso rejects one in `to`); a `Sender`
    gives both when it has both, and Meta then uses the phone number."""
    if isinstance(to, Sender):
        out = {}
        if to.phone:
            out["to"] = to.phone
        if to.user_id:
            out["recipient"] = to.user_id
        if not out:
            raise ValueError("the sender has no phone number or user ID to send to")
        return out
    if not isinstance(to, str) or not to.strip():
        raise ValueError("to must be a phone number, a BSUID or a Sender")
    return {"recipient": to} if is_bsuid(to) else {"to": to}


def message(to: Recipient, type_: str, body: Any, *, reply_to: str | None = None) -> dict[str, Any]:
    """The envelope every message shares."""
    payload: dict[str, Any] = {"messaging_product": "whatsapp", "recipient_type": "individual", **address(to)}
    if reply_to is not None:
        check_text("reply_to", reply_to, 512)
        payload["context"] = {"message_id": reply_to}
    payload["type"] = type_
    payload[type_] = body
    return payload


def media_ref(media: str) -> dict[str, str]:
    """A media ID from `client.media.upload()`, or an http(s) link Meta downloads."""
    if not isinstance(media, str) or not media.strip():
        raise ValueError("media must be a media ID or an https:// link")
    return {"link": media} if media.startswith(("https://", "http://")) else {"id": media}


# --- basic types -----------------------------------------------------------------------------


def text(to: Recipient, body: str, *, preview_url: bool | None = None, reply_to: str | None = None) -> dict:
    check_text("body", body, TEXT_MAX)
    content: dict[str, Any] = {"body": body}
    if preview_url is not None:
        content["preview_url"] = preview_url
    return message(to, "text", content, reply_to=reply_to)


def media(
    to: Recipient,
    kind: str,
    ref: str,
    *,
    caption: str | None = None,
    filename: str | None = None,
    voice: bool | None = None,
    reply_to: str | None = None,
) -> dict:
    content: dict[str, Any] = media_ref(ref)
    if caption:  # an empty caption is the same as none
        check_text("caption", caption, CAPTION_MAX)
        content["caption"] = caption
    if filename is not None:
        check_text("filename", filename, FILENAME_MAX)
        content["filename"] = filename
    if voice:
        content["voice"] = True
    return message(to, kind, content, reply_to=reply_to)


def location(
    to: Recipient,
    latitude: float,
    longitude: float,
    *,
    name: str | None = None,
    address: str | None = None,
    reply_to: str | None = None,
) -> dict:
    try:
        latitude, longitude = float(latitude), float(longitude)
    except (TypeError, ValueError):
        raise ValueError("latitude and longitude must be numbers") from None
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("latitude must be within ±90 and longitude within ±180")
    content: dict[str, Any] = {"latitude": latitude, "longitude": longitude}
    if name is not None:
        check_text("name", name, LOCATION_NAME_MAX)
        content["name"] = name
    if address is not None:
        check_text("address", address, LOCATION_ADDRESS_MAX)
        content["address"] = address
    return message(to, "location", content, reply_to=reply_to)


def contact_card(card: ContactCard) -> dict[str, Any]:
    name: dict[str, str] = {"formatted_name": card.name}
    if card.first_name or not card.last_name:
        name["first_name"] = card.first_name or card.name
    if card.last_name:
        name["last_name"] = card.last_name
    out: dict[str, Any] = {"name": name}
    if card.company:
        out["org"] = {"company": card.company}
    if card.phones:
        out["phones"] = [p.model_dump(exclude_none=True) for p in card.phones]
    if card.emails:
        out["emails"] = [{"email": e} for e in card.emails]
    if card.urls:
        out["urls"] = [{"url": u} for u in card.urls]
    return out


def contacts(to: Recipient, cards: Sequence[ContactCard], *, reply_to: str | None = None) -> dict:
    if not cards:
        raise ValueError("contacts is empty")
    return message(to, "contacts", [contact_card(c) for c in cards], reply_to=reply_to)


def reaction(to: Recipient, message_id: str, emoji: str) -> dict:
    """React to `message_id`. An empty `emoji` removes the reaction."""
    check_text("message_id", message_id, 512)
    if not isinstance(emoji, str):
        raise ValueError("emoji must be a string; pass '' to remove a reaction")
    return message(to, "reaction", {"message_id": message_id, "emoji": emoji})


def mark_read(message_id: str, *, typing: bool = False) -> dict:
    check_text("message_id", message_id, 512)
    payload: dict[str, Any] = {"messaging_product": "whatsapp", "status": "read", "message_id": message_id}
    if typing:
        payload["typing_indicator"] = {"type": "text"}
    return payload


# --- interactive -----------------------------------------------------------------------------


def _header(header: str | MediaHeader | None) -> dict[str, Any] | None:
    if header is None:
        return None
    if isinstance(header, MediaHeader):
        return {"type": header.kind, header.kind: media_ref(header.media)}
    check_text("header", header, HEADER_MAX)
    return {"type": "text", "text": header}


def interactive(
    to: Recipient,
    kind: str,
    body: str | None,
    action: dict[str, Any],
    *,
    header: str | MediaHeader | None = None,
    footer: str | None = None,
    body_max: int = INTERACTIVE_BODY_MAX,
    reply_to: str | None = None,
) -> dict:
    content: dict[str, Any] = {"type": kind}
    if (h := _header(header)) is not None:
        content["header"] = h
    if body is not None:
        check_text("body", body, body_max)
        content["body"] = {"text": body}
    if footer is not None:
        check_text("footer", footer, FOOTER_MAX)
        content["footer"] = {"text": footer}
    content["action"] = action
    return message(to, "interactive", content, reply_to=reply_to)


def buttons(
    to: Recipient,
    body: str,
    options: Sequence[Button],
    *,
    header: str | MediaHeader | None = None,
    footer: str | None = None,
    reply_to: str | None = None,
) -> dict:
    if not 1 <= len(options) <= 3:
        raise ValueError(f"a button message has 1 to 3 buttons, not {len(options)}")
    if len({b.id for b in options}) != len(options):
        raise ValueError("button ids must be unique")
    action = {"buttons": [{"type": "reply", "reply": {"id": b.id, "title": b.title}} for b in options]}
    return interactive(to, "button", body, action, header=header, footer=footer, reply_to=reply_to)


def list_message(
    to: Recipient,
    body: str,
    *,
    button: str,
    sections: Sequence[ListSection],
    header: str | None = None,
    footer: str | None = None,
    reply_to: str | None = None,
) -> dict:
    check_text("button", button, BUTTON_LABEL_MAX)
    if not sections:
        raise ValueError("a list message needs at least one section")
    if len(sections) > 1 and any(not s.title for s in sections):
        raise ValueError("every section needs a title when a list has more than one")
    rows = [r for s in sections for r in s.rows]
    if len(rows) > LIST_ROWS_MAX:
        raise ValueError(f"a list message has at most {LIST_ROWS_MAX} rows in total, not {len(rows)}")
    if len({r.id for r in rows}) != len(rows):
        raise ValueError("row ids must be unique across sections")
    action = {"button": button, "sections": [s.model_dump(exclude_none=True) for s in sections]}
    return interactive(
        to, "list", body, action, header=header, footer=footer, body_max=LIST_BODY_MAX, reply_to=reply_to
    )


def cta_url(
    to: Recipient,
    body: str,
    *,
    text: str,
    url: str,
    header: str | MediaHeader | None = None,
    footer: str | None = None,
    reply_to: str | None = None,
) -> dict:
    check_text("text", text, BUTTON_LABEL_MAX)
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        raise ValueError("url must start with https:// or http://")
    action = {"name": "cta_url", "parameters": {"display_text": text, "url": url}}
    return interactive(to, "cta_url", body, action, header=header, footer=footer, reply_to=reply_to)


def location_request(to: Recipient, body: str, *, reply_to: str | None = None) -> dict:
    return interactive(to, "location_request_message", body, {"name": "send_location"}, reply_to=reply_to)


def flow(
    to: Recipient,
    body: str,
    *,
    flow_id: str,
    cta: str,
    flow_token: str | None = None,
    screen: str | None = None,
    data: Mapping[str, Any] | None = None,
    draft: bool = False,
    header: str | None = None,
    footer: str | None = None,
    reply_to: str | None = None,
) -> dict:
    """A WhatsApp Flow. With `screen`, it opens there (`navigate`, `data` prefills it); without,
    WhatsApp asks your Flow endpoint for the first screen (`data_exchange`)."""
    check_text("flow_id", flow_id, 256)
    check_text("cta", cta, FLOW_CTA_MAX)
    if data is not None and screen is None:
        raise ValueError("data needs a screen to open")
    parameters: dict[str, Any] = {
        "flow_message_version": "3",
        "flow_id": flow_id,
        "flow_cta": cta,
        "mode": "draft" if draft else "published",
    }
    if flow_token is not None:
        parameters["flow_token"] = flow_token
    if screen is not None:
        parameters["flow_action"] = "navigate"
        parameters["flow_action_payload"] = {"screen": screen, **({"data": dict(data)} if data else {})}
    else:
        parameters["flow_action"] = "data_exchange"
    action = {"name": "flow", "parameters": parameters}
    return interactive(to, "flow", body, action, header=header, footer=footer, reply_to=reply_to)


# --- templates -------------------------------------------------------------------------------


def body_parameters(params: Sequence[str] | Mapping[str, str]) -> dict[str, Any]:
    """A template `body` component: positional (`{{1}}`, `{{2}}`) from a list, named from a dict."""
    if isinstance(params, Mapping):
        items = [{"type": "text", "parameter_name": k, "text": v} for k, v in params.items()]
    else:
        items = [{"type": "text", "text": v} for v in params]
    return {"type": "body", "parameters": items}


def template(
    to: Recipient,
    name: str,
    language: str,
    *,
    body: Sequence[str] | Mapping[str, str] | None = None,
    components: Sequence[Mapping[str, Any]] | None = None,
) -> dict:
    check_text("name", name, 512)
    check_text("language", language, 16)
    if isinstance(body, str):
        raise ValueError("body takes a list (positional) or a dict (named) of parameters, not a string")
    content: dict[str, Any] = {"name": name, "language": {"code": language}}
    parts = [dict(c) for c in components or ()]
    if body is not None:
        if any(str(c.get("type", "")).lower() == "body" for c in parts):
            raise ValueError("pass body parameters either as body= or inside components, not both")
        parts.insert(0, body_parameters(body))
    if parts:
        content["components"] = parts
    return message(to, "template", content)


def raw(payload: Mapping[str, Any]) -> dict:
    """Any message Meta accepts, as its JSON. Adds `messaging_product` if missing."""
    if not isinstance(payload, Mapping):
        raise ValueError("payload must be a dict")
    return {"messaging_product": "whatsapp", **payload}
