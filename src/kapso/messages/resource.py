from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from kapso.errors import KapsoError
from kapso.messages.models import SendMessageResponse

if TYPE_CHECKING:  # only for type hints: importing it at runtime would be circular
    from kapso.client import KapsoClient


class Messages:
    """`kapso.messages`: send WhatsApp messages. One public method per message type."""

    def __init__(self, client: KapsoClient):
        self._client = client

    async def send_text(self, phone_number_id: str, to: str, body: str) -> str:
        """Send a WhatsApp text. Returns the new message's WAMID."""
        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": body},
        }
        return await self._send(phone_number_id, payload)

    async def _send(self, phone_number_id: str, payload: dict[str, Any]) -> str:
        """POST a message payload; return its WAMID or raise KapsoError."""
        from kapso.client import path_segment  # runtime import: kapso.client imports this module

        data = await self._client._meta_request("POST", f"/{path_segment(phone_number_id)}/messages", json=payload)
        try:
            return SendMessageResponse.model_validate(data).messages[0].id
        except (ValidationError, IndexError):
            raise KapsoError(None, "unexpected response shape from the send endpoint") from None
