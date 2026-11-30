"""Typed content: each inbound type parses to its own variant; anything new parses to Unknown.

Messages come from Kapso's documented fragments or Meta's reference examples, merged into
Kapso's documented `whatsapp.message.received` body (conftest.received).
"""

import pytest
from conftest import fragment, public, received

from kapso import (
    Contacts,
    FlowReply,
    InteractiveReply,
    Location,
    MediaMessage,
    QuickReply,
    Reaction,
    Text,
    Unknown,
    parse,
)


def one(message: dict, **kapso):
    [msg] = parse(*received(message, **kapso))
    return msg


MEDIA_DATA = {"url": "https://api.kapso.ai/media/abc", "content_type": "video/mp4", "byte_size": 10}


def test_text():
    msg = one({"type": "text", "text": {"body": "Hello"}})
    assert msg.content == Text(body="Hello")
    assert msg.text == "Hello"


def test_video_with_caption():
    msg = one(
        {"type": "video", "video": {"id": "m1", "mime_type": "video/mp4", "sha256": "c2hh", "caption": "Look"}},
        media_data=MEDIA_DATA,
        has_media=True,
    )
    assert isinstance(msg.content, MediaMessage)
    assert msg.content.kind == "video"
    assert msg.text == msg.content.caption == "Look"
    assert msg.media.media_id == "m1"
    assert msg.media.sha256 == "c2hh"
    assert msg.media.size == 10


def test_audio_transcript_from_docs():
    msg = one(fragment("audio_messages"))
    assert msg.content.kind == "audio"
    assert msg.text == msg.content.transcript == "Hello, I need help with my order"
    assert msg.media.filename == "voice.ogg"


@pytest.mark.parametrize("animated", [False, True])
def test_sticker(animated):
    msg = one(
        {"type": "sticker", "sticker": {"id": "s1", "mime_type": "image/webp", "animated": animated}},
        media_url="https://api.kapso.ai/media/s1",
    )
    assert msg.content.kind == "sticker"
    assert msg.content.animated is animated
    assert msg.text is None


def test_location():
    msg = one(fragment("location_messages"))
    assert isinstance(msg.content, Location)
    assert (msg.content.latitude, msg.content.longitude) == (37.7749, -122.4194)
    assert msg.content.name == "San Francisco"
    assert msg.text is None


def test_contact_request():
    msg = one(
        {
            "type": "contacts",
            "contacts": [{"origin": "contact_request", "phones": [{"phone": "+16505551234", "wa_id": "16505551234"}]}],
        }
    )
    assert isinstance(msg.content, Contacts)
    [contact] = msg.content.contacts
    assert contact.origin == "contact_request"
    assert contact.phones == ["16505551234"]


def test_shared_contact_card():
    msg = one(
        {
            "type": "contacts",
            "contacts": [
                {"name": {"formatted_name": "Jane Roe"}, "phones": [{"phone": "+1 555 0100", "type": "CELL"}]}
            ],
        }
    )
    [contact] = msg.content.contacts
    assert contact.name == "Jane Roe"
    assert contact.phones == ["+1 555 0100"]


def test_button_reply():
    msg = one(fragment("interactive_messages"))
    assert msg.content == InteractiveReply(kind="button_reply", id="btn_1", title="Confirm")
    assert msg.text == "Confirm"


def test_list_reply():
    msg = one(
        {
            "type": "interactive",
            "interactive": {
                "type": "list_reply",
                "list_reply": {"id": "express", "title": "Express", "description": "1-2 days"},
            },
        }
    )
    assert msg.content == InteractiveReply(kind="list_reply", id="express", title="Express", description="1-2 days")
    assert msg.text == "Express"


def test_flow_reply():
    msg = one(fragment("flow_reply"))
    assert isinstance(msg.content, FlowReply)
    assert msg.content.flow_token == "1197715005513101"
    assert msg.content.response["appointment_time"] == "10:00"
    assert msg.text is None


def test_template_quick_reply():
    msg = one({"type": "button", "button": {"text": "Yes", "payload": "confirm_yes"}})
    assert msg.content == QuickReply(text="Yes", payload="confirm_yes")
    assert msg.text == "Yes"


