"""What the send methods take and return.

Inputs check WhatsApp's limits when they are built, so a bad message fails before any request.
Validation errors never include the value (`hide_input_in_errors`), and `repr()` leaves out
text, names, phone numbers and links: outbound content can hold customer data, and both end up
in logs. IDs your app defines (button and row ids) stay visible.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class SendResult(_Input):
    """What Meta answered for one sent message."""

    message_id: str  # the new message's WAMID: match it against status webhooks
    status: str | None = None  # Meta's message_status, e.g. "accepted" or "held_for_quality_assessment"
    wa_id: str | None = Field(default=None, repr=False)  # the phone number Meta resolved, if sent to one
    user_id: str | None = Field(default=None, repr=False)  # the BSUID, if sent to `recipient`


class Button(_Input):
    """A reply button. Up to 3 per message. Tapping it sends back an `InteractiveReply` with this `id`."""

    id: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=20, repr=False)


class ListRow(_Input):
    """One option in a list message. Picking it sends back an `InteractiveReply` with this `id`."""

    id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=24, repr=False)
    description: str | None = Field(default=None, max_length=72, repr=False)


class ListSection(_Input):
    """A group of rows. `title` is required when a list has more than one section."""

    title: str | None = Field(default=None, min_length=1, max_length=24, repr=False)
    rows: tuple[ListRow, ...] = Field(min_length=1, max_length=10)  # a tuple: frozen all the way down


class MediaHeader(_Input):
    """An image, video or document shown above a button or CTA message's body.
    `media` is a media ID from `client.media.upload()` or an https:// link."""

    kind: Literal["image", "video", "document"]
    media: str = Field(min_length=1, repr=False)  # a link can work without auth


class ContactPhone(_Input):
    phone: str = Field(min_length=1, repr=False)
    wa_id: str | None = Field(
        default=None, repr=False
    )  # set it to show a "Message" button instead of "Invite to WhatsApp"
    type: str | None = None  # a free label: "CELL", "WORK", "Móvil", ...


def _phone(value: object) -> object:
    return {"phone": value} if isinstance(value, str) else value


class ContactCard(_Input):
    """A contact card. Phones can be plain strings or `ContactPhone`s."""

    name: str = Field(min_length=1, repr=False)  # the name WhatsApp shows (Meta's formatted_name)
    first_name: str | None = Field(default=None, repr=False)  # defaults to `name`: Meta needs a first or last name
    last_name: str | None = Field(default=None, repr=False)
    company: str | None = Field(default=None, repr=False)
    phones: tuple[Annotated[ContactPhone, BeforeValidator(_phone)], ...] = Field(default=(), repr=False)
    emails: tuple[str, ...] = Field(default=(), repr=False)
    urls: tuple[str, ...] = Field(default=(), repr=False)
