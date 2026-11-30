"""Exceptions raised by the Kapso client."""


class KapsoError(Exception):
    """The Kapso API returned an error response.

    `status_code` is the HTTP status. `code` is the provider's error code when there is one:
    Meta's numeric codes (e.g. 131047, 24-hour window closed) or Kapso's own strings
    (e.g. "insufficient_credits"). The message never includes request headers or the API key.
    """

    def __init__(self, status_code: int, message: str, code: int | str | None = None):
        super().__init__(message)  # str(err) returns the message
        self.status_code = status_code
        self.message = message
        self.code = code

    def __repr__(self) -> str:
        return f"KapsoError(status_code={self.status_code}, code={self.code!r}, message={self.message!r})"
