"""`client.messages`: send WhatsApp messages through Kapso's Meta proxy.

`scripts/unasync.py` generates the sync version (`kapso/_sync/messages.py`) from this file.
Payloads are built in `kapso.messages.build`, shared by both.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from kapso._http import path_segment
from kapso.messages import build
from kapso.messages.build import Recipient
from kapso.messages.models import send_result
from kapso.messages.types import Button, ContactCard, ListSection, MediaHeader, SendResult

if TYPE_CHECKING:  # only for type hints: importing it at runtime would be circular
    from kapso.client import KapsoClient
    from kapso.types import InboundMessage


class Messages:
    """Send messages. Every method takes the business number (`phone_number_id`) and the
    recipient (`to`: a phone number, a BSUID, or `msg.sender`), and returns a `SendResult`.

    `reply_to` quotes an earlier message (its WAMID). Bad input raises `ValueError` before any
    request; API failures raise `KapsoError` (e.g. code 131047: the 24-hour window is closed,
    send a template instead).
    """

    def __init__(self, client: KapsoClient):
        self._client = client

    async def send_text(
        self,
        phone_number_id: str,
        to: Recipient,
        body: str,
        *,
        preview_url: bool | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """A text message, up to 4096 characters. `preview_url=True` shows a preview of the first link."""
        return await self.send_raw(phone_number_id, build.text(to, body, preview_url=preview_url, reply_to=reply_to))

    async def reply_text(self, msg: InboundMessage, body: str, *, quote: bool = False) -> SendResult:
        """Answer an inbound message: same business number, same sender. `quote=True` shows it as a reply."""
        return await self.send_text(msg.phone_number_id, msg.sender, body, reply_to=msg.message_id if quote else None)

    async def send_image(
        self,
        phone_number_id: str,
        to: Recipient,
        media: str,
        *,
        caption: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """`media` is a media ID from `client.media.upload()` or an https:// link (JPEG or PNG, up to 5 MB)."""
        payload = build.media(to, "image", media, caption=caption, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_video(
        self,
        phone_number_id: str,
        to: Recipient,
        media: str,
        *,
        caption: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """`media` is a media ID or an https:// link (MP4 or 3GP, up to 16 MB)."""
        payload = build.media(to, "video", media, caption=caption, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_audio(
        self, phone_number_id: str, to: Recipient, media: str, *, voice: bool = False, reply_to: str | None = None
    ) -> SendResult:
        """`voice=True` sends a voice note (OGG/Opus only); otherwise an audio file."""
        payload = build.media(to, "audio", media, voice=voice, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_document(
        self,
        phone_number_id: str,
        to: Recipient,
        media: str,
        *,
        filename: str | None = None,
        caption: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """`filename` is what the user sees and saves (keep the extension). Up to 100 MB."""
        payload = build.media(to, "document", media, caption=caption, filename=filename, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_sticker(
        self, phone_number_id: str, to: Recipient, media: str, *, reply_to: str | None = None
    ) -> SendResult:
        """A WebP sticker (static up to 100 KB, animated up to 500 KB)."""
        return await self.send_raw(phone_number_id, build.media(to, "sticker", media, reply_to=reply_to))

    async def send_location(
        self,
        phone_number_id: str,
        to: Recipient,
        latitude: float,
        longitude: float,
        *,
        name: str | None = None,
        address: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        payload = build.location(to, latitude, longitude, name=name, address=address, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_contacts(
        self, phone_number_id: str, to: Recipient, contacts: Sequence[ContactCard], *, reply_to: str | None = None
    ) -> SendResult:
        """One or more contact cards. They have no caption: send a text before or after."""
        return await self.send_raw(phone_number_id, build.contacts(to, contacts, reply_to=reply_to))

    async def send_reaction(self, phone_number_id: str, to: Recipient, message_id: str, emoji: str) -> SendResult:
        """React to `message_id` with one emoji. `emoji=""` removes your reaction."""
        return await self.send_raw(phone_number_id, build.reaction(to, message_id, emoji))

    async def send_buttons(
        self,
        phone_number_id: str,
        to: Recipient,
        body: str,
        buttons: Sequence[Button],
        *,
        header: str | MediaHeader | None = None,
        footer: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """Up to 3 reply buttons. The tap comes back as an `InteractiveReply` with the button's id."""
        payload = build.buttons(to, body, buttons, header=header, footer=footer, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_list(
        self,
        phone_number_id: str,
        to: Recipient,
        body: str,
        *,
        button: str,
        sections: Sequence[ListSection],
        header: str | None = None,
        footer: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """A list of up to 10 rows behind a `button` label. The pick comes back as an `InteractiveReply`."""
        payload = build.list_message(
            to, body, button=button, sections=sections, header=header, footer=footer, reply_to=reply_to
        )
        return await self.send_raw(phone_number_id, payload)

    async def send_cta_url(
        self,
        phone_number_id: str,
        to: Recipient,
        body: str,
        *,
        text: str,
        url: str,
        header: str | MediaHeader | None = None,
        footer: str | None = None,
        reply_to: str | None = None,
    ) -> SendResult:
        """A button that opens `url`. `text` is the button label (up to 20 characters)."""
        payload = build.cta_url(to, body, text=text, url=url, header=header, footer=footer, reply_to=reply_to)
        return await self.send_raw(phone_number_id, payload)

    async def send_location_request(
        self, phone_number_id: str, to: Recipient, body: str, *, reply_to: str | None = None
    ) -> SendResult:
        """Ask the user to share their location. It comes back as a `Location` message."""
        return await self.send_raw(phone_number_id, build.location_request(to, body, reply_to=reply_to))

    async def send_flow(
        self,
        phone_number_id: str,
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
    ) -> SendResult:
        """A WhatsApp Flow behind a `cta` button. The answers come back as a `FlowReply`."""
        payload = build.flow(
            to,
            body,
            flow_id=flow_id,
            cta=cta,
            flow_token=flow_token,
            screen=screen,
            data=data,
            draft=draft,
            header=header,
            footer=footer,
            reply_to=reply_to,
        )
        return await self.send_raw(phone_number_id, payload)

    async def send_template(
        self,
        phone_number_id: str,
        to: Recipient,
        name: str,
        language: str,
        *,
        body: Sequence[str] | Mapping[str, str] | None = None,
        components: Sequence[Mapping[str, Any]] | None = None,
    ) -> SendResult:
        """An approved template: the only kind of message allowed outside the 24-hour window.

        `body` fills the body's variables: a list for positional ones (`{{1}}`), a dict for named
        ones. `components` takes Meta's component objects as they are (header, buttons, ...).
        """
        payload = build.template(to, name, language, body=body, components=components)
        return await self.send_raw(phone_number_id, payload)

    async def mark_read(self, phone_number_id: str, message_id: str, *, typing: bool = False) -> None:
        """Mark an inbound message (and the ones before it) as read. `typing=True` also shows a
        typing indicator until you send a message or 25 seconds pass."""
        await self._client._meta_request(
            "POST", f"/{path_segment(phone_number_id)}/messages", json=build.mark_read(message_id, typing=typing)
        )

    async def send_raw(self, phone_number_id: str, payload: Mapping[str, Any]) -> SendResult:
        """Send any message as Meta's JSON, for types this SDK doesn't model yet."""
        data = await self._client._meta_request(
            "POST", f"/{path_segment(phone_number_id)}/messages", json=build.raw(payload)
        )
        return send_result(data)
