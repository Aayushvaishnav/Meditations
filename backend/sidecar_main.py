"""Packaged-app entrypoint: uvicorn serving app.main:app on loopback.

The Tauri shell spawns this binary with MEDITATIONS_PORT (a free port it
picked) and JOURNAL_DB_PATH (the app-data dir); the env defaults keep it
runnable standalone for debugging an installed app:

    MEDITATIONS_PORT=8747 ./meditations-backend
"""

from __future__ import annotations

import os

# frozen apps have no source on disk: pydantic plugins (logfire, via pydantic-ai)
# call inspect.getsource() at model creation and crash PyInstaller builds
os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "1")
import threading


def _watch_parent() -> None:
    """Exit when the desktop shell dies, even on SIGKILL — prevents an
    orphaned backend holding the DB and its port after a shell crash."""
    import time

    parent = os.getppid()
    while True:
        time.sleep(2)
        if os.getppid() != parent:
            os._exit(0)


def main() -> None:
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "restore":
        from app.recovery import main as recovery_main

        recovery_main()
        return

    import uvicorn

    os.environ.setdefault("JOURNAL_SCHEDULED_REVIEWS", "true")
    os.environ.setdefault("JOURNAL_ALLOW_LOCALHOST_CORS", "false")

    from app.main import app

    threading.Thread(target=_watch_parent, daemon=True).start()

    config = uvicorn.Config(
        app,
        host=os.environ.get("MEDITATIONS_HOST", "127.0.0.1"),
        port=int(os.environ.get("MEDITATIONS_PORT", "8747")),
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)

    def _request_shutdown() -> None:
        server.should_exit = True

    app.state.request_shutdown = _request_shutdown
    server.run()


if __name__ == "__main__":
    main()
