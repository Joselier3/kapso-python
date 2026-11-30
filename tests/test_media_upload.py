"""client.media.upload: multipart shape, MIME guessing, file inputs, timeout and errors."""

import io

import httpx
import pytest

from kapso import KapsoClient, KapsoError

PNID = "647015955153740"
PDF = b"%PDF-1.4 fake"


def client_with(body, status=200) -> tuple[KapsoClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        request.read()
        seen.append(request)
        return httpx.Response(status, json=body)

    return KapsoClient("k", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))), seen


def form(req: httpx.Request) -> str:
    return req.content.decode("latin-1")


async def test_upload_bytes_with_explicit_type():
    client, seen = client_with({"id": "4490709327384033"})
    media_id = await client.media.upload(PNID, PDF, mime_type="application/pdf", filename="quote.pdf")
    assert media_id == "4490709327384033"
    [req] = seen
    assert req.method == "POST" and req.url.path == f"/meta/whatsapp/v24.0/{PNID}/media"
    assert req.headers["content-type"].startswith("multipart/form-data")
    body = form(req)
    assert 'name="messaging_product"\r\n\r\nwhatsapp' in body
    assert 'name="type"\r\n\r\napplication/pdf' in body
    assert 'name="file"; filename="quote.pdf"' in body and "Content-Type: application/pdf" in body
    assert PDF.decode() in body


async def test_upload_path_guesses_type_from_its_name(tmp_path):
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"\xff\xd8 fake jpeg")
    client, seen = client_with({"id": "1"})
    await client.media.upload(PNID, path)
    assert 'name="type"\r\n\r\nimage/jpeg' in form(seen[0])
    assert 'filename="photo.jpg"' in form(seen[0])


async def test_upload_open_file_uses_its_name():
    f = io.BytesIO(b"OggS fake")
    f.name = "/tmp/voice.ogg"
    client, seen = client_with({"id": "1"})
    await client.media.upload(PNID, f)
    assert 'filename="voice.ogg"' in form(seen[0])
    assert 'name="type"\r\n\r\naudio/ogg' in form(seen[0])


async def test_upload_without_a_type_is_rejected_before_sending():
    client, seen = client_with({"id": "1"})
    with pytest.raises(ValueError, match="mime_type"):
        await client.media.upload(PNID, b"???")
    assert seen == []


async def test_upload_uses_a_longer_timeout():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(request.extensions["timeout"])
        return httpx.Response(200, json={"id": "1"})

    client = KapsoClient("k", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await client.media.upload(PNID, PDF, mime_type="application/pdf", timeout=99)
    assert captured["read"] == 99


async def test_upload_error_and_unexpected_shape():
    client, _ = client_with({"error": {"message": "Param file must be a file", "code": 100}}, status=400)
    with pytest.raises(KapsoError) as err:
        await client.media.upload(PNID, PDF, mime_type="application/pdf")
    assert (err.value.status_code, err.value.code) == (400, 100)

    client, _ = client_with({"ok": True})
    with pytest.raises(KapsoError, match="unexpected response shape"):
        await client.media.upload(PNID, PDF, mime_type="application/pdf")


async def test_a_link_is_rejected_without_echoing_it():
    client, seen = client_with({"id": "1"})
    with pytest.raises(ValueError) as err:
        await client.media.upload(PNID, "https://cdn.example/secret-token/abc.jpg")
    assert "secret-token" not in str(err.value)
    assert seen == []


@pytest.mark.parametrize(
    ("name", "expected"), [("a.m4a", "audio/mp4"), ("a.OPUS", "audio/ogg"), ("a.webp", "image/webp")]
)
async def test_type_comes_from_whatsapps_list_first(name, expected):
    client, seen = client_with({"id": "1"})
    await client.media.upload(PNID, b"x", filename=name)
    assert f'name="type"\r\n\r\n{expected}' in form(seen[0])


async def test_oversized_bytes_are_rejected_before_sending(monkeypatch):
    import kapso.media.resource as resource

    monkeypatch.setattr(resource, "MAX_MEDIA_BYTES", 3)
    client, seen = client_with({"id": "1"})
    with pytest.raises(ValueError, match="accepts up to 3"):
        await client.media.upload(PNID, b"1234", mime_type="application/pdf")
    assert seen == []


class Pipe(io.RawIOBase):
    """A readable stream that can't seek, like a pipe or a socket."""

    def __init__(self, data: bytes):
        self._data = io.BytesIO(data)

    def readable(self):
        return True

    def readinto(self, b):
        chunk = self._data.read(len(b))
        b[: len(chunk)] = chunk
        return len(chunk)


@pytest.mark.parametrize("make", [lambda d: io.BytesIO(d), lambda d: io.BufferedReader(Pipe(d))])
async def test_open_files_are_capped_seekable_or_not(monkeypatch, make):
    import kapso.media.resource as resource

    monkeypatch.setattr(resource, "MAX_MEDIA_BYTES", 3)
    client, seen = client_with({"id": "1"})
    with pytest.raises(ValueError, match="accepts up to 3"):
        await client.media.upload(PNID, make(b"1234"), mime_type="application/pdf")
    assert seen == []
    assert await client.media.upload(PNID, make(b"123"), mime_type="application/pdf") == "1"
    assert b"123" in seen[0].content


async def test_path_upload_streams_the_file(tmp_path):
    path = tmp_path / "q.pdf"
    path.write_bytes(PDF)
    client, seen = client_with({"id": "1"})
    await client.media.upload(PNID, str(path))
    assert PDF in seen[0].content
