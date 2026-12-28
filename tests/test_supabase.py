import unittest
from contextlib import AsyncExitStack
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx

from hobi.api import setup_store
from hobi.config import Settings
from hobi.domain import ChallengeRequest, Problem
from hobi.service import Daily
from hobi.storage import State, Supabase
from tests.test_api import DATA, NOW, draft

USER = str(uuid4())
URL = "https://test.supabase.co"
KEY = USER + "/" + DATA["day"]


class SupabaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_conflicting_writes_and_reads_shared_assignment(self):
        row = None
        conflict = True

        async def mock(req):
            nonlocal row, conflict
            self.assertEqual(req.headers["apikey"], "sb_secret_test")
            if req.method == "GET":
                self.assertEqual(req.url.params["user_id"], "eq." + USER)
                return httpx.Response(200, json=[row] if row else [])
            import json

            data = json.loads(req.content)
            if req.method == "POST":
                if conflict:
                    conflict = False
                    return httpx.Response(409, json={"code": "23505"})
                row = data
                return httpx.Response(201, json=[row])
            if req.method == "PATCH":
                self.assertEqual(req.url.params["version"], "eq." + str(row["version"]))
                row = {**row, **data}
                return httpx.Response(200, json=[row])
            self.fail("Unexpected request")

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            ai = AsyncMock()
            ai.generate.side_effect = [draft(), draft("Lectura")]
            first = Daily(Supabase(client, URL, "sb_secret_test"), ai, lambda: NOW)
            other = Daily(Supabase(client, URL, "sb_secret_test"), ai, lambda: NOW)
            request = ChallengeRequest(**DATA)
            initial = await first.execute(USER, request, False)
            self.assertEqual(initial, await other.execute(USER, request, False))
            swap = ChallengeRequest(**DATA, previousId=initial.id)
            replacement = await other.execute(USER, swap, True)
            self.assertEqual(replacement, await first.execute(USER, swap, True))
            self.assertEqual(ai.generate.await_count, 2)
            row["completed"] = True
            with self.assertRaises(Problem) as caught:
                await first.execute(USER, swap, True)
            self.assertEqual(caught.exception.code, "already_completed")

    async def test_auth_checks_user_service_and_does_not_send_secret(self):
        async def mock(req):
            self.assertEqual(req.url.path, "/auth/v1/user")
            self.assertEqual(req.headers["apikey"], "sb_publishable_test")
            token = req.headers["Authorization"]
            if token == "Bearer good":
                return httpx.Response(200, json={"id": USER, "role": "authenticated"})
            if token == "Bearer anonymous":
                return httpx.Response(
                    200,
                    json={"id": USER, "role": "authenticated", "is_anonymous": True},
                )
            return httpx.Response(401)

        settings = Settings(
            True,
            8000,
            "",
            URL,
            ("dummy",),
            ("model",),
            "sb_publishable_test",
            "sb_secret_test",
        )
        client = httpx.AsyncClient(transport=httpx.MockTransport(mock))
        async with AsyncExitStack() as stack:
            with patch("hobi.api.httpx.AsyncClient", return_value=client):
                _, auth = await setup_store(settings, stack)
            self.assertEqual(await auth("good"), USER)
            self.assertIsNone(await auth("bad"))
            self.assertIsNone(await auth("anonymous"))

    async def test_cas_conflict_is_not_success(self):
        async def mock(req):
            if req.method == "GET":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "challenge": None,
                            "replaced": "",
                            "lease": "",
                            "lease_until": None,
                            "completed": False,
                            "version": 3,
                        }
                    ],
                )
            return httpx.Response(200, json=[])

        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            with self.assertRaises(Problem) as caught:
                await Supabase(client, URL, "sb_secret_test").update(
                    KEY, lambda s: (State(), True)
                )
            self.assertEqual(caught.exception.code, "in_progress")
