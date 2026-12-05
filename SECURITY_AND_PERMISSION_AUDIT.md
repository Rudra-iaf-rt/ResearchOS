# ResearchOS - Security and Permission Audit

Phase 7.0 audit | December 3, 2026
Companion register: `TEST_COVERAGE_AND_RISK_REGISTER.md` (finding IDs B-*, C-*, E-*)

---

## 1. Executive assessment

**Current scope (local browser demo):** no confirmed P0 vulnerability. There is no server, no real credential, no network boundary, and no multi-tenant data. The highest-impact current risks are **silent local data loss** and **unsafe restore**, not remote compromise.

**Backend readiness:** **NOT READY.** The application has no enforceable tenant boundary, most core mutations have no permission check, the comment permission is wrong, and restore trusts its input. Building a backend on the current service contracts would reproduce these gaps server-side.

**Verdict for this area:** `READY WITH CONDITIONS` for continued local demo work; `NOT READY` for multi-user or public deployment.

> **Phase 7.1 update (December 4, 2026):** the 14 P1 findings were remediated in the local demo. Service-layer authorization, workspace scoping, comment permissions, dedicated restore permission, complete backups, validated restore, and persistence-failure reporting are now implemented and tested. The backend verdict remains `NOT READY`; see the addendum at the end of this document.

---

## 2. Scope and method

Inspected:

- identity and permission contracts (`src/services/identity/types.ts`, `development-provider.ts`, `index.ts`, `use-identity.ts`)
- authorization helpers (`src/features/collaboration/access.ts`)
- every feature `api.ts` for permission calls and tenant scoping
- persistence (`src/services/mock/storage.ts`, `client.ts`)
- import (`src/features/import/api.ts`, `lib/mapping.ts`, `lib/parsers.ts`)
- export/backup/restore (`src/features/settings/data-api.ts`)
- integrations, API keys, webhooks (`src/features/integrations/*`)
- sharing, reviews, comments, members, trash, templates
- auth pages/store and route guards
- export encoders (CSV/BibTeX/Markdown)

Method: static code review, permission-call inventory, contrast/format checks, and the executed test suite. No penetration testing, no live server, no alternate identity.

---

## 3. Assets and trust boundaries

| Asset | Location | Sensitivity |
| --- | --- | --- |
| Research records | `localStorage["researchos.demo.db.v1"]` | High (unpublished research, notes, decisions) |
| Session | `localStorage["researchos.session.v1"]` (Zustand persist) | Medium (demo identity only) |
| Backups/exports | Browser download / user file system | High; unencrypted |
| Import files | User-selected local file | Untrusted input |
| Provider secrets | `IntegrationConnection.config.secretLastFour` only | Low in demo; high in production |
| API keys | `apiKeys` metadata; token shown once | High in production; nonfunctional here |
| Webhook URLs/events | `webhooks` | Medium; SSRF surface in production |

Trust boundaries today:

1. **Browser storage → application.** Any script on the origin, any browser extension, or any user with DevTools can read and modify everything. There is no encryption at rest.
2. **User file → import parser.** Files are untrusted; parsers must validate.
3. **User file → restore.** Backups are untrusted; the checksum only detects accidental modification, not authenticity.
4. **Client → service layer.** All calls are in-process; the service layer is the only place authorization can be enforced, and it is incomplete.
5. **Future client → `/api/v1`.** Not implemented; the proposed contract is in `BACKEND_API_CONTRACT_PROPOSAL.md`.

---

## 4. Authentication

### Current behaviour

- `/login` accepts any email matching a simple regex and any password of 6+ characters. `authApi.login` never verifies a password; it derives a display name and returns `{ name, email, signedInAt }`.
- The demo entry button signs in as the seeded user without a password.
- The session is a persisted Zustand object. `ProtectedRoute` only checks that `session` is non-null.
- Route protection is therefore a UX gate, not an authentication control. `db.user` (Maya Chen) is the real principal for every service call, regardless of the email typed at login.

### Findings

| ID | Finding | Sev | Confidence |
| --- | --- | --- | --- |
| A-02 | Demo auth accepts any valid email/password; no token, no server verification | P2 | Verified |
| A-01 | Session and database are readable/writable by any script on the origin | P2 | Verified |

