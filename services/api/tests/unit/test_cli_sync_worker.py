import pytest

from app import cli


@pytest.mark.parametrize("command", ["sync-worker-loop", "sync-worker-run-once"])
def test_sync_commands_are_registered(command):
    assert cli.build_parser().parse_args([command]).command == command


def test_sync_run_once_reports_count_without_storage(monkeypatch, capsys):
    from app.sync import worker

    for key, value in {"DB_HOST": "h", "DB_NAME": "n", "DB_USER": "u", "DB_PASSWORD": "p"}.items():
        monkeypatch.setenv(key, value)
    calls = []

    class Engine:
        async def dispose(self):
            calls.append("dispose")

    class Pool:
        def __init__(self, *args):
            pass

        async def close_all(self):
            calls.append("close")

    async def once(*args, **kwargs):
        return 3

    def forbidden_store(*args, **kwargs):
        raise AssertionError("Sync must not initialize storage")

    monkeypatch.setattr(cli, "create_engine", lambda settings, **kwargs: Engine())
    monkeypatch.setattr(cli, "create_sessionmaker", lambda engine: object())
    monkeypatch.setattr(cli, "GcsStore", forbidden_store)
    monkeypatch.setattr(worker, "TargetPool", Pool)
    monkeypatch.setattr(worker, "run_once", once)
    assert cli.main(["sync-worker-run-once"]) == 0
    assert "sync worker: processed 3" in capsys.readouterr().out
    assert calls == ["close", "dispose"]
