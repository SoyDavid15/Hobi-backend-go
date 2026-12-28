import asyncio
import os
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hobi.api import create_app
from hobi.config import Settings
from hobi.domain import ChallengeRequest, Draft, Problem
from hobi.service import Daily
from hobi.storage import Memory, State, decode_state, encode_state

NOW = datetime(2026, 1, 1, 10, tzinfo=UTC)
DATA = {"day": "2026-01-01", "interests": ["Cocina", "Lectura", "Música"], "recent": []}
TOKEN = "local-test-only-" * 3
URL = "/v1/challenges/"


def draft(hobby="Cocina"):
    return Draft(
        hobby=hobby,
        title="Palabras",
        description="Crea",
        minutes=10,
        place="Casa",
        steps=["Elige un papel", "Dibuja", "Toma una foto del papel"],
    )


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Settings(False, 8787, TOKEN, "", (), ()))
        self.client = self.enterContext(
            TestClient(self.app, headers={"Authorization": "Bearer " + TOKEN})
        )
        self.service = self.app.state.service
        self.service.clock = lambda: NOW
        self.service.ai = AsyncMock()
        self.service.ai.generate.side_effect = lambda day, hobbies: draft(hobbies[0])

    def post(self, action="daily", status=200, **changes):
        response = self.client.post(URL + action, json=DATA | changes)
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn(TOKEN, response.text)
        if status != 200:
            self.assertEqual(list(response.json()), ["error"])
        return response.json()

    def test_routes(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        for path in ["/", "/docs", "/openapi.json", "/redoc", "/.env"]:
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(URL + "daily").status_code, 405)

    def test_daily_swap_and_replay(self):
        first = self.post()
        self.assertEqual(self.post(), first)
        self.assertEqual(
            set(first),
            {"id", "hobby", "title", "minutes", "description", "steps", "place"},
        )
        swap = self.post("swap", previousId=first["id"])
        self.assertNotEqual(swap["hobby"], first["hobby"])
        self.assertEqual(self.post("swap", previousId=first["id"]), swap)
        self.assertEqual(self.post(), swap)
        self.assertEqual(
            self.post("swap", 409, previousId=swap["id"])["error"], "already_swapped"
        )
        self.assertEqual(self.service.ai.generate.await_count, 2)

    def test_auth_before_body_and_no_reflection(self):
        for header in ["", "Bearer leaked", "Basic " + TOKEN]:
            res = self.client.post(
                URL + "daily", headers={"Authorization": header}, content="private"
            )
            self.assertEqual(res.status_code, 401)
            self.assertEqual(res.json(), {"error": "unauthorized"})
        self.assertEqual(
            self.client.post(URL + "daily", content="private").status_code, 415
        )
        for body in [b"private", b" " * 16385, b"\xff", b"{}{}"]:
            res = self.client.post(
                URL + "daily",
                headers={"Content-Type": "application/json"},
                content=body,
            )
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.json(), {"error": "invalid_request"})
        self.service.ai.generate.assert_not_called()

    def test_unexpected_and_invalid_fields(self):
        for values in [
            {"user": "private"},
            {"apiKey": "private"},
            {"photo": "private"},
            {"interests": ["Dibujo"] * 3},
            {"interests": ["Dibujo", "Música", "Otra"]},
            {"recent": ["x"] * 101},
            {"recent": ["bad/id"]},
            {"previousId": "x"},
            {"day": "2026-02-30"},
            {"day": "2026-01-03"},
        ]:
            self.post(status=400, **values)
        self.post("swap", 400)
        self.post("swap", 409, previousId="other")
        self.service.ai.generate.assert_not_called()

    def test_timezone_extremes(self):
        self.post(day="2025-12-31")
        self.post(day="2026-01-02")
        self.post(day="2025-12-30", status=400)

    def test_no_private_data_in_errors(self):
        self.service.ai.generate.side_effect = RuntimeError(TOKEN)
        self.assertEqual(self.post(status=502), {"error": "generation_failed"})
        self.service.store.update = AsyncMock(side_effect=RuntimeError(TOKEN))
        with self.assertLogs("hobi") as capture:
            self.assertEqual(self.post(status=500), {"error": "internal_error"})
        self.assertNotIn(TOKEN, str(capture.output))

    def test_rate_limit_per_user(self):
        self.service.ai = None
        with patch("hobi.api.time.time", return_value=0):
            for _ in range(20):
                self.post(status=503)
            self.post(status=429)
            self.app.state.authenticate = AsyncMock(return_value="other")
            self.post(status=503)

    def test_generation_failure_preserves_change_and_daily(self):
        initial = self.post()
        self.service.ai.generate.side_effect = [draft("Cocina"), draft("Lectura")]
        self.post("swap", 502, previousId=initial["id"])
        self.assertEqual(self.post(), initial)
        self.post("swap", previousId=initial["id"])

    def test_bad_drafts(self):
        valid = draft()
        for changes in [
            {"minutes": True},
            {"minutes": 4},
            {"minutes": 16},
            {"steps": ["a", "b"]},
            {"title": " "},
            {"private": 1},
        ]:
            with self.assertRaises(ValueError):
                Draft.model_validate(valid.model_dump() | changes)
        for step in ["Envíalo", "Elige una foto de la galería"]:
            with self.assertRaises(ValueError):
                valid.model_copy(update={"steps": ["a", "b", step]}).build(
                    DATA["interests"], []
                )
        cid = valid.build(DATA["interests"], []).id
        self.post(status=502, recent=[cid])
        self.post()

    def test_postgres_state_roundtrip(self):
        challenge = draft().build(DATA["interests"], [])
        state = State(challenge, "previous", "lease", NOW)
        raw = encode_state(state)
        self.assertEqual(raw["challenge"]["id"], challenge.id)
        self.assertEqual(decode_state(raw), state)
        self.assertEqual(decode_state(encode_state(State())), State())

    def test_cloud_rejects_local_auth_and_requires_supabase(self):
        with patch.dict(
            os.environ, {"WEBSITE_SITE_NAME": "test", "LOCAL_TOKEN": TOKEN}, clear=True
        ):
            with self.assertRaises(RuntimeError):
                Settings.load()
            os.environ.update(
                SUPABASE_URL="https://test.supabase.co",
                SUPABASE_PUBLISHABLE_KEY="sb_publishable_dummy",
                SUPABASE_SECRET_KEY="sb_secret_dummy",
                NVIDIA_API_KEYS="dummy",
            )
            self.assertEqual(Settings.load().token, "")
            self.assertEqual(Settings.load().port, 8000)
            os.environ["SUPABASE_URL"] = "https://evil.example"
            with self.assertRaises(RuntimeError):
                Settings.load()


class LeaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrency_retry_and_stale_owner(self):
        now = NOW
        gate = asyncio.Event()
        started = asyncio.Event()
        ai = AsyncMock()

        async def hold(day, interests):
            started.set()
            await gate.wait()
            return draft()

        ai.generate.side_effect = hold
        service = Daily(Memory(), ai, lambda: now)
        request = ChallengeRequest(**DATA)
        task = asyncio.create_task(service.execute("u", request, False))
        await asyncio.wait_for(started.wait(), 2)
        with self.assertRaises(Problem) as exc:
            await service.execute("u", request, False)
        self.assertEqual(exc.exception.code, "in_progress")
        self.assertEqual(ai.generate.await_count, 1)
        now += timedelta(seconds=61)
        ai.generate.side_effect = None
        ai.generate.return_value = draft("Música")
        fresh = await service.execute("u", request, False)
        gate.set()
        with self.assertRaises(Problem):
            await task
        self.assertEqual(await service.execute("u", request, False), fresh)

    async def test_cancelled_generation_releases_lease(self):
        ai = AsyncMock()
        ai.generate.side_effect = [asyncio.CancelledError(), draft()]
        service = Daily(Memory(), ai, lambda: NOW)
        request = ChallengeRequest(**DATA)
        with self.assertRaises(asyncio.CancelledError):
            await service.execute("u", request, False)
        self.assertEqual((await service.execute("u", request, False)).hobby, "Cocina")
