"""Wire models for the messages endpoint's responses, exactly as Kapso returns them.

POST /meta/whatsapp/{version}/{phone_number_id}/messages
"""

from pydantic import BaseModel


class SentContact(BaseModel):
    input: str  # the `to` (or `recipient`) we sent
    wa_id: str | None = None  # normalized phone number; absent when sending to a BSUID
    user_id: str | None = None  # BSUID, when sending to one


class SentMessage(BaseModel):
    id: str  # the new message's WAMID
    message_status: str | None = None


class SendMessageResponse(BaseModel):
    messaging_product: str
    contacts: list[SentContact] = []
    messages: list[SentMessage]
