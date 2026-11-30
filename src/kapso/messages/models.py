"""Wire models for the messages endpoint's responses, exactly as Kapso returns them.

POST /meta/whatsapp/{version}/{phone_number_id}/messages
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from kapso.errors import KapsoError
from kapso.messages.types import SendResult


class _Wire(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class SentContact(_Wire):
    input: str | None = None  # the `to` (or `recipient`) we sent
    wa_id: str | None = None  # normalized phone number; absent when sending to a BSUID
    user_id: str | None = None  # BSUID, when sending to one


class SentMessage(_Wire):
    id: str  # the new message's WAMID
    message_status: str | None = None


class SendMessageResponse(_Wire):
    messaging_product: str | None = None
    contacts: list[SentContact] = []
    messages: list[SentMessage]


def send_result(data: Any) -> SendResult:
    """The public result for a send response; KapsoError if Kapso answered something else."""
    try:
        res = SendMessageResponse.model_validate(data)
        sent = res.messages[0]
    except (ValidationError, IndexError):
        raise KapsoError(None, "unexpected response shape from the send endpoint") from None
    contact = res.contacts[0] if res.contacts else None
    return SendResult(
        message_id=sent.id,
        status=sent.message_status,
        wa_id=contact.wa_id if contact else None,
        user_id=contact.user_id if contact else None,
    )
