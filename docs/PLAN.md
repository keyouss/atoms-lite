# Implementation Plan — Codex Execution

## Atoms Lite 2.0 workspace upgrade

Work proceeds on `feature/atoms-lite-2.0-workspace`, starting at `70aaac0`. The original acceptance record below is the v1 baseline.

| Phase | Implementation | Verification |
| --- | --- | --- |
| 0. Audit | Inspect current source and both pinned references. Record [reference findings](REFERENCE_IMPLEMENTATION.md), [architecture](ARCHITECTURE.md), and [gaps](FEATURE_GAP_ANALYSIS.md). | Passed Ruff and TypeScript. Existing suite executed 25 cases against a temporary localhost PostgreSQL 19 cluster, with 24 passing and the opt-in live provider case skipped. |
| 1. Workspace | Three-panel workspace, project navigation, active model and version indicator. See `frontend/src/{main,ProjectWorkspace,SourceWorkspace}.tsx`, `frontend/src/workspace.css`, and `api/index.py`. | Local Vite build including TypeScript and Ruff passed. Backend suite ran 26 cases on local PostgreSQL 19, with 25 passing and one opt-in case skipped. In the browser, project creation, history, nested file selection and Sandpack passed. The configured `deepseek-v4-flash` generated a two-file counter and a preview click incremented it from 0 to 1. |
| 2. Files | Monaco 0.58.0 with bundled workers, file tree, dirty states, draft preview, Ctrl/Cmd+S, and append-only save through `api/file_tools.py` and `api/workspace_files.py`. | Ruff and Vite build including TypeScript passed. PostgreSQL suite ran 29 cases, with 28 passing and one opt-in case skipped. Browser created and edited TSX, rendered it before saving, saved with Ctrl+S, created/renamed and reloaded a nested JSON file, then deleted it. History showed three separate snapshots. Tests covered paths, origins, ownership, stale versions, and historical file integrity. |
| 3. Agent | `api/workspace_agent.py` uses the existing provider for a structured plan and bounded file operations. The workspace displays persisted plan and tool activity. | Ruff and Vite build including TypeScript passed. PostgreSQL suite ran 30 cases, with 29 passing and one opt-in case skipped. Separately, the configured `deepseek-v4-flash` generated a two-file project and modified only `/components/Counter.tsx`. Tool reads and writes appeared in the browser, clicking increment returned 2, and refresh retained the plan and activity. |
| 4. Preview | Candidate files are persisted independently until the browser reports Sandpack compilation. The preview renders compile status, diagnostics and scoped logs. See `api/preview_candidates.py` and `frontend/src/preview.tsx`. | Ruff and the Vite build including TypeScript passed. PostgreSQL suite ran 31 cases, with 30 passing and one opt-in case skipped. A real Agent candidate became current after browser compilation. A preview click emitted one console log. A malformed TSX draft and throwing React component produced distinct browser diagnostics. Discarding the drafts restored the same compiled version. |
| 5. Repair | Browser diagnostics open bounded Agent repair runs. Automatic retries stop after three attempts and advance the current snapshot only after Sandpack compilation. The editor waits for a compiled draft before save. | Ruff and the Vite build including TypeScript passed. PostgreSQL suite ran 33 cases, with 32 passing and one opt-in case skipped. In the browser, a deliberately malformed draft was blocked from save, repaired by `deepseek-v4-flash`, compiled and saved. An isolated missing-import fixture exercised automatic repair with real Sandpack and the provider. The app still incremented by two. Integration coverage confirmed the three-attempt limit and retention of the previous version. |
| 6. Delivery | Monaco Diff, desktop resizing, version-scoped ZIP and inventory acceptance. See `api/project_export.py`, `frontend/src/{VersionHistory,VersionChanges,MonacoDiff,PaneResizeHandle}.tsx`, and the updated README and acceptance checklist. | **Local acceptance passed.** Ruff, Vite and TypeScript passed. The isolated PostgreSQL suite ran 34 cases, with 33 passing and the separate legacy live case skipped. The public Vercel gate remains open. |

### Workspace 2.0 delivery evidence

- The configured `deepseek-v4-flash` created a four-file app after an initial invalid structured response. Workspace JSON requests to the official DeepSeek host now use its non-thinking mode to reserve the completion budget for the structured answer. Other hosts keep their existing request format.
- In Sandpack, added two products, observed a low-stock warning and chart totals, changed one quantity, deleted the other product, and reloaded the retained record. A real follow-up model call added `/xlsx.ts` and changed `/App.tsx`. The exported workbook from the real button was captured in a local browser harness running the same extracted source. ZIP CRCs and openpyxl validated the `Inventory` sheet, four headers, and the data row with numeric quantity and reorder level. Openpyxl used its default style because the generated workbook omitted one.
- Diff showed `/App.tsx` modified and `/xlsx.ts` added. Restoring version 1 created version 3 and kept the first two snapshots. The restored app retained its browser-local inventory and reverted its export control. The version 2 ZIP contained the expected source and fixed Vite bootstrap, and built after extraction with the existing toolchain.
- At a 1280 px viewport, the source/preview divider changed the grid using the arrow keys. The 390 px viewport used one column with no horizontal document overflow.
- No registered GitHub deployment record was found for `keyouss/atoms-lite`. Vercel account access, same-origin and Neon production queries, and timing of the deployed SSE frames are still pending.

