"""`client.media`: upload files to send, download inbound media.

`scripts/unasync.py` generates the sync version (`kapso/_sync/media.py`) from this file.
"""

import base64
import hashlib
import mimetypes
import os
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

import httpx

from kapso._http import path_segment
from kapso.errors import KapsoError, MediaChecksumMismatch, MediaTooLarge
from kapso.types import Media

if TYPE_CHECKING:
    from kapso.client import KapsoClient

MAX_MEDIA_BYTES = 100_000_000  # WhatsApp's largest media (documents)
# The types WhatsApp accepts, so the guess doesn't depend on the machine's mime.types.
UPLOAD_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".mp4": "video/mp4", ".3gp": "video/3gpp",
    ".aac": "audio/aac", ".amr": "audio/amr", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
    ".ogg": "audio/ogg", ".opus": "audio/ogg",
    ".pdf": "application/pdf", ".txt": "text/plain",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}  # fmt: skip
UPLOAD_TIMEOUT = 120.0  # seconds; the client's default (10 s) is too short for a large document
DOWNLOAD_TIMEOUT = 120.0
# The only headers a media fetch sends: never the API key, nor custom headers set on an injected
# httpx client (httpx forwards those across a cross-origin redirect).
FETCH_HEADERS = {"accept", "accept-encoding", "user-agent", "host", "connection"}


