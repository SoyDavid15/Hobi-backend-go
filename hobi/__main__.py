import uvicorn

from .api import create_app
from .config import Settings


def main():
    try:
        settings = Settings.load()
    except (ValueError, OSError, RuntimeError):
        raise SystemExit("Configuración de Hobi inválida.") from None
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0" if settings.production else "127.0.0.1",
        port=settings.port,
        access_log=False,
        server_header=False,
        proxy_headers=False,
        ws="none",
        timeout_keep_alive=10,
        timeout_graceful_shutdown=40,
        limit_concurrency=128,
    )


if __name__ == "__main__":
    main()
