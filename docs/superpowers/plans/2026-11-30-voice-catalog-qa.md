# NEYRONIX voice catalogue implementation plan

> Execute inline with `superpowers:executing-plans`; user explicitly authorizes continuous implementation, CI and verified Render deployment without repeated approvals.

**Goal:** Produce a persistent owner-only twenty-voice comparison pack without duplicate paid tasks.
**Architecture:** Extend the existing Comet preview seam; add one bounded catalogue runner and one Telegram delivery/startup adapter. Public generation and wallet flows stay unchanged.
**Tech Stack:** Python 3.12, httpx, FFmpeg/ffprobe, python-telegram-bot, Render persistent disk.
**Spec:** `docs/superpowers/specs/2026-11-30-voice-catalog-qa.md`.

## Global constraints

- Existing work branch and live service, no project replacement or destructive migration.
- Russian default; ten male / ten female candidates, Ella reserve, three existing approvals.
- At most seventeen new requests; USD 0.05 operational reserve each, actual costs may be unavailable.
- No arbitrary output hosts, no credentials or signed URLs in reports.
- No public release of unapproved voices; no changes to customer balances.

## Review focus

- Concurrent old/new commands must not submit the same preview twice.
- Crash after paid submission must retain uncertainty and block resubmission.
- Truncated or fake MP3 must not count as a ready sample.
- Restart must not reset request budget or resend uncertain Telegram deliveries.
- Missing credentials, owner or FFmpeg must not cause billable requests.

## Task 1: catalogue and preview safety

- [ ] Add failing tests for twenty candidate slots, three approvals, reserve exclusion, secure URL schemes and concurrent receipt reuse.
- [ ] Extend `voice_catalog.py` and `comet_voice_preview.py`; preserve existing cache keys.
- [ ] Run affected voice tests; replace obsolete empty-publication expectation with approval-isolation behaviour.

## Task 2: bounded persistent comparison pack

- [ ] Add real-MP3 transport tests for `prepare_catalog(directory, client, key, *, run_id, max_requests)` covering budget, restart, corruption and errors.
- [ ] Implement `voice_catalog_qa.py`: durable request ledger, decode/probe, SHA-256, unknown charge state, archive with gender directories and listening form.
- [ ] Add owner-only command/startup tests; implement `voice_catalog_handler.py`, register through existing Docker patch helper.
- [ ] Run focused and complete repository CI commands; review integrated diff.

## Task 3: deployment and evidence

- [ ] Commit/push working branch; inspect terminal CI results and fix any relevant failures.
- [ ] Fast-forward service branch only after rechecking both heads; deploy once with explicitly bounded startup QA settings.
- [ ] Monitor deploy to live, health, runtime logs and persistent QA results; inspect any failures without resubmission.
- [ ] Deliver one consolidated listening scenario and exact achieved/unverified results.
