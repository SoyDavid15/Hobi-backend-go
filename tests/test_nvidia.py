import json
import unittest
from email.utils import formatdate

import httpx

from hobi.config import PRIMARY
from hobi.nvidia import ENDPOINT, Nvidia, delay
from tests.test_api import DATA, draft

SECRET = "private-placeholder-key"
MODELS = (PRIMARY, "second", "third")


def response():
    return httpx.Response(
        200, json={"choices": [{"message": {"content": draft().model_dump_json()}}]}
    )


class ModelTests(unittest.IsolatedAsyncioTestCase):
    async def setup_nim(self, respond):
        client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.MockTransport(respond))
        )
        self.now = 1700000000
        self.nim = Nvidia(client, (SECRET, "second-key"), MODELS, lambda: self.now)

    async def generate(self):
        return await self.nim.generate(DATA["day"], DATA["interests"])

    async def test_model_priorities_and_cooldown(self):
        calls = []

        def respond(req):
            body = json.loads(req.content)
            self.assertEqual(str(req.url), ENDPOINT)
            self.assertEqual(req.headers["authorization"], "Bearer " + SECRET)
            self.assertNotIn(SECRET, str(body))
            self.assertEqual(
                json.loads(body["messages"][1]["content"]),
                {k: DATA[k] for k in ("day", "interests")},
            )
            calls.append(body["model"])
            if len(calls) == 1:
                self.assertEqual(
                    body["chat_template_kwargs"], {"enable_thinking": False}
                )
                return httpx.Response(429, headers={"Retry-After": "60"})
            if len(calls) == 2:
                return httpx.Response(
                    429, headers={"Retry-After": formatdate(self.now + 30, usegmt=True)}
                )
            return response()

        await self.setup_nim(respond)
        self.assertEqual(await self.generate(), draft())
        self.assertEqual(calls, list(MODELS))
        await self.generate()
        self.now += 30
        await self.generate()
        self.now += 30
        await self.generate()
        self.assertEqual(calls[3:], list(reversed(MODELS)))

    async def test_all_models_exhausted(self):
        calls = []

        def respond(req):
            calls.append(req.url)
            return httpx.Response(429, text=SECRET)

        await self.setup_nim(respond)
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "no available model"):
                await self.generate()
        self.assertEqual(len(calls), 3)
        self.assertEqual(
            delay(httpx.Headers({"x-ratelimit-reset-tokens": "1m3s"}), self.now), 63
        )
        self.assertEqual(delay(httpx.Headers(), self.now), 60)

    async def test_rejected_keys_only(self):
        calls = []

        def respond(req):
            calls.append(req.headers["Authorization"])
            return httpx.Response(401) if len(calls) == 1 else response()

        await self.setup_nim(respond)
        await self.generate()
        await self.generate()
        self.assertEqual(
            calls, ["Bearer " + SECRET, "Bearer second-key", "Bearer second-key"]
        )

    async def test_private_output_redirects_and_size(self):
        leaked = draft().model_copy(update={"description": SECRET})
        for bad in [
            httpx.Response(307, headers={"location": "https://example.org/"}),
            httpx.Response(200, content=b"x" * 65537),
            httpx.Response(
                200,
                json={"choices": [{"message": {"content": leaked.model_dump_json()}}]},
            ),
        ]:
            calls = []

            def respond(req, bad=bad, calls=calls):
                calls.append(req.url)
                return bad

            await self.setup_nim(respond)
            with self.assertRaises((ValueError, RuntimeError)) as err:
                await self.generate()
            self.assertNotIn(SECRET, str(err.exception))
            self.assertEqual(len(calls), 1)
