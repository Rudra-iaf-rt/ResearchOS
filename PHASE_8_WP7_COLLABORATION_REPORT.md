# Phase 8 WP-7 - Collaboration Report

Date: **December 9, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-8 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-7 adds artifact collaboration with server-enforced effective permission:

- Artifact shares with owner/editor/commenter/viewer roles.
- Owner-share materialization at artifact creation plus a data-only backfill for existing artifacts.
- Read-only share listing.
- Demo share links with hashed, rotated tokens.
- Demo invitations with a pending-only cancel transition.
- Threaded comments with notebook-entry anchors and resolve/reopen.
- Review requests with the frontend lifecycle and explicit transition actors.
- `ETag`/`If-Match` versioning for share, comment, and review mutations.
- One audit event per collaboration write, reusing WP-6.

Out of scope: data jobs (WP-8), integrations (WP-9), ETL/dual-run/shadow/cutover (WP-10), public share-link redemption, and real email delivery.

---

## 2. Contract added

All routes are under `/api/v1/workspaces/{workspaceId}` and require authentication.

| Method | Path | Behaviour |
| --- | --- | --- |
| `GET` | `/shares` | Read-only, owner first. |
| `GET` | `/shares/{id}` | One share with `ETag`. |
| `POST` | `/shares` | `201`; duplicate person or inactive member rejected. |
| `PATCH` | `/shares/{id}` | Role change; requires `If-Match`. |
| `DELETE` | `/shares/{id}` | Physical delete; requires `If-Match`. |
| `GET` | `/share-invitations` | List invitations. |
| `POST` | `/share-invitations` | `201`; pending invitation, no email. |
| `POST` | `/share-invitations/{id}/cancel` | Pending-only cancel. |
| `GET` | `/share-links` | Tokens always `null`. |
| `PUT` | `/share-links` | Create/rotate one link; returns the raw token. |
| `GET` | `/comments` | List comments for an artifact. |
| `GET` | `/comments/{id}` | One comment with `ETag`. |
| `POST` | `/comments` | `201`; optional notebook anchor. |
| `POST` | `/comments/{id}/reply` | `201`; replies flatten to the root. |
| `PATCH` | `/comments/{id}` | Edit; requires `If-Match`. |
| `POST` | `/comments/{id}/resolve` | Resolve a root thread. |
| `POST` | `/comments/{id}/reopen` | Reopen a resolved thread. |
| `DELETE` | `/comments/{id}` | Soft-delete the thread; requires `If-Match`. |
| `GET` | `/reviews` | Visible reviews, optional artifact filter. |
| `GET` | `/reviews/{id}` | One review with `ETag`. |
| `GET` | `/reviews/{id}/preview` | Plain-text artifact preview. |
| `POST` | `/reviews` | `201`; request a review. |
| `POST` | `/reviews/{id}/transitions` | Lifecycle move. |
| `DELETE` | `/reviews/{id}` | Soft-delete review and discussion; requires `If-Match`. |

The effective permission is `workspace role ∩ artifact share role`. No share grant yields `403`.

---

## 3. Implementation

### 3.1 Permission model

- `app/permissions/__init__.py` defines the `Permission` catalogue, the workspace and share matrices, artifact families, and review transitions.
- `app/permissions/artifacts.py` resolves artifacts and comment targets inside the principal's workspace, snapshots members, computes the effective intersection, and materializes owner shares.
- The matrices mirror `ROLE_PERMISSIONS` in `src/services/identity/types.ts` and the share-role metadata in `src/features/collaboration/access.ts`.
- A workspace owner shared as viewer can read but not write; an artifact owner with a viewer workspace role can still only read.

### 3.2 Shares and owner materialization

- Project, notebook, experiment, and decision creation calls `ensure_owner_share`.
- The owner ID is `owner_id`, or `author_id` for notebooks, falling back to the principal.
- The derived row is inserted before the single commit but emits no audit event, preserving the WP-6 one-event-per-write contract.
- `GET /shares` sorts owner first and never invents a row.
- Create rejects duplicate grants (`409`), inactive or unknown members (`422`), and unsupported types (`422`).
- Physical delete frees `uq_shares_artifact_person` so the person can be re-added.
- Downgrading or deleting the last owner share returns `409`.

### 3.3 Invitations and links

- Invitation emails are trimmed and lower-cased and validated by a simple address pattern.
- A duplicate pending invitation and inviting an active member who already holds a share both return `409`.
- Cancel is allowed only from `pending`.
- One link exists per artifact; every upsert rotates the token.
- The raw `demo_share_<hex>` token is returned only by the upsert response; reads return `token: null`.
- Only the SHA-256 hash is stored, in `token_hash`.

