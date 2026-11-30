# NEYRONIX Voice Studio: catalogue acceptance

Continue `work/margin-guard-20261129`, preserving the existing sample text, cache
keys, task receipts, CDN allowlist and public bot behaviour. Prepare ten male and
ten female Eleven v4 presets for owner listening QA; keep Ella as reserve and
only Maya, James and Bernard approved. Preset availability is documented at
https://apidoc.cometapi.com/api/video/runway/official-format/generate-speech-from-text.md
and https://docs.dev.runwayml.com/api/. Gender grouping of new candidates is
provisional until listening; no undocumented timbre claims.

Generate at most seventeen new short samples in one explicitly configured run.
Use a conservative operational reserve of USD 0.05 per submission (USD 0.85
total), explicitly distinguished from provider invoices and from a provider-side
spend cap. Comet's marketing price is token-labelled, so it is not proof of an
actual request charge. Record unknown charges as unknown, never zero. No wallet
or customer billing changes. Task uncertainty must prevent another submission.

Validate actual MP3 decode, duration, checksum and size, persist everything under
`/data/voice_studio/previews`, and deliver an owner-only grouped bundle. Startup
execution is opt-in, asynchronous, restart-safe and bounded; candidates are never
automatically published. The existing bot is live despite its staging name.

Human acceptance requires listening for accent, pronunciation, naturalness,
gender and variety. Technical success must not silently become quality approval.
Final completion requires CI success, verified deploy and actual sample delivery;
report missing access or listening evidence without claiming production readiness.
