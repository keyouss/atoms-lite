# Technical Specification — Atoms Lite

- Status: Workspace 2.0 implemented locally. The deployment gate is open.
- Architecture: React/Vite + FastAPI/Vercel Functions + Neon PostgreSQL + Sandpack
- Important: Codex must verify current Vercel Python runtime behavior and deployed streaming before committing to implementation details.

## 1. System context

```mermaid
flowchart LR
  U[Browser / Reviewer] --> FE[React + Vite Workspace]
  FE --> API[FastAPI on Vercel Python Runtime]
  API --> DB[(Neon PostgreSQL)]
  API --> LLM[OpenAI-compatible LLM API]
  FE --> SP[Sandpack Preview Runtime]
  SP --> APP[Generated React App]
```

Generated app code runs in the browser-side Sandpack preview. It is not executed by FastAPI or by a server shell.

## 2. Deployment layout

Phase 0 uses one Vercel project with repository root as its Root Directory:

```text
/
├── AGENTS.md
├── README.md
├── docs/
├── frontend/
│   ├── src/
│   ├── package.json          # React, Vite and TypeScript
│   ├── package-lock.json
│   └── vite.config.ts
├── api/
│   ├── db.py                # PostgreSQL connectivity probe
│   └── index.py             # FastAPI application
├── tests/                   # Phase 0 API contract tests
├── pyproject.toml           # Runtime dependencies and api.index:app entrypoint
├── vercel.json              # FastAPI preset and Vite build command
└── .env.example
```

Vercel is configured to run `npm --prefix frontend ci && npm --prefix frontend run build`. Vite writes `frontend/dist`, and the FastAPI app serves that build through a `StaticFiles` mount registered after the `/api` routes. This follows Vercel's documented FastAPI static-file routing. The browser uses relative `/api` URLs, and the Vite development server proxies them to `127.0.0.1:8000`. Vercel build and CDN routing still require deployment verification. [Vercel FastAPI reference](https://vercel.com/docs/frameworks/backend/fastapi#serving-frontend-and-static-assets)

## 3. Frontend modules

Suggested logical modules (adjust to existing repository conventions):

- `workspace`: shell, header, responsive panel layout.
- `projects`: project list, create/open/rename.
- `chat`: messages, prompt composer, activity timeline.
- `preview`: Sandpack wrapper, preview status, runtime errors.
- `files`: hierarchical file tree, editable Monaco, draft compilation, and versioned save.
- `versions`: version list, file Diff against the current snapshot, restore confirmation, and ZIP export.
- `api`: typed HTTP/SSE client.
- `state`: client state and query/cache handling.

Keep components small and avoid putting the entire product in one page component.

## 4. Backend modules

Suggested logical modules:

- `main`: FastAPI app and router registration.
- `config`: validated environment settings.
- `db`: SQLAlchemy/SQLModel or a small, explicit SQL layer; choose one, not both.
- `models`: persistence models.
- `schemas`: Pydantic request/response schemas.
- `services/projects`: project ownership and lifecycle.
- `services/generation`: prompt context, provider call, structured output validation.
- `services/versions`: immutable snapshots and restore.
- `services/sessions`: anonymous session creation/validation.
- `providers`: one OpenAI-compatible provider adapter.
- `routers`: HTTP endpoints.
- `security`: path validation, request limits, rate limiting helpers.

Do not over-engineer into microservices, queues, or multiple agents for this take-home.

## 5. Agent generation contract

The Workspace 2.0 client sets `workspace: true` and passes `base_version_id`. The server lists actual files and sends the provider the prompt, bounded conversation context, and path list. The first response contains `goal`, `steps`, and up to 12 existing `read_files` paths. After validated reads, the second response contains `summary`, optional `notes`, and `operations` with `tool`, `path`, and fields appropriate to the operation. Create and update carry `content`. Rename carries `new_path`. Delete carries the path only. The server applies each batch to a copy of the working files and validates the resulting snapshot. The published activity records actual reads and applied operations.

Structured workspace requests use the provider's JSON response mode. For `api.deepseek.com`, thinking is disabled on these requests so reasoning does not consume the structured completion budget. [DeepSeek chat completions](https://api-docs.deepseek.com/api/create-chat-completion/)

When files change, the run reaches `awaiting_preview`. The workspace loads the persisted candidate and sends an outcome tied to its ID. A positive browser observation advances the version. A compile or runtime diagnostic can trigger `repairing` with a new candidate ID. The limit is three repair attempts per run. A preview transport error terminates the run without a code repair. Manual repair can submit the current draft and its diagnostic or run against a previously failed candidate tied to the current base. The last saved snapshot remains available throughout.

The sections below describe the legacy `workspace: false` request, retained for existing callers.

### Input

A generation request contains:
- `project_id`
- `user_message`
- `mode`: `create` or `modify`
- current file map for modify mode (loaded server-side, not trusted from client)
- optional selected file/context (future extension)

### Model output

Require structured JSON, conceptually:

```json
{
  "summary": "Created a task manager with filters and statistics.",
  "files": {
    "/App.tsx": "export default function App() { ... }",
    "/styles.css": "..."
  },
  "notes": ["Uses localStorage for task persistence."]
}
```

