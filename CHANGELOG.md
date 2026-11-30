# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0, minor versions may include breaking changes.

## [Unreleased]

## [0.1.0a2] - 2026-11-30

### Fixed
- Cap dependencies at their current major versions (`httpx<1`, `pydantic<3`). With pre-releases
  allowed (e.g. `uv add --prerelease=allow`), 0.1.0a1 could resolve httpx `1.0.devN`, which has no
  `httpx.AsyncClient`, and fail on import.

### Changed
- Smaller source distribution: only the package, tests and docs.

## [0.1.0a1] - 2026-11-30

First alpha.

### Added
- `verify()`: constant-time check of Kapso's `X-Webhook-Signature` (HMAC-SHA256 of the raw body),
  safe on missing or malformed headers.
- Pydantic models for `whatsapp.message.*` webhook payloads, single and batched (buffering on),
  including image, document, audio and video media.
- `parse()`: turns a verified delivery into a flat `list[InboundMessage]`, ignoring status events,
  outbound messages and imported history.
- `KapsoClient` (async, httpx) with `client.messages.send_text(...)`, returning the new message's WAMID.
- `KapsoError` with `status_code`, `code` and Kapso's message for every API error shape.
- Example FastAPI receiver that verifies, parses and replies from a background task.
