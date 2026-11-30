"""Exceptions raised by the Kapso client."""


class KapsoError(Exception):
    """A Kapso API call failed.

    `status_code` is the HTTP status, or None when the failure happened on our side (a network
    error, an oversized download). `code` is the provider's error code when there is one:
    Meta's numeric codes (e.g. 131047, 24-hour window closed) or Kapso's own strings
    (e.g. "insufficient_credits"). The SDK never puts request headers, the API key or media
    URLs in the message; for API errors, the message is the provider's text as returned.
    """

    def __init__(
        self,
        status_code: int | None,
        message: str,
        code: int | str | None = None,
        request_id: str | None = None,
    ):
        super().__init__(message)  # str(err) returns the message
        self.status_code = status_code
        self.message = message
        self.code = code
        self.request_id = request_id  # Kapso's x-request-id: quote it when asking Kapso support

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(status_code={self.status_code}, code={self.code!r}, "
            f"request_id={self.request_id!r}, message={self.message!r})"
        )


class MediaTooLarge(KapsoError):
    """A media download went over `max_bytes`. Raised before more than one extra chunk is read."""

    def __init__(self, max_bytes: int):
        super().__init__(None, f"media is larger than max_bytes={max_bytes}")
        self.max_bytes = max_bytes


class MediaChecksumMismatch(KapsoError):
    """The downloaded bytes don't match the SHA-256 WhatsApp sent with the message."""

    def __init__(self) -> None:
        super().__init__(None, "downloaded media does not match its sha256")
