import httpx

from kapso.errors import KapsoError
from kapso.models import SendMessageResponse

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

    async def __aenter__(self) -> "KapsoClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        # Only close what we created; an injected client belongs to the caller.
        if self._own_http:
            await self._http.aclose()

    async def send_text(self, phone_number_id: str, to: str, body: str) -> str:
        """Send a WhatsApp text. Returns the new message's WAMID."""
        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": body},
        }
        return await self._send(phone_number_id, payload)

    async def _send(self, phone_number_id: str, payload: dict) -> str:
        """POST a message payload; return its WAMID or raise KapsoError."""
        url = f"{self._base_url}/meta/whatsapp/{META_API_VERSION}/{phone_number_id}/messages"
        res = await self._http.post(url, json=payload, headers=self._headers)

        if not res.is_success:
            raise _error_from_response(res)

        parsed = SendMessageResponse.model_validate(res.json())
        return parsed.messages[0].id