- Delivery target: 6–8 focused hours.
- Deployment: Vercel + Neon PostgreSQL.
- Local execution order (owner decision, 2026-11-30): implement and verify Phases 1–6 locally, then return to the Phase 0 deployment gate and public delivery.

## 0. Preflight (human actions)

For Phase 0 deployment, the owner must:
- Create or select a GitHub repository.
- Create a Vercel account/project and connect the repository.
- Provision Neon PostgreSQL through Vercel Marketplace or use an existing Neon project, and configure its pooled `DATABASE_URL` server-side in Vercel.

Before Phase 1, configure the production session secret. Before Phase 2, configure the server-side LLM API key, model and provider URL. Keep credentials in server environments.

Codex may prepare configuration and deployment instructions, but must not invent credentials or claim deployment succeeded without a real deployment result.

## Phase 0 — Repository inspection and deployment spike

Status on 2026-11-30 — local checks passed and the public source repository is linked below. The deployed Vercel acceptance gate remains open.

- Read `AGENTS.md`, `CODEX_TASK.md`, the five files under `docs/`, `README.md` and `.env.example`. The starting directory contained only those files, with no Git metadata, application source, test suite or deployment configuration.
- Added `frontend/` with a React connection-check page and npm lockfile, `api/` with typed FastAPI probes, `tests/test_health.py`, `pyproject.toml`, `vercel.json`, Git and Vercel ignore files, and a pooled DSN example. `docs/SPEC.md` records the candidate Vercel layout and the Neon-backed pooling strategy.
- `npm --prefix frontend ci` and `npm --prefix frontend run build` passed. The build includes `tsc --noEmit`. The configured npm proxy was unreachable and the offline cache was incomplete. The locked install passed with npm configured to reach the official registry directly for that invocation.
- `python -B -m unittest discover -s tests -v` passed all four tests, and `ruff check --no-cache api tests` passed with the existing LR environment. Local Uvicorn served `/` and its bundled JavaScript. In a browser, **Check connections** reached the same-origin APIs and displayed FastAPI as `Connected` and the PostgreSQL configuration message. The server recorded HTTP 200 for `/api/health` and HTTP 503 for `/api/health/db` with `database_not_configured`.
- A real local HTTP client observed two ordered SSE events 1.203 seconds apart. The deployed transport remains undecided. Use SSE if frames arrive separately on Vercel. Implement polling over persisted run status if the deployment buffers or repeatedly interrupts the stream.
- After the owner configured Neon, the pooled endpoint returned `SELECT 1` and the application schema migration succeeded. This evidence is from the local process.

Pending exit criteria:

- [ ] Verify a Vercel URL serves the compiled frontend and same-origin API.
- [ ] Observe `/api/health` returning HTTP 200 on Vercel.
- [ ] Observe `/api/health/db` returning HTTP 200 after a query against Neon from the deployed function.
- [ ] Time the deployed SSE probe and record the transport decision in this plan and `docs/SPEC.md`.

