import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

PRIMARY = "nvidia/nemotron-3.5-lightning-30b-a3b"
BACKUPS = "nvidia/nemotron-3.5-super-vl-120b-a12b,nvidia/nemotron-3.5-bolt-e4b"


@dataclass(frozen=True, slots=True, repr=False)
class Settings:
    production: bool
    port: int
    token: str
    supabase_url: str
    keys: tuple[str, ...]
    models: tuple[str, ...]
    publishable_key: str = ""
    secret_key: str = ""

    @classmethod
    def load(cls):
        env = dict(os.environ)
        hosted = bool(env.get("WEBSITE_SITE_NAME"))
        mode = env.get("APP_ENV", "local")
        if mode not in ("local", "development", "production"):
            raise RuntimeError("Invalid environment")
        production = hosted or mode == "production"
        if not production:
            # Only read local configuration. Never inject .env into the process environment.
            path = Path(__file__).resolve().parent.parent / ".env"
            env = {**dotenv_values(path, interpolate=False), **env}
        keys = tuple(
            dict.fromkeys(
                filter(None, re.split(r"[,\s]+", env.get("NVIDIA_API_KEYS") or ""))
            )
        )
        primary = env.get("NVIDIA_MODEL") or PRIMARY
        backups = (env.get("NVIDIA_FALLBACK_MODELS", BACKUPS) or "").split(",")
        models = tuple(
            dict.fromkeys(m.strip() for m in [primary, *backups] if m.strip())
        )
        port = int(env.get("PORT") or (8000 if env.get("WEBSITE_SITE_NAME") else 8787))
        token = "" if production else env.get("LOCAL_TOKEN", "") or ""
        url = (env.get("SUPABASE_URL") or "").rstrip("/")
        publishable = env.get("SUPABASE_PUBLISHABLE_KEY") or ""
        secret = env.get("SUPABASE_SECRET_KEY") or ""
        if not 1 <= port <= 65535 or not models:
            raise RuntimeError("Invalid configuration")
        if production:
            if (
                not re.fullmatch(r"https://[a-z0-9]+\.supabase\.co", url)
                or not keys
                or not publishable.startswith("sb_publishable_")
                or not secret.startswith("sb_secret_")
                or any(ch.isspace() for ch in publishable + secret)
            ):
                raise RuntimeError("Invalid production configuration")
        elif (
            len(token) < 32 or not token.isascii() or any(ch.isspace() for ch in token)
        ):
            raise RuntimeError("Invalid local configuration")
        return cls(production, port, token, url, keys, models, publishable, secret)