Implementation requirements:
- Prefer provider-supported structured output / JSON schema when available.
- Validate response with Pydantic.
- Reject malformed JSON and invalid file maps.
- Enforce allowlisted file extensions and safe relative paths.
- Enforce maximum file count and per-file/total size.
- Do not accept package scripts, server code, shell commands, or arbitrary dependency manifests from the model in v1.
- Keep the generated template bounded to supported React + TypeScript/CSS/JSON assets.
- For modifications, send current files and relevant conversation context; require the model to return the complete new file map for the bounded project.
- Keep prompts versioned in source control.

### Generation stages

1. `queued`
2. `planning`
3. `generating`
4. `validating`
5. `persisting`
6. `ready` or `failed`

Progress events must correspond to actual backend stages. The model's self-report is not proof of validation.

## 6. Preview contract

- Use Sandpack's supported React/React TypeScript template.
- Provide a known-good starter file set.
- Pass the validated file map to Sandpack.
- Restrict or avoid dynamic dependency installation in v1.
- Capture preview errors where supported and show them to the user.
- Preserve the last known-good file snapshot if a new candidate fails validation.
- Use the scoped Sandpack client messages for compilation status and expose the browser console. Compilation covers the observed preview, with interaction verified separately.
- The preview is not a general-purpose secure sandbox; do not execute arbitrary backend code.

## 7. Persistence model

Use Neon PostgreSQL. Use SQLAlchemy 2.x async or sync mode consistently; select a driver and pooling strategy suitable for Vercel serverless execution. Do not use a long-lived process assumption.

The database layer uses synchronous SQLAlchemy 2.x with psycopg 3. Vercel uses `NullPool` with Neon's pooled TLS `DATABASE_URL`, giving Neon responsibility for connection reuse across functions. Local development reuses one connection per process, and a generation releases it while waiting for the model. The readiness probe runs `SELECT 1`. An unconfigured or unreachable database produces a structured HTTP 503 with a safe message. [Neon connection pooling](https://neon.com/docs/connect/connection-pooling)

Suggested tables:

### `anonymous_sessions`
- `id` UUID primary key
- `token_hash` or equivalent server-verifiable opaque session reference
- `created_at`
- `last_seen_at`
- `expires_at` (optional for demo)

### `projects`
- `id` UUID primary key
- `session_id` foreign key
- `name`
- `created_at`
- `updated_at`
- `current_version_id` nullable

### `messages`
- `id` UUID primary key
- `project_id` foreign key
- `role` (`user`, `assistant`, `system`)
- `content`
- `created_at`
- `metadata` JSONB

### `project_versions`
- `id` UUID primary key
- `project_id` foreign key
- `version_number`
- `files` JSONB
- `summary`
- `created_at`
- `created_from_version_id` nullable

### `generation_runs`
- `id` UUID primary key
- `project_id` foreign key
- `status`, ordered `stage_history`, and last update time
- `error_code` nullable
- `safe_error_message` nullable
- `created_at`
- `finished_at` nullable
- `metadata` JSONB containing the Workspace 2.0 plan, actual tool activity, and safe diagnostic state

### `generation_candidates`

- `run_id` UUID primary key and foreign key
- `id` changes as each candidate replaces the previous candidate for the same run
- `base_version_id` nullable, candidate files, summary, notes, diagnostic, and repair count

Add indexes for session ownership, project updated time, project message order, and unique `(project_id, version_number)`.

A restore operation should create a new version from the selected historical snapshot (append-only history), not mutate/delete historical versions.

## 8. API contract

All project endpoints must verify that the project belongs to the current anonymous session.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/health/db` | Run a PostgreSQL query and report database readiness |
| `GET` | `/api/health/stream` | Send two timed diagnostic SSE events for Phase 0 |
| `GET` | `/api/model` | Read public provider label, model name, and configuration state |
| `GET` | `/api/session` | Create/return anonymous session metadata |
| `GET` | `/api/projects` | List current visitor's projects |
| `POST` | `/api/projects` | Create project |
| `GET` | `/api/projects/{project_id}` | Get project metadata/current files |
| `PATCH` | `/api/projects/{project_id}` | Rename project |
| `POST` | `/api/projects/{project_id}/files` | Apply validated file operations and append an edited snapshot |
| `GET` | `/api/projects/{project_id}/messages` | Get conversation |
| `POST` | `/api/projects/{project_id}/generate` | Start generation; stream progress if supported |
| `GET` | `/api/projects/{project_id}/runs/latest` | Recover the latest persisted run after reload or stream interruption |
| `GET` | `/api/projects/{project_id}/runs/{run_id}/candidate` | Read candidate files for browser preview |
| `POST` | `/api/projects/{project_id}/runs/{run_id}/preview` | Report a candidate outcome and accept, repair, or retain the baseline |
| `POST` | `/api/projects/{project_id}/repair` | Start a manually requested preview repair |
| `GET` | `/api/projects/{project_id}/versions` | List versions |
| `GET` | `/api/projects/{project_id}/versions/{version_id}` | Read an immutable version's files and metadata |
| `POST` | `/api/projects/{project_id}/versions/{version_id}/restore` | Restore snapshot as a new version |
| `GET` | `/api/projects/{project_id}/versions/{version_id}/export` | Download a runnable React/Vite ZIP for a saved snapshot |

Use typed Pydantic request/response schemas. Return consistent error envelopes with a stable error code and safe user-facing message.

## 9. Streaming

Phase 0 implements an SSE probe with an immediate `started` event followed by a `finished` event after 1.2 seconds. The progress transport decision is pending until both frames are observed arriving separately on Vercel. If the deployed runtime delivers the frames together or repeatedly interrupts the stream, use polling over persisted `generation_runs` state. The diagnostic events report stream behavior only.

The local workspace requests SSE for generation and can look up the persisted run after an interrupted stream or a reload. The same POST also supports a terminal JSON response for clients that poll separately while the request is running. The deployment transport decision remains pending.

Preferred: Server-Sent Events from FastAPI `StreamingResponse`, with events such as:

```text
event: stage
data: {"stage":"generating","message":"Generating application files"}

