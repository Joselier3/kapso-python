"""parse(): real Kapso deliveries in, InboundMessage lists out.

The fixtures are real captures (gitignored: they hold phone numbers and message text).
A test whose fixture is missing is skipped, not failed, so a fresh clone still runs green.
"""

import json
from pathlib import Path

import pytest

from kapso_python.parse import parse

FIXTURES = Path(__file__).parent / "fixtures"

SENT = "20261128-222945-sent"
DELIVERED = "20261128-222947-delivered"
SINGLE_TEXT = "20261128-234941-659203"
BATCH_4 = "20261129-040355-190107"
BATCH_6 = "20261129-040357-271392"
IMAGE = "20261129-163405-358381"
PDF = "20261129-163446-145724"
AUDIO = "20261129-180649-40bb0b8d"


def load(name: str) -> tuple[bytes, str | None]:
    """A fixture's raw body and its x-webhook-event header."""
    body_path = FIXTURES / f"{name}.body"
    if not body_path.exists():
        pytest.skip(f"fixture {name} not captured on this machine")
    headers = json.loads((FIXTURES / f"{name}.headers.json").read_text())
    return body_path.read_bytes(), headers.get("x-webhook-event")


# --- deliveries to ignore -------------------------------------------------------------


@pytest.mark.parametrize("name", [SENT, DELIVERED])
def test_status_events_are_ignored(name):
    raw_body, event = load(name)
    assert parse(raw_body, event) == []


@pytest.mark.parametrize("event", ["whatsapp.message.read", None])
def test_other_or_missing_event_is_ignored_without_parsing(event):
    # the body isn't even JSON: parse must decide from the event alone
    assert parse(b"not json", event) == []


# --- text -----------------------------------------------------------------------------


def test_single_text_message():
    messages = parse(*load(SINGLE_TEXT))

    assert len(messages) == 1
    msg = messages[0]
    assert msg.type == "text"
    assert msg.text is not None
    assert msg.media is None
    assert msg.message_id.startswith("wamid.")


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

    assert msg.type == "image"
    assert msg.text is None  # sent without a caption
    assert msg.media is not None
    assert msg.media.mime_type == "image/jpeg"
    assert msg.media.size == 71049
    assert msg.media.media_id


def test_pdf_message():
    [msg] = parse(*load(PDF))

    assert msg.type == "document"
    assert msg.media is not None
    assert msg.media.mime_type == "application/pdf"
    assert msg.media.filename


def test_audio_message():
    [msg] = parse(*load(AUDIO))

    assert msg.type == "audio"
    assert msg.media is not None
    assert msg.media.mime_type == "audio/ogg"


@pytest.mark.xfail(reason="transcript not modeled yet (message.kapso.transcript.text)", strict=True)
def test_audio_transcript_reaches_the_message():
    [msg] = parse(*load(AUDIO))

    assert msg.text is not None


# --- privacy --------------------------------------------------------------------------


def test_repr_does_not_leak_media_url():
    [msg] = parse(*load(IMAGE))

    assert "http" not in repr(msg)
    assert "http" not in repr(msg.media)