### Consequences

- Anyone with access to the browser profile has full access to the local workspace.
- Signing in as a different email does not change the service principal; `identityProvider` still returns `user_maya`.
- This is acceptable for a labelled prototype and unacceptable for any shared or deployed instance.

### Required remediation (Phase 9)

1. Replace `DevelopmentIdentityProvider` with a real provider (Clerk or equivalent) behind the existing `IdentityProvider` interface.
2. Protect routes from the provider session, not the demo store.
3. Enforce the same permission checks on the server for every request.
4. Remove the demo credentials path from production builds.
5. Add session expiry, revocation, MFA policy, and audit events.

---

## 5. Authorization model

### Declared roles and permissions

From `src/services/identity/types.ts:57-90`:

| Permission | Owner | Admin | Editor | Commenter | Viewer |
| --- | :-: | :-: | :-: | :-: | :-: |
| `artifact:read` | yes | yes | yes | yes | yes |
| `artifact:write` | yes | yes | yes | no | no |
| `artifact:delete` | yes | yes | yes | no | no |
| `log:write` | yes | yes | yes | yes | no |
| `review:submit` | yes | yes | yes | yes | no |
| `member:manage` | yes | yes | no | no | no |
| `workspace:manage` | yes | yes | no | no | no |
| `integration:manage` | yes | yes | no | no | no |
| `data:export` | yes | yes | yes | no | no |

The matrix itself is coherent. The problem is **enforcement coverage**, not the role definitions.

### Enforcement inventory

Modules that call `assertPermissionFor` / `assertPermission` / `requireWrite`:

`collaboration`, `comments`, `import`, `integrations`, `members`, `research-log`, `reviews`, `settings`, `sharing`, `templates`, `trash`.

Modules with **no** service-layer authorization (verified by grep and reading the files):

`activity`, `artifacts`, `dashboard`, `decisions`, `evidence`, `experiments`, `feed`, `files`, `graph`, `history`, `hypotheses`, `insights`, `library`, `milestones`, `notebooks`, `notifications`, `projects`, `runs`, `search`, `snapshots`, `tasks`, `workspace`.

### Findings

| ID | Finding | Sev | Confidence |
| --- | --- | --- | --- |
| C-01 | Core CRUD and delete paths have no permission checks; `softDeleteArtifact` is called without `artifact:delete` | P1 | Verified |
| C-02 | One workspace and one user; core models lack `workspaceId`; list APIs are global | P1 | Verified |
| C-03 | Comment create/reply/resolve/reopen require only `artifact:read` | P1 | Verified |
| C-04 | Artifact share roles are not enforced for content access | P2 | Verified |
| C-05 | `listShares` writes an owner share during a read | P2 | Verified |
| C-06 | Templates list/get are not workspace-scoped | P2 | Verified |
| C-07 | Restore is gated by `data:export`, not an admin/restore permission | P2 | Verified |
| C-08 | Review transitions do not assert `review:submit` | P2 | Verified |

### Evidence highlights

- `src/features/projects/api.ts:133-137`: `remove` calls `softDeleteArtifact(db, "project", id)` with no `assertPermissionFor(identity, "artifact:delete")`.
- `src/features/library/api.ts` and `src/features/files/api.ts`: remove paths call `softDeleteArtifact` with no permission check.
- `src/features/tasks/api.ts`: create/update/remove/reparent have no permission checks.
- `src/features/snapshots/api.ts:197-210`: `remove` deletes a snapshot and logs activity without authorization.
- `src/features/history/api.ts:83-123`: create/restore versions with no authorization.
- `src/features/comments/api.ts:104,155,214,234`: all four mutations assert `artifact:read`.
- `src/features/sharing/api.ts:150-170`: `listShares` calls `mutateDb` and `ensureOwnerShare`.
- `src/features/templates/api.ts:41-54`: `list`/`get` return all templates.

### Exploit scenarios (current demo, owner identity)

Because the provider is always owner, these are **latent** rather than currently exploitable through the UI. They become real the moment a non-owner identity or backend exists.

