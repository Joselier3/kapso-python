"""parse(): real Kapso deliveries in, InboundMessage lists out.

The fixtures are real captures, sanitized (tests/fixtures/public, see scripts/sanitize_fixture.py).
"""

import pytest
from conftest import public

from kapso import parse

SENT = "message-sent-single-text-01"
DELIVERED = "message-delivered-single-text-01"
SINGLE_TEXT = "message-received-single-text-01"
BATCH_4 = "message-received-batch4-text-01"
BATCH_6 = "message-received-batch6-text-01"
IMAGE = "message-received-batch1-image-01"
PDF = "message-received-batch1-document-01"
AUDIO = "message-received-batch1-audio-01"


def load(name: str) -> tuple[bytes, str | None]:
    raw, headers = public(name)
    return raw, headers.get("x-webhook-event")


# --- deliveries to ignore -------------------------------------------------------------


@pytest.mark.parametrize("name", [SENT, DELIVERED])
def test_status_events_are_ignored(name):
    assert parse(*load(name)) == []


@pytest.mark.parametrize("event", ["whatsapp.message.read", None])
def test_other_or_missing_event_is_ignored_without_parsing(event):
    # the body isn't even JSON: parse must decide from the event alone
    assert parse(b"not json", event) == []


# --- text -----------------------------------------------------------------------------


def test_single_text_message():
    [msg] = parse(*load(SINGLE_TEXT))

    assert msg.type == "text"
    assert msg.content.kind == "text"
    assert msg.text == msg.content.body
    assert msg.media is None
    assert msg.message_id.startswith("wamid.")
    assert msg.dedup_key == msg.message_id


def test_batch_of_4_gives_4_messages():
    assert len(parse(*load(BATCH_4))) == 4


def test_batch_of_6_keeps_order_identity_and_conversation():
    messages = parse(*load(BATCH_6))

    assert len(messages) == 6
    timestamps = [m.timestamp for m in messages]
    assert timestamps == sorted(timestamps)
    assert len({m.message_id for m in messages}) == 6
    assert len({m.conversation_id for m in messages}) == 1


# --- media ----------------------------------------------------------------------------


def test_image_message():
    [msg] = parse(*load(IMAGE))

    assert msg.content.kind == "image"
    assert msg.text is None  # sent without a caption
    assert msg.media is not None
    assert msg.media is msg.content.media
    assert msg.media.mime_type == "image/jpeg"
    assert msg.media.size == 71049
    assert msg.media.media_id


def test_pdf_message():
    [msg] = parse(*load(PDF))

    assert msg.content.kind == "document"
    assert msg.media.mime_type == "application/pdf"
    assert msg.media.filename == "file.pdf"


def test_voice_note_text_is_its_transcript():
    [msg] = parse(*load(AUDIO))

    assert msg.content.kind == "audio"
    assert msg.content.voice is True
    assert msg.media.mime_type == "audio/ogg"
    assert msg.text == msg.content.transcript == "Test transcript"


# --- sender ---------------------------------------------------------------------------


def test_sender_and_backward_compatible_fields():
    [msg] = parse(*load(SINGLE_TEXT))

    assert msg.sender.phone.startswith("1555")
    assert msg.sender.user_id.startswith("US.")
    assert msg.sender.name == "Test User"
    dumped = msg.model_dump()
    assert dumped["sender_phone"] == msg.sender.phone
    assert dumped["sender_user_id"] == msg.sender.user_id
    assert dumped["contact_name"] == msg.sender.name
