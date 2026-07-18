# CLAUDE.md — AnthroBar

## Project overview
A privacy-first CLI (`anthrobar`) that reports Anthropic (Claude) API token usage
and estimated cost. Local-only: no server, no telemetry. Public open-source repo.

## Stack
- Python 3.11+
- Typer (CLI), Rich (output), keyring (secret storage), anthropic SDK (key
  validation), httpx (Admin usage endpoint). Packaged with hatchling.

## Architecture decisions
- **Network confined to `api.py`.** Only that module hits the internet, and only
  `api.anthropic.com`. Shrinks the trust boundary for audit.
- **Secrets confined to `storage.py`.** Keyring first; 0600 file fallback in the
  user config dir (never the project dir). Key masked everywhere it's displayed.
- **core.py is UI-agnostic** and returns plain data; `cli.py` only renders.
- **Usage requires an Admin API key** (`sk-ant-admin…`). Standard keys get a
  clear permission error instead of fabricated numbers. This is an Anthropic API
  constraint, not our choice — documented in README + setup output.
- **Cost is estimated** from `utils.PRICING` (dated table), not fetched. Console
  is the source of truth; we say so wherever a cost is shown.

## File map
- `cli.py` — Typer commands: setup/status/history/reset; default → status.
- `core.py` — save_api_key, reset_api_key, get_usage, key_status, UsageSummary.
- `storage.py` — save_key/get_key/delete_key + backend detection + chmod logic.
- `api.py` — validate_key (SDK), fetch_usage (Admin endpoint), normalization.
- `utils.py` — key validation/masking, PRICING table, date/format helpers.

## Conventions
- Never print a full key. Use `utils.mask_key`.
- Friendly exceptions bubble to cli.py which renders them red and exits non-zero.

## Known gotchas / privacy
- No maintainer email anywhere (public repo). LICENSE/pyproject use handle only.
  Replace `<your-handle>` in pyproject URLs + README before publishing.
- Pricing table drifts — update `utils.PRICING` + `PRICING_LAST_UPDATED`.
- Usage report field names vary; `api._normalize` maps several spellings.

## Current status
- v0.1.0 scaffold complete: all commands implemented, imports verified.
- NOT yet: tests, live end-to-end run against a real Admin key, published to PyPI.
