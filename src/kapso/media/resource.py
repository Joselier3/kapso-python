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
            filename = filename or path.name
            if path.stat().st_size > MAX_MEDIA_BYTES:
                raise ValueError(f"the file is larger than WhatsApp's {MAX_MEDIA_BYTES} byte limit")
            content: bytes | BinaryIO = path.read_bytes()
        elif isinstance(file, (bytes, bytearray)):
            if len(file) > MAX_MEDIA_BYTES:
                raise ValueError(f"the file is larger than WhatsApp's {MAX_MEDIA_BYTES} byte limit")
            content = bytes(file)
        else:
            content = file
            filename = filename or os.path.basename(getattr(file, "name", "") or "") or None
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

    async def download(self, media: Media, *, phone_number_id: str, max_bytes: int = MAX_MEDIA_BYTES) -> bytes:
        """The file's bytes.

        1. Download Kapso's copy (`media.url`).
        2. If that fails and the message had a Meta media ID, ask Kapso for a fresh
           `download_url` (GET /meta/whatsapp/{version}/{media_id}?phone_number_id=...) and use it.
        3. Check the bytes against `media.sha256` when WhatsApp sent one.

        Raises `MediaTooLarge` past `max_bytes` (no fallback: the size won't change),
        `MediaChecksumMismatch` on a corrupt download, `KapsoError` when both paths fail.
        """
        try:
            return self._verified(await self._fetch(media.url, max_bytes), media)
        except MediaTooLarge:
            raise
        except KapsoError as primary:  # includes a corrupt copy (MediaChecksumMismatch)
            if not media.media_id:
                raise
            data = await self._fallback(media.media_id, phone_number_id, max_bytes, primary)
            return self._verified(data, media)

    @staticmethod
    def _verified(data: bytes, media: Media) -> bytes:
        if media.sha256 and base64.b64encode(hashlib.sha256(data).digest()).decode() != media.sha256:
            raise MediaChecksumMismatch()
        return data

    async def _fallback(self, media_id: str, phone_number_id: str, max_bytes: int, primary: KapsoError) -> bytes:
        try:
            info = await self._client._meta_request(
                "GET", f"/{path_segment(media_id)}", params={"phone_number_id": phone_number_id}
            )
            url = info.get("download_url") if isinstance(info, dict) else None
            if not url:  # Meta's own `url` needs Meta's token: it would 401
                raise KapsoError(None, "media metadata has no download_url")
            return await self._fetch(url, max_bytes)
        except MediaTooLarge:
            raise
        except KapsoError as fallback:
            raise KapsoError(
                fallback.status_code,
                f"media download failed: primary ({primary.message}), fallback ({fallback.message})",
                fallback.code,
            ) from None

    async def _fetch(self, url: str, max_bytes: int) -> bytes:
        """Stream `url` without the API key: neither media URL needs it, and httpx forwards
        custom headers (unlike `Authorization`) across a cross-origin redirect.
        Errors never include the URL: it works without auth."""
        try:
            async with self._client._http.stream("GET", url, follow_redirects=True) as res:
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
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            # `from None`: httpx's exceptions carry the request, and so the URL
            raise KapsoError(None, type(e).__name__) from None
