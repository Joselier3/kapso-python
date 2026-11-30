from typing import Any

import httpx

from kapso.errors import KapsoError
from kapso.media.resource import MediaResource
from kapso.messages.resource import Messages

META_API_VERSION = "v24.0"


def _error_from_response(res: httpx.Response) -> KapsoError:
    """Build a KapsoError from any failed response. Never raises while parsing.

    Kapso returns errors in more than one shape:
      Meta-style (400, 401, 404, 422):  {"error": {"message": "...", "code": 131047, ...}}
      Kapso-style (402, 409):           {"error": "...", "code": "insufficient_credits"}
      Not JSON at all (e.g. a proxy's HTML 502 page)
    """
    try:
        body = res.json()
    except ValueError:  # includes json.JSONDecodeError
        body = None

    message: str | None = None
    code: int | str | None = None

    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            code = error.get("code")
        elif isinstance(error, str):
            message = error
            code = body.get("code")

    if not message:
        message = res.text.strip()[:500] or f"HTTP {res.status_code}"

    return KapsoError(res.status_code, message, code)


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
            raise _error_from_response(res)
        try:
            return res.json()
        except ValueError:
            raise KapsoError(res.status_code, "response body is not valid JSON") from None

    async def _meta_request(
        self, method: str, path: str, *, json: Any = None, params: dict[str, str] | None = None
    ) -> Any:
        """Meta proxy (`/meta/whatsapp/{version}/...`): messages, media, templates."""
        return await self._request(method, f"/meta/whatsapp/{META_API_VERSION}{path}", json=json, params=params)
