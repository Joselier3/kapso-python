import re
from typing import Any
from urllib.parse import quote

import httpx

from kapso.errors import KapsoError
from kapso.media.resource import MediaResource
from kapso.messages.resource import Messages

META_API_VERSION = "v24.0"


_UNSAFE = re.compile(r"[^A-Za-z0-9_.:-]+")


def _request_id(res: httpx.Response) -> str | None:
    """Kapso's x-request-id, reduced to safe characters: it goes into logs."""
    value = _UNSAFE.sub("", res.headers.get("x-request-id", ""))[:64]
    return value or None


def path_segment(value: str) -> str:
    """Escape a caller-supplied ID for use as one URL path segment.

    "." and ".." are rejected: URL normalization would turn them into path steps."""
    if value in ("", ".", ".."):
        raise ValueError(f"invalid ID for a URL path: {value!r}")
    return quote(value, safe="")


def _error_from_response(res: httpx.Response, api_key: str | None = None) -> KapsoError:
    """Build a KapsoError from any failed response. Never raises while parsing.

    Kapso returns errors in more than one shape:
      Meta-style (400, 401, 404, 422):  {"error": {"message": "...", "code": 131047, ...}}
      Kapso-style (402, 409):           {"error": "...", "code": "insufficient_credits"}
      Validation-style:                 {"errors": [...]} or {"errors": {...}}
      Not JSON at all (e.g. a proxy's HTML 502 page)
    If the API key appears in the message (some servers echo the request), it is redacted.
    """
    try:
        body = res.json()
    except ValueError:  # includes json.JSONDecodeError
        body = None

    message: str | None = None
    code: int | str | None = None

    if isinstance(body, dict):
        error = body.get("error", body.get("errors"))
        if isinstance(error, list) and error:
            error = error[0]
        if isinstance(error, dict):
            message = error.get("message")
            code = error.get("code")
        elif isinstance(error, str):
            message = error
            code = body.get("code")

    if message is not None and not isinstance(message, str):
        message = str(message)  # e.g. {"error": {"message": {...}}}
    if not message:
        message = res.text.strip()[:500] or f"HTTP {res.status_code}"
    if api_key:
        message = message.replace(api_key, "[redacted]")

    return KapsoError(res.status_code, message, code, _request_id(res))


class KapsoClient:
    """Async client for the Kapso API.

    Holds what every call shares (API key, base URL, one HTTP connection pool) and exposes
    the API by area: `kapso.messages.send_text(...)`.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.kapso.ai",
        http_client: httpx.AsyncClient | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._headers = {"X-API-Key": api_key}
        self._own_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=10.0)

        self.messages = Messages(self)
        self.media = MediaResource(self)

    async def __aenter__(self) -> "KapsoClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        # Only close what we created; an injected client belongs to the caller.
        if self._own_http:
            await self._http.aclose()

    async def _request(self, method: str, path: str, *, json: Any = None, params: dict[str, str] | None = None) -> Any:
        """Send one request to `base_url + path`. Return the parsed JSON body, or raise KapsoError
        for any non-2xx response or network error (`status_code` None)."""
        try:
            res = await self._http.request(
                method, f"{self._base_url}{path}", json=json, params=params, headers=self._headers
            )
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            # `from None`: httpx's exceptions carry the request (URL and headers, so the API key)
            raise KapsoError(None, f"request failed: {type(e).__name__}") from None
        if not res.is_success:
            raise _error_from_response(res, self._headers["X-API-Key"])
        try:
            return res.json()
        except ValueError:
            raise KapsoError(res.status_code, "response body is not valid JSON", None, _request_id(res)) from None

    async def _meta_request(
        self, method: str, path: str, *, json: Any = None, params: dict[str, str] | None = None
    ) -> Any:
        """Meta proxy (`/meta/whatsapp/{version}/...`): messages, media, templates."""
        return await self._request(method, f"/meta/whatsapp/{META_API_VERSION}{path}", json=json, params=params)
