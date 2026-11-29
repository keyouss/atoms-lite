# PRD — Atoms Lite: AI Application Builder

- Status: Draft for implementation
- Product type: AI Native full-stack demo
- Target delivery: 6–8 focused engineering hours
- Primary deployment: Vercel + Neon PostgreSQL

## 1. Product summary

Atoms Lite is a browser-based AI application builder. A user describes a small React application in natural language; the system generates a runnable application, previews it interactively, accepts follow-up changes, and preserves project history.

The product demonstrates an end-to-end AI-native building workflow rather than a static mockup or a one-shot code-generation form.

## 2. Goals

### Must achieve

- A reviewer can open a public URL and use the product without creating an account.
- A user can submit a natural-language app request.
- The backend makes a real LLM API call and produces a structured React file set.
- The generated application runs in an embedded interactive preview.
- A user can request at least one follow-up change to the existing project.
- Projects, conversations, generated files, and version snapshots persist in PostgreSQL.
- A user can inspect and restore an earlier project version.
- The source repository is public and contains clear setup instructions.

### Non-goals for this time-boxed version

- Recreating all Atoms features.
- Multi-agent collaboration with independently reasoning agents.
- Arbitrary language/framework support.
- Arbitrary server-side code execution or shell access.
- Automatically provisioning a backend for each generated app.
- Independent public hosting for every generated app.
- Team collaboration, billing, user registration, or enterprise authentication.
- A production-grade general-purpose code sandbox.

## 3. Target user and primary scenario

### Target user

A reviewer evaluating whether the candidate can use AI tools to build a useful, coherent, working product with sound engineering trade-offs.

### Primary scenario

1. Reviewer opens the deployed app.
2. Reviewer enters: "Build a task manager with add, complete, delete, filter, and summary statistics."
3. The app shows actual generation progress.
4. The generated task manager appears in the preview.
5. Reviewer adds and completes tasks.
6. Reviewer asks: "Add priority levels and a dark mode."
7. The agent updates the existing application rather than replacing it with an unrelated scaffold.
8. Reviewer refreshes the builder and sees the project, conversation, files, and history.
9. Reviewer restores the previous version.

## 4. Information architecture

### Main workspace

- Header: product name, project title, project selector/history access.
- Left panel: project conversation and prompt input.
- Center/right panel: generated application preview.
- Optional file panel/tab: generated file tree and selected file content.
- Activity area: concise generation stages and errors.

The layout must remain usable on a laptop viewport. On narrow screens, panels may stack or become tabs.

## 5. Functional requirements

Priority definitions:
- P0: required for the demo's core success.
- P1: important differentiator; implement after P0.
- P2: explicitly deferred.

| ID | Priority | Requirement | Acceptance intent |
|---|---|---|---|
| FR-01 | P0 | Anonymous session | A visitor can use the product without a registration flow |
| FR-02 | P0 | Create/open project | Visitor can create and reopen a project |
| FR-03 | P0 | Prompt submission | User can submit an app-generation request |
| FR-04 | P0 | Real model generation | Backend calls configured LLM provider; no hard-coded demo response |
| FR-05 | P0 | Structured files | Model output is parsed and schema-validated before use |
| FR-06 | P0 | Interactive preview | Generated React app runs in Sandpack |
| FR-07 | P0 | Follow-up edit | User can request a change using current files as context |
| FR-08 | P0 | Persistence | Project, messages, current files, and versions survive refresh |
| FR-09 | P0 | Failure preservation | Failed generation does not overwrite the last working version |
| FR-10 | P1 | Version history | User can list and inspect project versions |
| FR-11 | P1 | Restore version | User can restore a previous snapshot as the current project state |
| FR-12 | P1 | File inspection | User can inspect generated file paths and contents |
| FR-13 | P1 | Activity status | User sees meaningful generation/validation stages |
| FR-14 | P1 | Basic responsive UI | Workspace remains usable on common laptop and mobile widths |
| FR-15 | P2 | Multi-agent collaboration | Deferred |
| FR-16 | P2 | Visual element editor | Deferred |
| FR-17 | P2 | Arbitrary package installation | Deferred |
| FR-18 | P2 | Generated app independent deployment | Deferred |

## 6. UX and behavior requirements

- Clearly distinguish user messages, assistant explanations, and system activity events.
- Show stages such as `queued`, `planning`, `generating`, `validating`, `ready`, and `failed`.
- Do not claim that an app passed validation unless the file schema and preview/runtime checks actually succeeded.
- During generation, disable duplicate submission or provide a clear cancellation/locking behavior.
- If generation fails, show a concise error and preserve the previous working preview.
- A new project should have a useful example prompt and a clear empty state.
- The user must be able to tell which project is open and which version is previewed.
- Never expose API keys or internal environment variables in the browser.

## 7. Persistence requirements

### Platform persistence

Persist in Neon:
- Anonymous session ownership identifier.
- Projects and project metadata.
- Conversation messages.
- Generated file snapshots.
- Version history and restore metadata.
- Generation task status and safe error summaries.

### Generated app data

The generated app's own business data is separate from platform data. For the demo, instruct the generator to use browser-local persistence (e.g. localStorage) for simple app data where appropriate. Verify that persistence works in the Sandpack preview origin. Do not claim cross-device or server-side persistence for generated app data.

If Sandpack origin/storage behavior is inconsistent in the deployed environment, document the limitation and use a small demo app whose state is persisted through an explicit preview-compatible mechanism. Do not silently claim persistence that has not been tested.

## 8. Safety, privacy, and abuse controls

- Anonymous sessions must not share project data.
- Use a server-issued opaque session cookie or an equivalent server-verifiable session mechanism.
- Validate ownership on every project/message/version endpoint.
- Apply request-size limits, generation rate limits, and per-session usage limits.
- Keep provider credentials on the server.
- Do not execute generated server-side code.
- Restrict generated files and dependency choices to the supported Sandpack React template.
- Treat model output as untrusted data; validate paths, file count, file size, and schema.
- Avoid storing secrets or personal data in prompts and logs.

## 9. Success criteria

The demo is successful when an unauthenticated reviewer can:
1. Open the public site.
2. Generate a working React app using a real model.
3. Interact with the generated app.
4. Request a follow-up change.
5. Refresh and recover the project.
6. Restore a prior version.
7. Find the public source code and understand how to run it.

## 10. Product decisions

- Product name: Atoms Lite (working name; change if needed to avoid implying affiliation).
- Frontend: React + TypeScript + Vite.
- Backend: FastAPI on Vercel Python runtime.
- Database: Neon PostgreSQL.
- Preview: Sandpack React template.
- Agent: one orchestrating workflow with explicit stages; not a multi-agent system.
- Communication: SSE for progress if verified in deployed Vercel environment; otherwise use a robust polling fallback.
- Deployment: Vercel connected to public GitHub repository.
