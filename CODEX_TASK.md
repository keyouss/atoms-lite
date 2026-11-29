# Codex Execution Prompt

You are the implementation engineer for this repository. Build the Atoms Lite demo according to `AGENTS.md` and `docs/`.

## First action — inspect, do not immediately code

1. Inspect the current repository tree, git status, package manifests, existing app, tests, and deployment files.
2. Read `AGENTS.md` and all documents in `docs/`.
3. Summarize the existing state and identify conflicts between the repository and the planned architecture.
4. Do not overwrite or delete existing code before understanding it.

## First milestone — prove the deployment architecture

Before implementing the complete product, build the smallest end-to-end deployment spike:

- Vite/React page loads on Vercel.
- FastAPI `/api/health` works on the same deployment.
- FastAPI can connect to Neon PostgreSQL using `DATABASE_URL`.
- A small test endpoint can return a streamed response; test it from the deployed URL.
- If SSE is not reliable on the deployed Vercel Python runtime, implement a persisted run-status endpoint and frontend polling instead.
- Record the actual project layout, Vercel configuration, Neon connection strategy, and streaming decision in `docs/PLAN.md` and `docs/SPEC.md`.

Do not assume a Vercel configuration works without deploying and testing it.

## Then implement in order

1. Anonymous visitor session and project CRUD with PostgreSQL persistence.
2. Chat UI and a real server-side LLM provider adapter.
3. Strict structured output schema for React file maps.
4. Sandpack interactive preview using a supported React template.
5. Follow-up modification using current project files as context.
6. Immutable version snapshots and restore.
7. Error handling, limits, tests, responsive polish, README, and final deployment.

## Implementation rules

- Follow the requirements and constraints in `AGENTS.md`.
- Use one bounded orchestration workflow; do not add multi-agent complexity.
- Never hard-code a fake successful generation path.
- Do not expose LLM or database secrets in frontend code.
- Do not execute generated server-side code, shell commands, or arbitrary package scripts.
- Preserve last-known-good files if generation or validation fails.
- A restore must create a new version snapshot, preserving historical versions.
- Enforce ownership checks on all project resources.
- Keep the app functional before spending time on decorative UI.

## Credential handling

If Vercel, Neon, GitHub, or LLM credentials are not configured, continue local implementation and provide exact owner setup steps. Do not fabricate credentials or claim a live deployment.

## Required progress reports

After each phase, update `docs/PLAN.md` and report:
- Completed work.
- Changed files.
- Test commands and results.
- Deployment verification status.
- Blockers and next steps.

At the end, run the full acceptance checklist and update `README.md` with verified facts only.
