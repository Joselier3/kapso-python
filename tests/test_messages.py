"""client.messages: the exact JSON each method sends, recipient routing, and limits.

No network: httpx.MockTransport records each request and answers with Kapso's documented
send response (https://docs.kapso.ai/api/meta/whatsapp/messages/send-a-message.md).
"""

import json
from datetime import UTC, datetime

import httpx
import pytest

from kapso import (
    Button,
    ContactCard,
    ContactPhone,
    InboundMessage,
    KapsoClient,
    ListRow,
    ListSection,
    MediaHeader,
    Sender,
    SendResult,
    Text,
)

PNID = "647015955153740"
PHONE = "15551234567"
BSUID = "US.13491208655302741918"
PARENT_BSUID = "US.ENT.506847293015824"
WAMID = "wamid.TEST.1"
SENT = {"messaging_product": "whatsapp", "contacts": [{"input": PHONE, "wa_id": PHONE}], "messages": [{"id": WAMID}]}
ENVELOPE = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": PHONE}


def client_with(body=SENT, status=200) -> tuple[KapsoClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    return KapsoClient("k", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))), seen


async def sent(call) -> dict:
    """Run `call(messages)` and return the one JSON body it sent."""
    client, seen = client_with()
    result = await call(client.messages)
    assert isinstance(result, SendResult)
    [req] = seen
    assert req.method == "POST"
    assert req.url.path == f"/meta/whatsapp/v24.0/{PNID}/messages"
    return json.loads(req.content)


# --- recipients ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("to", "expected"),
    [
        (PHONE, {"to": PHONE}),
        ("+1 555 123 4567", {"to": "+1 555 123 4567"}),
        (BSUID, {"recipient": BSUID}),
        (PARENT_BSUID, {"recipient": PARENT_BSUID}),
        (Sender(phone=PHONE, user_id=BSUID), {"to": PHONE, "recipient": BSUID}),
        (Sender(user_id=BSUID), {"recipient": BSUID}),
        (Sender(phone=PHONE), {"to": PHONE}),
    ],
)
async def test_recipient_routing(to, expected):
    body = await sent(lambda m: m.send_text(PNID, to, "hi"))
    assert {k: body[k] for k in ("to", "recipient") if k in body} == expected


@pytest.mark.parametrize("to", ["", "  ", Sender(), None])
async def test_missing_recipient_is_rejected_before_sending(to):
    client, seen = client_with()
    with pytest.raises(ValueError):
        await client.messages.send_text(PNID, to, "hi")
    assert seen == []


async def test_result_carries_status_and_resolved_identity():
    client, _ = client_with(
        {
            "messaging_product": "whatsapp",
            "contacts": [{"input": BSUID, "user_id": BSUID}],
            "messages": [{"id": WAMID, "message_status": "accepted"}],
        }
    )
    result = await client.messages.send_text(PNID, BSUID, "hi")
    assert (result.message_id, result.status, result.wa_id, result.user_id) == (WAMID, "accepted", None, BSUID)
    assert BSUID not in repr(result)


# --- basic types -----------------------------------------------------------------------------


async def test_text_with_preview_and_reply():
    body = await sent(lambda m: m.send_text(PNID, PHONE, "see https://x.test", preview_url=True, reply_to="wamid.A"))
    assert body == {
        **ENVELOPE,
        "context": {"message_id": "wamid.A"},
        "type": "text",
        "text": {"body": "see https://x.test", "preview_url": True},
    }


async def test_reply_text_answers_the_sender_on_the_same_number():
    msg = InboundMessage.model_construct(  # only the fields reply_text reads; parse() builds real ones
        message_id="wamid.IN",
        timestamp=datetime.now(UTC),
        type="text",
        conversation_id="c1",
        phone_number_id=PNID,
        sender=Sender(phone=PHONE, user_id=BSUID),
        content=Text(body="hola"),
        text="hola",
        media=None,
    )
    body = await sent(lambda m: m.reply_text(msg, "hi", quote=True))
    assert body["to"] == PHONE and body["recipient"] == BSUID
    assert body["context"] == {"message_id": "wamid.IN"}
    assert "context" not in await sent(lambda m: m.reply_text(msg, "hi"))