def test_reaction_added_and_removed():
    added = one(fragment("reaction_messages"))
    assert isinstance(added.content, Reaction)
    assert added.content.emoji == "👍"
    assert added.content.removed is False

    removed = one({"type": "reaction", "reaction": {"message_id": "wamid.HBgNNTU0MTIzNDU2Nzg5MA"}})
    assert removed.content.removed is True
    assert removed.text is None


def test_unsupported_keeps_its_subtype():
    msg = one({"type": "unsupported", "unsupported": {"type": "poll"}, "errors": [{"code": 131051}]})
    assert isinstance(msg.content, Unknown)
    assert (msg.content.type, msg.content.subtype) == ("unsupported", "poll")
    assert msg.content.raw["errors"] == [{"code": 131051}]


def test_new_type_is_unknown_with_raw():
    order = {"catalog_id": "c1", "product_items": [{"product_retailer_id": "p1", "quantity": 1}]}
    msg = one({"type": "order", "order": order})
    assert isinstance(msg.content, Unknown)
    assert msg.content.type == "order"
    assert msg.content.raw["order"] == order
    assert msg.text is None


def test_new_interactive_subtype_is_unknown():
    msg = one({"type": "interactive", "interactive": {"type": "product", "product": {"id": "p1"}}})
    assert isinstance(msg.content, Unknown)
    assert msg.content.subtype == "product"
    assert msg.content.raw["interactive"]["product"] == {"id": "p1"}


def test_known_type_with_missing_body_is_unknown():
    assert isinstance(one({"type": "image"}).content, Unknown)


def test_reply_and_forwarded_context():
    reply = one({"type": "text", "text": {"body": "yes"}, "context": {"from": "15550001111", "id": "wamid.PARENT"}})
    assert reply.reply_to == "wamid.PARENT"
    assert reply.forwarded is False

    forwarded = one({"type": "text", "text": {"body": "fw"}, "context": {"frequently_forwarded": True}})
    assert forwarded.forwarded is True
    assert forwarded.reply_to is None


def test_referral():
    msg = one(
        {
            "type": "text",
            "text": {"body": "Hi"},
            "referral": {"source_type": "ad", "source_id": "ad1", "source_url": "https://fb.me/x", "ctwa_clid": "clid"},
        }
    )
    assert msg.referral.source_type == "ad"
    assert msg.referral.ctwa_clid == "clid"


def test_passive_messages_are_dropped():
    text = {"type": "text", "text": {"body": "handled elsewhere"}}
    assert parse(*received(text, passive=True)) == []
    assert len(parse(*received(text, passive=False))) == 1


def test_history_sync_and_outbound_are_dropped():
    text = {"type": "text", "text": {"body": "old"}}
    assert parse(*received(text, origin="history_sync")) == []
    assert parse(*received(text, direction="outbound")) == []


def test_repr_hides_personal_data():
    secrets = ["Hello there", "16315551181", "John Doe", "@testusername", "https://", "37.77", "San Francisco"]
    secrets += ["15550000001", "Test User", "Test caption", "@testuser1"]  # the public image fixture's values
    messages = [
        one({"type": "text", "text": {"body": "Hello there"}}),
        one(fragment("location_messages")),
        one(fragment("audio_messages")),
        one({"type": "contacts", "contacts": [{"name": {"formatted_name": "John Doe"}, "phones": [{"phone": "1"}]}]}),
    ]
    raw, headers = public("message-received-batch1-image-01")
    [image] = parse(raw, headers["x-webhook-event"])
    for msg in [*messages, image]:
        for obj in (msg, msg.sender, msg.content, msg.media):
            text = repr(obj)
            for secret in secrets:
                assert secret not in text, (type(obj).__name__, secret)


def test_flow_reply_decodes_response_json_when_kapso_did_not():
    message = fragment("flow_reply")
    del message["kapso"]["flow_response"]
    msg = one(message)
    assert msg.content.response["appointment_date"] == "2024-01-15"


def test_repr_hides_user_ids():
    msg = one({"type": "text", "text": {"body": "x"}})
    assert "US.13491208655302741918" not in repr(msg)
