# NEYRONIX Voice Studio: owner comparison campaign

The Render service `neyronix-bot-staging` serves the real bot. It has one instance,
Docker runtime, automatic deploys disabled, and a 10 GB disk mounted at `/data`.
Do not start another Telegram consumer for this token. This change adds owner QA
only; it does not switch public TTS, translation or wallet billing.

## Campaign

`NEYRONIX_VOICE_QA_RUN_ID=ru-catalog-20261130-v1` enables asynchronous startup QA.
`NEYRONIX_VOICE_QA_MAX_REQUESTS=17` permits at most seventeen **new submissions
across all restarts of this campaign**. Default startup execution is disabled.
`NEYRONIX_VOICE_QA_ENABLED=0` disables the commands and startup QA.
Keys and `OWNER_ID` come from existing service configuration. The owner must be
reachable in private Telegram before any billable task can be submitted.

Request receipts, previews, campaign and delivery journals stay in
`/data/voice_studio/previews`. They are not temporary build files. A null task ID
means submission outcome is uncertain and requires reconciliation: do not delete
the receipt or retry submission. `listen` can resume an existing known task and
download without creating a replacement. Cross-process per-preview locks cover
both old individual commands and the new batch runner.

The conservative operational reserve is USD 0.05 per short request, USD 0.85 for
17 requests. This is an estimate, **not a provider-side monetary spending cap**.
Provider-reported `cost_usd` / `usage.cost_usd` is retained separately; credits or
quota are never converted without a documented conversion. A reported charge
above the reserve blocks further submissions. Unknown charges are `null`, never
zero. Legacy cached receipts get one free task-metadata lookup to attempt cost
reconciliation. If no charge is returned, CometAPI account request logs/invoices
remain necessary to reconcile historical and new charges.

## Owner commands

- `/voice_catalog_test listen`: recover/download existing tasks and resend the
  available comparison pack; does not authorize a new paid task.
- `/voice_catalog_test confirm 17`: allow up to seventeen new short samples in
  the fixed campaign. The same campaign's paid budget cannot be increased.
- Existing `/russian_voice_test comet NAME listen` remains supported.

Delivery writes a claim **before** each Telegram call. On an ambiguous network
failure startup will not resend automatically. Explicit `listen` requests
redelivery. Failures do not refund or alter any customer wallet because QA does
not debit customer balances.

## Single listening session

The bot sends the owner two groups of MP3s plus a ZIP containing `male/`,
`female/`, `manifest.json`, `listening.csv`, and `README.txt`. Each valid file
has measured duration, size, full-decode validation and SHA-256. The unchanged
base Russian text preserves the four existing cached voice identities.

Listen to both groups once; in `listening.csv` record naturalness, absence of
accent and pronunciation from 1 to 5 (5 is best), confirm the provisional gender
group, and mark approved/rejected. Record timbre/use-case descriptions only from
what is actually heard. Maya, James and Bernard retain the owner's prior approval;
Ella remains outside the 20-slot pool as reserve. All other presets remain
unapproved even after successful generation and Telegram delivery.

Preset IDs were checked on 2026-11-30 in the CometAPI endpoint schema and Runway
reference. Documentation proves ID validity, not Russian naturalness or timbre:

- https://apidoc.cometapi.com/api/video/runway/official-format/generate-speech-from-text.md
- https://docs.dev.runwayml.com/api/
- https://www.cometapi.com/models/elevenlabs/eleven-v4/

After the listening decision, publish only approved voices through a separately
verified change. General-user Voice Studio, translation/lip-sync voice selection,
and their production billing still require their own acceptance evidence.