@pytest.mark.parametrize(
    ("call", "kind", "content"),
    [
        (lambda m: m.send_image(PNID, PHONE, "123", caption="c"), "image", {"id": "123", "caption": "c"}),
        (lambda m: m.send_image(PNID, PHONE, "https://x.test/a.jpg"), "image", {"link": "https://x.test/a.jpg"}),
        (lambda m: m.send_video(PNID, PHONE, "123"), "video", {"id": "123"}),
        (lambda m: m.send_audio(PNID, PHONE, "123", voice=True), "audio", {"id": "123", "voice": True}),
        (lambda m: m.send_audio(PNID, PHONE, "123"), "audio", {"id": "123"}),
        (
            lambda m: m.send_document(PNID, PHONE, "123", filename="quote.pdf", caption="Your quote"),
            "document",
            {"id": "123", "caption": "Your quote", "filename": "quote.pdf"},
        ),
        (lambda m: m.send_sticker(PNID, PHONE, "123"), "sticker", {"id": "123"}),
    ],
)
async def test_media_messages(call, kind, content):
    assert await sent(call) == {**ENVELOPE, "type": kind, kind: content}


async def test_location():
    body = await sent(lambda m: m.send_location(PNID, PHONE, 18.47, -69.9, name="Store", address="Main St 1"))
    assert body["location"] == {"latitude": 18.47, "longitude": -69.9, "name": "Store", "address": "Main St 1"}


async def test_contacts():
    cards = [
        ContactCard(
            name="Lens Support",
            company="Acme",
            phones=["+1 (555) 000-0000", ContactPhone(phone="+1 555 000 0001", wa_id="15550000001", type="WORK")],
            emails=["help@example.com"],
            urls=["https://example.com"],
        ),
        ContactCard(name="Ana Pérez", first_name="Ana", last_name="Pérez"),
    ]
    body = await sent(lambda m: m.send_contacts(PNID, PHONE, cards))
    assert body["contacts"] == [
        {
            "name": {"formatted_name": "Lens Support", "first_name": "Lens Support"},
            "org": {"company": "Acme"},
            "phones": [
                {"phone": "+1 (555) 000-0000"},
                {"phone": "+1 555 000 0001", "wa_id": "15550000001", "type": "WORK"},
            ],
            "emails": [{"email": "help@example.com"}],
            "urls": [{"url": "https://example.com"}],
        },
        {"name": {"formatted_name": "Ana Pérez", "first_name": "Ana", "last_name": "Pérez"}},
    ]


async def test_reaction_and_removal():
    body = await sent(lambda m: m.send_reaction(PNID, PHONE, "wamid.A", "👍"))
    assert body == {**ENVELOPE, "type": "reaction", "reaction": {"message_id": "wamid.A", "emoji": "👍"}}
    removed = await sent(lambda m: m.send_reaction(PNID, PHONE, "wamid.A", ""))
    assert removed["reaction"]["emoji"] == ""


async def test_mark_read_with_typing():
    client, seen = client_with({"success": True})
    assert await client.messages.mark_read(PNID, "wamid.A", typing=True) is None
    assert json.loads(seen[0].content) == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": "wamid.A",
        "typing_indicator": {"type": "text"},
    }


async def test_send_raw_adds_messaging_product():
    body = await sent(lambda m: m.send_raw(PNID, {"to": PHONE, "type": "text", "text": {"body": "x"}}))
    assert body == {"messaging_product": "whatsapp", "to": PHONE, "type": "text", "text": {"body": "x"}}


# --- interactive -----------------------------------------------------------------------------


async def test_buttons_with_media_header_and_footer():
    body = await sent(
        lambda m: m.send_buttons(
            PNID,
            PHONE,
            "Confirm?",
            [Button(id="yes", title="Yes"), Button(id="no", title="No")],
            header=MediaHeader(kind="image", media="https://x.test/a.jpg"),
            footer="Reply below",
        )
    )
    assert body["type"] == "interactive"
    assert body["interactive"] == {
        "type": "button",
        "header": {"type": "image", "image": {"link": "https://x.test/a.jpg"}},
        "body": {"text": "Confirm?"},
        "footer": {"text": "Reply below"},
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": "yes", "title": "Yes"}},
                {"type": "reply", "reply": {"id": "no", "title": "No"}},
            ]
        },
    }


