"""KapsoSyncClient: same API as KapsoClient, without async.

Payloads come from the same builders (tested in test_messages.py), so these tests check the
generated plumbing: signatures match, requests go out, errors and downloads behave the same.
"""

import base64
import hashlib
import inspect
import json

import httpx
import pytest

from kapso import KapsoClient, KapsoError, KapsoSyncClient, Media, MediaTooLarge, Sender

PNID = "647015955153740"
PHONE = "15551234567"
SENT = {
    "messaging_product": "whatsapp",
    "contacts": [{"input": PHONE, "wa_id": PHONE}],
    "messages": [{"id": "wamid.S"}],
}


def sync_client(handler) -> tuple[KapsoSyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        request.read()
        seen.append(request)
        return handler(request)

    return KapsoSyncClient("sync-key", http_client=httpx.Client(transport=httpx.MockTransport(record))), seen


def public_methods(obj) -> dict[str, inspect.Signature]:
    return {
        name: inspect.signature(fn)
        for name, fn in inspect.getmembers(type(obj), inspect.isfunction)
        if not name.startswith("_")
    }


@pytest.mark.parametrize("area", ["messages", "media"])
def test_sync_and_async_expose_the_same_methods_and_signatures(area):
    a, s = getattr(KapsoClient("k"), area), getattr(KapsoSyncClient("k"), area)
    async_methods, sync_methods = public_methods(a), public_methods(s)
    assert async_methods.keys() == sync_methods.keys()
    for name in async_methods:
        assert inspect.iscoroutinefunction(getattr(type(a), name))
        assert not inspect.iscoroutinefunction(getattr(type(s), name))
        assert str(async_methods[name]).replace("KapsoClient", "X") == str(sync_methods[name]).replace(
            "KapsoSyncClient", "X"
        ), name


def test_send_text_and_reply_context():
    client, seen = sync_client(lambda r: httpx.Response(200, json=SENT))
    result = client.messages.send_text(PNID, Sender(phone=PHONE), "hola", reply_to="wamid.A")
    assert result.message_id == "wamid.S"
    [req] = seen
    assert req.url.path == f"/meta/whatsapp/v24.0/{PNID}/messages"
    assert req.headers["X-API-Key"] == "sync-key"
    assert json.loads(req.content)["context"] == {"message_id": "wamid.A"}


def test_mark_read_and_upload():
    client, seen = sync_client(lambda r: httpx.Response(200, json={"success": True, "id": "M1"}))
    client.messages.mark_read(PNID, "wamid.A")
    assert client.media.upload(PNID, b"%PDF", filename="q.pdf") == "M1"
    assert seen[1].url.path.endswith("/media")
    assert b'name="type"\r\n\r\napplication/pdf' in seen[1].content


def test_errors_are_kapso_errors_without_the_key():
    client, _ = sync_client(lambda r: httpx.Response(401, json={"error": {"message": "bad key sync-key", "code": 0}}))
    with pytest.raises(KapsoError) as err:
        client.messages.send_text(PNID, PHONE, "hi")
    assert err.value.status_code == 401
    assert "sync-key" not in str(err.value)

    def boom(request):
        raise httpx.ConnectError("down", request=request)

    client, _ = sync_client(boom)
    with pytest.raises(KapsoError) as err:
        client.messages.send_text(PNID, PHONE, "hi")
    assert err.value.status_code is None


def test_download_with_checksum_and_fallback():
    data = b"image bytes"
    sha = base64.b64encode(hashlib.sha256(data).digest()).decode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/primary":
            return httpx.Response(404)
        if request.url.path.endswith("/M1"):
            return httpx.Response(200, json={"download_url": "https://api.kapso.ai/fresh"})
        return httpx.Response(200, content=data)

    client, seen = sync_client(handler)
    media = Media(url="https://api.kapso.ai/primary", media_id="M1", sha256=sha)
    assert client.media.download(media, phone_number_id=PNID) == data
    assert [r.url.path for r in seen] == ["/primary", "/meta/whatsapp/v24.0/M1", "/fresh"]
    assert "x-api-key" not in seen[0].headers and "x-api-key" not in seen[2].headers

    client, _ = sync_client(lambda r: httpx.Response(200, content=b"x" * 20))
    with pytest.raises(MediaTooLarge):
        client.media.download(Media(url="https://api.kapso.ai/big"), phone_number_id=PNID, max_bytes=10)


def test_context_manager_closes_only_an_owned_client():
    with KapsoSyncClient("k") as owned:
        pass
    assert owned._http.is_closed

    http = httpx.Client()
    with KapsoSyncClient("k", http_client=http):
        pass
    assert not http.is_closed
    http.close()


def test_generator_refuses_async_leftovers(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("unasync", Path(__file__).parents[1] / "scripts" / "unasync.py")
    unasync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(unasync)
    (tmp_path / "mod.py").write_text("import asyncio\n\n\nasync def f():\n    await asyncio.sleep(1)\n")
    monkeypatch.setattr(unasync, "SRC", tmp_path)
    with pytest.raises(SystemExit, match="asyncio"):
        unasync.generate("mod.py")