### 3.4 Comments

- Authoring requires effective `comment:write`.
- Editing and deleting require the author, the workspace owner, or effective `comment:moderate`.
- Anchors are allowed only for notebook comments, must reference a live entry of that notebook, and require `0 <= from < to`.
- Replies have no anchor and flatten to the root.
- Resolve/reopen require effective `comment:moderate` and apply only to root comments.
- Deleting a root soft-deletes every reply in the same transaction.
- Comment targets include `project`, `notebook`, `experiment`, `decision`, `review`, and `graph_node`.

### 3.5 Reviews

- Creation requires effective `review:submit`, an active reviewer other than the requester, and no other active review by that reviewer on the artifact.
- Lifecycle: `open -> in_review -> approved | changes_requested`; both terminal states reopen to `in_review`.
- Approving from `open` returns `409`.
- Transitions require workspace `review:submit`; the actor must be the reviewer, requester, or workspace owner.
- Delete requires workspace `artifact:delete` and the requester or workspace owner, and soft-deletes the review's comments.
- List, read, and preview are allowed for effective artifact readers and for the reviewer, requester, or workspace owner.

### 3.6 Concurrency and audit

- `ETag` is the record `version`.
- Share, comment, and review `PATCH`/`DELETE` require `If-Match`; missing is `428`, stale is `409`.
- Review transitions and comment resolve/reopen are state-validated actions without `If-Match`.
- Every successful collaboration write emits exactly one audit event with the artifact `project_id` where present.

### 3.7 Schema

WP-7 adds **no new tables**. The `shares`, `share_links`, `share_invitations`, `comments`, and `reviews` tables already existed from the initial schema. Migration `9b1e4c7d2a63` is data-only:

- Inserts one owner share for each existing project, notebook, experiment, and decision that has an owner and no existing share row for that person.
- Never overwrites an explicit grant.
- Has a documented no-op downgrade so explicit owner grants are never deleted.

The schema head moves from `7f3a1c9e2b60` to `9b1e4c7d2a63`; the tenant-table count remains 42.

---

## 4. Files

