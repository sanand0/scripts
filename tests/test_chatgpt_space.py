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
