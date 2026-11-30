"""Wire models: every documented Kapso payload validates against its event's model."""

from datetime import UTC, datetime

import pytest
from conftest import DOCS, doc

from kapso.webhooks.payloads import (
    Message,
    MessageEvent,
    MessageReceivedBatch,
    wire_model_for,
)


def validate(name: str):
    raw, headers = doc(name)
    return wire_model_for(headers["x-webhook-event"]).validate_json(raw)


def test_every_documented_event_has_a_model():
    names = sorted(p.stem for p in DOCS.glob("whatsapp.*.json") if not p.stem.endswith(".batch"))
    assert len(names) == 11  # message.read is the 12th event: Kapso documents no body for it
    for name in names:
        assert wire_model_for(name) is not None, name
    assert wire_model_for("whatsapp.message.read") is not None


def test_received():
    payload = validate("whatsapp.message.received")
    assert isinstance(payload, MessageEvent)
    assert payload.message.from_user_id == "US.13491208655302741918"
    assert payload.conversation.kapso.last_message_id == "wamid.123"


def test_received_batch():
    payload = validate("whatsapp.message.received.batch")
    assert isinstance(payload, MessageReceivedBatch)
    assert [e.message.id for e in payload.data] == ["wamid.111", "wamid.112"]
    assert payload.batch_info.first_sequence == 101


def test_sent():
    assert validate("whatsapp.message.sent").message.kapso.statuses[-1].status == "sent"


def test_delivered():
    assert [s.status for s in validate("whatsapp.message.delivered").message.kapso.statuses] == ["sent", "delivered"]


def test_failed_carries_meta_error():
    error = validate("whatsapp.message.failed").message.kapso.statuses[-1].errors[0]
    assert error.code == 131047


@pytest.mark.parametrize("name", ["whatsapp.conversation.created", "whatsapp.conversation.ended"])
def test_conversation(name):
    payload = validate(name)
    assert payload.conversation.id == "conv_789"
    assert payload.conversation.status == name.rsplit(".", 1)[1].replace("created", "active")


def test_conversation_inactive():
    payload = validate("whatsapp.conversation.inactive")
    assert payload.inactivity.minutes == 60
    assert payload.since_message.whatsapp_message_id == "wamid.ANCHOR"


def test_contact_identity_changed():
    payload = validate("whatsapp.contact.identity_changed")
    assert payload.previous.business_scoped_user_id == "US.OLD.13491208655302741918"


def test_marketing_preference_changed():
    assert validate("whatsapp.contact.marketing_preference_changed").marketing_preference.sequence == 4821


def test_thread_ownership_changed():
    payload = validate("whatsapp.thread.ownership_changed")
    assert payload.thread.event_id == "5f2d9c1e-8b7a-4c3d-a1e0-9f8e7d6c5b4a"
    assert payload.conversation.kapso.thread.ownership == "this_app"


def test_thread_standby():
    payload = validate("whatsapp.thread.standby")
    assert payload.standby.kind == "message_received"
    assert payload.message.kapso.passive is True


def test_unknown_keys_are_kept():
    raw = b'{"id":"wamid.1","type":"text","timestamp":"1730092800","brand_new":{"x":1}}'
    message = Message.model_validate_json(raw)
    assert message.model_extra == {"brand_new": {"x": 1}}


def test_unknown_event_has_no_model():
    assert wire_model_for("whatsapp.something.new") is None
    assert wire_model_for(None) is None


@pytest.mark.parametrize(
    "value",
    ["1730092800", "2024-10-28T05:20:00+00:00", "2024-10-28T02:20:00-03:00", "2024-10-28T05:20:00.000000Z"],
)
def test_timestamp_formats(value):
    message = Message.model_validate({"id": "wamid.1", "type": "text", "timestamp": value})
    assert message.timestamp.astimezone(UTC) == datetime(2024, 10, 28, 5, 20, tzinfo=UTC)
