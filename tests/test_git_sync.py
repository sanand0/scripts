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


def test_actionable_reporting(capsys):
    assert sync.recommend("some repo", "dirty-checkout", "graphene") == (
        "Graphene: uncommitted changes. git -C ~/code/'some repo' status"
    )
    assert sync.recommend("scripts", "dirty-checkout", "plutonium") == (
        "Plutonium: uncommitted changes. git -C C:/code/scripts status"
    )
    assert sync.recommend("scripts", "github-changed-during-sync; retry") == (
        "Changed during sync. git sync --apply scripts"
    )
    assert "review" in sync.recommend("scripts", "merge-conflict", "graphene").lower()
    assert "secret.example" not in sync.recommend("scripts", "git fetch: fatal: https://secret.example")
    sync.row("🟡", "a", "git sync --apply a", 12)
    sync.row("🔴", "long-repo", "Check changes", 12)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].index("git sync") == lines[1].index("Check changes")
    assert "repo=" not in "\n".join(lines)


def test_parallel_reports_results_before_return():
    seen = []
    result = sync.parallel(lambda n: (str(n), n * 2), [1, 2, 3],
                           lambda name, value: seen.append((name, value)))
    assert dict(seen) == result == {"1": 2, "2": 4, "3": 6}


def test_scan_reports_commands_and_blockers_without_applying(tmp_path, monkeypatch, capsys):
    import sys

    (tmp_path / "code").mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["git-sync", "ready", "dirty", "same"])
    names = ["ready", "dirty", "same"]
    tip = "a" * 40
    old = "b" * 40

    def fake_worker(op, items, side):
        if op == "inventory":
            return {
                name: dict(branch="main", head=old if side == "plutonium" and name != "same" else tip,
                           remote="origin", url="sanand0/" + name)
                for name in names
            }
        assert op == "check", "read-only scan must not apply"
        return {name: {"error": "dirty-checkout"} if name == "dirty" and side == "plutonium" else {"ok": True}
                for name, info, target in items}

    monkeypatch.setattr(sync, "worker", lambda root, op, items, on_result=None: fake_worker(op, items, "graphene"))
    monkeypatch.setattr(sync, "remote_worker", lambda command, op, items, on_result=None: fake_worker(op, items, "plutonium"))
    monkeypatch.setattr(sync, "github_tips", lambda urls: {url: ("main", tip) for url in urls})
    assert sync.main() == 0
    output = capsys.readouterr().out
    assert "git sync --apply ready" in output
    assert "git -C C:/code/dirty status" in output
    assert "git sync --apply dirty" not in output
    assert "1 in sync · 1 to sync · 1 need attention" in output
    assert tip not in output and old not in output and "repo=" not in output


def test_github_access_instruction_names_machine_and_repo():
    assert sync.recommend("pinterest", "github-default-unavailable", "graphene", "gramener/pinterest") == (
        "Graphene: GitHub repo unavailable. gh repo view gramener/pinterest --json defaultBranchRef"
    )


@pytest.mark.parametrize("tty", [True, False])
def test_scan_progress_terminal_and_pipe(monkeypatch, tty):
    import io

    class Output(io.StringIO):
        def isatty(self):
            return tty

    stream = Output()
    monkeypatch.setattr("sys.stdout", stream)
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setattr(sync.shutil, "get_terminal_size", lambda: __import__("os").terminal_size((80, 24)))
    scan = sync.ScanProgress()
    scan.finish("Graphene", 328)
    scan.finish("Plutonium", 266)
    scan.close()
    sync.say("Results")
    output = stream.getvalue()
    assert "328" in output and "266" in output
    assert ("\r" in output) == tty
    assert output.endswith("\nResults\n")
    if tty:
        assert output.count("\n") == 2
    else:
        assert "\x1b" not in output


def test_long_repo_wraps_only_on_terminal(monkeypatch, capsys):
    name = "long-repository-name"
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    sync.row("🔴", name, "Review", 12)
    assert capsys.readouterr().out == f"🔴 {name}\n{' ' * 17}Review\n"
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    sync.row("🔴", name, "Review", 12)
    assert capsys.readouterr().out == f"🔴 {name}  Review\n"


def test_branch_and_tag_same_name(repos):
    a, b, remote, base = repos
    git(a, "tag", "main")
    assert sync.repo_info(a)["branch"] == "main"


def test_missing_details_local_and_occupied(repos, tmp_path):
    a, b, remote, base = repos
    assert sync.missing_details(a)["kind"] == "repo"
    assert sync.missing_details(a)["dirty"] is False
    (a / "new").write_text("local")
    assert sync.missing_details(a)["dirty"] is True
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    assert sync.missing_details(occupied) == {"kind": "occupied"}
    assert sync.missing_details(tmp_path / "missing") == {"kind": "absent"}


def test_missing_recommendations():
    published = dict(kind="repo", branch="main", head="abc", url="sanand0/example",
                     tracking="main", remote="origin", dirty=False, unique=0)
    absent = {"kind": "absent"}
    tips = {"sanand0/example": ("main", "abc")}
    msg = sync.missing_message("example", published, absent, tips)
    assert "Graphene only" in msg and "Plutonium:" in msg
    assert "git clone -- git@github.com:sanand0/example.git C:/code/example" in msg
    assert "git clone" not in sync.missing_message("example", dict(published, dirty=True), absent, tips)
    assert "local commits" in sync.missing_message("example", dict(published, unique=2), absent, tips)
    assert "occupied" in sync.missing_message("example", published, {"kind": "occupied"}, tips)
    assert "no remote" in sync.missing_message("example", dict(published, remote="", url=""), absent, tips)
    assert "different repositories" in sync.missing_message("example", published, dict(published, url="other/example"), tips)
    assert "worktree" in sync.missing_message("example", published, {"kind": "worktree"}, tips)
    assert "Plutonium only" in sync.missing_message("example", absent, published, tips)


def test_bare_repo_name_prefers_code_root(tmp_path, monkeypatch):
    root = tmp_path / "code"
    cwd = root / "scripts"
    cwd.mkdir(parents=True)
    (cwd / "prompts").mkdir()
    (root / "prompts").mkdir()
    monkeypatch.chdir(cwd)
    assert sync.resolve_repo(root, "prompts") == root / "prompts"
    assert sync.resolve_repo(root, "./prompts") == cwd / "prompts"
    assert sync.resolve_repo(root, ".") == cwd


def test_read_only_check_rejects_known_third_party_publication(repos, monkeypatch):
    a, b, remote, base = repos
    commit(a, "local", "local")
    monkeypatch.setattr(sync, "github_url", lambda url: "someone/test")
    result = sync.worker(a.parent, "check", [(a.name, sync.repo_info(a), base)])
    assert "publication disabled" in result[a.name]["error"]
    assert git(remote, "rev-parse", "main") == base