1. **Viewer edits everything:** after Phase 9, a viewer calls `projectsApi.update`, `tasksApi.remove`, `notebooksApi.update`, or `snapshotsApi.remove` from the console or a compromised client. No service check stops it.
2. **Commenter resolves threads:** a commenter/viewer can create and resolve comments; the UI may hide the button but the service accepts the call.
3. **Cross-workspace read:** a second workspace is added; `db.projects` is global, so `projectsApi.list()` returns both workspaces' projects. Only records that carry `workspaceId` are checked by `assertWorkspace`.
4. **Export-to-delete:** an editor with `data:export` uploads a crafted backup and calls `restoreBackup` to replace collections.

---

## 6. Tenant isolation

### Current state

- `ResearchDatabase` has a single `workspace` and a single `user`.
- Core models without `workspaceId`: `Project`, `Task`, `Milestone`, `Notebook`, `Paper`, `ResearchFile`, `Folder`, `GraphNode`, `GraphEdge`, `CitationLink`, `AppNotification`, analytics.
- Models with `workspaceId`: experiments, runs, hypotheses, evidence, decisions, snapshots, versions, shares, share links/invitations, reviews, comments, integrations, API keys, webhooks, import jobs, trash, members, activity, research log.
- `assertWorkspace` (`src/features/collaboration/access.ts:76-83`) is only called on records that already carry the field.
- `workspaceApi.members()` builds a directory from records referenced in the current database; it is not a membership service.

### Finding C-02 (P1, Verified)

There is no enforceable tenant boundary. Adding a second workspace to this database would create immediate cross-tenant reads and writes. The UI has no workspace switcher because the model cannot support one.

### Required remediation

1. Add `workspaceId` to every tenant-owned table in the target schema.
2. Scope every query by the authenticated workspace; never accept `workspaceId` from the client body.
3. Use PostgreSQL row-level security as a second line of defence.
4. Add a two-workspace fixture and a negative test for every list/get/update/delete.
5. Backfill the current workspace ID during migration (`DATA_MIGRATION_STRATEGY.md`).

---

## 7. Input validation and injection

### 7.1 Import

`validateImport` parses and maps records with field validation and duplicate detection. However:

- `createImportJob` stores the **client-supplied** `records`, `mapping`, `source`, and record `status`.
- `executeImport` reads `job.records` and trusts `current.status`/`current.mapped`; it does not re-run `validateMappedRecords`.
- A caller can mark an invalid record `valid`, inject extra mapped fields, or set a `projectId` that exists in another workspace (the current check only verifies existence, not tenancy).
- Provenance stores `originalValues` and `mapping`, which is good, but it is client-authored.

**Finding B-09 (P2, Verified).** Revalidate on the server at execution; derive status and mapped fields server-side. Treat the client payload as untrusted text.

### 7.2 Restore

`parseBackupText` verifies the `kind`, schema range, manifest presence, payload object shape, and payload checksum. That is an **integrity** check, not an authenticity check: an attacker can compute a valid SHA-256 for a malicious payload.

After parsing:

- `previewRestore` casts `payload.papers` to `Paper[]` and dereferences fields (`data-api.ts:537-546`). A `null` entry throws a TypeError.
- `restoreBackup` merges or replaces records without per-record schema validation, ID regeneration, workspace remapping, or foreign-key checks.
- Clean restore replaces only collections present in the payload, creating mixed-generation state.

**Findings B-03 (P1), B-04 (P2), B-07 (P2), B-10 (P2).**

Required:

1. Validate every record against a versioned schema before any write.
2. Reject or remap `workspaceId` to the authenticated workspace.
3. Remap all references, including nested arrays.
4. Require `data:restore`/`workspace:manage` and a typed confirmation.
5. Perform the restore in a transaction with a pre-restore snapshot.
6. Limit file size and collection counts to prevent browser lock-up.

### 7.3 HTML content

Notebook entries are TipTap HTML. Rendering goes through TipTap/ProseMirror (`notebook-editor-page.tsx:207`), which filters content to the editor schema. The outline helper (`src/features/graph/lib/outline.ts:84-160`) parses HTML with `DOMParser` and rewrites heading tags; it returns a string to the editor, not to a live DOM sink.