async def test_list():
    sections = [
        ListSection(title="Shipping", rows=[ListRow(id="express", title="Express", description="1-2 days")]),
        ListSection(title="Pickup", rows=[ListRow(id="store", title="Store")]),
    ]
    body = await sent(
        lambda m: m.send_list(PNID, PHONE, "How?", button="Options", sections=sections, header="Delivery")
    )
    assert body["interactive"] == {
        "type": "list",
        "header": {"type": "text", "text": "Delivery"},
        "body": {"text": "How?"},
        "action": {
            "button": "Options",
            "sections": [
                {"title": "Shipping", "rows": [{"id": "express", "title": "Express", "description": "1-2 days"}]},
                {"title": "Pickup", "rows": [{"id": "store", "title": "Store"}]},
            ],
        },
    }


async def test_cta_url_and_location_request():
    cta = await sent(lambda m: m.send_cta_url(PNID, PHONE, "Track it", text="Track", url="https://x.test/t/1"))
    assert cta["interactive"] == {
        "type": "cta_url",
        "body": {"text": "Track it"},
        "action": {"name": "cta_url", "parameters": {"display_text": "Track", "url": "https://x.test/t/1"}},
    }
    loc = await sent(lambda m: m.send_location_request(PNID, PHONE, "Where are you?"))
    assert loc["interactive"] == {
        "type": "location_request_message",
        "body": {"text": "Where are you?"},
        "action": {"name": "send_location"},
    }


async def test_flow_navigate_and_data_exchange():
    nav = await sent(
        lambda m: m.send_flow(
            PNID, PHONE, "Book", flow_id="F1", cta="Open", flow_token="t", screen="START", data={"a": 1}
        )
    )
    assert nav["interactive"]["action"] == {
        "name": "flow",
        "parameters": {
            "flow_message_version": "3",
            "flow_id": "F1",
            "flow_cta": "Open",
            "mode": "published",
            "flow_token": "t",
            "flow_action": "navigate",
            "flow_action_payload": {"screen": "START", "data": {"a": 1}},
        },
    }
    exchange = await sent(lambda m: m.send_flow(PNID, PHONE, "Book", flow_id="F1", cta="Open", draft=True))
    params = exchange["interactive"]["action"]["parameters"]
    assert (params["flow_action"], params["mode"]) == ("data_exchange", "draft")
    assert "flow_action_payload" not in params


# --- templates -------------------------------------------------------------------------------


async def test_template_positional_and_named_body():
    positional = await sent(lambda m: m.send_template(PNID, BSUID, "order_update", "en_US", body=["Ana", "#12"]))
    assert positional == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "recipient": BSUID,
        "type": "template",
        "template": {
            "name": "order_update",
            "language": {"code": "en_US"},
            "components": [
                {"type": "body", "parameters": [{"type": "text", "text": "Ana"}, {"type": "text", "text": "#12"}]}
            ],
        },
    }
    named = await sent(
        lambda m: m.send_template(
            PNID,
            PHONE,
            "order_confirmation",
            "es",
            body={"first_name": "Ana"},
            components=[
                {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "x"}]}
            ],
        )
    )
    assert named["template"]["components"] == [
        {"type": "body", "parameters": [{"type": "text", "parameter_name": "first_name", "text": "Ana"}]},
        {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "x"}]},
    ]
    bare = await sent(lambda m: m.send_template(PNID, PHONE, "hello_world", "en_US"))
    assert bare["template"] == {"name": "hello_world", "language": {"code": "en_US"}}


# --- limits: checked before any request, never echoing the text --------------------------------

SECRET = "customer-secret-text-22"  # longer than every label limit (20)