event: complete
data: {"run_id":"...","version_id":"...","summary":"..."}
```

Rules:
- Send an initial event promptly.
- Set appropriate `Content-Type: text/event-stream`, cache-control, and connection headers.
- Do not assume local SSE success proves Vercel production compatibility.
- Verify streaming from the deployed Vercel URL.
- If the deployed Python function buffers or disrupts streaming, switch to a persisted run-status endpoint and client polling. Do not block delivery on SSE.
- Respect Vercel execution duration; set a safe `maxDuration` only using currently supported configuration.
- Handle client disconnects and provider timeouts.
- Do not run unbounded generation loops.

## 10. Anonymous session and security

- Issue a cryptographically random session token in an HttpOnly, Secure (production), SameSite cookie; store only a hash or otherwise protect the server-side reference.
- For local development, Secure may be disabled only in local mode.
- Use a server-side session lookup and project ownership check for every read/write.
- Apply same-origin/CSRF protections appropriate to cookie-authenticated mutations.
- Apply per-session rate and request-size limits.
- The local implementation caps write bodies at 32 KiB and prompts at 6,000 characters. It locks project writes to admit one generation at a time and applies an hourly generation quota across projects belonging to the same session.
- Avoid logging raw prompts if they may contain secrets.
- Keep `LLM_API_KEY` and `DATABASE_URL` server-only.
- Never prefix secrets with `VITE_`.
- Do not expose database connection strings to Sandpack or generated apps.

## 11. Environment variables

Required server-side:
- `DATABASE_URL`
- `LLM_API_KEY`
- `LLM_BASE_URL` (if using an OpenAI-compatible endpoint)
- `LLM_MODEL`
- `SESSION_SECRET`
- `APP_ENV`

Optional:
- `LLM_TIMEOUT_SECONDS`
- `MAX_GENERATION_TOKENS`
- `MAX_PROMPTS_PER_SESSION_PER_HOUR`
- `ALLOWED_ORIGINS` (only if separate origins are introduced)

Frontend:
- No secret environment variables. Use relative `/api` routes for same-origin deployment.

## 12. Error handling and consistency

- Validate user input before model call.
- Distinguish provider timeout, provider error, malformed output, validation failure, persistence failure, and preview runtime error.
- A candidate file set is not current until validation and persistence succeed.
- Persist generation run state and user message before starting the model call where feasible.
- On failure, preserve current version and record a safe error summary.
- Ensure duplicate submissions are guarded with a per-project generation lock or idempotency key.
- Restore creates a new version; it does not erase history.
- Never claim the generated application has passed functional QA based solely on compilation.

## 13. Observability

For the demo, record:
- run ID, project ID, stage transitions, timestamps, model name, token usage if provider returns it, validation result, version ID.
- Do not log API keys, cookies, or full database URLs.
- Provide a concise activity timeline in the UI.

## 14. Technical risks and fallback

| Risk | Mitigation / fallback |
|---|---|
| Vercel Python runtime/layout incompatibility | Validate a minimal FastAPI endpoint in Phase 0 before building features |
| SSE buffering or disconnect | Implement polling fallback over persisted generation status |
| Model returns invalid file JSON | Schema validation and one bounded repair/retry; preserve previous version |
| Slow model call exceeds Hobby duration | Keep prompt/output bounded; timeout clearly; do not implement long agent loops |
| Serverless DB connection exhaustion | Use Neon pooled connection string / supported pooling strategy |
| Sandpack preview fails | Keep a known-good starter; show preview error; preserve previous working snapshot |
| Browser storage does not persist in Sandpack origin | Explicitly test; document limitation or use an app-specific persistence adapter |

## 15. Definition of technical completion

The deployed application must:
- Serve frontend and API under the expected routes.
- Connect to Neon from a Vercel Function.
- Complete a real model-backed generation.
- Stream or poll generation status reliably.
- Render validated files in Sandpack.
- Persist project state and version history across refreshes.
- Keep secrets server-side.