No `dangerouslySetInnerHTML` was found in application code. Residual risk: if notebook HTML is ever rendered outside TipTap (export preview, email, PDF), it must be sanitised. Record as **P3, Unknown** until such a sink exists; do not claim sanitisation that is not there.

### 7.4 CSV export

`papersToCsv` (`data-api.ts:221-249`) quotes values and doubles quotes, but does not neutralise cells beginning with `=`, `+`, `-`, or `@`. Opening the CSV in Excel/Sheets can execute a formula. **Finding G-06 (P2, Verified)**

Required: prefix dangerous cells with `'` (or a zero-width prefix) after CSV escaping, and add a test with a title such as `=HYPERLINK("http://attacker")`.

### 7.5 BibTeX

`papersToBibTeX` inserts raw field values inside `{}` without escaping braces or backslashes. A title containing `}` can break the entry. **P3, Verified**; low security impact, correctness impact for exports.

### 7.6 IDs

`uid()` uses `Math.random().toString(36).slice(2, 9)` plus a timestamp. Collision probability is low for a demo but not cryptographically safe. A backend must issue IDs; do not use client IDs as authorization tokens. **Finding F-06 (P3, Verified).**

---

## 8. Secrets and credentials

### What is handled well

- Demo API keys use the `demo_not_a_real_key_` prefix, are displayed once, and persist only `prefix` and `lastFour`. The full token is never stored (`src/features/integrations/api.ts`; `DemoApiKey` type).
- Provider configuration stores only public fields plus `secretLastFour`; the full secret is not persisted (`saveProviderConfig`).
- No real OAuth tokens, client secrets, or webhook signing secrets exist in the repository.
- Exports and backups are generated in the browser and contain no API tokens.
- Webhook URLs require `https://`.

### Gaps / production requirements

| Risk | Current state | Requirement |
| --- | --- | --- |
| API-key verification | Tokens cannot authenticate; no hash is stored | Store a slow hash (Argon2id/bcrypt) server-side; show prefix only; support rotation/revocation |
| Provider secrets | Only last four retained; demo only | Encrypt at rest (KMS/envelope encryption), never return in responses |
| Webhook signing | No signing secret | Generate per-webhook secret; sign payloads (HMAC) and verify in tests |
| SSRF | URL validation only (`https://`) | Resolve DNS, block private/link-local ranges, cap redirects, use an egress proxy |
| Secret redaction in logs | No server logs | Redact `Authorization`, cookies, tokens, and provider config |
| Backup encryption | None; SHA-256 integrity only | Encrypt at rest and in transit; sign manifests with a server key; document that checksum is not authentication |

**Findings A-03 (P2), E-10 (P3).** The demo labels are honest and should be preserved.

---

## 9. Data protection and privacy

- The entire research workspace is stored unencrypted in `localStorage`. Any script on the origin, any extension with storage access, and anyone using the same browser profile can read it.
- Backups and CSV/BibTeX/Markdown exports are downloaded unencrypted. They may contain unpublished research and personal data (author names, emails in shares/invitations, notes).
- Activity is capped at 120 events and notifications at 80; this is availability/audit retention, not a privacy control.
- Deleted projects are soft-deleted for 30 days but the trash item contains the full record snapshot. "Delete" is not erasure.
- Restore can reintroduce deleted data from a backup.

**Findings A-01 (P2), A-05 (P3), B-02 (P1).**

Required for production:

1. TLS everywhere; encryption at rest for the database and object storage.
2. Per-workspace data export with an audit trail; signed, encrypted backups.
3. Configurable retention and true erasure (hard delete) with legal hold where needed.
4. A privacy notice that explains local demo storage versus server storage.
5. Field-level redaction for secrets in logs and support tooling.

---

## 10. Availability and integrity

