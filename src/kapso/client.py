"""The async client. `scripts/unasync.py` generates the sync client (`kapso/_sync/client.py`) from
this file: edit here, then run the script."""

from typing import Any, Self

import httpx

from kapso._http import META_API_VERSION, USER_AGENT, error_from_response, request_id_of
from kapso.errors import KapsoError
from kapso.media.resource import MediaResource
from kapso.messages.resource import Messages

DEFAULT_TIMEOUT = 10.0


class KapsoClient:
    """Async client for the Kapso API.

    Holds what every call shares (API key, base URL, one HTTP connection pool) and exposes
    the API by area: `client.messages.send_text(...)`, `client.media.upload(...)`.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.kapso.ai",
        http_client: httpx.AsyncClient | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._headers = {"X-API-Key": api_key, "User-Agent": USER_AGENT}
        self._own_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=DEFAULT_TIMEOUT)

        self.messages = Messages(self)
        self.media = MediaResource(self)

    def __repr__(self) -> str:
        # The host only: a base_url can carry credentials in its userinfo or query.
        return f"{type(self).__name__}(host={httpx.URL(self._base_url).host!r})"

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        # Only close what we created; an injected client belongs to the caller.
        if self._own_http:
            await self._http.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, str] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        """Send one request to `base_url + path`. Return the parsed JSON body, or raise KapsoError
        for any non-2xx response or network error (`status_code` None)."""
        try:
            res = await self._http.request(
                method,
                f"{self._base_url}{path}",
                json=json,
                params=params,
                files=files,
                data=data,
                headers=self._headers,
                timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
            )
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            # `from None`: httpx's exceptions carry the request (URL and headers, so the API key)
            raise KapsoError(None, f"request failed: {type(e).__name__}") from None
        if not res.is_success:
            raise error_from_response(res, self._api_key)
        try:
            return res.json()
        except ValueError:
            raise KapsoError(res.status_code, "response body is not valid JSON", None, request_id_of(res)) from None

    async def _meta_request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Meta proxy (`/meta/whatsapp/{version}/...`): messages, media, templates."""
        return await self._request(method, f"/meta/whatsapp/{META_API_VERSION}{path}", **kwargs)
