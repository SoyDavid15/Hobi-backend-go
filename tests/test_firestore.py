"""Opt-in integration test. Never use a real project or credentials."""

import asyncio
import os
import secrets
import unittest
from hashlib import sha256
from unittest.mock import AsyncMock

from hobi.domain import ChallengeRequest, Problem
from hobi.service import Daily
from hobi.storage import Firestore
from tests.test_api import DATA, NOW, draft


@unittest.skipUnless(
    os.environ.get("FIRESTORE_EMULATOR_HOST") == "127.0.0.1:18791",
    "local emulator only",
)
class FirestoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_assignment_and_existing_document(self):
        from google.auth.credentials import AnonymousCredentials
        from google.cloud.firestore import AsyncClient

        db = AsyncClient(project="demo-hobi", credentials=AnonymousCredentials())
        self.addCleanup(db.close)
        user = secrets.token_hex(8)
        ai = AsyncMock()
        ai.generate.side_effect = [draft(), draft("Lectura")]
        daily = Daily(Firestore(db), ai, lambda: NOW)
        other = Daily(Firestore(db), ai, lambda: NOW)
        request = ChallengeRequest(**DATA)
        first = await daily.execute(user, request, False)
        key = sha256((user + "\0" + DATA["day"]).encode()).hexdigest()
        ref = db.collection("dailyChallenges").document(key)
        raw = (await ref.get()).to_dict()
        self.assertEqual(raw["Assignment"]["Challenge"]["ID"], first.id)
        self.assertNotIn(user, str(raw))
        self.assertEqual(first, await other.execute(user, request, False))
        swap = ChallengeRequest(**DATA, previousId=first.id)
        second = await other.execute(user, swap, True)
        self.assertEqual(await daily.execute(user, swap, True), second)
        self.assertEqual(await other.execute(user, request, False), second)
        with self.assertRaises(Problem) as err:
            await daily.execute(
                user, ChallengeRequest(**DATA, previousId=second.id), True
            )
        self.assertEqual(err.exception.code, "already_swapped")
        self.assertEqual(ai.generate.await_count, 2)

    async def test_race_between_instances(self):
        from google.auth.credentials import AnonymousCredentials
        from google.cloud.firestore import AsyncClient

        db = AsyncClient(project="demo-hobi", credentials=AnonymousCredentials())
        self.addCleanup(db.close)
        user = secrets.token_hex(8)
        ai = AsyncMock()
        ai.generate.side_effect = [draft(), draft("Lectura")]
        clients = [Daily(Firestore(db), ai, lambda: NOW) for _ in range(8)]

        async def race(payload, swap):
            results = await asyncio.gather(
                *(svc.execute(user, payload, swap) for svc in clients),
                return_exceptions=True,
            )
            accepted = []
            for result in results:
                if isinstance(result, Problem):
                    self.assertEqual(result.code, "in_progress")
                elif isinstance(result, BaseException):
                    raise result
                else:
                    accepted.append(result.id)
            self.assertEqual(len(set(accepted)), 1)
            return accepted[0]

        first = await race(ChallengeRequest(**DATA), False)
        second = await race(ChallengeRequest(**DATA, previousId=first), True)
        self.assertNotEqual(first, second)
        self.assertEqual(ai.generate.await_count, 2)