The public source repository is [keyouss/atoms-lite](https://github.com/keyouss/atoms-lite). The remaining Phase 0 dependency is a Vercel project connected to Neon with a server-side pooled `DATABASE_URL`. See `README.md` and the Phase 0 gate in `docs/ACCEPTANCE.md` for verification steps.

## Phase 1 — Workspace shell and anonymous session

Local acceptance passed. The browser obtained an anonymous session, created a project, and reopened it after refresh. Neon integration tests verified project rename and two independent cookies, including denial of listing, opening, renaming, or generating for another session's project. The migration, session, and project implementations are in `api/` and the workspace is in `frontend/src/`.

Tasks:
- Build responsive workspace shell.
- Add anonymous session bootstrap.
- Add project create/list/open.
- Add server-side ownership checks.
- Persist projects in Neon.

Exit criteria:
- A visitor can create a project without a registration form.
- Refresh restores the project.
- A separate browser session cannot access the first session's project.

## Phase 2 — Conversation and real generation

Local acceptance passed. The real provider returned a validated file map through `POST /generate` over SSE. The integration test checked event order and the persisted run, conversation, and file snapshot. The browser showed the model stages and opened the resulting preview. Parser tests, frontend build, and SSE decoder checks passed.

Tasks:
- Add prompt composer and message history.
- Add provider adapter using server-only environment variables.
- Define Pydantic schema for generated file map.
- Implement create-mode generation.
- Persist user/assistant messages and generation run state.
- Show truthful generation stages.

Exit criteria:
- A real model call returns a validated React file map.
- A provider error or malformed output is visible and does not destroy prior state.

## Phase 3 — Sandpack preview

Local acceptance passed. The Neon-backed browser workspace loaded the first generated counter in Sandpack. Clicking Increment changed the count from 0 to 1. In the second version, Increment and Reset changed the count to 1 and back to 0. Earlier isolated Chromium checks also displayed generated source, surfaced an intentional runtime error, and verified storage persistence after reload and isolation across projects. Deployed browser checks remain open.

Tasks:
- Integrate supported Sandpack React template.
- Load known-good starter files.
- Pass validated generated files to preview.
- Show preview runtime/build errors.
- Confirm a generated app can be used, not merely displayed.

Exit criteria:
- Reviewer can create and interact with a generated app.
- At least one generated app demonstrates form/input/state interaction.

## Phase 4 — Follow-up modification

Local acceptance passed. A real follow-up used the persisted files and recent conversation to add Reset while preserving Increment. Both the API test and browser observed a new version, and the browser reopened the modified version after refresh. A separate PostgreSQL regression forced a provider validation failure and confirmed the current pointer and prior files stayed intact.

Tasks:
- Load current project files server-side.
- Include relevant conversation context and current file map in model request.
- Generate a complete updated file map.
- Validate and persist as a new immutable version.
- Preserve last known-good version on failure.

Exit criteria:
- A follow-up prompt modifies the existing application coherently.
- Previous version remains accessible.

## Phase 5 — Version history and restore

Local acceptance passed. The browser restored version 1 as version 3, kept versions 1 and 2 in history, and displayed version 1's Increment-only preview. Neon tests verified unchanged source snapshots, the restore source pointer, cross-session and cross-project denial, and rejection of restore during active generation.

Tasks:
- List project versions.
- Show version number, timestamp, and summary.
- Restore selected snapshot by creating a new version from it.
- Update current preview after restore.

Exit criteria:
- Reviewer can restore a previous version.
- Historical snapshots remain unchanged.

## Phase 6 — Hardening and delivery

Local API hardening adds same-origin mutation checks, HTTP-only cookies, 32 KiB write limits, a session quota, concurrent-run guards, and persisted error/status timestamps. The focused oversize tests exercise both ordinary and streamed requests. SSE disconnect regression tests cover ASGI 2.3 and 2.4 and verify worker completion after the client leaves. Ruff and TypeScript passed.

The production build showed the restored, Neon-backed project and Sandpack frame at viewport settings of 1280 and 390 pixels with no horizontal overflow. A clean `npm ci` and Vite build passed with warnings about the lazy Sandpack bundle size and the library's `use client` directive. A previous Chrome profile returned a connection-closed error for the hosted iframe. The in-app browser completed the integrated workflow in this run.

Both the pooled and direct Neon endpoints answered `SELECT 1`. Fresh TLS connections intermittently timed out on this host, including on an initial full suite run. The local process now reuses one connection. A concurrent initialization check confirmed a single engine, and Vercel selects `NullPool` with Neon-managed pooling. The final run used a TLS-verified connection against an isolated schema and passed all 25 `unittest` cases in 283.185 seconds, including the opt-in real provider flow. The browser test and full suite cleaned their temporary schemas. Phase 1–6 local acceptance is complete. The public GitHub repository is linked above. Vercel Phase 0 verification remains pending.

Tasks:
- Add request limits, per-session generation limits, duplicate-submit guard.
- Verify cookie/session security and project isolation.
- Test reload persistence and deployed streaming/polling.
- Add empty, loading, failed, and success states.
- Test at laptop viewport and narrow viewport.
- Run lint, typecheck, backend tests, and available end-to-end tests.
- Update README with actual setup/deployment steps and known limitations.
- Confirm public GitHub URL and deployed demo URL.

Exit criteria:
- Acceptance checklist passes.
- README claims only what was actually tested.
- No secrets are committed.

## Time allocation

| Workstream | Budget |
|---|---:|
| Phase 0 deployment spike | 1.0 h |
| Phase 1 workspace/session | 1.0 h |
| Phase 2 generation | 1.5 h |
| Phase 3 preview | 1.0 h |
| Phase 4 modification | 1.0 h |
| Phase 5 version history | 0.75 h |
| Phase 6 hardening/delivery | 1.75 h |
| Total | 8.0 h |

If time runs short, preserve the deployed vertical slice and cut in this order:
1. Advanced code editor.
2. Rich diff visualization.
3. Polished multi-agent activity UI.
4. Advanced visual styling.
5. Version restore only if the core generation and refresh persistence are not yet stable.

Do not cut real generation, interactive preview, basic persistence, or a working public URL.

## Codex progress protocol

After each phase:
- Update this file's status/checklist.
- Record files changed.
- Record commands and tests run.
- Record deployed URL only if verified.
- List unresolved risks.
- Do not mark a phase complete based only on code generation; run the exit criteria.
