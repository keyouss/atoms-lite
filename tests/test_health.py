import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.index import app


class HealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = self.enterContext(TestClient(app))

    def test_liveness_is_independent_of_database_configuration(self) -> None:
        with patch.dict(os.environ, {"DATABASE_URL": ""}):
            response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_model_status_returns_public_fields_only(self) -> None:
        with patch.dict(os.environ, {
            "LLM_PROVIDER_NAME": "Example provider", "LLM_MODEL": "example-model",
            "LLM_API_KEY": "example-key-only-on-server", "LLM_BASE_URL": "https://private.example.invalid/v1",
        }):
            response = self.client.get("/api/model")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "provider": "Example provider", "model": "example-model", "configured": True,
        })
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_database_probe_requires_a_connection_url(self) -> None:
        with patch.dict(os.environ, {"DATABASE_URL": ""}):
            response = self.client.get("/api/health/db")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "database_not_configured")
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_database_probe_does_not_expose_invalid_configuration(self) -> None:
        invalid_url = "not-a-postgres-url"
        with patch.dict(os.environ, {"DATABASE_URL": invalid_url}):
            response = self.client.get("/api/health/db")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "database_unavailable")
        self.assertNotIn(invalid_url, response.text)

    def test_stream_probe_emits_two_sse_frames_in_order(self) -> None:
        response = self.client.get("/api/health/stream")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(response.headers["cache-control"], "no-store, no-transform")
        self.assertEqual(
            response.text.split("\n\n"),
            ['event: probe\ndata: {"step":"started"}',
             'event: probe\ndata: {"step":"finished"}', ""],
        )
