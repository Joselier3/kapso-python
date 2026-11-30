"""The headers Kapso sends with every webhook delivery."""

from collections.abc import Mapping
from dataclasses import dataclass, field


class UnsupportedPayloadVersion(Exception):
    """The webhook sends a payload version this SDK can't parse (only `v2` is supported).

    Switch the webhook to v2 in Kapso. v1 is Kapso's legacy format."""

    def __init__(self, version: str):
        super().__init__(f"unsupported webhook payload version {version!r}; this SDK parses v2")
        self.version = version


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


@dataclass(frozen=True)
class WebhookHeaders:
    event: str | None  # X-Webhook-Event, e.g. "whatsapp.message.received"
    delivery_id: str | None  # X-Idempotency-Key: same value on every retry of one delivery
    signature: str | None = field(default=None, repr=False)  # X-Webhook-Signature
    payload_version: str | None = None  # X-Webhook-Payload-Version, "v2"
    batch: bool = False  # X-Webhook-Batch
    batch_size: int | None = None  # X-Batch-Size

    @classmethod
    def from_mapping(cls, headers: Mapping[str, str]) -> "WebhookHeaders":
        """Read Kapso's headers from any mapping (a dict, Starlette's `request.headers`, ...).
        Header names are matched case-insensitively."""
        h = {k.lower(): v for k, v in headers.items()}
        return cls(
            event=h.get("x-webhook-event"),
            delivery_id=h.get("x-idempotency-key"),
            signature=h.get("x-webhook-signature"),
            payload_version=h.get("x-webhook-payload-version"),
            batch=h.get("x-webhook-batch", "").lower() == "true",
            batch_size=_int_or_none(h.get("x-batch-size")),
        )
