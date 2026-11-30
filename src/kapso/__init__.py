"""Python SDK for Kapso (WhatsApp Business).

The library never reads environment variables or .env files: secrets and keys are
passed in explicitly by the application that uses it.
"""

from kapso.client import KapsoClient
from kapso.errors import KapsoError, MediaChecksumMismatch, MediaTooLarge
from kapso.types import InboundMessage, Media
from kapso.webhooks.parse import parse
from kapso.webhooks.signature import verify

__all__ = [
    "InboundMessage",
    "KapsoClient",
    "KapsoError",
    "Media",
    "MediaChecksumMismatch",
    "MediaTooLarge",
    "parse",
    "verify",
]
