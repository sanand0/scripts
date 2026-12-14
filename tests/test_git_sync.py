"""Exercise reconciliation with real repositories, not mocked git commands."""
import importlib.machinery
import importlib.util
import subprocess
from pathlib import Path

import pytest

loader = importlib.machinery.SourceFileLoader("git_sync", str(Path(__file__).resolve().parents[1] / "git-sync"))
spec = importlib.util.spec_from_loader(loader.name, loader)
sync = importlib.util.module_from_spec(spec)
loader.exec_module(sync)


def git(path, *args):
    return subprocess.check_output(["git", *args], cwd=path, text=True, stderr=subprocess.STDOUT).strip()


def commit(path, name, value):
    (path / name).write_text(value)
    git(path, "add", name)
    git(path, "commit", "-m", name)
    return git(path, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", "--initial-branch=main", str(remote))
    a = tmp_path / "a"
    b = tmp_path / "b"
    git(tmp_path, "clone", str(remote), str(a))
    for p in [a]:
        git(p, "config", "user.name", "Test")
        git(p, "config", "user.email", "test@example.com")
    commit(a, ".gitignore", "ignored\n")
    base = commit(a, "base", "base")
    git(a, "push", "-u", "origin", "main")
    git(tmp_path, "clone", str(remote), str(b))
    git(b, "config", "user.name", "Test")
    git(b, "config", "user.email", "test@example.com")
    # Local bare remote stands in for a validated GitHub URL.
    monkeypatch.setattr(sync, "github_url", lambda url: "sanand0/test")
    return a, b, remote, base


def reconcile(p, target):
    info = sync.repo_info(p)
    return sync.reconcile(p, info, target)


def test_ahead_and_behind(repos):
    a, b, remote, base = repos
    tip = commit(a, "new", "new")
    assert reconcile(a, base)["head"] == tip
    assert reconcile(b, tip)["head"] == tip
    assert git(remote, "rev-parse", "main") == tip
    assert git(b, "status", "--porcelain") == ""


def test_independent_commits_linear_and_backup(repos):
    a, b, remote, base = repos
    one = commit(a, "a", "a")
    two = commit(b, "b", "b")
    reconcile(a, base)
    result = reconcile(b, one)
    assert result["action"] == "rebased+pushed"
    tip = result["head"]
    assert git(b, "rev-parse", "HEAD^") == one
    assert git(b, "rev-parse", f"refs/git-sync/backup/{two}") == two
    assert git(b, "show", "HEAD:a") == "a"
    assert git(b, "show", "HEAD:b") == "b"
    assert reconcile(a, tip)["head"] == tip


def test_amended_commit_no_information_loss(repos):
    a, b, remote, base = repos
    published = commit(a, "a", "a")
    git(a, "push")
    git(b, "pull", "--ff-only")
    (b / "b").write_text("extra")
    git(b, "add", "b")
    git(b, "commit", "--amend", "--no-edit")
    original = git(b, "rev-parse", "HEAD")
    expected = git(b, "rev-parse", "HEAD^{tree}")
    result = reconcile(b, published)
    assert git(b, "rev-parse", "HEAD^{tree}") == expected
    assert git(b, "rev-parse", "HEAD^") == published
    assert git(b, "rev-parse", f"refs/git-sync/backup/{original}") == original
    assert result["action"] == "rebased+pushed"


def test_conflict_preserves_both_sides(repos):
    a, b, remote, base = repos
    one = commit(a, "base", "one")
    two = commit(b, "base", "two")
    reconcile(a, base)
    with pytest.raises(sync.Blocked, match="conflict"):
        reconcile(b, one)
    assert git(b, "rev-parse", "HEAD") == two
    assert git(remote, "rev-parse", "main") == one
    assert git(b, "status", "--porcelain") == ""
    assert (b / "base").read_text() == "two"


def test_ignored_file_is_not_overwritten(repos):
    a, b, remote, base = repos
    (a / "ignored").write_text("tracked")
    git(a, "add", "-f", "ignored")
    git(a, "commit", "-m", "track ignored")
    one = git(a, "rev-parse", "HEAD")
    git(a, "push")
    two = commit(b, "b", "b")
    (b / "ignored").write_text("precious")
    with pytest.raises(sync.Blocked, match="ignored"):
        reconcile(b, one)
    assert (b / "ignored").read_text() == "precious"
    assert git(b, "rev-parse", "HEAD") == two


def test_dirty_and_stale_snapshot(repos):
    a, b, remote, base = repos
    info = sync.repo_info(a)
    (a / "base").write_text("dirty")
    with pytest.raises(sync.Blocked, match="dirty"):
        sync.preflight(a, info)
    git(a, "restore", "base")
    commit(a, "later", "later")
    with pytest.raises(sync.Blocked, match="changed"):
        sync.preflight(a, info)


def test_remote_rewrite_remains_blocked_on_retry(repos):
    a, b, remote, base = repos
    one = commit(a, "a", "a")
    git(a, "push")
    git(b, "pull", "--ff-only")
    git(a, "reset", "--hard", base)
    rewritten = commit(a, "other", "other")
    git(a, "push", "--force")
    for _ in range(2):
        with pytest.raises(sync.Blocked, match="rewritten"):
            reconcile(b, rewritten)
        assert git(b, "rev-parse", "origin/main") == one
        assert git(b, "rev-parse", "HEAD") == one


def test_feature_branch_not_managed(repos):
    a, b, remote, base = repos
    git(a, "switch", "-c", "feature")
    assert sync.repo_info(a) is None


def test_unpublished_merge_is_not_pushed(repos):
    a, b, remote, base = repos
    git(a, "switch", "-c", "feature")
    commit(a, "feature", "feature")
    git(a, "switch", "main")
    commit(a, "main-file", "main")
    git(a, "merge", "--no-ff", "feature", "-m", "merge")
    old = git(a, "rev-parse", "HEAD")
    with pytest.raises(sync.Blocked, match="unpublished-merge"):
        reconcile(a, base)
    assert git(remote, "rev-parse", "main") == base
    assert git(a, "rev-parse", "HEAD") == old


def test_third_party_can_fast_forward_but_not_push(repos, monkeypatch):
    a, b, remote, base = repos
    tip = commit(a, "new", "new")
    git(a, "push")
    monkeypatch.setattr(sync, "github_url", lambda url: "someone/test")
    assert reconcile(b, tip)["action"] == "fast-forward"
    local = commit(b, "local", "local")
    with pytest.raises(sync.Blocked, match="publication disabled"):
        reconcile(b, tip)
    assert git(remote, "rev-parse", "main") == tip
    assert git(b, "rev-parse", "HEAD") == local


def test_github_advanced_after_scan(repos):
    a, b, remote, base = repos
    tip = commit(a, "new", "new")
    git(a, "push")
    with pytest.raises(sync.Blocked, match="github-changed"):
        reconcile(b, base)
    assert git(b, "rev-parse", "HEAD") == base
    assert git(remote, "rev-parse", "main") == tip
