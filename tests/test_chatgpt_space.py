"""Offline regression tests for chatgpt-space download fallback and sync error resilience."""
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
loader = importlib.machinery.SourceFileLoader("chatgpt_space", str(ROOT / "chatgpt-space"))
spec = importlib.util.spec_from_loader(loader.name, loader)
cs = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = cs
loader.exec_module(cs)


def make_client(backend_handler, web_handler=None, *, cookies=None):
    b_client = httpx.Client(headers={"Authorization": "Bearer tok"}, transport=httpx.MockTransport(backend_handler))
    w_client = httpx.Client(transport=httpx.MockTransport(web_handler or (lambda req: httpx.Response(404))))
    return cs.SpaceClient("tok", cookies=cookies, client=b_client, web_client=w_client)


def test_download_bytes_project_content_fallback():
    seen_web_headers = []

    def backend(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/download_url"):
            return httpx.Response(200, json={"download_url": "https://chatgpt.com/backend-api/estuary/content?id=file_1&sig=abc"})
        if req.url.path == "/backend-api/estuary/content":
            return httpx.Response(404, json={"detail": "File link not found."})
        if req.url.path.endswith("/content_url"):
            return httpx.Response(200, json={"content_url": "/api/library/files/libfile_1/project-content?file_id=file_1"})
        raise AssertionError(f"unexpected backend URL: {req.url}")

    def web(req: httpx.Request) -> httpx.Response:
        seen_web_headers.append(dict(req.headers))
        assert str(req.url) == "https://chatgpt.com/api/library/files/libfile_1/project-content?file_id=file_1"
        assert "session-token.0=s0" in req.headers.get("cookie", "")
        assert "authorization" not in req.headers
        return httpx.Response(200, content=b"# Chapter 12\n", headers={"etag": 'W/"123"'})

    c = make_client(backend, web, cookies={"__Secure-next-auth.session-token.0": "s0"})
    try:
        data, etag = c.download_bytes("libfile_1")
        assert data == b"# Chapter 12\n"
        assert etag == 'W/"123"'
        assert len(seen_web_headers) == 1
    finally:
        c.close()


def test_download_bytes_external_content_url_fallback():
    def backend(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/download_url"):
            return httpx.Response(404)
        if req.url.path.endswith("/content_url"):
            return httpx.Response(200, json={"content_url": "https://blob.oaiusercontent.com/files/raw?sig=xyz"})
        raise AssertionError(f"unexpected backend URL: {req.url}")

    def web(req: httpx.Request) -> httpx.Response:
        assert "authorization" not in req.headers
        return httpx.Response(200, content=b"blob-bytes")

    c = make_client(backend, web)
    try:
        data, _ = c.download_bytes("libfile_2")
        assert data == b"blob-bytes"
    finally:
        c.close()


def test_download_bytes_project_content_requires_cookies():
    def backend(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/download_url"):
            return httpx.Response(200, json={"download_url": "https://chatgpt.com/backend-api/estuary/content?id=file_1"})
        if req.url.path == "/backend-api/estuary/content":
            return httpx.Response(404)
        if req.url.path.endswith("/content_url"):
            return httpx.Response(200, json={"content_url": "/api/library/files/libfile_1/project-content?file_id=file_1"})
        raise AssertionError(f"unexpected backend URL: {req.url}")

    c = make_client(backend, cookies=None)
    try:
        with pytest.raises(cs.AuthError, match="session cookies missing"):
            c.download_bytes("libfile_1")
    finally:
        c.close()


def test_download_bytes_both_fail_raises_concise_sync_error():
    def backend(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/download_url"):
            return httpx.Response(200, json={"download_url": "https://chatgpt.com/backend-api/estuary/content?id=file_1&sig=secret"})
        return httpx.Response(404, json={"detail": "Not found"})

    c = make_client(backend)
    try:
        with pytest.raises(cs.SyncError, match=r"^download failed \(HTTP 404\) for libfile_1$"):
            c.download_bytes("libfile_1")
    finally:
        c.close()


def test_run_sync_refreshes_cookies_and_continues_after_per_file_error(tmp_path, monkeypatch):
    local_dir = tmp_path / "space"
    cache_dir = tmp_path / "cache"
    cfg = tmp_path / "rules.json"
    cfg.write_text(json.dumps([{"remote": "/", "local": str(local_dir), "mode": "pull", "index": False}]))

    remote_files = [
        {"id": "lib_bad", "file_id": "f_bad", "file_name": "a_broken.md", "directory_id": "root", "updated_at": "2026-12-20T01:00:00Z", "state": "ready", "access_kind": "owned"},
        {"id": "lib_proj", "file_id": "f_proj", "file_name": "b_project.md", "directory_id": "root", "updated_at": "2026-12-20T02:00:00Z", "state": "ready", "access_kind": "owned"},
        {"id": "lib_ok", "file_id": "f_ok", "file_name": "c_ok.txt", "directory_id": "root", "updated_at": "2026-12-20T03:00:00Z", "state": "ready", "access_kind": "owned"},
    ]

    refresh_calls = []

    def fake_get_token(cdir, cdp, *, force_refresh=False, no_browser=False):
        if force_refresh:
            refresh_calls.append(True)
            return {"access_token": "tok2", "cookies": {"__Secure-next-auth.session-token.0": "fresh"}}
        return {"access_token": "tok1"}

    class FakeClient:
        def __init__(self, token, *, cookies=None, **_):
            self.cookies = dict(cookies or {})

        def close(self):
            pass

        def usage(self):
            return {"used_bytes": 100, "allowed_bytes": 1000}

        def root_dir_id(self):
            return "root"

        def list_dirs(self, _):
            return {"/": "root"}

        def list_files(self, **_):
            return remote_files, True

        def list_trashed_ids(self):
            return set()

        def download_bytes(self, lid):
            if lid == "lib_bad":
                raise cs.SyncError("download failed (HTTP 404) for lib_bad")
            if lid == "lib_proj":
                if not self.cookies:
                    raise cs.AuthError("ChatGPT session cookies missing")
                return b"project-body", None
            return b"ok-body", None

    monkeypatch.setattr(cs, "get_token", fake_get_token)
    monkeypatch.setattr(cs, "SpaceClient", FakeClient)

    with pytest.raises(cs.typer.Exit) as exc_info:
        cs.run_sync(
            apply=True, dry_run=False, delete=False, refresh=False,
            glob=None, since=None, quiet=True, verbose=False, fmt="text",
            config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
        )
    assert exc_info.value.exit_code == 1
    assert refresh_calls == [True]
    # Both b_project.md and c_ok.txt succeeded despite a_broken.md failing!
    assert (local_dir / "b_project.md").read_bytes() == b"project-body"
    assert (local_dir / "c_ok.txt").read_bytes() == b"ok-body"
    assert not (local_dir / "a_broken.md").exists()

    db = cs.StateDB(cache_dir)
    try:
        assert db.get_meta("last_run_had_errors") == "1"
        assert db.get_meta("last_remote_watermark") is None
    finally:
        db.close()

    # Fix a_broken.md and re-run: watermark should advance and last_run_had_errors clear.
    FakeClient.download_bytes = lambda self, lid: (b"now-fixed", None) if lid == "lib_bad" else (b"ok", None)
    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    assert (local_dir / "a_broken.md").read_bytes() == b"now-fixed"
    db = cs.StateDB(cache_dir)
    try:
        assert db.get_meta("last_run_had_errors") == "0"
        assert db.get_meta("last_remote_watermark") == "2026-12-20T03:00:00Z"
    finally:
        db.close()


def test_download_bytes_415_raises_unsupported_media_error():
    def backend(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/download_url"):
            return httpx.Response(200, json={"download_url": "https://chatgpt.com/backend-api/estuary/content?id=file_js"})
        if req.url.path.endswith("/content_url"):
            return httpx.Response(200, json={"content_url": "https://chatgpt.com/backend-api/estuary/content?id=file_js&p=fsns"})
        if req.url.path == "/backend-api/estuary/content":
            return httpx.Response(415, text="Unsupported Media Type")
        raise AssertionError(f"unexpected backend URL: {req.url}")

    c = make_client(backend)
    try:
        with pytest.raises(cs.UnsupportedMediaError, match=r"^download failed \(HTTP 415\) for libfile_js$"):
            c.download_bytes("libfile_js")
    finally:
        c.close()


def test_run_sync_archived_locally_updates_db_without_typeerror(tmp_path, monkeypatch):
    local_dir = tmp_path / "space"
    local_dir.mkdir()
    kept = local_dir / "kept.png"
    kept.write_bytes(b"png-bytes")
    cache_dir = tmp_path / "cache"
    cfg = tmp_path / "rules.json"
    cfg.write_text(json.dumps([{"remote": "/", "local": str(local_dir), "mode": "pull", "index": False}]))

    st = kept.stat()
    db = cs.StateDB(cache_dir)
    try:
        db.upsert_item(
            rule="/", rel_local="kept.png", rel_remote="kept.png",
            libfile_id="lib_gone", file_id="f_gone",
            remote_updated_at="2026-12-20T01:00:00Z", remote_size=9,
            local_mtime_ns=st.st_mtime_ns, local_size=st.st_size,
            local_sha256=cs.bytes_sha256(b"png-bytes"),
            archived_locally=0, last_synced_at="2026-12-20T01:00:00Z",
        )
    finally:
        db.close()

    class FakeClient:
        def __init__(self, *_a, **_kw):
            pass
        def close(self): pass
        def usage(self): return {"used_bytes": 0, "allowed_bytes": 1000}
        def root_dir_id(self): return "root"
        def list_dirs(self, _): return {"/": "root"}
        def list_files(self, **_): return [], True
        def list_trashed_ids(self): return set()

    monkeypatch.setattr(cs, "get_token", lambda *_a, **_kw: {"access_token": "tok"})
    monkeypatch.setattr(cs, "SpaceClient", FakeClient)

    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    assert kept.read_bytes() == b"png-bytes"
    db = cs.StateDB(cache_dir)
    try:
        row = db.find_by_local("/", "kept.png")
        assert row is not None
        assert row["archived_locally"] == 1
        assert row["local_sha256"] == cs.bytes_sha256(b"png-bytes")
    finally:
        db.close()

    # Re-run remains a clean no-op
    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    assert kept.exists()


def test_run_sync_marks_415_unreadable_and_skips_subsequent_runs(tmp_path, monkeypatch, capsys):
    local_dir = tmp_path / "space"
    cache_dir = tmp_path / "cache"
    cfg = tmp_path / "rules.json"
    cfg.write_text(json.dumps([{"remote": "/", "local": str(local_dir), "mode": "pull", "index": False}]))

    remote_files = [
        {"id": "lib_js", "file_id": "f_js", "file_name": "script.js", "directory_id": "root", "updated_at": "2026-05-04T21:37:21Z", "state": "ready", "access_kind": "owned"},
        {"id": "lib_ok", "file_id": "f_ok", "file_name": "ok.txt", "directory_id": "root", "updated_at": "2026-12-20T03:00:00Z", "state": "ready", "access_kind": "owned"},
    ]
    calls = []

    class FakeClient:
        def __init__(self, *_a, **_kw):
            pass
        def close(self): pass
        def usage(self): return {"used_bytes": 100, "allowed_bytes": 1000}
        def root_dir_id(self): return "root"
        def list_dirs(self, _): return {"/": "root"}
        def list_files(self, **_): return list(remote_files), True
        def list_trashed_ids(self): return set()
        def download_bytes(self, lid):
            calls.append(lid)
            if lid == "lib_js":
                raise cs.UnsupportedMediaError("download failed (HTTP 415) for lib_js")
            return b"ok-body", None

    monkeypatch.setattr(cs, "get_token", lambda *_a, **_kw: {"access_token": "tok"})
    monkeypatch.setattr(cs, "SpaceClient", FakeClient)

    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    err = capsys.readouterr().err
    assert "🟡 /script.js: skipped (HTTP 415 Unsupported Media Type" in err
    assert "//script.js" not in err
    assert (local_dir / "ok.txt").read_bytes() == b"ok-body"
    assert not (local_dir / "script.js").exists()

    db = cs.StateDB(cache_dir)
    try:
        assert db.is_unreadable("lib_js", "2026-05-04T21:37:21Z")
        assert db.get_meta("last_run_had_errors") == "0"
        assert db.get_meta("last_remote_watermark") == "2026-12-20T03:00:00Z"
    finally:
        db.close()

    # Second run skips script.js without hitting download_bytes
    calls.clear()
    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    assert calls == []
    err2 = capsys.readouterr().err
    assert "🟡" not in err2
    assert "🔴" not in err2
    assert "script.js" not in err2

    # If the remote file gets a newer updated_at and becomes readable, it downloads
    remote_files[0] = {**remote_files[0], "updated_at": "2026-12-21T01:00:00Z"}
    FakeClient.download_bytes = lambda self, lid: (b"console.log(1)\n", None)
    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    assert (local_dir / "script.js").read_bytes() == b"console.log(1)\n"


def test_list_trashed_ids_caps_limit_at_50_and_paginates():
    bodies = []

    def backend(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/backend-api/files/library/trash"
        body = json.loads(req.content)
        bodies.append(body)
        assert body["limit"] <= 50
        if "cursor" not in body:
            return httpx.Response(200, json={"items": [{"node": {"id": "lib_t1"}}], "cursor": "p2"})
        assert body["cursor"] == "p2"
        return httpx.Response(200, json={"items": [{"node": {"id": "lib_t2"}}], "cursor": None})

    c = make_client(backend)
    try:
        assert c.list_trashed_ids(limit=100) == {"lib_t1", "lib_t2"}
        assert bodies == [
            {"limit": 50, "include_files": True},
            {"limit": 50, "include_files": True, "cursor": "p2"},
        ]
    finally:
        c.close()


def test_format_error_includes_path_and_validation_detail():
    req = httpx.Request("POST", "https://chatgpt.com/backend-api/files/library/trash")
    resp = httpx.Response(422, request=req, json={"detail": [{"msg": "Input should be less than or equal to 50"}]})
    exc = httpx.HTTPStatusError("422 Unprocessable Entity", request=req, response=resp)
    msg = cs.format_error(exc)
    assert "HTTP 422" in msg
    assert "/backend-api/files/library/trash" in msg
    assert "less than or equal to 50" in msg


def test_run_sync_incremental_calls_trash_and_archives_without_error(tmp_path, monkeypatch):
    local_dir = tmp_path / "space"
    local_dir.mkdir()
    kept = local_dir / "trashed.png"
    kept.write_bytes(b"png")
    cache_dir = tmp_path / "cache"
    cfg = tmp_path / "rules.json"
    cfg.write_text(json.dumps([{"remote": "/", "local": str(local_dir), "mode": "pull", "index": False}]))

    st = kept.stat()
    db = cs.StateDB(cache_dir)
    try:
        db.set_meta("last_remote_watermark", "2026-12-20T10:00:00Z")
        db.set_meta("last_full_reconcile_at", str(1e18))
        db.set_meta("last_run_had_errors", "0")
        db.upsert_item(
            rule="/", rel_local="trashed.png", rel_remote="trashed.png",
            libfile_id="lib_trashed", file_id="f_trashed",
            remote_updated_at="2026-12-20T09:00:00Z", remote_size=3,
            local_mtime_ns=st.st_mtime_ns, local_size=st.st_size,
            local_sha256=cs.bytes_sha256(b"png"),
            archived_locally=0, last_synced_at="2026-12-20T09:00:00Z",
        )
    finally:
        db.close()

    trash_calls = []

    class FakeClient:
        def __init__(self, *_a, **_kw): pass
        def close(self): pass
        def usage(self): return {"used_bytes": 100, "allowed_bytes": 1000}
        def root_dir_id(self): return "root"
        def list_dirs(self, _): return {"/": "root"}
        def list_files(self, *, watermark=None, full=True):
            assert not full
            assert watermark == "2026-12-20T10:00:00Z"
            return [], False
        def list_trashed_ids(self, *, limit=50):
            trash_calls.append(limit)
            assert limit <= 50
            return {"lib_trashed"}

    monkeypatch.setattr(cs, "get_token", lambda *_a, **_kw: {"access_token": "tok"})
    monkeypatch.setattr(cs, "SpaceClient", FakeClient)

    cs.run_sync(
        apply=True, dry_run=False, delete=False, refresh=False,
        glob=None, since=None, quiet=True, verbose=False, fmt="text",
        config=cfg, cache_dir=cache_dir, cdp="http://localhost:9222", no_browser=False,
    )
    assert trash_calls == [50]
    db = cs.StateDB(cache_dir)
    try:
        assert db.find_by_local("/", "trashed.png")["archived_locally"] == 1
    finally:
        db.close()
