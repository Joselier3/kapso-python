"""Shapes confirmed from real traffic (sanitized captures in tests/fixtures/public)."""

import json

from conftest import PUBLIC, public

from kapso import Contacts, Location, MediaMessage, Reaction, StatusUpdate, Unknown, parse_event


def messages(name: str):
    return parse_event(*public(name)).messages


def test_static_and_animated_stickers():
    [static] = messages("message-received-batch1-sticker-01")
    [animated] = messages("message-received-batch1-sticker-02")
    assert isinstance(static.content, MediaMessage) and static.content.kind == "sticker"
    assert (static.content.animated, animated.content.animated) == (False, True)
    assert static.text is None and static.media.sha256


def test_dropped_pin_has_coordinates_only():
    [msg] = messages("message-received-batch1-location-01")
    assert isinstance(msg.content, Location)
    assert msg.content.latitude is not None and msg.content.longitude is not None
    assert msg.content.name is None and msg.content.address is None


def test_shared_contact_card():
    [msg] = messages("message-received-batch1-contacts-01")
    assert isinstance(msg.content, Contacts)
    [card] = msg.content.contacts
    assert card.origin == "other"  # shared from the address book, not a request-contact tap
    assert card.name == "Test User"
    assert card.phones


def test_reaction_then_removal_of_the_same_message():
    [added] = messages("message-received-batch1-reaction-01")
    [removed] = messages("message-received-batch1-reaction-02")
    assert isinstance(added.content, Reaction) and not added.content.removed
    assert removed.content.removed is True  # Meta omits `emoji` on removal
    assert added.content.message_id == removed.content.message_id


def test_poll_arrives_as_unsupported_with_131051():
    [msg] = messages("message-received-batch1-unsupported-01")
    assert isinstance(msg.content, Unknown)
    assert (msg.content.type, msg.content.subtype) == ("unsupported", "poll_creation")
    assert msg.content.raw["errors"][0]["code"] == 131051


def test_forwarded_text():
    [msg] = messages("message-received-batch1-text-06")
    assert msg.forwarded is True
    assert msg.reply_to is None


def test_forwarded_video_and_swipe_reply_in_one_batch():
    video, reply = messages("message-received-batch2-text+video-01")
    assert (video.content.kind, video.forwarded) == ("video", True)
    assert reply.reply_to is not None and reply.reply_to.startswith("wamid.TEST.")
    assert reply.forwarded is False


def test_voice_notes_carry_voice_flag_and_transcript():
    for n in (1, 2, 3):
        [msg] = messages(f"message-received-batch1-audio-0{n}")
        assert msg.content.voice is True
        assert msg.text == msg.content.transcript


def test_real_sent_has_no_statuses_array():
    body = json.loads((PUBLIC / "message-sent-single-text-03.json").read_text())["body"]
    assert "statuses" not in body["message"]["kapso"]
    ev = parse_event(*public("message-sent-single-text-03"))
    assert isinstance(ev, StatusUpdate) and ev.status == "sent"


def test_delivered_can_skip_the_sent_entry():
    ev = parse_event(*public("message-delivered-single-text-06"))
    assert ev.status == "delivered"
    assert ev.timestamp is not None


# --- second capture session: probes, statuses, conversation events -------------------------


def test_reply_button_and_list_row_carry_the_ids_we_sent():
    [button] = messages("message-received-single-interactive-01")
    [row] = messages("message-received-single-interactive-02")
    assert (button.content.kind, button.content.id) == ("button_reply", "probe_yes")
    assert (row.content.kind, row.content.id) == ("list_reply", "standard")
    assert button.text and row.text  # the titles the user tapped


def test_contact_request_reply():
    [msg] = messages("message-received-single-contacts-01")
    [card] = msg.content.contacts
    assert card.origin == "contact_request"
    assert card.phones


def test_forwarded_audio_file_is_not_a_voice_note():
    [msg] = messages("message-received-single-audio-01")
    assert (msg.content.kind, msg.content.voice, msg.forwarded) == ("audio", False, True)
    assert msg.media.mime_type == "audio/mpeg"


def test_first_message_after_a_closed_conversation_is_new():
    [msg] = messages("message-received-single-text-04")
    assert msg.is_new_conversation is True


def test_read_status():
    ev = parse_event(*public("message-read-single-text-01"))
    assert (ev.status, ev.dedup_key.endswith(":read")) == ("read", True)


def test_failed_media_send_carries_meta_error():
    sent = parse_event(*public("message-sent-single-image-01"))
    failed = parse_event(*public("message-failed-single-image-01"))
    assert sent.message_id == failed.message_id
    assert failed.status == "failed"
    assert [e.code for e in failed.errors] == [2]
    assert failed.errors[0].details


def test_late_sent_status_keeps_its_own_timestamp():
    # The `sent` delivery arrived after `delivered`, and both carry the full history.
    sent = parse_event(*public("message-sent-single-audio-01"))
    delivered = parse_event(*public("message-delivered-single-audio-01"))
    assert (sent.status, delivered.status) == ("sent", "delivered")
    assert sent.timestamp <= delivered.timestamp
    assert sent.dedup_key != delivered.dedup_key


def test_conversation_lifecycle():
    created = parse_event(*public("conversation-created-single-none-01"))
    ended = parse_event(*public("conversation-ended-single-none-01"))
    inactive = parse_event(*public("conversation-inactive-single-none-01"))
    assert (created.name, created.status) == ("whatsapp.conversation.created", "active")
    assert ended.status == "ended"
    assert inactive.inactive_minutes == 1
    assert inactive.since_message_id is None or inactive.since_message_id.startswith("wamid.TEST.")
