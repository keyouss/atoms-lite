# Research Notes: Atoms-like AI App Builder

> Purpose: product and implementation research for this take-home demo.  
> Research date: 2026-11-30. Re-check linked documentation before implementation because hosted-platform limits and product capabilities can change.

## 1. Product understanding: Atoms

The take-home brief describes Atoms as an AI Agent platform that turns natural-language requests into runnable applications and presents the result as a visual web experience.

For this demo, model the user experience as a project-centric application builder:

1. User creates or opens a project.
2. User describes an application in natural language.
3. The agent plans the change and generates or updates project files.
4. The platform validates the generated file structure.
5. The generated app runs in an embedded preview.
6. User tests the app and asks for another change.
7. The platform saves project state and version snapshots.

The goal is not to clone every Atoms feature. The take-home scope is a small, reliable vertical slice of this workflow.

### Product capabilities worth studying

- Project-scoped conversation and context.
- Visible agent activity and tool/task status.
- File tree and generated-code inspection.
- Interactive application preview.
- Iterative edits that preserve existing project context.
- Version history and restore.
- Publish/share workflows.
- Optional backend/database capabilities.

These are research references, not a claim that this demo will implement all of them.

### Official Atoms references

- Atoms product: https://atoms.dev/
- Atoms help center: https://support.mgx.dev/en
- Project chat: https://help.atoms.dev/en/articles/12129550-project-chat
- App viewer: https://help.atoms.dev/en/articles/12129554-app-viewer
- Code and files: https://help.atoms.dev/en/articles/12129559-code-and-files
- Project history: https://help.atoms.dev/en/articles/12129557-project-history
- Database: https://help.atoms.dev/en/articles/12129562-database
- Publish a project: https://help.atoms.dev/en/articles/12129577-publish-your-project

Note: the help-center URLs are references to investigate. Confirm current availability and exact behavior during implementation.

## 2. Reference implementation: bolt.diy

Repository: https://github.com/stackblitz-labs/bolt.diy

bolt.diy is a much broader open-source AI application-building workspace. It is useful for studying:
- Chat-driven application generation.
- Model-provider abstraction.
- File operations and project context.
- Editor/preview layout.
- Runtime and terminal integration.
- Error reporting and iterative changes.

Do not blindly fork or copy its full architecture for this time-boxed exercise. It has a larger surface area than required. Borrow interaction patterns and architectural ideas; implement a smaller product with a clearly bounded runtime.

## 3. Reference component: Sandpack

Documentation: https://sandpack.codesandbox.io/docs  
Repository: https://github.com/codesandbox/sandpack

Sandpack is an embeddable in-browser code editor/runtime/preview toolkit, not a complete AI app-builder product.

Use it for:
- Rendering a generated React application.
- Showing an interactive preview.
- Optionally exposing a read-only code/file view or editor.

Do not treat Sandpack as a secure general-purpose backend sandbox. Keep generated applications inside the supported Sandpack templates and constrain dependencies. Do not execute generated server-side code.

## 4. Deployment decision: Vercel + Neon PostgreSQL

### Vercel

Official references:
- FastAPI on Vercel: https://vercel.com/docs/frameworks/backend/fastapi
- Python runtime: https://vercel.com/docs/functions/runtimes/python
- Function limits: https://vercel.com/docs/functions/limitations
- Function duration: https://vercel.com/docs/functions/configuring-functions/duration
- Streaming functions: https://vercel.com/docs/functions/streaming-functions
- Hobby plan: https://vercel.com/docs/plans/hobby

Current documentation indicates:
- Vercel supports Python Functions and documents FastAPI deployment.
- Python Functions support streaming responses.
- With Fluid Compute, Hobby function duration is currently documented up to 300 seconds; confirm the live plan limits before relying on long-running generation.
- A function timeout can interrupt a long model call. Keep generation bounded, configure max duration where supported, and handle timeouts explicitly.
- Vercel's Python runtime is documented as Beta; treat deployment compatibility as an early technical spike.

### Neon PostgreSQL

Official references:
- Vercel Neon integration: https://vercel.com/integrations/neon
- Neon marketplace listing: https://vercel.com/marketplace/neon
- Vercel Postgres guidance: https://vercel.com/docs/postgres

Vercel Postgres is no longer a separately provisioned Vercel database product; new projects should use a Marketplace Postgres provider such as Neon. Neon provides a managed serverless PostgreSQL database and a Vercel integration.

### Deployment architecture decision

Use one GitHub repository connected to Vercel:
- React + Vite frontend build.
- FastAPI served through Vercel's Python runtime.
- Neon PostgreSQL for persistent platform data.
- Model API calls made only from the server.
- Sandpack runs generated React app code in the browser preview.

Do not use SQLite on Vercel Functions as the persistent database. Function instances are not a durable shared filesystem. Use PostgreSQL.

### Important operational constraints

- Verify that the chosen Vercel project layout correctly builds and routes both the Vite frontend and Python FastAPI function.
- Verify SSE/streaming behavior in a deployed preview, not only locally.
- Keep each generation request bounded to fit the selected Vercel plan's execution duration.
- Do not assume Hobby supports unlimited execution or unlimited model calls.
- Use a connection strategy suitable for serverless PostgreSQL; avoid opening an unbounded number of direct database connections.
- Set the function region close to the Neon database region where practical.
- Keep model keys and database credentials in Vercel environment variables, never in Vite `VITE_*` variables.

## 5. Recommended scope

### Build now
- Anonymous visitor access (no registration form).
- Project creation/list/open.
- Project-scoped conversation.
- Real LLM-backed React app generation.
- Structured file output and validation.
- Interactive Sandpack preview.
- At least one iterative modification using existing project files as context.
- Persistent project, messages, files, and version snapshots in Neon.
- Version history and restore.
- Deployed public URL and public GitHub source.

### Defer
- Multiple autonomous agents.
- Arbitrary shell/terminal access.
- Arbitrary npm installation.
- Server-side execution of generated code.
- Generated backend/API/database provisioning.
- Per-project independent production deployment.
- Visual drag-and-drop editing.
- Full IDE features and collaborative editing.

## 6. Research conclusions

1. Atoms is the product-experience reference.
2. bolt.diy is the broader architecture/workflow reference.
3. Sandpack is the selected preview/runtime component.
4. Vercel + Neon is the selected hosting and persistence route.
5. The differentiator should be a trustworthy end-to-end loop, not superficial multi-agent theatrics:
   `Prompt -> Plan -> Generate -> Validate -> Preview -> Modify -> Version`.
