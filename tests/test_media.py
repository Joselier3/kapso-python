"""client.media.download: primary path, fallback, size cap, checksum, and no key or URL leaks."""

import base64
import hashlib

import httpx
import pytest

from kapso import KapsoClient, KapsoError, Media, MediaChecksumMismatch, MediaTooLarge

KEY = "sk-test-key"
PRIMARY = "https://api.kapso.ai/media/primary"
FRESH = "https://api.kapso.ai/meta/whatsapp/media_download?token=t0k3n"
DATA = b"\x89PNG fake image bytes"
SHA = base64.b64encode(hashlib.sha256(DATA).digest()).decode()


def media(**overrides) -> Media:
    return Media(**{"url": PRIMARY, "media_id": "M1", "sha256": SHA, **overrides})


def client_for(handler) -> tuple[KapsoClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return KapsoClient(KEY, http_client=http), seen


async def test_primary_path_returns_the_bytes_without_the_key():
    client, seen = client_for(lambda r: httpx.Response(200, content=DATA))
    assert await client.media.download(media(), phone_number_id="P1") == DATA
    assert [str(r.url) for r in seen] == [PRIMARY]
    assert "x-api-key" not in seen[0].headers


async def test_redirect_is_followed_without_the_key():
    def handler(request):
        if request.url.host == "api.kapso.ai":
            return httpx.Response(302, headers={"location": "https://storage.example/file"})
        return httpx.Response(200, content=DATA)

    client, seen = client_for(handler)
    assert await client.media.download(media(), phone_number_id="P1") == DATA
    assert seen[-1].url.host == "storage.example"
    assert all("x-api-key" not in r.headers for r in seen)


async def test_oversized_body_stops_after_one_extra_chunk():
    sent = []

    async def chunks():
        for _ in range(100):
            sent.append(1)
            yield b"x" * 1000

    client, _ = client_for(lambda r: httpx.Response(200, content=chunks()))
    with pytest.raises(MediaTooLarge):
        await client.media.download(media(sha256=None), phone_number_id="P1", max_bytes=2500)
    assert len(sent) <= 4  # 2500 bytes is 3 chunks; the 3rd crosses the cap


async def test_declared_length_over_the_cap_fails_before_reading():
    client, _ = client_for(lambda r: httpx.Response(200, content=b"x" * 10, headers={"content-length": "10"}))
    with pytest.raises(MediaTooLarge):
        await client.media.download(media(sha256=None), phone_number_id="P1", max_bytes=5)


async def test_primary_404_falls_back_to_a_fresh_download_url():
    def handler(request):
        if str(request.url) == PRIMARY:
            return httpx.Response(404)
        if request.url.path == "/meta/whatsapp/v24.0/M1":
            return httpx.Response(200, json={"id": "M1", "download_url": FRESH, "url": "https://lookaside.fbsbx.com/x"})
        if str(request.url) == FRESH:
            return httpx.Response(200, content=DATA)
        return httpx.Response(500)

    client, seen = client_for(handler)
    assert await client.media.download(media(), phone_number_id="P1") == DATA
    metadata = seen[1]
    assert metadata.url.params["phone_number_id"] == "P1"
    assert [r.headers.get("x-api-key") for r in seen] == [None, KEY, None]  # the key only on the metadata call


async def test_both_paths_failing_raises_without_urls():
    def handler(request):
        if request.url.path == "/meta/whatsapp/v24.0/M1":
            return httpx.Response(200, json={"download_url": FRESH})
        return httpx.Response(403)

    client, _ = client_for(handler)
    with pytest.raises(KapsoError) as info:
        await client.media.download(media(), phone_number_id="P1")
    assert info.value.status_code == 403
    for text in (str(info.value), repr(info.value)):
        assert "http" not in text and "t0k3n" not in text


async def test_no_media_id_means_no_fallback():
    client, seen = client_for(lambda r: httpx.Response(404))
    with pytest.raises(KapsoError) as info:
        await client.media.download(media(media_id=None), phone_number_id="P1")
    assert info.value.status_code == 404
    assert len(seen) == 1


async def test_network_error_has_no_url():
    def handler(request):
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    client, _ = client_for(handler)
    with pytest.raises(KapsoError) as info:
        await client.media.download(media(media_id=None), phone_number_id="P1")
    assert info.value.status_code is None
    assert "http" not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


async def test_checksum_mismatch_without_fallback():
    client, _ = client_for(lambda r: httpx.Response(200, content=b"tampered"))
    with pytest.raises(MediaChecksumMismatch):
        await client.media.download(media(media_id=None), phone_number_id="P1")


async def test_corrupt_primary_copy_falls_back_and_is_verified():
    def handler(request):
        if str(request.url) == PRIMARY:
            return httpx.Response(200, content=b"corrupt copy")
        if request.url.path == "/meta/whatsapp/v24.0/M1":
            return httpx.Response(200, json={"download_url": FRESH})
        return httpx.Response(200, content=DATA)

    client, seen = client_for(handler)
    assert await client.media.download(media(), phone_number_id="P1") == DATA
    assert len(seen) == 3


async def test_malformed_metadata_json_is_a_kapso_error():
    def handler(request):
        if str(request.url) == PRIMARY:
            return httpx.Response(404)
        return httpx.Response(200, content=b"<html>not json</html>")

    client, _ = client_for(handler)
    with pytest.raises(KapsoError):
        await client.media.download(media(), phone_number_id="P1")


async def test_network_error_on_the_fallback_metadata_call_is_a_kapso_error():
    def handler(request):
        if str(request.url) == PRIMARY:
            return httpx.Response(404)
        raise httpx.ReadTimeout(f"timed out {request.url}", request=request)

    client, _ = client_for(handler)
    with pytest.raises(KapsoError) as info:
        await client.media.download(media(), phone_number_id="P1")
    assert "ReadTimeout" in info.value.message
    assert "http" not in str(info.value) and KEY not in str(info.value)


async def test_custom_headers_on_an_injected_client_never_reach_the_media_host():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.kapso.ai":
            return httpx.Response(302, headers={"location": "https://storage.example/file"})
        return httpx.Response(200, content=DATA)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), headers={"X-Internal-Token": "secret"})
    client = KapsoClient(KEY, http_client=http)
    assert await client.media.download(media(), phone_number_id="P1") == DATA
    assert [r.url.host for r in seen] == ["api.kapso.ai", "storage.example"]
    for r in seen:
        assert "x-internal-token" not in r.headers and "x-api-key" not in r.headers


async def test_download_timeout_is_configurable():
    timeouts = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, content=DATA)

    client = KapsoClient(KEY, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await client.media.download(media(), phone_number_id="P1")
    await client.media.download(media(), phone_number_id="P1", timeout=5)
    assert timeouts == [120.0, 5]