| Risk | Evidence | Sev |
| --- | --- | --- |
| Silent persistence failure | `saveDatabase` catches quota errors (`storage.ts:179-187`); `mutateDb` returns success | P1 (B-05) |
| Corrupt/forward-version reseed | `loadDatabase` reseeds on corrupt JSON and version > current (`storage.ts:153-177`) | P2 (B-06) |
| No transaction across collections | `mutateDb` runs one updater then one write; a partial failure leaves in-memory DB | P1 (B-05) |
| Activity/notification truncation | 120/80 caps (`client.ts:76-77,117-118`) | P3 (A-05) |
| No backup schedule | Browser-only manual export | P3 (B-13) |
| No restore pre-snapshot | Restore writes directly; a bad restore is not reversible | P2 (B-03/B-07) |

The most important fix is to make persistence failure observable. Right now a quota error is indistinguishable from success, which is a trust failure as much as a technical one.

---

## 11. Permission test matrix (proposed)

The current suite runs as the owner. The following matrix should become executable in Phase 8. Every cell is a service call, not a UI click.

| Operation | Owner | Admin | Editor | Commenter | Viewer | Non-member |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| List/read project | allow | allow | allow | allow | allow | deny |
| Create/update project | allow | allow | allow | deny | deny | deny |
| Delete project | allow | allow | allow | deny | deny | deny |
| Create/update notebook | allow | allow | allow | deny | deny | deny |
| Delete notebook | allow | allow | allow | deny | deny | deny |
| Add experiment/run | allow | allow | allow | deny | deny | deny |
| Add hypothesis/evidence | allow | allow | allow | deny | deny | deny |
| Create decision/snapshot | allow | allow | allow | deny | deny | deny |
| Create/reply comment | allow | allow | allow | allow | deny | deny |
| Resolve/reopen comment | allow | allow | allow | deny | deny | deny |
| Submit review | allow | allow | allow | allow | deny | deny |
| Transition review | allow | allow | allow | reviewer only | deny | deny |
| Share artifact | allow | allow | editor+ | deny | deny | deny |
| Manage members | allow | allow | deny | deny | deny | deny |
| Export | allow | allow | allow | deny | deny | deny |
| Restore | allow | allow | deny | deny | deny | deny |
| Manage integrations/keys/webhooks | allow | allow | deny | deny | deny | deny |

Notes:

- "Commenter" should be able to comment but not resolve/reopen unless they authored the thread or are a moderator.
- "Viewer" must be strictly read-only, including comments.
- "Editor" should not manage members or integrations.
- Restore needs a permission distinct from export.

---

## 12. Remediation sequence for this area

### Immediate (before any backend work)

1. **B-05** - make `saveDatabase` throw or return a typed failure; propagate to the UI; add a quota test.
2. **B-06** - quarantine corrupt data instead of reseeding; refuse forward versions with an export path.
3. **B-03/B-04/B-10** - validate restore records; remap workspace and nested references; reject malformed payloads.
4. **B-02** - either include all collections in the backup or relabel it clearly as a partial export.
5. **B-01** - define project deletion policy and capture all children in trash.

### Before Phase 9

6. **C-01/C-03/C-04** - authorize every mutation; add dedicated comment permissions; resolve share roles.
7. **C-02/F-02** - add `workspaceId` and audit columns; scope every query.
8. **C-05/C-06/C-07/C-08** - make reads read-only, scope templates, add `data:restore`, align review transitions.
9. **E-01/E-02** - introduce the `/api/v1` client interface with Zod validation and structured errors.
10. **G-01/G-02/G-09** - injectable identity and the permission/isolation/restore test matrix.

### Before public deployment

11. Real authentication, TLS, encryption at rest, secret management, SSRF protection, signed webhooks, rate limiting, audit logging, retention/erasure, and a security review.

---

## 13. Security readiness checklist

| Control | Status | Evidence |
| --- | --- | --- |
| Real authentication | Not present (demo only) | A-02 |
| Server-side authorization | Not present | C-01 |
| Tenant isolation | Not present | C-02 |
| Input validation at boundary | Partial/import only | E-02, B-09 |
| Output encoding | React/TipTap; CSV gap | G-06 |
| Secret storage | Demo-safe; no production vault | A-03 |
| Encryption in transit | N/A (local) | - |
| Encryption at rest | Not present | A-01 |
| Backup integrity | SHA-256 only; not authenticity | B-02/B-03 |
| Audit log | Partial, capped, client-authored | B-11, A-05 |
| Rate limiting / lockout | Not present | A-02 |
| Dependency scanning | Not configured | G-07 |
| Security tests | None | G-01/G-02 |

