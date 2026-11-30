"""parse_event(): every Kapso WhatsApp event gives a typed object with the right dedup key."""

import json

import pytest
from conftest import doc, public, received_body

from kapso import (
    ContactIdentityChanged,
    ConversationEvent,
    ConversationInactive,
    MarketingPreferenceChanged,
    MessagesReceived,
    StatusUpdate,
    ThreadOwnershipChanged,
    ThreadStandby,
    UnknownEvent,
    UnsupportedPayloadVersion,
    WebhookHeaders,
    parse,
    parse_event,
)


def event(name: str):
    return parse_event(*doc(name))


# --- one test per event ------------------------------------------------------------------


def test_received_single():
    ev = event("whatsapp.message.received")
    assert isinstance(ev, MessagesReceived)
    assert [m.message_id for m in ev.messages] == ["wamid.123"]
    assert ev.batch is False
    assert ev.dedup_key is None  # dedup the messages inside, never the delivery
    assert ev.delivery_id is not None


def test_received_batch():
    ev = event("whatsapp.message.received.batch")
    assert ev.batch is True
    assert [m.message_id for m in ev.messages] == ["wamid.111", "wamid.112"]
    assert (ev.batch_info.first_sequence, ev.batch_info.last_sequence) == (101, 102)


def test_sent():
    ev = event("whatsapp.message.sent")
    assert isinstance(ev, StatusUpdate)
    assert (ev.status, ev.message_id, ev.dedup_key) == ("sent", "wamid.456", "wamid.456:sent")


def test_delivered_picks_its_own_status_entry():
    ev = event("whatsapp.message.delivered")
    assert ev.status == "delivered"
    assert ev.timestamp.timestamp() == 1730092888  # the delivered entry, not the sent one


def test_failed_exposes_errors():
    ev = event("whatsapp.message.failed")
    assert ev.status == "failed"
    assert [e.code for e in ev.errors] == [131047]


def test_read_without_documented_body():
    # Kapso documents no body for message.read: modeled on the other status events
    body = json.loads(doc("whatsapp.message.delivered")[0])
    body["message"]["kapso"]["statuses"].append(
        {"id": "wamid.456", "status": "read", "timestamp": "1730092900", "recipient_id": "15551234567"}
    )
    ev = parse_event(json.dumps(body), {"X-Webhook-Event": "whatsapp.message.read"})
    assert (ev.status, ev.dedup_key) == ("read", "wamid.456:read")


def test_sent_without_statuses_array():
    body = json.loads(doc("whatsapp.message.sent")[0])
    del body["message"]["kapso"]["statuses"]
    ev = parse_event(json.dumps(body), {"x-webhook-event": "whatsapp.message.sent"})
    assert isinstance(ev, StatusUpdate)
    assert (ev.status, ev.dedup_key, ev.errors) == ("sent", "wamid.456:sent", [])


def test_real_sent_and_delivered_captures():
    sent = parse_event(*public("message-sent-single-text-01"))
    delivered = parse_event(*public("message-delivered-single-text-01"))
    assert (sent.status, delivered.status) == ("sent", "delivered")
    assert sent.message_id == delivered.message_id
    assert sent.dedup_key != delivered.dedup_key


@pytest.mark.parametrize("name", ["whatsapp.conversation.created", "whatsapp.conversation.ended"])
def test_conversation(name):
    ev = event(name)
    assert type(ev) is ConversationEvent
    assert ev.conversation_id == "conv_789"
    assert ev.dedup_key == ev.delivery_id


def test_conversation_inactive():
    ev = event("whatsapp.conversation.inactive")
    assert isinstance(ev, ConversationInactive)
    assert (ev.inactive_minutes, ev.since_message_id) == (60, "wamid.ANCHOR")


def test_contact_identity_changed():
    ev = event("whatsapp.contact.identity_changed")
    assert isinstance(ev, ContactIdentityChanged)
    assert ev.previous_user_id == "US.OLD.13491208655302741918"
    assert ev.user_id == "US.13491208655302741918"


def test_marketing_preference_changed():
    ev = event("whatsapp.contact.marketing_preference_changed")
    assert isinstance(ev, MarketingPreferenceChanged)
    assert (ev.status, ev.sequence, ev.dedup_key) == ("stopped", 4821, "contact_123:4821")


def test_thread_ownership_changed():
    ev = event("whatsapp.thread.ownership_changed")
    assert isinstance(ev, ThreadOwnershipChanged)
    assert (ev.ownership, ev.previous_ownership) == ("this_app", "other_app")
    assert ev.dedup_key == "5f2d9c1e-8b7a-4c3d-a1e0-9f8e7d6c5b4a"


def test_thread_standby():
    ev = event("whatsapp.thread.standby")
    assert isinstance(ev, ThreadStandby)
    assert (ev.kind, ev.message_id) == ("message_received", "wamid.789")


# --- dedup -------------------------------------------------------------------------------


def test_same_content_under_two_delivery_ids_has_one_dedup_key():
    raw, headers = doc("whatsapp.message.sent")
    a = parse_event(raw, {**headers, "x-idempotency-key": "first"})
    b = parse_event(raw, {**headers, "x-idempotency-key": "second"})
    assert a.delivery_id != b.delivery_id
    assert a.dedup_key == b.dedup_key


