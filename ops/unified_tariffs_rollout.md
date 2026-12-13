# Unified Web retail tariff rollout — 2026-12-13

The Web calculator reuses `neyronix_pricing.retail_credits`: 100 credits/USD,
60% target margin, 45% stressed floor, 15% cost stress, 5% payment reserve,
cheapest package basis, round upward to 5 credits, multiplier 2.0/2.2.

The operator rate card `WEB_VERIFIED_STAGE_COSTS_USD` contains only exact
server-side costs or explicitly conservative ceilings, never browser inputs.
Missing rates fail closed in strict scope. Keep owner/pilot entitlement checks
and shared wallet write switch unchanged. No ledger migration in this release.

## Sources and initial scope

- https://www.cometapi.com/models/doubao/seedance-2-5/ — default-group 480p
  0.0927 USD/sec and 720p 0.2079 USD/sec, reference official 0.103 and 0.231.
  Existing Telegram uses 0.2079 as its minimum canonical Seedance rate.
  Only documented sizes get a configured rate. No assumption for 720x720.
- https://www.cometapi.com/suno-music-api/ — 0.144 USD/create public rate.
  Existing Telegram conservatively budgets 0.20 USD/create. Use that
  ceiling for the documented chirp-bluejay model, subject to actual account
  billing verification.
- Stage rates for marketplace TTS, assembly, other image models, dubbing,
  avatar and character flows require operator verification. The calculator
  has stage plans for continuation, marketplace and music clips, and
  dubbing/Lip Sync; the owner-only pilot restrictions remain intact.
- Text/medical/work calls require exact model selection and enforced token
  or media usage caps before strict paid rollout. Do not mark the entire
  platform ready based on the Seedance/Suno slice.

Roll out strict scope explicitly with WEB_TARIFF_STRICT_KINDS.
The audit endpoint reports effective Web credits and candidate credits,
not wholesale costs. It must keep paid_cutover_ready false until
all operations, real paid usage and wallet cutover are verified.
For rollback, set WEB_TARIFF_MODE=legacy and redeploy; no balance mutation
or receipt migration is part of this rollout. Existing quote tokens are
rechecked at confirmation, stale prices must be reconfirmed.
