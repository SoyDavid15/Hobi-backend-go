import asyncio
import logging
import secrets
import time
from contextlib import AsyncExitStack, asynccontextmanager
from hashlib import sha256

import httpx
from fastapi import FastAPI, Request
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response

from .config import Settings
from .domain import ChallengeRequest, Problem
from .nvidia import Nvidia
from .service import Daily
from .storage import Firestore, Memory

MAX_BODY = 16384
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
log = logging.getLogger("hobi")


class Limits:
    """Fixed per-user minute budget, scoped to a single ASGI event loop."""

    def __init__(self):
        self.minute = -1
        self.counts = {}

    def check(self, uid: str):
        minute = int(time.time()) // 60
        if minute != self.minute:
            self.minute = minute
            self.counts.clear()
        key = sha256(uid.encode()).digest()
        count = self.counts.get(key, 0)
        if count >= 20:
            raise Problem(429, "rate_limited")
        self.counts[key] = count + 1


def setup_store(settings: Settings, stack: AsyncExitStack):
    if not settings.production:

        async def local(token: str):
            return "local" if secrets.compare_digest(token, settings.token) else None

        return Memory(), local

    import firebase_admin
    from firebase_admin import auth, firestore_async

    firebase = firebase_admin.initialize_app(
        options={"projectId": settings.project, "httpTimeout": 5}
    )
    stack.callback(firebase_admin.delete_app, firebase)
    db = firestore_async.client(app=firebase)
    stack.callback(db.close)

    async def authenticate(token: str):
        # The Admin SDK checks the signature, audience and issuer. Keep blocking certificate I/O off the event loop.
        claims = await asyncio.to_thread(auth.verify_id_token, token, app=firebase)
        return claims["uid"]

    return Firestore(db), authenticate


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncExitStack() as stack:
        try:
            settings = app.state.settings or Settings.load()
            store, app.state.authenticate = setup_store(settings, stack)
            ai = None
            if settings.keys:
                client = await stack.enter_async_context(
                    httpx.AsyncClient(
                        trust_env=False,
                        follow_redirects=False,
                        timeout=httpx.Timeout(24, connect=5, pool=2),
                        limits=httpx.Limits(
                            max_connections=32,
                            max_keepalive_connections=16,
                            keepalive_expiry=60,
                        ),
                    )
                )
                ai = Nvidia(client, settings.keys, settings.models)
            app.state.service = Daily(store, ai)
            app.state.limits = Limits()
        except Exception:  # noqa: BLE001 - redact SDK exceptions at the API boundary
            raise RuntimeError("Hobi could not initialize the backend") from None
        yield


async def authorize(request: Request) -> str:
    auth = request.headers.getlist("authorization")
    fields = auth[0].split() if len(auth) == 1 and len(auth[0]) <= 8192 else []
    if len(fields) != 2 or fields[0].lower() != "bearer" or not fields[1].isascii():
        raise Problem(401, "unauthorized")
    try:
        async with asyncio.timeout(6):
            uid = await request.app.state.authenticate(fields[1])
    except Exception:  # noqa: BLE001 - redact SDK exceptions at the API boundary
        uid = None
    if not uid:
        raise Problem(401, "unauthorized")
    request.app.state.limits.check(uid)
    return uid


async def read_request(request: Request) -> ChallengeRequest:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise Problem(415, "invalid_request")
    if request.headers.get("content-encoding", "identity") != "identity":
        raise Problem(415, "invalid_request")
    try:
        if int(request.headers.get("content-length", "0")) > MAX_BODY:
            raise Problem(400, "invalid_request")
        body = bytearray()
        async with asyncio.timeout(10):
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY:
                    raise Problem(400, "invalid_request")
                body.extend(chunk)
        return ChallengeRequest.model_validate_json(body)
    except (ValueError, ClientDisconnect, TimeoutError):
        raise Problem(400, "invalid_request") from None


def error(status: int, code: str):
    headers = HEADERS.copy()
    if code == "in_progress":
        headers["Retry-After"] = "2"
    return JSONResponse({"error": code}, status, headers)


async def handle(request: Request, swap: bool):
    try:
        uid = await authorize(request)
        payload = await read_request(request)
        challenge = await request.app.state.service.execute(uid, payload, swap)
        return Response(
            challenge.model_dump_json(), media_type="application/json", headers=HEADERS
        )
    except Problem as exc:
        return error(exc.status, exc.code)
    except Exception:  # noqa: BLE001 - redact SDK exceptions at the API boundary
        # Never stringify provider responses, tokens, validation inputs or SDK exceptions.
        log.error("Challenge processing failed")
        return error(500, "internal_error")


def create_app(settings: Settings | None = None):
    api = FastAPI(
        lifespan=lifespan,
        debug=False,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
    )
    api.state.settings = settings

    @api.exception_handler(HTTPException)
    async def http_failure(request: Request, exc: HTTPException):
        return error(exc.status_code, "invalid_request")

    @api.get("/health")
    async def health():
        return JSONResponse({"status": "ok"}, headers=HEADERS)

    @api.post("/v1/challenges/daily")
    async def daily(request: Request):
        return await handle(request, False)

    @api.post("/v1/challenges/swap")
    async def swap(request: Request):
        return await handle(request, True)

    return api


app = create_app()
