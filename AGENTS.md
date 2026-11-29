# AGENTS.md — Codex Project Instructions

## Mission

Build **Atoms Lite**, a small, real, publicly accessible AI application builder for a time-boxed engineering take-home challenge.

The required user journey is:

`Prompt -> Plan/Generate -> Validate -> Interactive Preview -> Modify -> Persist -> Restore Version`

## Read first

Before editing code, read these files in order:

1. `docs/RESEARCH.md`
2. `docs/PRD.md`
3. `docs/SPEC.md`
4. `docs/ACCEPTANCE.md`
5. `docs/PLAN.md`

If repository-specific instructions already exist, preserve and reconcile them. Do not overwrite useful existing work without inspection.

## Fixed decisions

- Hosting: Vercel.
- Database: Neon PostgreSQL via Vercel Marketplace integration or an existing Neon project.
- Frontend: React + TypeScript + Vite.
- Backend: FastAPI on Vercel Python runtime.
- Preview: Sandpack with a supported React template.
- LLM: one server-side provider adapter configured through environment variables.
- Persistence: projects, messages, generated file snapshots, generation runs, and versions in PostgreSQL.
- Agent orchestration: one bounded workflow; no multi-agent framework required for v1.
- Anonymous access: no registration UI; use server-verifiable visitor sessions and enforce project ownership.

## Mandatory workflow

1. Inspect the repository and report its current state before changing architecture.
2. Validate the Vercel + FastAPI + Neon deployment path with a minimal vertical slice before building the full product.
3. Implement in the phases in `docs/PLAN.md`.
4. After each phase, run relevant tests and update `docs/PLAN.md`.
5. Keep `docs/ACCEPTANCE.md` aligned with implemented behavior.
6. Update `README.md` with only verified commands and capabilities.
7. Do not claim a deployment, test, or feature succeeded unless it was actually verified.

## Engineering constraints

- Prefer the simplest maintainable implementation that satisfies the PRD.
- Do not introduce microservices, Redis, queues, Kubernetes, or multiple autonomous agents for this demo.
- Do not execute generated backend code, shell commands, or arbitrary npm scripts.
- Restrict generated files to safe, supported paths and file types.
- Validate model output with a schema before rendering it.
- Keep a last-known-good project version; failed generation must not destroy it.
- Use append-only version snapshots; restore creates a new version.
- Enforce anonymous-session ownership for every project resource.
- Keep `LLM_API_KEY`, `DATABASE_URL`, and `SESSION_SECRET` server-side. Never use `VITE_` prefixes for secrets.
- Add sensible request limits, generation timeouts, and per-session usage limits.
- Use a Neon pooled connection strategy appropriate for serverless functions.
- Avoid assumptions about persistent local disk in Vercel Functions.
- Test SSE on the deployed Vercel URL. If unreliable, implement polling over persisted run status.
- Do not overbuild UI polish before the core vertical slice works.

## Quality requirements

- TypeScript types should be explicit at API boundaries.
- Backend request/response models should be validated.
- Errors should be structured and user-readable.
- Add tests for file-path validation, ownership checks, version restore, and generation-output parsing.
- Run lint/typecheck/backend tests before declaring completion.
- Do not commit `.env` files, API keys, database URLs, cookies, or user secrets.

## Communication and progress

At the end of each implementation phase, report:
- What changed.
- Files created/modified.
- Commands/tests run and their actual results.
- Deployment status and verified URL, if any.
- Known issues and next phase.

If a required external credential or account action is missing, stop at that dependency, explain exactly what the owner must configure, and continue with independent work where possible. Never invent credentials.

## Scope control

P0 features in `docs/PRD.md` outrank P1/P2 features. If time is constrained, preserve:
1. A working deployed app.
2. Real model-backed generation.
3. Interactive Sandpack preview.
4. Follow-up modification.
5. PostgreSQL persistence.
6. Honest failure handling.

Defer advanced editor features and visual polish before cutting the core journey.
