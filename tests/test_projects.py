import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from io import BytesIO
from threading import Event
from typing import Literal
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Connection

from api.generated_files import GeneratedApp, GenerationError
from api.index import app

TEST_ORIGIN = "http://testserver"
SESSION_COOKIE = "atoms_session"
LIVE_MODEL_TEST = os.getenv("ATOMS_RUN_LIVE_MODEL_TEST") == "1"
INITIAL_FILES = {"/App.tsx": "export default function App() { return <h1>Tasks</h1>; }"}
MODIFIED_FILES = {
    "/App.tsx": "export default function App() { return <h1>Priority tasks</h1>; }",
    "/styles.css": "h1 { color: black; }",
}


class ProjectIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        test_url = os.environ.get("ATOMS_TEST_DATABASE_URL")
        if not test_url:
            if LIVE_MODEL_TEST:
                raise RuntimeError("The live model test requires ATOMS_TEST_DATABASE_URL.")
            raise unittest.SkipTest(
                "Set ATOMS_TEST_DATABASE_URL to a PostgreSQL test database."
            )

        from api.db import database_engine, migrate

        schema = f"atoms_test_{uuid4().hex}"
        cls.enterClassContext(
            patch.dict(
                os.environ,
                {
                    "APP_ENV": "development",
                    "DATABASE_URL": test_url,
                    "MAX_PROMPTS_PER_SESSION_PER_HOUR": "10",
                    "SESSION_SECRET": f"project-test-{uuid4().hex}",
                    "VERCEL": "0",
                },
            )
        )
        engine = database_engine(test_url)
        quoted_schema = engine.dialect.identifier_preparer.quote_identifier(schema)
        with engine.begin() as connection:
            connection.exec_driver_sql(f"CREATE SCHEMA {quoted_schema}")

        def set_search_path(connection: Connection) -> None:
            connection.exec_driver_sql(f"SET LOCAL search_path TO {quoted_schema}")

        event.listen(engine, "begin", set_search_path)

        def drop_test_schema() -> None:
            event.remove(engine, "begin", set_search_path)
            try:
                with engine.begin() as connection:
                    connection.exec_driver_sql(f"DROP SCHEMA {quoted_schema} CASCADE")
            finally:
                engine.dispose()

        cls.addClassCleanup(drop_test_schema)
        with engine.connect() as connection:
            if connection.scalar(text("SELECT current_schema()")) != schema:
                raise RuntimeError("PostgreSQL integration tests require an isolated schema.")
        migrate(test_url)

    def new_client(self, base_url: str = TEST_ORIGIN) -> TestClient:
        return self.enterContext(TestClient(app, base_url=base_url))

    def start_session(self, client: TestClient) -> str:
        response = client.get("/api/session")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(SESSION_COOKIE, client.cookies)
        session_id = response.json()["id"]
        self.assertEqual(str(UUID(session_id)), session_id)
        return session_id

    def create_project(self, client: TestClient, name: str = "First project") -> dict:
        response = client.post(
            "/api/projects",
            json={"name": name},
            headers={"Origin": TEST_ORIGIN},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_save_source_snapshot_checks_origin_ownership_and_base_version(self) -> None:
        owner = self.new_client()
        stranger = self.new_client()
        self.start_session(owner)
        self.start_session(stranger)
        project = self.create_project(owner)
        root = f"/api/projects/{project['id']}"
        headers = {"Origin": TEST_ORIGIN}
        initial = {"base_version_id": None, "operations": [
            {"tool": "create_file", "path": "/App.tsx", "content": INITIAL_FILES["/App.tsx"]},
        ]}
        invalid = {"base_version_id": None, "operations": [
            {"tool": "create_file", "path": "/../App.tsx", "content": "invalid"},
        ]}
        self.assertEqual(stranger.post(f"{root}/files", json=initial, headers=headers).status_code, 404)
        self.assertEqual(owner.post(f"{root}/files", json=initial).status_code, 403)
        self.assertEqual(owner.post(f"{root}/files", json=invalid, headers=headers).status_code, 422)
        first = owner.post(f"{root}/files", json=initial, headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["files"], INITIAL_FILES)
        old_id = first.json()["current_version_id"]
        stale = owner.post(f"{root}/files", json=initial, headers=headers)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["error"]["code"], "stale_version")

        edit = {"base_version_id": old_id, "operations": [
            {"tool": "update_file", "path": "/App.tsx", "content": MODIFIED_FILES["/App.tsx"]},
            {"tool": "create_file", "path": "/styles.css", "content": MODIFIED_FILES["/styles.css"]},
        ]}
        second = owner.post(f"{root}/files", json=edit, headers=headers)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["files"], MODIFIED_FILES)
        new_id = second.json()["current_version_id"]
        self.assertNotEqual(new_id, old_id)
        self.assertEqual(owner.get(root).json()["files"], MODIFIED_FILES)
        self.assertEqual(owner.get(f"{root}/versions/{old_id}").json()["files"], INITIAL_FILES)
        self.assertEqual(owner.get(f"{root}/versions/{new_id}").json()["created_from_version_id"], old_id)

    def test_workspace_agent_records_the_plan_reads_and_applied_changes(self) -> None:
        client = self.new_client()
        self.start_session(client)
        project = self.create_project(client)
        path = f"/api/projects/{project['id']}"
        headers = {"Origin": TEST_ORIGIN}
        original = {**INITIAL_FILES, "/untouched.json": "{}"}
        saved = client.post(f"{path}/files", headers=headers, json={
            "base_version_id": None,
            "operations": [{"tool": "create_file", "path": name, "content": value} for name, value in original.items()],
        })
        self.assertEqual(saved.status_code, 200, saved.text)

        def completion(value: dict) -> dict:
            return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}]}

        current_version_id = saved.json()["current_version_id"]
        updated_app = MODIFIED_FILES["/App.tsx"]
        provider = AsyncMock(side_effect=[
            completion({"goal": "Rename the heading", "steps": ["Read the app", "Update the heading"],
                        "read_files": ["/App.tsx"]}),
            completion({"summary": "Updated the heading", "operations": [
                {"tool": "update_file", "path": "/App.tsx", "content": updated_app},
            ]}),
        ])
        with patch.dict(os.environ, {"LLM_BASE_URL": "http://localhost", "LLM_MODEL": "test", "LLM_API_KEY": "test"}):
            with patch("api.provider._completion", provider):
                response = client.post(f"{path}/generate", headers=headers, json={
                    "mode": "modify", "user_message": "Rename the heading", "workspace": True,
                    "base_version_id": current_version_id,
                })
        self.assertEqual(response.status_code, 200, response.text)
        run = response.json()
        self.assertEqual(run["status"], "awaiting_preview", run)
        self.assertEqual(run["plan"]["read_files"], ["/App.tsx"])
        self.assertEqual([entry["tool"] for entry in run["activity"]], ["list_files", "read_file", "update_file"])
        self.assertEqual(client.get(f"{path}/runs/latest").json()["run"], run)
        self.assertEqual(client.get(path).json()["files"], original)
        other = self.new_client()
        self.start_session(other)
        route = f"{path}/runs/{run['id']}"
        self.assertEqual(other.get(f"{route}/candidate").status_code, 404)
        self.assertEqual(client.get(f"{route}/candidate").json()["files"], {**original, "/App.tsx": updated_app})
        report = {"candidate_id": run["candidate_id"], "outcome": "compiled"}
        self.assertEqual(other.post(f"{route}/preview", headers=headers, json=report).status_code, 404)
        self.assertEqual(client.post(f"{route}/preview", headers=headers, json={
            **report, "candidate_id": str(uuid4()),
        }).status_code, 409)
        accepted = client.post(f"{route}/preview", headers=headers, json=report)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["status"], "ready")
        self.assertEqual(client.post(f"{route}/preview", headers=headers, json=report).json(), accepted.json())
        self.assertEqual(client.get(path).json()["files"], {**original, "/App.tsx": updated_app})
        request = json.loads(provider.await_args.args[2]["messages"][-1]["content"])
        self.assertEqual(request["selected_files"], INITIAL_FILES)

    def test_failed_preview_retains_the_last_saved_version(self) -> None:
        client = self.new_client()
        self.start_session(client)
        project = self.create_project(client)
        path = f"/api/projects/{project['id']}"
        headers = {"Origin": TEST_ORIGIN}
        saved = client.post(f"{path}/files", headers=headers, json={
            "base_version_id": None,
            "operations": [{"tool": "create_file", "path": "/App.tsx", "content": INITIAL_FILES["/App.tsx"]}],
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        base = saved.json()["current_version_id"]
        with patch("api.runs.execute_workspace_agent", return_value=GeneratedApp(
            summary="Broken syntax fixture", files={"/App.tsx": "export default ???"},
        )):
            proposed = client.post(f"{path}/generate", headers=headers, json={
                "mode": "modify", "user_message": "Exercise preview validation", "workspace": True, "base_version_id": base,
            })
        self.assertEqual(proposed.status_code, 200, proposed.text)
        run = proposed.json()
        self.assertEqual(run["status"], "awaiting_preview")
        diagnostic = {"kind": "unavailable", "message": "Preview did not respond", "path": None}
        rejected = client.post(f"{path}/runs/{run['id']}/preview", headers=headers, json={
            "candidate_id": run["candidate_id"], "outcome": "error", "diagnostic": diagnostic,
        })
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["status"], "failed")
        self.assertEqual(rejected.json()["preview_diagnostic"], diagnostic)
        self.assertEqual(client.get(f"{path}/runs/latest").json()["run"], rejected.json())
        self.assertEqual(client.get(path).json()["current_version_id"], base)
        self.assertEqual(client.get(path).json()["files"], INITIAL_FILES)
        self.assertEqual(len(client.get(f"{path}/versions").json()["versions"]), 1)

    def test_automatic_preview_repair_stops_after_three_attempts(self) -> None:
        client = self.new_client()
        self.start_session(client)
        project = self.create_project(client)
        path = f"/api/projects/{project['id']}"
        headers = {"Origin": TEST_ORIGIN}
        first = GeneratedApp(summary="Starting candidate", files={"/App.tsx": "export default ???"})
        with patch("api.runs.execute_workspace_agent", return_value=first):
            proposed = client.post(f"{path}/generate", headers=headers, json={
                "mode": "create", "user_message": "Exercise bounded repair", "workspace": True,
                "base_version_id": None,
            })
        self.assertEqual(proposed.status_code, 200, proposed.text)
        run = proposed.json()
        self.assertEqual(run["status"], "awaiting_preview")
        route = f"{path}/runs/{run['id']}/preview"
        fixes = [GeneratedApp(summary=f"Attempt {i}", files={"/App.tsx": f"invalid {i}"}) for i in range(1, 4)]
        with patch("api.runs.execute_workspace_repair", side_effect=fixes) as repair:
            for attempt in range(1, 5):
                previous = run["candidate_id"]
                result = client.post(route, headers=headers, json={
                    "candidate_id": previous, "outcome": "error",
                    "diagnostic": {"kind": "compile", "message": "Unexpected token", "path": "/App.tsx"},
                })
                self.assertEqual(result.status_code, 200, result.text)
                run = result.json()
                self.assertEqual(run["repair_count"], min(attempt, 3))
                self.assertNotEqual(run["candidate_id"], previous)
                self.assertIsNone(client.get(path).json()["current_version_id"])
        self.assertEqual(repair.call_count, 3)
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["error"]["code"], "repair_limit")
        self.assertTrue(run["failed_candidate"])
        self.assertEqual(client.get(f"{path}/versions").json()["versions"], [])

    def test_manual_repair_uses_a_draft_and_only_saves_after_preview(self) -> None:
        client = self.new_client()
        self.start_session(client)
        project = self.create_project(client)
        path = f"/api/projects/{project['id']}"
        headers = {"Origin": TEST_ORIGIN}
        existing = client.post(f"{path}/files", headers=headers, json={
            "base_version_id": None,
            "operations": [{"tool": "create_file", "path": "/App.tsx", "content": INITIAL_FILES["/App.tsx"]}],
        }).json()
        base = existing["current_version_id"]
        broken = "export default ???"
        with patch("api.runs.execute_workspace_repair", return_value=GeneratedApp(
            summary="Fixed the draft", files=MODIFIED_FILES,
        )) as repair:
            response = client.post(f"{path}/repair", headers=headers, json={
                "base_version_id": base,
                "operations": [{"tool": "update_file", "path": "/App.tsx", "content": broken}],
                "diagnostic": {"kind": "compile", "message": "Unexpected token", "path": "/App.tsx"},
            })
        self.assertEqual(response.status_code, 200, response.text)
        run = response.json()
        self.assertEqual(repair.call_args.args[1], {"/App.tsx": broken})
        self.assertTrue(run["manual_repair"])
        self.assertEqual(run["repair_count"], 1)
        self.assertEqual(run["status"], "awaiting_preview")
        self.assertEqual(client.get(path).json()["files"], INITIAL_FILES)
        accepted = client.post(f"{path}/runs/{run['id']}/preview", headers=headers, json={
            "candidate_id": run["candidate_id"], "outcome": "compiled",
        })
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertIsNone(accepted.json()["preview_diagnostic"])
        self.assertEqual(client.get(path).json()["files"], MODIFIED_FILES)
        self.assertEqual(client.get(f"{path}/versions/{base}").json()["files"], INITIAL_FILES)

    def test_export_contains_the_requested_snapshot_and_requires_ownership(self) -> None:
        owner = self.new_client()
        stranger = self.new_client()
        self.start_session(owner)
        self.start_session(stranger)
        project = self.create_project(owner, "Inventory Demo")
        path = f"/api/projects/{project['id']}"
        headers = {"Origin": TEST_ORIGIN}
        first = owner.post(f"{path}/files", headers=headers, json={
            "base_version_id": None,
            "operations": [{"tool": "create_file", "path": "/App.tsx", "content": INITIAL_FILES["/App.tsx"]}],
        })
        self.assertEqual(first.status_code, 200, first.text)
        version_id = first.json()["current_version_id"]
        second = owner.post(f"{path}/files", headers=headers, json={
            "base_version_id": version_id,
            "operations": [{"tool": "update_file", "path": "/App.tsx", "content": MODIFIED_FILES["/App.tsx"]}],
        })
        self.assertEqual(second.status_code, 200, second.text)
        endpoint = f"{path}/versions/{version_id}/export"
        self.assertEqual(stranger.get(endpoint).status_code, 404)
        self.assertEqual(owner.get(f"{path}/versions/{uuid4()}/export").status_code, 404)
        exported = owner.get(endpoint)
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(exported.headers["content-type"], "application/zip")
        self.assertIn('filename="inventory-demo-v1.zip"', exported.headers["content-disposition"])
        with ZipFile(BytesIO(exported.content)) as archive:
            self.assertIn("index.html", archive.namelist())
            self.assertEqual(archive.read("App.tsx").decode(), INITIAL_FILES["/App.tsx"])
            self.assertEqual(json.loads(archive.read("package.json"))["scripts"]["build"], "vite build")

    def test_owner_can_reopen_and_rename_the_same_project_with_the_session_cookie(
        self,
    ) -> None:
        original = self.new_client()
        session_id = self.start_session(original)
        created = self.create_project(original)
        self.assertEqual(created["name"], "First project")
        self.assertEqual(created["files"], {})
        self.assertIsNone(created["current_version_id"])

        reopened = self.new_client()
        reopened.cookies.update(original.cookies)
        self.assertEqual(self.start_session(reopened), session_id)

        project_id = created["id"]
        path = f"/api/projects/{project_id}"
        response = reopened.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), created)

        response = reopened.patch(
            path,
            json={"name": "Renamed project"},
            headers={"Origin": TEST_ORIGIN},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], project_id)
        self.assertEqual(response.json()["name"], "Renamed project")
        response = original.get("/api/projects")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.json()["projects"]], [project_id]
        )
        self.assertEqual(original.get(path).json()["name"], "Renamed project")

    def test_a_second_session_cannot_list_read_or_rename_the_project(self) -> None:
        owner = self.new_client()
        other = self.new_client()
        self.assertNotEqual(self.start_session(owner), self.start_session(other))
        created = self.create_project(owner)
        path = f"/api/projects/{created['id']}"

        response = other.get("/api/projects")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["projects"], [])
        self.assertEqual(other.get(path).status_code, 404)
        response = other.patch(
            path, json={"name": "Another name"}, headers={"Origin": TEST_ORIGIN}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(owner.get(path).json()["name"], "First project")

    def test_missing_and_forged_cookies_cannot_open_project_list(self) -> None:
        visitor = self.new_client()
        self.assertEqual(visitor.get("/api/projects").status_code, 401)
        visitor.cookies.set(SESSION_COOKIE, "a" * 43)
        self.assertEqual(visitor.get("/api/projects").status_code, 401)

    def test_cookie_has_javascript_and_cross_site_protections(self) -> None:
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            client = self.new_client("https://testserver")
            response = client.get("/api/session")

        self.assertEqual(response.status_code, 200, response.text)
        cookie = SimpleCookie(response.headers["set-cookie"])[SESSION_COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertTrue(cookie["secure"])
        self.assertEqual(cookie["samesite"].lower(), "lax")
        self.assertEqual(cookie["path"], "/")
        self.assertNotIn(cookie.value, response.text)
        self.assertNotIn(os.environ["SESSION_SECRET"], response.text)

    def test_mutations_require_the_workspace_origin(self) -> None:
        client = self.new_client()
        self.start_session(client)
        created = self.create_project(client)
        path = f"/api/projects/{created['id']}"

        response = client.post("/api/projects", json={"name": "Missing Origin"})
        self.assertEqual(response.status_code, 403)
        response = client.patch(
            path,
            json={"name": "External Origin"},
            headers={"Origin": "https://elsewhere.invalid"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(client.get(path).json()["name"], "First project")

    def submit_generation(
        self,
        client: TestClient,
        path: str,
        user_message: str,
        mode: Literal["create", "modify"] = "create",
    ) -> httpx.Response:
        return client.post(
            f"{path}/generate",
            json={"user_message": user_message, "mode": mode},
            headers={"Origin": TEST_ORIGIN},
        )

    def test_generation_persists_a_file_snapshot_messages_and_run(self) -> None:
        owner = self.new_client()
        self.start_session(owner)
        project = self.create_project(owner)
        path = f"/api/projects/{project['id']}"
        app_output = GeneratedApp(summary="Created a task list.", files=INITIAL_FILES)

        with patch("api.runs.generate_files", return_value=app_output) as provider:
            response = self.submit_generation(owner, path, "Build a task list.")

        self.assertEqual(response.status_code, 200, response.text)
        run = response.json()
        self.assertEqual(run["status"], "ready")
        self.assertIsNotNone(run["version_id"])
        self.assertEqual(run["project_id"], project["id"])
        provider.assert_called_once()
        self.assertIsNone(provider.call_args.kwargs["current_files"])
        self.assertEqual(provider.call_args.kwargs["conversation"], [])

        reopened = self.new_client()
        reopened.cookies.update(owner.cookies)
        saved = reopened.get(path).json()
        self.assertEqual(saved["current_version_id"], run["version_id"])
        self.assertEqual(saved["files"], INITIAL_FILES)
        self.assertEqual(reopened.get(f"{path}/runs/latest").json()["run"], run)
        messages = reopened.get(f"{path}/messages").json()["messages"]
        self.assertEqual(
            [(message["role"], message["content"]) for message in messages],
            [("user", "Build a task list."), ("assistant", "Created a task list.")],
        )

    def test_modification_uses_current_files_and_keeps_them_on_failure(self) -> None:
        client = self.new_client()
        self.start_session(client)
        project = self.create_project(client)
        path = f"/api/projects/{project['id']}"
        first = GeneratedApp(summary="Created tasks.", files=INITIAL_FILES)
        second = GeneratedApp(summary="Added priorities.", files=MODIFIED_FILES)
        failure = GenerationError(
            "generation_invalid_files", "The file set is invalid."
        )

        with patch(
            "api.runs.generate_files", side_effect=[first, second, failure]
        ) as provider:
            initial_response = self.submit_generation(client, path, "Build tasks.")
            modified_response = self.submit_generation(
                client, path, "Add priorities.", "modify"
            )
            failed_response = self.submit_generation(
                client, path, "Add sorting.", "modify"
            )

        for response in (initial_response, modified_response, failed_response):
            self.assertEqual(response.status_code, 200, response.text)
        initial = initial_response.json()
        modified = modified_response.json()
        failed = failed_response.json()
        self.assertEqual(modified["status"], "ready")
        self.assertNotEqual(initial["version_id"], modified["version_id"])
        modify_context = provider.call_args_list[1].kwargs
        self.assertEqual(modify_context["current_files"], INITIAL_FILES)
        self.assertEqual(
            modify_context["conversation"],
            [
                {"role": "user", "content": "Build tasks."},
                {"role": "assistant", "content": "Created tasks."},
            ],
        )
        self.assertEqual(
            provider.call_args_list[2].kwargs["current_files"], MODIFIED_FILES
        )
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"]["code"], "generation_invalid_files")
        self.assertEqual(client.get(f"{path}/runs/latest").json()["run"], failed)
        saved = client.get(path).json()
        self.assertEqual(saved["current_version_id"], modified["version_id"])
        self.assertEqual(saved["files"], MODIFIED_FILES)

    def test_a_second_session_cannot_read_or_submit_generation(self) -> None:
        owner = self.new_client()
        other = self.new_client()
        self.start_session(owner)
        self.start_session(other)
        project = self.create_project(owner)
        path = f"/api/projects/{project['id']}"

        with patch("api.runs.generate_files") as provider:
            self.assertEqual(other.get(f"{path}/messages").status_code, 404)
            self.assertEqual(other.get(f"{path}/runs/latest").status_code, 404)
            self.assertEqual(
                self.submit_generation(other, path, "Build tasks.").status_code, 404
            )
        provider.assert_not_called()
        self.assertEqual(owner.get(f"{path}/messages").json()["messages"], [])
        self.assertIsNone(owner.get(f"{path}/runs/latest").json()["run"])

    def test_active_generation_blocks_duplicate_submission_and_restore(self) -> None:
        owner = self.new_client()
        self.start_session(owner)
        project = self.create_project(owner)
        path = f"/api/projects/{project['id']}"
        second_request = self.new_client()
        second_request.cookies.update(owner.cookies)
        baseline = GeneratedApp(summary="Created tasks.", files=INITIAL_FILES)
        with patch("api.runs.generate_files", return_value=baseline):
            created = self.submit_generation(owner, path, "Build tasks.")
        self.assertEqual(created.status_code, 200, created.text)
        baseline_id = created.json()["version_id"]
        self.assertIsNotNone(baseline_id)
        started = Event()
        release = Event()

        def blocked_provider(**_) -> GeneratedApp:
            started.set()
            if not release.wait(10):
                raise RuntimeError("The concurrent request did not finish in time.")
            return GeneratedApp(summary="Added priorities.", files=MODIFIED_FILES)

        with patch("api.runs.generate_files", side_effect=blocked_provider) as provider:
            with ThreadPoolExecutor(max_workers=1) as executor:
                active = executor.submit(
                    self.submit_generation, owner, path, "Add priorities.", "modify"
                )
                try:
                    self.assertTrue(
                        started.wait(10), "First request did not reach the provider."
                    )
                    duplicate = self.submit_generation(
                        second_request, path, "Add priorities again.", "modify"
                    )
                    self.assertEqual(duplicate.status_code, 409, duplicate.text)
                    self.assertEqual(
                        duplicate.json()["error"]["code"], "generation_in_progress"
                    )
                    restore = second_request.post(
                        f"{path}/versions/{baseline_id}/restore",
                        headers={"Origin": TEST_ORIGIN},
                    )
                    self.assertEqual(restore.status_code, 409, restore.text)
                    self.assertEqual(
                        restore.json()["error"]["code"], "generation_in_progress"
                    )
                finally:
                    release.set()
                completed = active.result(timeout=10)

        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["status"], "ready")
        provider.assert_called_once()
        messages = owner.get(f"{path}/messages").json()["messages"]
        self.assertEqual(
            [message["content"] for message in messages],
            ["Build tasks.", "Created tasks.", "Add priorities.", "Added priorities."],
        )

    def test_restore_appends_a_snapshot_and_leaves_both_historical_versions_unchanged(
        self,
    ) -> None:
        owner = self.new_client()
        self.start_session(owner)
        project = self.create_project(owner)
        path = f"/api/projects/{project['id']}"
        app_outputs = [
            GeneratedApp(summary="Created tasks.", files=INITIAL_FILES),
            GeneratedApp(summary="Added priorities.", files=MODIFIED_FILES),
        ]
        with patch("api.runs.generate_files", side_effect=app_outputs):
            first_run = self.submit_generation(owner, path, "Build tasks.")
            second_run = self.submit_generation(
                owner, path, "Add priorities.", "modify"
            )
        self.assertEqual(first_run.json()["status"], "ready")
        self.assertEqual(second_run.json()["status"], "ready")
        first_id, second_id = (
            first_run.json()["version_id"],
            second_run.json()["version_id"],
        )

        history_before = owner.get(f"{path}/versions").json()["versions"]
        self.assertEqual(
            [version["version_number"] for version in history_before], [2, 1]
        )
        first_path = f"{path}/versions/{first_id}"
        second_path = f"{path}/versions/{second_id}"
        first = owner.get(first_path).json()
        second = owner.get(second_path).json()
        self.assertEqual(first["files"], INITIAL_FILES)
        self.assertEqual(second["files"], MODIFIED_FILES)

        restored = owner.post(f"{first_path}/restore", headers={"Origin": TEST_ORIGIN})
        self.assertEqual(restored.status_code, 200, restored.text)
        restored_id = restored.json()["current_version_id"]
        self.assertNotIn(restored_id, [first_id, second_id])
        self.assertEqual(restored.json()["files"], INITIAL_FILES)

        reopened = self.new_client()
        reopened.cookies.update(owner.cookies)
        self.assertEqual(reopened.get(path).json()["current_version_id"], restored_id)
        history_after = reopened.get(f"{path}/versions").json()["versions"]
        self.assertEqual(history_after[1:], history_before)
        self.assertEqual(history_after[0]["version_number"], 3)
        self.assertEqual(history_after[0]["id"], restored_id)
        self.assertEqual(history_after[0]["created_from_version_id"], first_id)
        self.assertEqual(reopened.get(first_path).json(), first)
        self.assertEqual(reopened.get(second_path).json(), second)

    def test_version_cannot_be_copied_from_a_different_project_or_session(self) -> None:
        owner = self.new_client()
        outsider = self.new_client()
        self.start_session(owner)
        self.start_session(outsider)
        source = self.create_project(owner, "Source project")
        unrelated = self.create_project(owner, "Unrelated project")
        source_path = f"/api/projects/{source['id']}"
        unrelated_path = f"/api/projects/{unrelated['id']}"
        output = GeneratedApp(summary="Created tasks.", files=INITIAL_FILES)
        with patch("api.runs.generate_files", return_value=output):
            result = self.submit_generation(owner, source_path, "Build tasks.")
        self.assertEqual(result.json()["status"], "ready")
        version_id = result.json()["version_id"]
        source_version_path = f"{source_path}/versions/{version_id}"
        wrong_version_path = f"{unrelated_path}/versions/{version_id}"

        self.assertEqual(outsider.get(f"{source_path}/versions").status_code, 404)
        for client, path in (
            (outsider, source_version_path),
            (owner, wrong_version_path),
        ):
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 404)
                denied = client.post(f"{path}/restore", headers={"Origin": TEST_ORIGIN})
                self.assertEqual(denied.status_code, 404)
        self.assertEqual(owner.get(f"{unrelated_path}/versions").json()["versions"], [])

    @unittest.skipUnless(LIVE_MODEL_TEST, "Set ATOMS_RUN_LIVE_MODEL_TEST=1 to call the configured model.")
    def test_live_model_generates_modifies_and_restores_through_the_api(self) -> None:
        owner = self.new_client()
        session_id = self.start_session(owner)
        project = self.create_project(owner, "Live acceptance counter")
        path = f"/api/projects/{project['id']}"

        def generate(message: str, mode: Literal["create", "modify"]) -> dict:
            response = owner.post(
                f"{path}/generate",
                headers={"Origin": TEST_ORIGIN, "Accept": "text/event-stream"},
                json={"user_message": message, "mode": mode},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
            events = []
            for frame in response.text.split("\n\n"):
                if frame.startswith("event: "):
                    kind, data = frame.splitlines()
                    events.append((kind.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
            self.assertTrue(events, "Generation returned no SSE events.")
            kind, latest = events[-1]
            self.assertEqual(kind, "complete", latest)
            self.assertEqual(latest["status"], "ready")
            self.assertTrue(latest["version_id"])
            stages = [event["status"] for _, event in events]
            ordered = ["queued", "planning", "generating", "validating", "persisting", "ready"]
            previous = -1
            for stage in ordered:
                self.assertIn(stage, stages[previous + 1:])
                previous = stages.index(stage, previous + 1)
            self.assertEqual(owner.get(f"{path}/runs/latest").json()["run"], latest)
            return latest

        first = generate(
            "Build a minimal React counter showing the count, initially zero, with an Increment button.",
            "create",
        )
        first_path = f"{path}/versions/{first['version_id']}"
        initial = owner.get(first_path).json()
        self.assertIn("/App.tsx", initial["files"])

        second = generate("Add a Reset button that sets the count to zero. Keep Increment behavior.", "modify")
        second_path = f"{path}/versions/{second['version_id']}"
        modified = owner.get(second_path).json()
        self.assertIn("/App.tsx", modified["files"])
        self.assertNotEqual(initial["files"], modified["files"])

        reloaded = self.new_client()
        reloaded.cookies.update(owner.cookies)
        self.assertEqual(self.start_session(reloaded), session_id)
        self.assertEqual(reloaded.get(path).json()["files"], modified["files"])
        history = reloaded.get(f"{path}/messages").json()["messages"]
        self.assertEqual([message["role"] for message in history], ["user", "assistant", "user", "assistant"])

        second_session = self.new_client()
        self.assertNotEqual(self.start_session(second_session), session_id)
        self.assertEqual(second_session.get(path).status_code, 404)
        self.assertEqual(second_session.get(first_path).status_code, 404)

        restored = reloaded.post(f"{first_path}/restore", headers={"Origin": TEST_ORIGIN})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["files"], initial["files"])
        restored_id = restored.json()["current_version_id"]
        self.assertNotIn(restored_id, [first["version_id"], second["version_id"]])
        versions = reloaded.get(f"{path}/versions").json()["versions"]
        self.assertEqual([version["version_number"] for version in versions], [3, 2, 1])
        self.assertEqual(versions[0]["created_from_version_id"], first["version_id"])
        self.assertEqual(reloaded.get(first_path).json(), initial)
        self.assertEqual(reloaded.get(second_path).json(), modified)