@pytest.mark.parametrize(
    "call",
    [
        lambda m: m.send_text(PNID, PHONE, ""),
        lambda m: m.send_text(PNID, PHONE, SECRET * 300),
        lambda m: m.send_image(PNID, PHONE, "1", caption=SECRET * 60),
        lambda m: m.send_image(PNID, PHONE, ""),
        lambda m: m.send_document(PNID, PHONE, "1", filename=SECRET * 20),
        lambda m: m.send_location(PNID, PHONE, 91, 0),
        lambda m: m.send_contacts(PNID, PHONE, []),
        lambda m: m.send_buttons(PNID, PHONE, "b", []),
        lambda m: m.send_buttons(PNID, PHONE, "b", [Button(id=str(i), title="t") for i in range(4)]),
        lambda m: m.send_buttons(PNID, PHONE, "b", [Button(id="a", title="t"), Button(id="a", title="u")]),
        lambda m: m.send_buttons(PNID, PHONE, SECRET * 60, [Button(id="a", title="t")]),
        lambda m: m.send_buttons(PNID, PHONE, "b", [Button(id="a", title="t")], header=SECRET * 4),
        lambda m: m.send_list(
            PNID,
            PHONE,
            "b",
            button="btn",
            sections=[ListSection(rows=[ListRow(id=str(i), title="t") for i in range(6)])] * 2,
        ),
        lambda m: m.send_list(
            PNID,
            PHONE,
            "b",
            button="btn",
            sections=[ListSection(rows=[ListRow(id="a", title="t")]), ListSection(rows=[ListRow(id="b", title="t")])],
        ),
        lambda m: m.send_list(
            PNID, PHONE, "b", button=SECRET, sections=[ListSection(rows=[ListRow(id="a", title="t")])]
        ),
        lambda m: m.send_cta_url(PNID, PHONE, "b", text="Go", url="javascript:alert(1)"),
        lambda m: m.send_flow(PNID, PHONE, "b", flow_id="F1", cta="Open", data={"a": 1}),
        lambda m: m.send_template(PNID, PHONE, "t", "en", body="not a list"),
        lambda m: m.send_template(PNID, PHONE, "t", "en", body=["a"], components=[{"type": "body"}]),
        lambda m: m.send_template(PNID, PHONE, "t", "en", body=["a"], components=[{"type": "BODY"}]),
        lambda m: m.send_location(PNID, PHONE, "north", 0),
        lambda m: m.send_flow(PNID, PHONE, "b", flow_id="F1", cta="x" * 31),
    ],
)
async def test_invalid_input_raises_value_error_without_sending_or_echoing(call):
    client, seen = client_with()
    with pytest.raises(ValueError) as err:
        await call(client.messages)
    assert seen == []
    assert SECRET not in str(err.value)


@pytest.mark.parametrize(
    "build",
    [
        lambda: Button(id="a", title=SECRET),
        lambda: Button(id="", title="t"),
        lambda: ListRow(id="a", title=SECRET * 2),
        lambda: ListRow(id="a", title="t", description=SECRET * 4),
        lambda: ListSection(rows=[]),
        lambda: ContactCard(name=""),
        lambda: MediaHeader(kind="audio", media="1"),
    ],
)
def test_input_models_check_limits_without_echoing(build):
    with pytest.raises(ValueError) as err:
        build()
    assert SECRET not in str(err.value)


async def test_text_at_the_limit_is_accepted():
    body = await sent(lambda m: m.send_text(PNID, PHONE, "x" * 4096))
    assert len(body["text"]["body"]) == 4096


async def test_flow_cta_allows_30_characters():
    body = await sent(lambda m: m.send_flow(PNID, PHONE, "b", flow_id="F1", cta="x" * 30))
    assert body["interactive"]["action"]["parameters"]["flow_cta"] == "x" * 30


async def test_labels_are_keyword_only():
    client, _ = client_with()
    with pytest.raises(TypeError):
        await client.messages.send_list(PNID, PHONE, "body", "btn", [])  # body and button can't be swapped silently


def test_input_reprs_leave_out_private_data():
    objects = [
        ContactCard(name=SECRET, company=SECRET, phones=[SECRET], emails=[SECRET], urls=[SECRET]),
        ContactPhone(phone=SECRET, wa_id=SECRET),
        Button(id="ok", title="Ana's order"),
        ListRow(id="ok", title="Ana's order", description=SECRET),
        ListSection(title="Ana's", rows=[ListRow(id="ok", title="Ana's order")]),
        MediaHeader(kind="image", media="https://x.test/" + SECRET),
    ]
    for obj in objects:
        assert SECRET not in repr(obj) and "Ana" not in repr(obj), type(obj).__name__
    assert "ok" in repr(Button(id="ok", title="t"))  # app-defined ids stay visible


async def test_list_body_limit_is_1024():
    # Live check (2026-11-30): a 1500-character list body got Meta error 131009.
    rows = [ListSection(rows=[ListRow(id="a", title="t")])]
    client, seen = client_with()
    with pytest.raises(ValueError, match="1024"):
        await client.messages.send_list(PNID, PHONE, "x" * 1025, button="b", sections=rows)
    assert seen == []


def test_input_collections_are_immutable():
    section = ListSection(rows=[ListRow(id="a", title="t")])
    card = ContactCard(name="n", phones=["1"])
    with pytest.raises(AttributeError):
        section.rows.clear()
    with pytest.raises(AttributeError):
        card.phones.append("2")
