import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api.index import app


class RequestLimitTests(unittest.TestCase):
    def test_oversized_generation_body_is_rejected_before_database_lookup(self) -> None:
        client = self.enterContext(TestClient(app))
        with patch("api.runs.configured_database") as database:
            response = client.post(
                f"/api/projects/{uuid4()}/generate",
                json={"user_message": "a" * 32768, "mode": "create"},
                headers={"Origin": "http://testserver"},
            )

        self.assertEqual(response.status_code, 413, response.text)
        self.assertEqual(response.json()["error"]["code"], "request_too_large")
        database.assert_not_called()

    def test_oversized_rename_is_rejected_without_content_length(self) -> None:
        client = self.enterContext(TestClient(app))
        chunks = iter((b'{"name":"', b"a" * 16384, b"a" * 16384, b'"}'))
        with patch("api.projects.configured_database") as database:
            response = client.patch(
                f"/api/projects/{uuid4()}",
                content=chunks,
                headers={
                    "Origin": "http://testserver",
                    "Content-Type": "application/json",
                },
            )

        self.assertNotIn("content-length", response.request.headers)
        self.assertEqual(response.status_code, 413, response.text)
        self.assertEqual(response.json()["error"]["code"], "request_too_large")
        database.assert_not_called()