---

## 14. Conclusion

The demo is honest about being a demo, and its developer-facing choices (demo key prefix, secret redaction, labelled simulations) are good. The security model is nevertheless a **single-user local prototype**: one owner, one workspace, no server enforcement, and no authenticated identity.

The security-critical conclusion for Phase 7 is:

> Do not build the backend by mechanically replacing `readDb`/`mutateDb` with HTTP calls. First make the service contracts tenant-aware and authorized, and make backup/restore validate and remap. Otherwise the backend will faithfully reproduce the current gaps.

No P0 issue was found in the current demo. Fourteen P1 issues must be closed or explicitly accepted before Phase 8 implementation begins.

---

## 15. Phase 7.1 remediation addendum (December 2026)

All 14 P1 findings from `PHASE_7_AUDIT_REPORT.md` are closed in the local demo. P2/P3 items remain open by design.

| Finding | Status | Evidence |
| --- | --- | --- |
| B-01 project-deletion orphans | Closed | Project delete captures tasks, milestones, experiments, runs, hypotheses, evidence, decisions, snapshots, versions, graph nodes/edges, reviews, and comments in one Trash item; restore re-inserts and re-links shared library artifacts. |
| B-02 incomplete backup | Closed | 38-collection complete backup with declared exclusions and redaction metadata. |
| B-03 unsafe restore | Closed | Envelope/schema/checksum/record/ID/relationship validation; workspace remap opt-in; merge ID/reference remapping; atomic clean restore. |
| B-05 silent persistence failure | Closed | `saveDatabase` validates, serializes, writes, reads back, and throws typed errors; `mutateDb` propagates them; migrations are atomic. |
| C-01 missing service authorization | Closed | Core feature services check `artifact:write`/`artifact:delete`/`log:write`/`graph:write`/`file:upload`/`share:manage`/`data:export`/`data:restore` before writes. |
| C-02 no tenant key | Closed locally | v8 backfills `workspaceId`/audit fields; mutations reject foreign records; derived reads are scoped. |
| C-03 comment permission | Closed | `comment:write` for create/reply/edit; `comment:moderate` for resolve/reopen/delete moderation. |
| D-01 no skip link/main | Closed | `AppShell` skip link targets `<main id="main">`; tested. |
| E-01 no transport contract | Closed locally | `WorkspaceTransport` + local adapter; feature services use the seam. |
| E-02 no validation/error contract | Closed locally | Zod validation and typed `AppError`/`ErrorCode` taxonomy. |
| F-01 no tenancy/audit migration plan | Closed locally | Implemented v8 deterministic backfill; tested v1 → v8 and v7 → v8. Relational ETL remains the Phase 8 plan. |
| F-02 workspace leakage | Closed locally | `scopeDatabaseToWorkspace` for derived reads; foreign-record guards on mutations and Trash. |
| G-01 no permission/isolation tests | Closed | Static identity provider plus permission and foreign-workspace tests. |
| G-02 no restore/persistence safety tests | Closed | `phase7-1.test.tsx` covers tamper, forward version, malformed records, duplicates, remap, merge, clean, quota, serialization, and migration failure. |

### Residual security posture

- Authorization and tenancy are still **client-local**. Direct `localStorage` edits are possible; server enforcement is required before any multi-user deployment.
- Backup checksums detect tampering/corruption but are **not signatures**; authenticity requires server-side key management.
- Credential-shaped fields are stripped from backups, but provider/API-key simulations remain nonfunctional and no vault exists.
- P2/P3 items remain: CSV formula escaping, command-palette combobox semantics, global reduced motion, broader audit-log coverage, dependency scanning, rate limiting, real E2E/axe automation, and server-side pagination/concurrency/idempotency.

Phase 8 must not treat the local guards as a server security model. It should implement the same matrix on the `/api/v1` boundary, add authenticated workspace resolution, and reject foreign IDs with 404/403 semantics rather than trusting client filters.
