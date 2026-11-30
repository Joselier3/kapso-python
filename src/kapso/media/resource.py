import base64
import hashlib
from typing import TYPE_CHECKING

import httpx

from kapso.errors import KapsoError, MediaChecksumMismatch, MediaTooLarge
from kapso.types import Media

if TYPE_CHECKING:
    from kapso.client import KapsoClient

MAX_MEDIA_BYTES = 100_000_000  # WhatsApp's largest media (documents)


class MediaResource:
    """Inbound media. Used through the client: `await client.media.download(msg.media, ...)`."""

    def __init__(self, client: "KapsoClient"):
        self._client = client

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
            from kapso.client import path_segment  # runtime import: kapso.client imports this module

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