| Area | Path |
| --- | --- |
| Permission catalogue | `backend/app/permissions/__init__.py` |
| Artifact/permission helpers | `backend/app/permissions/artifacts.py` |
| Collaboration DTOs | `backend/app/schemas/collaboration.py` |
| Collaboration routes | `backend/app/api/collaboration.py` |
| Router registration | `backend/app/api/router.py` |
| Owner-share materialization | `backend/app/api/resources.py` |
| Migration | `backend/alembic/versions/9b1e4c7d2a63_backfill_owner_shares.py` |
| Unit tests | `backend/tests/test_permissions_units.py` |
| Integration tests | `backend/tests/test_collaboration_integration.py` |
| Docs | `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `IMPLEMENTATION_STATUS.md`, `DEVELOPMENT_LOG.md`, `backend/README.md` |

---

## 5. Tests

| Gate | Result |
| --- | --- |
| Backend full (PostgreSQL 16) | **379 passed** |
| WP-7 collaboration integration | **134 passed** |
| WP-7 permission units | **7 passed** |
| Effective-permission deny matrix | **100 cases** (5 workspace roles × 5 share states × 4 artifact types) |
| Share-management matrix | **25 cases** (5 workspace roles × 5 share states) |
| Ruff format | Pass, 85 files |
| Ruff lint | Pass |
| mypy strict | Pass, 83 source files |
| `alembic upgrade head` | `7f3a1c9e2b60 -> 9b1e4c7d2a63` |
| `alembic current` | `9b1e4c7d2a63 (head)` |
| `alembic check` | No drift |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; pre-existing chunk-size warning only |

### WP-7 test inventory

- `test_permissions_units.py`: workspace matrix, exact intersection, share roles and artifact families, review transitions, full intersection sweep, camelCase DTOs with server-field rejection, and anchor/response aliases.
- `test_collaboration_integration.py`:
  - 100-case deny matrix across 5 workspace roles, 5 share states (4 roles + none), and 4 artifact types, asserting read and comment-write results.
  - 25-case share-management matrix asserting link upsert permission.
  - Owner-share materialization and read-only listing.
  - Share CRUD, duplicate rejection, last-owner protection, physical delete and re-add.
  - Invitation create/duplicate/invalid/cancel/re-invite and existing-member conflict.
  - Share-link rotation and token redaction.
  - Comment reply/flatten/edit/delete/resolve/reopen and anchor validation.
  - Review create/self-review/duplicate/approve-from-open/transitions/preview/delete cascade.
  - Explicit review-actor denial for an unrelated editor.
  - Workspace isolation.
  - Audit shape for explicit writes and no event for the derived owner share.

### Live behaviour confirmed

| Scenario | Result |
| --- | --- |
| Create a shareable artifact | One owner share, sorted first. |
| Remove the owner share and list | `403`; no row invented. |
| Duplicate share grant | `409`; re-add after delete succeeds. |
| Downgrade/delete the last owner | `409`; promote first to allow it. |
| Missing/stale `If-Match` | `428` / `409`. |
| Invitation duplicate/cancel twice | `409` / `409`. |
| Link upsert twice | Same ID, rotated token, reads redact it. |
| Reply to a reply | Flattens to root. |
| Resolve a reply | `409`. |
| Invalid anchor | `422`. |
| Approve from `open` | `409`. |
| Unrelated editor transition | `403`. |
| Delete a review | Discussion comments soft-deleted too. |
| Foreign workspace | `404`. |
| Derived owner share | No audit event. |
| Explicit share create | One `share.create` event. |

---

## 6. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 local migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.
- The only schema change is a data-only backfill; no table or column is added or altered.

---

## 7. Limitations

- No real identity provider; protected requests still use the development principal until Phase 9.
- No public share-link redemption; links are stored demo data only.
- No email delivery for invitations.
- No frontend HTTP adapter; the local adapter remains authoritative.
- The compose database user is a superuser; production must use a non-superuser role.
- E2E, Playwright, axe, device, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 8. Traceability

| WP-7 requirement | Evidence |
| --- | --- |
| Effective permission = workspace role ∩ share role | `effective_permissions`; unit intersection test; 100-case integration matrix. |
| Owner shares materialized at creation | `ensure_owner_share` in `resources.py`; materialization test. |
| Read-only `listShares` | No writes in `list_shares`; missing-owner test returns `403`. |
| Deny tests for every role/artifact combination | 100-case matrix plus 25-case share-management matrix. |
| Last-owner protection | Downgrade and delete on the last owner share return `409`; promotion-first test. |
| Share lifecycle and duplicate handling | Share CRUD test; duplicate `409`; physical delete and re-add. |
| Invitation lifecycle | Create/duplicate/invalid/cancel/re-invite test. |
| Share-link token safety | SHA-256 storage; rotation; reads redact token. |
| Comment lifecycle matches frontend | Reply/flatten/edit/delete/resolve/reopen and anchor tests. |
| Review lifecycle matches frontend | Transition test including approve-from-open rejection and reopen. |
| Explicit transition actors | Reviewer/requester/owner rule; unrelated-editor `403`. |
| Concurrency | `If-Match` required on share/comment/review mutations; `428`/`409` tests. |
| Audit integration | One event per explicit write; no event for derived owner share. |
| Workspace isolation | Foreign path/header `404` test; all queries filter `workspace_id`. |
| Migration quality | Upgrade applied; `alembic current` at head; `alembic check` clean. |

---

## 9. Approval

WP-7 is complete. Work stops here.

**Requested decision:** approve WP-7 and authorize WP-8 (data jobs: import/export/backup/restore). WP-8 must not begin without explicit approval.

## 10. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Shares, links, invitations, comments, reviews, permissions, backfill, tests, docs. |
| B | Functional correctness | **PASS** locally; 379 backend tests pass. |
| C | Authorization correctness | **PASS**; 100-case deny matrix and 25-case share-management matrix. |
| D | Lifecycle correctness | **PASS**; share, invitation, link, comment, and review lifecycles verified. |
| E | Last-owner and token safety | **PASS**; last-owner `409`, hashed rotated tokens, redacted reads. |
| F | Concurrency | **PASS**; `If-Match` required where specified; `428`/`409` verified. |
| G | Audit integration | **PASS**; one event per write, none for derived owner shares. |
| H | Workspace isolation | **PASS**; foreign workspace returns `404`; explicit filters. |
| I | Preservation | **PASS**; frontend 214/214, schema v8, storage key, IDs, relationships, and user data unchanged. |
| J | Quality gates | **PASS**; Ruff format/lint, mypy, `alembic check`, frontend lint/build pass. |
| K | Not run / not claimed | GitHub Actions, E2E/Playwright/axe/device/viewport, frontend HTTP adapter, share redemption, later work packages. |
| L | Readiness | **NOT READY**; WP-8 through WP-10 and Phase 9 remain. |
