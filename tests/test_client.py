"""KapsoClient tests. No network: httpx.MockTransport answers every request in-process.

Response bodies below are the examples from Kapso's API reference
(https://docs.kapso.ai/api/meta/whatsapp/messages/send-a-message.md).
"""

import json

import httpx
import pytest

from kapso import KapsoClient, KapsoError

API_KEY = "test-key-not-real-1234"
PHONE_NUMBER_ID = "647015955153740"
TO = "15551234567"
WAMID = "wamid.HBgNMTU1NTE0OTU5Nzg1FQIAERgSMDhGRjdBMDEyOTcxQzFFQkFBAA=="

SUCCESS = {
    "messaging_product": "whatsapp",
    "contacts": [{"input": TO, "wa_id": TO}],
    "messages": [{"id": WAMID}],
}

# Meta-style error: "error" is an object
WINDOW_EXPIRED = {
    "error": {
        "message": "Cannot send non-template messages outside the 24-hour window.",
        "type": "MessageError",
        "code": 131047,
        "error_subcode": 131047,
        "fbtrace_id": "AXk7s_8dR4eVHp9Kq2MmNlO",
    }
}

# Kapso-style error: "error" is a string
IN_FLIGHT = {"error": "Another message is already in-flight for this conversation. Please retry shortly."}


def make_client(status: int, body=None, *, text: str | None = None):
    """Return (client, requests): a KapsoClient whose every call gets this response,
    and the list where each request it sends is recorded."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=body)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return KapsoClient(API_KEY, http_client=http), requests


async def test_send_text_success():
    client, requests = make_client(200, SUCCESS)

    result = await client.messages.send_text(PHONE_NUMBER_ID, TO, "hola")

    assert result.message_id == WAMID
    assert result.wa_id == TO
    [req] = requests  # exactly one request
    assert req.method == "POST"
    assert str(req.url) == f"https://api.kapso.ai/meta/whatsapp/v24.0/{PHONE_NUMBER_ID}/messages"
    assert req.headers["X-API-Key"] == API_KEY
    assert req.headers["User-Agent"].startswith("kapso-python")
    assert json.loads(req.content) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": TO,
        "type": "text",
        "text": {"body": "hola"},
    }


async def test_custom_base_url():
    requests: list[httpx.Request] = []
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: requests.append(r) or httpx.Response(200, json=SUCCESS))
    )
    client = KapsoClient(API_KEY, base_url="http://localhost:9999", http_client=http)

    await client.messages.send_text(PHONE_NUMBER_ID, TO, "hola")

    assert str(requests[0].url).startswith("http://localhost:9999/meta/whatsapp/")


async def test_meta_error_object():
    client, _ = make_client(422, WINDOW_EXPIRED)

    with pytest.raises(KapsoError) as exc_info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hola")

    err = exc_info.value
    assert err.status_code == 422
    assert "24-hour window" in str(err)
    assert API_KEY not in str(err)
    assert API_KEY not in repr(err)


async def test_kapso_error_string():
    client, _ = make_client(409, IN_FLIGHT)

    with pytest.raises(KapsoError) as exc_info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hola")

    assert exc_info.value.status_code == 409
    assert "in-flight" in str(exc_info.value)


async def test_non_json_error_body():
    # e.g. an HTML page from a proxy: must still be a KapsoError, not a JSONDecodeError
    client, _ = make_client(502, text="<html>Bad Gateway</html>")

    with pytest.raises(KapsoError) as exc_info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hola")

    assert exc_info.value.status_code == 502


async def test_unauthorized_does_not_leak_key():
    client, _ = make_client(401, {"error": {"message": "Invalid API key", "code": 401}})

    with pytest.raises(KapsoError) as exc_info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hola")

    assert exc_info.value.status_code == 401
    assert API_KEY not in str(exc_info.value)


def test_repr_hides_key():
    client = KapsoClient(API_KEY)
    assert API_KEY not in repr(client)
    assert API_KEY not in str(client)


def test_repr_shows_only_the_host_of_base_url():
    client = KapsoClient(API_KEY, base_url="https://user:pass@proxy.example/kapso?token=abc")
    assert repr(client) == "KapsoClient(host='proxy.example')"


async def test_injected_client_is_not_closed():
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=SUCCESS)))

    async with KapsoClient(API_KEY, http_client=http):
        pass

    assert not http.is_closed  # the caller owns it


async def test_owned_client_is_closed():
    client = KapsoClient(API_KEY)

    async with client:
        pass

    assert client._http.is_closed  # KapsoClient created it, so KapsoClient closes it


async def test_network_error_raises_kapso_error_without_key_or_url():
    def handler(request):
        raise httpx.ConnectTimeout(f"timed out connecting to {request.url}", request=request)

    client = KapsoClient(API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(KapsoError) as info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hi")
    err = info.value
    assert err.status_code is None
    assert "ConnectTimeout" in err.message
    assert API_KEY not in repr(err) and "http" not in str(err)
    assert err.__suppress_context__


async def test_error_carries_request_id_and_redacts_an_echoed_key():
    def handler(request):
        body = {"error": f"bad key {API_KEY}"}
        return httpx.Response(401, json=body, headers={"x-request-id": "req_123\nINJECTED"})

    client = KapsoClient(API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(KapsoError) as info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hi")
    assert info.value.request_id == "req_123INJECTED"  # newline stripped: safe to log
    assert API_KEY not in info.value.message and "[redacted]" in info.value.message


async def test_plural_errors_shape():
    client, _ = make_client(400, {"errors": [{"message": "to is invalid", "code": "invalid_param"}]})
    with pytest.raises(KapsoError) as info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hi")
    assert (info.value.message, info.value.code) == ("to is invalid", "invalid_param")


async def test_unexpected_success_shape_is_a_kapso_error():
    client, _ = make_client(200, {"messages": []})
    with pytest.raises(KapsoError):
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hi")


async def test_ids_are_escaped_in_the_path():
    seen = []

    def handler(request):
        seen.append(request.url.raw_path)
        return httpx.Response(200, json=SUCCESS)

    client = KapsoClient(API_KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await client.messages.send_text("123/../../platform", TO, "hi")
    assert seen == [b"/meta/whatsapp/v24.0/123%2F..%2F..%2Fplatform/messages"]


async def test_non_string_error_message_is_still_a_kapso_error():
    client, _ = make_client(400, {"error": {"message": {"detail": "nested"}, "code": 100}})
    with pytest.raises(KapsoError) as info:
        await client.messages.send_text(PHONE_NUMBER_ID, TO, "hi")
    assert info.value.code == 100


@pytest.mark.parametrize("bad_id", ["", ".", ".."])
async def test_dot_ids_are_rejected_before_any_request(bad_id):
    client, requests = make_client(200, SUCCESS)
    with pytest.raises(ValueError):
        await client.messages.send_text(bad_id, TO, "hi")
    assert requests == []
