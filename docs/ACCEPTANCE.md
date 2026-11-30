# Acceptance Test Plan — Atoms Lite

Each test must be executed against the deployed Vercel URL before final submission. Mark results only after observing them.

Local browser and database acceptance results are tracked in `docs/PLAN.md`. The deployed checklist remains open while publication is deferred.

## Phase 0 deployment gate

- [ ] The Vercel project builds and serves the Vite page and its JavaScript at `/`.
- [ ] The page's connection check reaches `/api/health` and `/api/health/db` on the same origin.
- [ ] `/api/health` returns HTTP 200 with `status: ok`.
- [ ] `/api/health/db` runs `SELECT 1` against Neon and returns HTTP 200 with `status: ok`.
- [ ] The deployed SSE probe is timed, and the choice of SSE or persisted-status polling is recorded in `docs/PLAN.md` and `docs/SPEC.md`.

## A. Access and session

- [ ] A first-time visitor can open the public URL without creating an account.
- [ ] A session is established without exposing a session secret to JavaScript.
- [ ] A project can be created.
- [ ] Refreshing restores the project.
- [ ] A separate browser profile cannot read or modify the first profile's project.
- [ ] Project IDs cannot be used to bypass ownership checks.

## B. Real generation

Prompt:

> Build a task manager with a title, task input, add button, complete checkbox, delete action, filters for all/active/completed, and summary counts. Keep the design clean and responsive.

- [ ] The backend makes a real LLM request.
- [ ] UI shows truthful stages while generation runs.
- [ ] A valid structured file map is returned.
- [ ] Generated files are persisted.
- [ ] The preview renders the generated app.
- [ ] Add, complete, delete, and filter actions work.
- [ ] No hard-coded canned response is used as the actual generation result.

## C. Generated app data persistence

- [ ] Add at least two tasks in the generated app.
- [ ] Refresh or remount the preview.
- [ ] Confirm tasks remain if the selected app template claims local persistence.
- [ ] If Sandpack storage behavior does not persist in the deployed origin, record the limitation and do not claim it works.

## D. Follow-up modification

Prompt:

> Add priority levels (low, medium, high), allow filtering by priority, and add a dark mode toggle. Preserve the existing task manager behavior.

- [ ] The backend loads the existing project files.
- [ ] The model receives current files as modification context.
- [ ] The update is based on the existing app, not an unrelated replacement.
- [ ] The new preview works.
- [ ] Previous version remains in history.

## E. Version history and restore

- [ ] Version list is visible.
- [ ] Each version has a timestamp and summary.
- [ ] Restore creates a new current version from the selected historical snapshot.
- [ ] Earlier snapshots remain unchanged.
- [ ] Preview updates to the restored files.

## F. Failure handling

- [ ] Missing LLM key produces a clear configuration error, not a blank page.
- [ ] Provider timeout is handled and surfaced.
- [ ] Invalid model JSON is rejected.
- [ ] Failed generation does not overwrite last known-good files.
- [ ] Duplicate submissions are guarded.
- [ ] A Sandpack runtime error is visible to the user.

## G. Deployment and security

- [ ] `/api/health` works on the deployed domain.
- [ ] Frontend and API work under the intended same-origin routes.
- [ ] Neon persistence survives a new deployment.
- [ ] LLM and database secrets are not present in frontend bundles or Git history.
- [ ] Request size and per-session generation limits exist.
- [ ] No arbitrary generated server code or shell command is executed.
- [ ] Public GitHub repository contains no secrets.
- [ ] README setup steps work on a clean checkout.

## H. Final reviewer journey

- [ ] Open public URL in a fresh browser session.
- [ ] Generate a useful app.
- [ ] Interact with it.
- [ ] Ask for a follow-up change.
- [ ] Refresh and reopen the project.
- [ ] Restore an earlier version.
- [ ] Find source code and implementation notes from README.

## I. Workspace 2.0 reviewer journey

- [ ] Create an anonymous project and generate a React app with a visible development plan and actual tool calls.
- [ ] Open a nested source file in Monaco, edit it, observe the fresh preview, save, and reload.
- [ ] Observe the Sandpack console and distinguish compilation failure from a runtime exception.
- [ ] Trigger repair and verify that only the compiled candidate is saved. Confirm that exhausting the repair limit leaves the prior snapshot intact.
- [ ] Implement a second feature, inspect file additions/edits in Diff, then restore the prior snapshot as a new version.
- [ ] Download the current ZIP and run its Vite build from the extracted source.
- [ ] Generate a multi-file inventory app. Add, edit, and delete products, check low-stock alerts and the chart, then request and verify Excel export.
