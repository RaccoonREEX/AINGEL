# Claude integration: work in progress, not deployable

The original uncommitted changes are preserved in the original working tree and in local commit `83f4b0e`.
This branch merges those changes with `origin/main` at `43eb0b0`. Conflicting files were provisionally resolved
in favour of `main`; therefore several Claude features are not yet wired up and must be integrated individually.
This is not a release and must not be merged or deployed in its current state.

## Safety and migration work

- The new `KnownFace` migration is `0011_known_face`, based on `0010_account_territory`, and
  `makemigrations --check --dry-run` reports no missing model migrations. A PostgreSQL restore and upgrade test
  is still required before deployment.
- `LiveConsumer` rejects production connections before contacting Gemini. That restriction must remain until
  provider-specific consent and revocation, real-media restrictions and global/account/budget quotas are
  implemented and tested. It intentionally leaves live conversation unavailable in production.
- `care.people.identify` checks the existing global biometric switch before reading templates or running OpenCV.
  The new people endpoints are not wired up. Their full consent/revocation design is still required.
- REST Gemini and ElevenLabs are also blocked at the provider boundary in production; ElevenLabs is not
  advertised as configured. New facial capture views reject production requests before handling images even if
  the biometric switch is mistakenly enabled. These guards are intentionally stricter than the finished design.
- The legacy agent screen/conversation endpoints and Gemini audio transcription explicitly reject production
  requests before reading uploads or forwarding content. Their routes remain unexposed until adapted to the
  existing consent, revocation and synthetic-only policies. These are pending integrations, not finished features.
- Each Gemini HTTP retry reserves a separate call, and new endpoint throttle scopes now have configured rates.
- Extension/desktop bearer tokens now have database-backed individual grants, expire after 30 days and are
  rejected immediately after revocation or profile-access removal. Pairing uses expiring database challenges,
  atomic row locks, single approval and single token delivery, without storing bearer/device secrets. It limits
  approval attempts and handles random-code collisions without overwriting another challenge. The list/revoke
  view and agent routes are not exposed: PostgreSQL concurrency/security review and consent integration remain.
  Extension gloss now shares the web's Meta eligibility, purpose-specific consent and revocation checks.
  Existing older tokens are rejected.
- `assistance.test_integration_guards` verifies these two fail-closed behaviors.

## Verification performed

- `manage.py makemigrations --check --dry-run`: passed on the local development environment.
- `manage.py test assistance.test_integration_guards`: 2 passed.
- Provider/face guard and Gemini client/fallback checks after hardening: 15 passed.
- A separate regression run of facial hotfix, account security, consent, Meta access, private media,
  conversation and the new guard tests passed all 65 tests.
- Extension grant lifecycle and fail-closed guards: 12 tests passed, including revocation, expiry,
  forgery, legacy tokens and loss of profile access; SQLite test database only.
- Pairing, extension grants and provider/biometric guards: 16 checks passed on SQLite, which cannot validate row
  locks. New migration `assistance.0004_agentpairing` is not applied in production.
- Local isolated PostgreSQL 18 on loopback: 13 pairing/grant tests passed, including two simultaneous polls and
  exactly one token delivery. Its disposable test database was destroyed by Django and the isolated server was
  stopped afterward.
- A second PostgreSQL 18 concurrency test confirmed simultaneous approvals create exactly one grant. The first
  run encountered local OpenBLAS memory allocation failures; limiting its worker threads and test database memory
  allowed both PostgreSQL concurrency checks to pass. The synthetic-only server was stopped afterward.
- Web/extension gloss and grant checks: 11 passed, including refusal before provider access without consent and
  discarding a response when consent is revoked during the request. The extension route is not yet exposed.
- A combined run of provider/agent guards and gloss/grant regression checks passed 19 tests; the new agent
  guards were verified to reject before image normalization or model invocation.
- Android `testDebugUnitTest lintDebug`: 85 unit tests passed; lint found 0 errors and 88 warnings. This is
  not a device or staging end-to-end test, and the conflicted Claude Android changes are not fully integrated.
- Desktop core checks: 101 passed, including capture privacy; no backend was supplied, so server integration
  checks were skipped. Claude's separate Windows agent still requires security and integration work.
- `npm run build`: passed after restoring the missing MediaPipe dependency; bundle-size warnings remain.
- The nine existing web script checks passed. Initially the sign-registry check failed because Claude's
  hand-rotation change altered the animation fingerprints. The previously shipped rotation was restored,
  preserving the registry's fingerprints; the altered rotation still needs separate review before use.
  The registry currently reports 81 signs and zero reviewed.
- Initial full backend run: 376 tests, 2 failures, 3 errors, 7 skipped. One error was an import for
  `parse_boxes`, now added; the other failures exposed unintegrated people features.
- Subsequent targeted Gemini/people/guard run: 36 tests, 8 failures, 15 errors. These cover missing routes,
  incompatible conversation and desktop/browser actions, and tests expecting operation without consent.
  These failures must be resolved without weakening privacy controls.
- Full run after the provider and extension changes: 415 tests, 8 failures, 15 errors and 7 skips; the same
  categories remain unresolved. This is not a passing release test.
- A later full-suite rerun was stopped before completion because the Windows host had almost no free virtual
  memory; the partial output already contained unresolved Gemini/agent failures. It is not a test pass and must
  be rerun after memory is available. Focused checks above were run separately.
- 2026-12-03: a fresh PostgreSQL custom-format backup was created with root-only permissions under
  `/opt/apps/aingel-private/restore-validation-eay1DogH/postgres.dump`. `pg_restore --exit-on-error` succeeded
  in a PostgreSQL 16 container on an internal-only network with no published ports and tmpfs storage. Counts of
  public tables, migration records, users and profiles matched production at verification. The disposable
  container and network were removed afterward; the backup remains. This checks restoration, not the new
  migrations or rollback after deploying; repeat a fresh backup immediately before any eventual deployment.
- PostgreSQL 16 isolated validation on commit `fc24d20`: all migrations applied on an empty synthetic database;
  an independent migration from `care.0006` with a synthetic profile to the current heads preserved that profile,
  set its subject status to pending and left recognition off. The 13 pairing/grant tests also passed, including
  concurrent single-use polling. The test database container and internal network were stopped and removed; the
  checkout under `/opt/apps/aingel-private/claude-validation-20261203` is separate from production. No production
  data were used. This does not by itself prove rollback compatibility with the currently deployed application.
- The new Windows agent now confirms each model-directed screen click and keyboard action, validates click boxes,
  and aborts when the foreground window changes. Four mocked tests passed without touching the real mouse/keyboard.
  This does not solve capture privacy: unlike the existing Desktop app, the new agent's `ImageGrab` path does not
  establish its own window-exclusion protection or enforce the full screen-sharing consent flow. Keep its routes
  and production distribution disabled until that is implemented and verified end to end.

## Remaining work

Reconcile the conflicted web and Android changes, provider integrations, agent and extension routes and all
associated tests; implement and test proper consent, revocation, media restrictions and per-account/budget
limits; run the complete backend and web suites and Android/Desktop tests; restore a production backup in a
protected isolated environment; test staging end to end, then prepare backup, rollback and controlled deployment.
Do not use this branch to migrate or restart production.