def test_single_and_batch_give_equal_messages():
    single = received_body({"type": "text", "text": {"body": "same"}})
    batch = {"type": "whatsapp.message.received", "batch": True, "data": [single], "batch_info": {"size": 1}}
    headers = {"x-webhook-event": "whatsapp.message.received"}
    [a] = parse_event(json.dumps(single), headers).messages
    [b] = parse_event(json.dumps(batch), headers).messages
    assert a == b


# --- headers -----------------------------------------------------------------------------


def test_header_names_are_case_insensitive():
    lower = WebhookHeaders.from_mapping({"x-webhook-event": "e", "x-idempotency-key": "k", "x-batch-size": "2"})
    mixed = WebhookHeaders.from_mapping({"X-Webhook-Event": "e", "X-Idempotency-Key": "k", "X-Batch-Size": "2"})
    assert lower == mixed
    assert lower.batch_size == 2


def test_signature_is_not_in_repr():
    assert "abc123" not in repr(WebhookHeaders.from_mapping({"x-webhook-signature": "abc123"}))


def test_missing_event_header_gives_unknown_event():
    raw, _ = doc("whatsapp.message.received")
    ev = parse_event(raw, {})
    assert isinstance(ev, UnknownEvent)
    assert ev.body["message"]["id"] == "wamid.123"
    assert ev.phone_number_id == "123456789012345"


def test_unregistered_event_gives_unknown_event():
    ev = parse_event(b'{"phone_number_id": "1"}', {"x-webhook-event": "whatsapp.call.started"})
    assert (type(ev), ev.name) == (UnknownEvent, "whatsapp.call.started")


def test_batch_detected_with_and_without_header():
    raw, headers = doc("whatsapp.message.received.batch")
    without = {k: v for k, v in headers.items() if k not in ("x-webhook-batch", "x-batch-size")}
    assert parse_event(raw, headers).batch is True
    assert parse_event(raw, without).batch is True


def test_v1_payload_raises():
    raw, headers = doc("whatsapp.message.received")
    with pytest.raises(UnsupportedPayloadVersion):
        parse_event(raw, {**headers, "x-webhook-payload-version": "v1"})


def test_parse_skips_other_events_without_reading_the_body():
    assert parse(b"not json", "whatsapp.message.sent") == []


@pytest.mark.parametrize(
    "name", ["whatsapp.message.received", "whatsapp.message.received.batch", "whatsapp.message.sent"]
)
def test_validation_errors_do_not_echo_the_payload(name):
    from pydantic import ValidationError

    raw, headers = doc(name)
    body = json.loads(raw)
    target = body["data"][1] if body.get("batch") else body
    del target["message"]["id"]
    with pytest.raises(ValidationError) as info:
        parse_event(json.dumps(body), headers)
    text = str(info.value)
    assert "Field required" in text
    for secret in ("15551234567", "16315551181", "Hello", "Second in batch", "On my way", "John Doe"):
        assert secret not in text


def test_null_lists_and_bad_nested_items_do_not_lose_the_batch():
    raw, headers = doc("whatsapp.message.received.batch")
    body = json.loads(raw)
    body["data"][1]["message"]["kapso"]["statuses"] = None
    body["data"][1]["message"]["type"] = "image"
    body["data"][1]["message"]["kapso"]["media_data"] = {"url": None}
    ev = parse_event(json.dumps(body), headers)
    first, second = ev.messages
    assert (first.content.kind, second.content.kind) == ("text", "image")
    assert second.media is None  # no usable URL: the message survives without media


def test_marketing_event_without_sequence_falls_back_to_delivery_id():
    raw, headers = doc("whatsapp.contact.marketing_preference_changed")
    body = json.loads(raw)
    del body["marketing_preference"]["sequence"]
    ev = parse_event(json.dumps(body), headers)
    assert ev.dedup_key == headers["x-idempotency-key"]


def test_failed_errors_fall_back_to_message_errors():
    raw, headers = doc("whatsapp.message.failed")
    body = json.loads(raw)
    body["message"]["errors"] = body["message"]["kapso"]["statuses"][-1].pop("errors")
    ev = parse_event(json.dumps(body), headers)
    assert [e.code for e in ev.errors] == [131047]


def test_event_reprs_hide_personal_data():
    for name in ("whatsapp.message.failed", "whatsapp.conversation.ended", "whatsapp.contact.identity_changed"):
        text = repr(event(name))
        for secret in ("15551234567", "John Doe", "@testusername", "Thanks!"):
            assert secret not in text, (name, secret)


def test_events_keep_the_wire_payload_with_unmodeled_fields():
    raw, headers = doc("whatsapp.conversation.ended")
    body = json.loads(raw)
    body["brand_new_field"] = {"x": 1}
    ev = parse_event(json.dumps(body), headers)
    assert ev.raw.model_extra["brand_new_field"] == {"x": 1}
    assert "brand_new_field" not in repr(ev)


def test_marketing_detail_is_kept():
    ev = event("whatsapp.contact.marketing_preference_changed")
    assert ev.detail == "User requested to stop marketing messages"


def test_malformed_batch_size_header_is_ignored():
    assert WebhookHeaders.from_mapping({"x-batch-size": "²"}).batch_size is None
    assert WebhookHeaders.from_mapping({"x-batch-size": "abc"}).batch_size is None


def test_message_without_kapso_block_is_still_received():
    raw, headers = doc("whatsapp.message.received")
    body = json.loads(raw)
    del body["message"]["kapso"]
    [msg] = parse_event(json.dumps(body), headers).messages
    assert msg.text == "Hello"
