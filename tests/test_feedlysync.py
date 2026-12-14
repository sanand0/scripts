"""Offline regression tests for Feedly authentication, pagination and archive writes."""
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
loader = importlib.machinery.SourceFileLoader("feedlysync", str(ROOT / "feedlysync"))
spec = importlib.util.spec_from_loader(loader.name, loader)
sync = importlib.util.module_from_spec(spec)
loader.exec_module(sync)


class Cache:
    account = "me"

    def __init__(self, values=None):
        self.values = values or {}

    def get(self, kind):
        return self.values.get(kind, "")

    def put(self, kind, token):
        self.values[kind] = token

    def discard(self, kind):
        self.values.pop(kind, None)


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for name in ("FEEDLY_TOKEN", "FEEDLY_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    monkeypatch.setattr(sync, "browser_token", Mock(side_effect=AssertionError("unexpected browser access")))


def client(handler):
    return httpx.Client(base_url=sync.BASE + "/", transport=httpx.MockTransport(handler))


def profile(request):
    return httpx.Response(200, json={"id": "me", "plan": "standard"})


def test_valid_cache_never_uses_browser():
    cache = Cache({"browser": "cached"})
    with client(profile) as c:
        result, method = sync.authenticate(c, "me", sync.Auth.auto, True, "invalid", cache)
        assert result["id"] == "me" and method == "browser-cache"
        assert c.headers["Authorization"] == "Bearer cached"


def test_expired_cache_renews_once(monkeypatch):
    cache = Cache({"browser": "expired"})
    browser = Mock(return_value="new")
    monkeypatch.setattr(sync, "browser_token", browser)

    def handler(req):
        if req.headers["Authorization"] == "Bearer expired":
            return httpx.Response(401)
        return profile(req)

    with client(handler) as c:
        _, method = sync.authenticate(c, "me", sync.Auth.auto, False, "local", cache)
    assert method == "browser" and cache.values == {"browser": "new"}
    browser.assert_called_once_with("local")


def test_expired_cache_headless_fails_without_browser():
    cache = Cache({"browser": "expired"})
    with client(lambda _: httpx.Response(401)) as c:
        with pytest.raises(sync.SyncError, match="No valid cached"):
            sync.authenticate(c, "me", sync.Auth.auto, True, "invalid", cache)
    assert not cache.values


@pytest.mark.parametrize("code", [429, 503])
def test_network_and_rate_limit_do_not_invalidate_cache(code):
    cache = Cache({"browser": "cached"})
    handler = Mock(return_value=httpx.Response(code))
    with client(handler) as c:
        with pytest.raises(sync.SyncError):
            sync.authenticate(c, "me", sync.Auth.auto, False, "invalid", cache)
    assert cache.values == {"browser": "cached"}
    assert handler.call_count == (2 if code == 503 else 1)


def test_wrong_account_never_writes_cache():
    cache = Cache({"browser": "cached"})
    with client(lambda _: httpx.Response(200, json={"id": "other"})) as c:
        with pytest.raises(sync.SyncError, match="account changed"):
            sync.authenticate(c, "me", sync.Auth.auto, False, "invalid", cache)
    assert cache.values == {"browser": "cached"}


def test_official_refresh_cached_and_reused(monkeypatch):
    monkeypatch.setenv("FEEDLY_REFRESH_TOKEN", "synthetic-refresh")
    cache = Cache()
    calls = []

    def handler(req):
        calls.append(req.method)
        if req.method == "POST":
            assert req.url.path == "/v3/auth/token"
            assert json.loads(req.content)["grant_type"] == "refresh_token"
            return httpx.Response(200, json={"access_token": "synthetic-access"})
        assert req.headers["authorization"] == "Bearer synthetic-access"
        return profile(req)

    with client(handler) as c:
        assert sync.authenticate(c, "me", sync.Auth.api, True, "invalid", cache)[1] == "api"
        assert sync.authenticate(c, "me", sync.Auth.api, True, "invalid", cache)[1] == "api-cache"
    assert calls == ["POST", "GET", "GET"]


def test_official_mode_does_not_use_browser_cache():
    with client(profile) as c:
        with pytest.raises(sync.SyncError, match="No Feedly API credential"):
            sync.authenticate(c, "me", sync.Auth.api, False, "invalid", Cache({"browser": "cached"}))


def test_get_retries_timeout_once():
    handler = Mock(side_effect=[httpx.ReadTimeout("synthetic"), httpx.Response(200, json={"ok": True})])
    with client(handler) as c:
        assert sync.get_json(c, "profile") == {"ok": True}
    assert handler.call_count == 2


def item(id, at, **kwargs):
    return {"id": id, "actionTimestamp": at, "title": id, **kwargs}


def stream(pages, cutoff=0, max_pages=10, status="read"):
    handler = Mock(side_effect=[httpx.Response(200, json=page) for page in pages])
    with client(handler) as c:
        result = sync.read_stream(c, "me", "/tag/global.read", status, "now", cutoff, max_pages, Mock(), "browser-cache")
    return result, handler.call_count


def test_incremental_cutoff_filters_and_stops():
    (rows, complete), calls = stream([
        {"items": [item("a", 300), item("b", 200)], "continuation": "a"},
        {"items": [item("c", 100)], "continuation": "b"},
    ], cutoff=200)
    assert complete and calls == 2
    assert [r["id"] for r in rows] == ["a", "b"]


def test_equal_timestamp_page_boundary_not_lost():
    (rows, complete), calls = stream([
        {"items": [item("a", 200)], "continuation": "a"},
        {"items": [item("b", 200), item("c", 199)]},
    ], cutoff=200)
    assert complete and calls == 2
    assert [r["id"] for r in rows] == ["a", "b"]


def test_repeated_continuation_fails():
    with pytest.raises(sync.SyncError, match="Repeated"):
        stream([{"items": [item("a", 200)], "continuation": "x"},
                {"items": [item("b", 199)], "continuation": "x"}])


def test_out_of_order_history_fails():
    with pytest.raises(sync.SyncError, match="out-of-order"):
        stream([{"items": [item("a", 100), item("b", 200)]}])


def test_missing_timestamp_fails():
    with pytest.raises(sync.SyncError, match="actionTimestamp"):
        stream([{"items": [item("a", None)]}])


def test_page_cap_not_complete():
    (rows, complete), calls = stream([{"items": [item("a", 200)], "continuation": "x"}], max_pages=1)
    assert len(rows) == 1 and not complete and calls == 1


def test_pending_stream_rejects_read_items():
    with pytest.raises(sync.SyncError, match="non-unread"):
        stream([{"items": [item("a", 200, unread=False)]}], status="pending")


def test_history_deduplicates_actions_but_keeps_rereads(tmp_path):
    a = {"id": "a", "action_at": "2026-12-10T00:00:00+00:00"}
    b = {**a, "action_at": "2026-12-11T00:00:00+00:00"}
    assert sync.save_history(tmp_path, [a, a, b]) == 2
    path = tmp_path / "read-2026-12.jsonl"
    stamp = path.stat().st_mtime_ns
    assert sync.save_history(tmp_path, [a, b]) == 0
    assert path.stat().st_mtime_ns == stamp
    assert sync.history_count(tmp_path) == 2


def test_snapshot_unchanged_content_keeps_observation_and_file(tmp_path):
    path = tmp_path / "pending.jsonl"
    a = {"id": "a", "title": "A", "observed_at": "first"}
    b = {"id": "b", "title": "B", "observed_at": "first"}
    assert sync.update_snapshot(path, [b, a]) == (2, 0)
    stamp = path.stat().st_mtime_ns
    assert sync.update_snapshot(path, [{**a, "observed_at": "second"}, b]) == (0, 0)
    assert path.stat().st_mtime_ns == stamp
    assert sync.update_snapshot(path, [{**a, "title": "A changed", "observed_at": "third"}]) == (0, 1)
    assert sync.rows(path) == [{**a, "title": "A changed", "observed_at": "third"}]


def test_atomic_write_replaces_only_complete_file(tmp_path, monkeypatch):
    path = tmp_path / "file"
    sync.atomic(path, "old")
    monkeypatch.setattr(sync.os, "fsync", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        sync.atomic(path, "new")
    assert path.read_text() == "old"
    assert list(tmp_path.iterdir()) == [path]


def test_incremental_uses_small_first_page_then_large_continuation():
    sizes = []

    def handler(req):
        sizes.append(req.url.params["count"])
        if len(sizes) == 1:
            return httpx.Response(200, json={"items": [item("a", 300)], "continuation": "x"})
        assert req.url.params["continuation"] == "x"
        return httpx.Response(200, json={"items": [item("b", 100)]})

    with client(handler) as c:
        rows, complete = sync.read_stream(c, "me", "/tag/global.read", "read", "now", 200, 10, Mock(), "browser-cache")
    assert complete and sizes == ["50", "250"]
    assert [row["id"] for row in rows] == ["a"]


def test_incomplete_incremental_run_never_advances_archive(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    root = tmp_path / "archive"
    root.mkdir()
    old = {"account": "me", "observed_at": "2026-12-14T00:00:00+00:00"}
    snapshot = root / "snapshot.json"
    snapshot.write_text(json.dumps(old))
    monkeypatch.setattr(sync, "load_dotenv", lambda *a, **kw: None)
    trace = Mock(cache_dir=tmp_path / "cache", events_path=tmp_path / "events.jsonl")
    monkeypatch.setattr(sync.obs, "new_run", lambda *a, **kw: trace)
    monkeypatch.setattr(sync, "capture", Mock(side_effect=sync.SyncError("Incomplete incremental history; archive unchanged.")))
    result = CliRunner().invoke(sync.app, ["--root", str(root), "--no-browser"])
    assert result.exit_code == 1
    assert "🔴" in result.output
    assert json.loads(snapshot.read_text()) == old
    assert list(root.iterdir()) == [snapshot]
    trace.finish.assert_called_once_with({"status": "error"})