class MediaResource:
    """Media. Used through the client: `await client.media.upload(...)`, `await client.media.download(...)`."""

    def __init__(self, client: "KapsoClient"):
        self._client = client

    async def upload(
        self,
        phone_number_id: str,
        file: bytes | str | os.PathLike[str] | BinaryIO,
        *,
        mime_type: str | None = None,
        filename: str | None = None,
        timeout: float = UPLOAD_TIMEOUT,
    ) -> str:
        """Upload a file to WhatsApp and return its media ID, for `send_image(..., media=media_id)` and
        the other media sends. Meta keeps uploaded media for 30 days.

        `file` is the bytes, a path, or an open binary file. `mime_type` is guessed from the
        file name when not given (e.g. "application/pdf" for "quote.pdf"). For documents, pass
        the name the user should see to `send_document(filename=...)` too: the upload's file
        name isn't shown.
        """
        if isinstance(file, str) and file.startswith(("https://", "http://")):
            raise ValueError("upload takes bytes, a path or an open file; pass a link straight to the send method")
        if isinstance(file, (str, os.PathLike)):
            path = Path(file)
            _check_size(path.stat().st_size)
            with path.open("rb") as f:  # streamed, not read into memory
                return await self._upload(phone_number_id, f, mime_type, filename or path.name, timeout)
        if isinstance(file, (bytes, bytearray)):
            _check_size(len(file))
            return await self._upload(phone_number_id, bytes(file), mime_type, filename, timeout)
        filename = filename or os.path.basename(getattr(file, "name", "") or "") or None
        size = _remaining(file)
        if size is None:  # not seekable: read it, but never more than the limit allows
            data = file.read(MAX_MEDIA_BYTES + 1)
            _check_size(len(data))
            return await self._upload(phone_number_id, data, mime_type, filename, timeout)
        _check_size(size)
        return await self._upload(phone_number_id, file, mime_type, filename, timeout)

    async def _upload(
        self,
        phone_number_id: str,
        content: bytes | BinaryIO,
        mime_type: str | None,
        filename: str | None,
        timeout: float,
    ) -> str:
        if not mime_type and filename:
            mime_type = UPLOAD_TYPES.get(Path(filename).suffix.lower()) or mimetypes.guess_type(filename)[0]
        if not mime_type:
            raise ValueError("can't tell the file's type: pass mime_type (e.g. 'image/jpeg')")
        info = await self._client._meta_request(
            "POST",
            f"/{path_segment(phone_number_id)}/media",
            data={"messaging_product": "whatsapp", "type": mime_type},
            files={"file": (filename or "upload", content, mime_type)},
            timeout=timeout,
        )
        media_id = info.get("id") if isinstance(info, dict) else None
        if not isinstance(media_id, str) or not media_id:
            raise KapsoError(None, "unexpected response shape from the media upload endpoint")
        return media_id

    async def download(
        self,
        media: Media,
        *,
        phone_number_id: str,
        max_bytes: int = MAX_MEDIA_BYTES,
        timeout: float = DOWNLOAD_TIMEOUT,
    ) -> bytes:
        """The file's bytes.

        1. Download Kapso's copy (`media.url`).
        2. If that fails and the message had a Meta media ID, ask Kapso for a fresh
           `download_url` (GET /meta/whatsapp/{version}/{media_id}?phone_number_id=...) and use it.
        3. Check the bytes against `media.sha256` when WhatsApp sent one.

        Raises `MediaTooLarge` past `max_bytes` (no fallback: the size won't change),
        `MediaChecksumMismatch` on a corrupt download, `KapsoError` when both paths fail.
        """
        try:
            return self._verified(await self._fetch(media.url, max_bytes, timeout), media)
        except MediaTooLarge:
            raise
        except KapsoError as primary:  # includes a corrupt copy (MediaChecksumMismatch)
            if not media.media_id:
                raise
            data = await self._fallback(media.media_id, phone_number_id, max_bytes, timeout, primary)
            return self._verified(data, media)

    @staticmethod
    def _verified(data: bytes, media: Media) -> bytes:
        if media.sha256 and base64.b64encode(hashlib.sha256(data).digest()).decode() != media.sha256:
            raise MediaChecksumMismatch()
        return data

    async def _fallback(
        self, media_id: str, phone_number_id: str, max_bytes: int, timeout: float, primary: KapsoError
    ) -> bytes:
        try:
            info = await self._client._meta_request(
                "GET", f"/{path_segment(media_id)}", params={"phone_number_id": phone_number_id}
            )
            url = info.get("download_url") if isinstance(info, dict) else None
            if not url:  # Meta's own `url` needs Meta's token: it would 401
                raise KapsoError(None, "media metadata has no download_url")
            return await self._fetch(url, max_bytes, timeout)
        except MediaTooLarge:
            raise
        except KapsoError as fallback:
            raise KapsoError(
                fallback.status_code,
                f"media download failed: primary ({primary.message}), fallback ({fallback.message})",
                fallback.code,
            ) from None

    async def _fetch(self, url: str, max_bytes: int, timeout: float) -> bytes:
        """Stream `url` with only FETCH_HEADERS: neither media URL needs the API key, and httpx
        forwards custom headers (unlike `Authorization`) across a cross-origin redirect.
        Errors never include the URL: it works without auth."""
        http = self._client._http
        try:
            req = http.build_request("GET", url, timeout=timeout)
            for name in [k for k in req.headers if k.lower() not in FETCH_HEADERS]:
                del req.headers[name]
            res = await http.send(req, stream=True, follow_redirects=True)
            try:
                if not res.is_success:
                    raise KapsoError(res.status_code, f"HTTP {res.status_code}")
                declared = res.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise MediaTooLarge(max_bytes)
                chunks, total = [], 0
                async for chunk in res.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise MediaTooLarge(max_bytes)
                    chunks.append(chunk)
                return b"".join(chunks)
            finally:
                await res.aclose()
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            # `from None`: httpx's exceptions carry the request, and so the URL
            raise KapsoError(None, type(e).__name__) from None


def _check_size(size: int) -> None:
    if size > MAX_MEDIA_BYTES:
        raise ValueError(f"the file is {size} bytes; WhatsApp accepts up to {MAX_MEDIA_BYTES}")


def _remaining(file: BinaryIO) -> int | None:
    """Bytes left in a seekable file, or None when it can't seek (a pipe, a socket)."""
    try:
        if not file.seekable():
            return None
        pos = file.tell()
        end = file.seek(0, os.SEEK_END)
        file.seek(pos)
        return end - pos
    except (AttributeError, OSError, ValueError):
        return None
