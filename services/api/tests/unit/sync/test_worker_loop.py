import asyncio
from contextlib import asynccontextmanager

from app.sync import worker
from app.sync.runtime import DEFAULTS


async def test_listener_failure_still_runs_poll_and_scrubs_log(settings, monkeypatch, caplog):
    calls = []
    stop = asyncio.Event()

    class Pool:
        def __init__(self, settings):
            pass

        async def close_all(self):
            calls.append("closed")

    @asynccontextmanager
    async def maker():
        yield object()

    async def unavailable(**kwargs):
        raise ConnectionError("host=secret-host password=secret-password")

    async def once(*args, **kwargs):
        calls.append("poll")
        stop.set()
        return 0

    async def runtime(db):
        return DEFAULTS

    monkeypatch.setattr(worker, "TargetPool", Pool)
    monkeypatch.setattr(worker.asyncpg, "connect", unavailable)
    monkeypatch.setattr(worker, "run_once", once)
    monkeypatch.setattr(worker, "load_runtime", runtime)
    await asyncio.wait_for(worker.loop(maker, settings, stop), 0.2)
    assert calls == ["poll", "closed"]
    assert "secret-host" not in caplog.text and "secret-password" not in caplog.text
