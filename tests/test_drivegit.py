"""Offline end-to-end drivegit tests using rclone's local backend."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "drivegit"


class DriveGitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "local"
        self.remote = Path(self.tmp.name) / "remote"
        self.root.mkdir()
        self.remote.mkdir()

    def cmd(self, *args, cwd=None, ok=True):
        result = subprocess.run([str(CLI), *args], cwd=cwd or self.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout+result.stderr)
        return result.stdout

    def file(self, path, value, remote=False):
        p = (self.remote if remote else self.root) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value)
        return p

    def init(self):
        self.cmd("init", str(self.remote))

    def test_publish_immutable_snapshot_from_nested_repo(self):
        self.file("project/.gitignore", "data/\n")
        subprocess.run(["git", "init", "-q", str(self.root/"project")], check=True)
        self.file("project/data/private", "private")
        self.file("project/.env", "secret")
        self.file("project/.venv/dependency", "dependency")
        report = self.file("project/report.txt", "committed")
        self.init()
        self.cmd("add", ".", cwd=report.parent)
        self.cmd("commit", "-m", "report")
        report.write_text("working")
        self.cmd("push", "--dry-run", cwd=report.parent)
        self.assertFalse((self.remote/"project/report.txt").exists())
        self.cmd("push", cwd=report.parent)
        self.assertEqual((self.remote/"project/report.txt").read_text(), "committed")
        self.assertFalse((self.remote/"project/.env").exists())
        self.assertFalse((self.remote/"project/.git").exists())
        self.assertFalse((self.remote/"project/data").exists())
        self.assertFalse((self.remote/"project/.venv").exists())

    def test_pull_conflict_resolution_and_prune(self):
        self.file("adopted.txt", "same")
        self.file("adopted.txt", "same", remote=True)
        self.file("incoming.txt", "incoming", remote=True)
        self.init()
        self.cmd("pull")
        self.assertEqual((self.root/"incoming.txt").read_text(), "incoming")
        f = self.file("report", "first")
        self.cmd("add", "report")
        self.cmd("commit", "-m", "first")
        self.cmd("push")
        f.write_text("ours")
        self.file("report", "theirs", remote=True)
        self.cmd("add", "report")
        self.cmd("commit", "-m", "ours")
        self.cmd("push", ok=False)
        self.cmd("pull", ok=False)
        self.assertEqual(f.read_text(), "ours")
        self.assertEqual((self.remote/"report").read_text(), "theirs")
        self.cmd("resolve", "--ours", "report")
        self.cmd("commit", "-m", "resolve")
        self.cmd("push")
        self.assertEqual((self.remote/"report").read_text(), "ours")
        self.file("report", "external", remote=True)
        f.write_text("uncommitted")
        self.cmd("resolve", "--theirs", "report")
        self.assertEqual(f.read_text(), "external")
        self.assertTrue(any(p.read_text()=="uncommitted" for p in
                            (self.root/".drivegit/conflicts").rglob("report")))
        f.unlink()
        self.cmd("add", "report")
        self.cmd("commit", "-m", "delete")
        self.cmd("push")
        self.assertTrue((self.remote/"report").exists())
        self.cmd("push", "--prune")
        self.assertFalse((self.remote/"report").exists())
        (self.root/"adopted.txt").unlink()
        self.cmd("add", "adopted.txt")
        self.cmd("commit", "-m", "not owned")
        self.cmd("push", "--prune", ok=False)
        self.assertTrue((self.remote/"adopted.txt").exists())

    def test_status_actionable_summary(self):
        self.file("same.txt", "same")
        self.file("same.txt", "same", remote=True)
        self.init()
        status = self.cmd("status")
        self.assertIn("🟢 Working", status)
        self.assertIn("🟢 Sync", status)
        self.assertNotIn("Reading remote inventory", status)
        self.assertNotIn("same.txt", status)
        self.file("new.txt", "new")
        status = self.cmd("status")
        self.assertIn("🟡 Working", status)
        self.assertIn("drivegit status --files working", status)
        self.assertNotIn("new.txt", status)
        self.assertIn("new.txt", self.cmd("status", "--files", "working"))
        self.file("same.txt", "external", remote=True)
        self.assertIn("1 incoming · drivegit sync", self.cmd("status"))
        self.file("same.txt", "local edit")
        status = self.cmd("status", "--files", "conflicts")
        self.assertIn("🔴 Conflicts", status)
        self.assertIn("same.txt", status)
        self.assertNotIn("new.txt", status)
        self.assertIn("drivegit resolve --ours", status)

    def test_status_remote_deletion_and_already_uploaded_commit(self):
        self.file("same.txt", "same")
        self.file("same.txt", "same", remote=True)
        self.init()
        (self.remote/"same.txt").unlink()
        self.assertIn("🔴 Conflicts", self.cmd("status"))
        self.assertIn("same.txt", self.cmd("status", "--files", "conflicts"))
        self.file("same.txt", "same", remote=True)
        self.file("same.txt", "new")
        self.cmd("add", "same.txt")
        self.cmd("commit", "-m", "new")
        self.file("same.txt", "new", remote=True)
        status = self.cmd("status")
        self.assertIn("1 outgoing, 0 incoming · drivegit sync", status)
        self.assertNotIn("🔴 Conflicts", status)

    def test_sync_and_clean(self):
        self.file("old.txt", "old")
        self.file("old.txt", "old", remote=True)
        self.init()
        self.file("outgoing.txt", "outgoing")
        self.cmd("add", "outgoing.txt")
        self.cmd("commit", "-m", "outgoing")
        self.file("incoming.txt", "incoming", remote=True)
        self.cmd("sync", "--dry-run")
        self.assertFalse((self.root/"incoming.txt").exists())
        self.assertFalse((self.remote/"outgoing.txt").exists())
        self.cmd("sync")
        self.assertEqual((self.root/"incoming.txt").read_text(), "incoming")
        self.assertEqual((self.remote/"outgoing.txt").read_text(), "outgoing")
        self.assertIn("🟢 Sync", self.cmd("status", "--refresh"))
        self.file(".gitignore", "old.txt\n")
        self.cmd("clean", "--dry-run")
        self.assertTrue((self.remote/"old.txt").exists())
        self.cmd("clean")
        self.assertFalse((self.remote/"old.txt").exists())
        self.assertTrue((self.root/"old.txt").exists())
        self.file("old.txt", "different", remote=True)
        self.cmd("clean", ok=False)
        self.assertTrue((self.remote/"old.txt").exists())

    def test_local_hash_cache_detects_same_size_edit(self):
        f = self.file("file", "one")
        self.file("file", "one", remote=True)
        self.init()
        self.cmd("status")
        st = f.stat()
        f.write_text("two")
        os.utime(f,ns=(st.st_atime_ns,st.st_mtime_ns))
        self.assertIn("1 modified",self.cmd("status"))
        self.assertIn("1 modified",self.cmd("status","--refresh"))

    def test_symlinks_and_keys(self):
        outside = Path(self.tmp.name)/"outside"
        outside.write_text("secret")
        (self.root/"symlink").symlink_to(outside)
        self.file("bad.txt", "AIza"+"A"*35)
        self.init()
        self.cmd("add", "bad.txt", ok=False)
        (self.root/"bad.txt").unlink()
        self.cmd("add", ".")
        self.cmd("commit", "-m", "nothing")
        self.cmd("push")
        self.assertFalse((self.remote/"symlink").exists())


if __name__ == "__main__":
    unittest.main()
