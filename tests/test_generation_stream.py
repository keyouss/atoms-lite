import asyncio
import unittest
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import create_engine
from starlette.types import Message, Scope

from api.runs import GenerationStream, Run, RunInput


class GenerationStreamTests(unittest.IsolatedAsyncioTestCase):
    async def assert_worker_finishes_after_disconnect(self, asgi_version: str) -> None:
        engine = create_engine("postgresql+psycopg://")
        self.addCleanup(engine.dispose)
        run = Run(id=uuid4(), project_id=uuid4(), status="queued")
        response = GenerationStream(
            engine, RunInput(run, "Build a task list.", None, [])
        )
        frame_sent = asyncio.Event()
        disconnected = Event()
        worker_completed = Event()
        frames: list[bytes] = []

        def run_worker(*_) -> Run:
            if not disconnected.wait(3):
                raise TimeoutError("ASGI did not simulate a disconnect.")
            worker_completed.set()
            return run.model_copy(update={"status": "ready", "version_id": uuid4()})

        async def receive() -> Message:
            if asgi_version == "2.4":
                self.fail("ASGI 2.4 detects disconnects on send.")
            await frame_sent.wait()
            disconnected.set()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            if message["type"] != "http.response.body":
                return
            frames.append(message["body"])
            if asgi_version == "2.4":
                disconnected.set()
                raise OSError("The client disconnected while data was being sent.")
            frame_sent.set()
            await asyncio.Future()

        scope: Scope = {"type": "http", "asgi": {"spec_version": asgi_version}}
        with patch("api.runs.run_generation", side_effect=run_worker) as worker:
            await asyncio.wait_for(response(scope, receive, send), timeout=5)
            worker.assert_called_once()

        self.assertTrue(worker_completed.is_set())
        self.assertEqual(len(frames), 1)
        self.assertIn(b'"status":"queued"', frames[0])
        # The response consumer may close the suspended iterator from another task.
        await response.body_iterator.aclose()

    async def test_asgi_23_disconnect_after_first_event_preserves_worker(self) -> None:
        await self.assert_worker_finishes_after_disconnect("2.3")

    async def test_asgi_24_send_failure_preserves_worker(self) -> None:
        await self.assert_worker_finishes_after_disconnect("2.4")
