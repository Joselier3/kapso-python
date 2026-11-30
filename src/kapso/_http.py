"""HTTP helpers shared by the async and sync clients. Not generated: see scripts/unasync.py."""

import re
from importlib.metadata import PackageNotFoundError, version
from urllib.parse import quote

import httpx

from kapso.errors import KapsoError

META_API_VERSION = "v24.0"

try:
    USER_AGENT = f"kapso-python/{version('kapso-python')}"
except PackageNotFoundError:  # running from a source tree that was never installed
    USER_AGENT = "kapso-python"


_UNSAFE = re.compile(r"[^A-Za-z0-9_.:-]+")


def request_id_of(res: httpx.Response) -> str | None:
    """Kapso's x-request-id, reduced to safe characters: it goes into logs."""
    value = _UNSAFE.sub("", res.headers.get("x-request-id", ""))[:64]
    return value or None


def path_segment(value: str) -> str:
    """Escape a caller-supplied ID for use as one URL path segment.

    "." and ".." are rejected: URL normalization would turn them into path steps."""
    if value in ("", ".", ".."):
        raise ValueError(f"invalid ID for a URL path: {value!r}")
    return quote(value, safe="")


def error_from_response(res: httpx.Response, api_key: str | None = None) -> KapsoError:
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

    return KapsoError(res.status_code, message, code, request_id_of(res))
