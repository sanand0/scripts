"""Exercise both transports against an isolated phone filesystem, never a real phone."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


def load(name):
    loader = importlib.machinery.SourceFileLoader(name, str(Path(__file__).parents[1] / name))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


sync = load("phonesync")
music = load("phonemusic")

# Emulate only the SSH connection; run real shell commands, Python, tar and rsync
# against local fixture files. Assert that every call requires strict host checks.
SSH = r'''#!/usr/bin/python3
import os, shlex, subprocess, sys
args = sys.argv[1:]
assert 'StrictHostKeyChecking=yes' in args and 'BatchMode=yes' in args
i = args.index('test-phone')
cmd = args[i+1:]
root = os.environ['TEST_PHONE_ROOT']
if len(cmd) == 1:
    cmd = shlex.split(cmd[0])
if cmd[:2] == ['bash', '-c']:
    inner = cmd[2]
    parts = shlex.split(inner)
    if parts[0] == 'tar':
        names = [p.lstrip('/') for p in parts[parts.index('--')+1:]]
        os.chdir(root)
        os.execvp('tar', ['tar', '-cf', '-', '--', *names])
    translated = inner.replace('/sdcard', root + '/sdcard')
    if 'os.walk(' in inner or inner.startswith('if [ -d '):
        p = subprocess.run(['bash', '-c', translated], stdout=subprocess.PIPE)
        sys.stdout.buffer.write(p.stdout.replace(root.encode(), b''))
        sys.exit(p.returncode)
    cmd = ['bash', '-c', translated]
os.execvp(cmd[0], cmd)
'''


@unittest.skipUnless(shutil.which("rsync"), "requires rsync")
class WirelessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "ssh").write_text(SSH)
        (self.bin / "ssh").chmod(0o755)
        self.env = patch.dict(os.environ, {
            "HOME": str(self.home),
            "PATH": str(self.bin) + ":" + os.environ["PATH"],
            "TEST_PHONE_ROOT": str(self.root),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.phone = self.root / "sdcard"
        self.phone.mkdir()
        self.config = self.home / ".config/sanand-scripts/phone-ssh.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps({"host": "test-phone", "device": "device-test"}))
        self.archive = sync.default_root("device-test")
        a = sync.Archive(self.archive)
        a.manifest["device"] = {"device_id": "device-test", "user_id": 0}
        a.update_source("sms", "_id", [{"_id": 1, "body": "retained"}], "seed")
        a.update_source("shared_files", "path", [{"path": "/sdcard/Android/data/hidden", "size": 1, "mtime": 0, "readable": True}], "seed")
        a.commit({"run_id": "seed"})

    def invoke(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = sync.main(["sync", "--transport", "ssh", *args])
        return code, json.loads(out.getvalue())

    def test_file_archive_and_export(self):
        doc = self.phone / "Documents" / "a ' & 你好.txt"
        doc.parent.mkdir()
        doc.write_bytes(b"example content")
        export = doc.parent / "PhoneSync/ReadEra/backup.bak"
        export.parent.mkdir(parents=True)
        with zipfile.ZipFile(export, "w") as z:
            z.writestr("docs_1.json", json.dumps([{"uri": "sha-1:test", "data": {"doc_title": "Test"}}]))
        manifest = self.archive / "manifest.json"
        before = manifest.read_bytes()
        code, plan = self.invoke("--dry-run", "--sources", "readera", "--files", "documents")
        self.assertEqual(code, 0)
        self.assertEqual(plan["transport"], "ssh")
        self.assertEqual(manifest.read_bytes(), before)

        code, report = self.invoke("--sources", "readera", "--files", "documents")
        self.assertEqual(code, 0, report)
        self.assertEqual(report["files"]["copied"], 2)
        a = sync.Archive(self.archive)
        self.assertEqual(a.read_source("sms")["1"]["data"]["body"], "retained")
        self.assertIsNone(a.read_source("shared_files")["/sdcard/Android/data/hidden"]["_sync"]["missing_since"])
        ref = a.read_source("_files")["/sdcard/Documents/a ' & 你好.txt"]["data"]["asset"]
        self.assertEqual(a.assets.read(ref), doc.read_bytes())
        self.assertIn("book:sha-1:test", a.read_source("readera"))
        self.assertEqual(sync.verify_archive(a)["status"], "ok")

        code, report = self.invoke("--sources", "readera", "--files", "documents")
        self.assertEqual(code, 0, report)
        self.assertEqual(report["files"]["copied"], 0)
        self.assertEqual(report["files"]["unchanged"], 2)

    def test_auto_selects_only_configured_phone(self):
        with patch.object(sync.shutil, "which", return_value=None):
            args = sync.argparse.Namespace(transport="auto", serial=None, data_dir=None, device=None, timeout=5)
            backend = sync.ssh_transport(args)
            self.assertIsInstance(backend, sync.SSHFiles)
            self.assertEqual(backend.identity()["device_id"], "device-test")
            args.serial = "usb-device"
            self.assertIsNone(sync.ssh_transport(args))
            args.serial = None
            args.device = "another-device"
            with self.assertRaises(sync.SyncError):
                sync.ssh_transport(args)

    def test_unsupported_provider_does_not_reconcile(self):
        before = sync.Archive(self.archive).read_source("sms")
        code, report = self.invoke("--sources", "sms", "--files", "none")
        self.assertEqual(code, 2)
        self.assertEqual(report["sources"]["sms"]["status"], "skipped")
        self.assertEqual(sync.Archive(self.archive).read_source("sms"), before)

    def test_scheduled_events_only(self):
        local = self.home / "Music"
        local.mkdir()
        remote = self.phone / "Music"
        remote.mkdir()
        (remote / "untouched.mp3").write_bytes(b"unchanged")
        (remote / "music-events").mkdir()
        name = "2026-12-14-device.jsonl"
        event = json.dumps({"id": "event-only", "time": "2026-12-14T00:00:00+00:00"}) + "\n"
        (remote / "music-events" / name).write_text(event)
        with patch.object(music, "MUSIC", local):
            music.collect_ssh_events("test-phone")
            target = local / "music-events/phone" / name
            self.assertEqual(target.read_text(), event)
            old = target.stat().st_mtime_ns
            music.collect_ssh_events("test-phone")
            self.assertEqual(target.stat().st_mtime_ns, old)
            self.assertFalse((local / "untouched.mp3").exists())
            self.assertEqual((remote / "untouched.mp3").read_bytes(), b"unchanged")

    def test_music_dry_run_sync_and_repeat(self):
        local = self.home / "Music"
        local.mkdir()
        remote = self.root / "remote-music"
        remote.mkdir()
        song = "Song's 你好.mp3"
        (local / song).write_bytes(b"GOOD")
        (remote / song).write_bytes(b"BAD!")
        (remote / "extra.mp3").write_bytes(b"keep")
        (local / "lists").mkdir()
        (local / "lists/mix.m3u").write_text(song + "\n")
        (local / "Intro/Film").mkdir(parents=True)
        (local / "Intro/Film/Intro.mp3").write_bytes(b"intro audio")
        (local / "Intro/Film/notes.txt").write_text("not synced")
        (local / "Other").mkdir()
        (local / "Other/extra.mp3").write_bytes(b"not in sync scope")
        (local / "musicdump.csv").write_text("song\n")
        (local / "music-history.tsv").write_text("2026-12-12\tlocal\n")
        (remote / "music-history.tsv").write_text("2026-12-13\tphone\n")
        (remote / "music-events").mkdir()
        batch = "2026-12-12-device.jsonl"
        event = json.dumps({"id": "e1", "time": "2026-12-12T00:00:00+00:00"}) + "\n"
        (remote / "music-events" / batch).write_text(event)
        with patch.object(music, "MUSIC", local):
            music.sync_ssh("test-phone", False, True, folder=str(remote))
            self.assertEqual((remote / song).read_bytes(), b"BAD!")
            self.assertFalse((remote / "Intro/Film/Intro.mp3").exists())
            self.assertFalse((local / "music-events/phone" / batch).exists())
            music.sync_ssh("test-phone", False, False, folder=str(remote))
            self.assertEqual((remote / song).read_bytes(), b"GOOD")
            self.assertEqual((remote / "Intro/Film/Intro.mp3").read_bytes(), b"intro audio")
            self.assertFalse((remote / "Intro/Film/notes.txt").exists())
            self.assertFalse((remote / "Other/extra.mp3").exists())
            self.assertEqual((remote / "lists/mix.m3u").read_text(), song + "\n")
            self.assertEqual((remote / "musicdump.csv").read_text(), "song\n")
            self.assertEqual((remote / "extra.mp3").read_bytes(), b"keep")
            self.assertEqual((local / "music-history.tsv").read_bytes(), (remote / "music-history.tsv").read_bytes())
            self.assertEqual((local / "music-events/phone" / batch).read_text(), event)
            old = (remote / song).stat().st_mtime_ns
            music.sync_ssh("test-phone", False, False, folder=str(remote))
            self.assertEqual((remote / song).stat().st_mtime_ns, old)

    def test_usb_sync_copies_intro_mp3_with_relative_path(self):
        local = self.home / "Music"
        intro = local / "Intro" / "Film"
        intro.mkdir(parents=True)
        (intro / "Song.Intro 1.mp3").write_bytes(b"intro audio")
        (intro / "script.txt").write_text("not synced")
        (local / "Other").mkdir()
        (local / "Other/other.mp3").write_bytes(b"not in scope")
        (local / "musicdump.csv").write_text("song\n")
        (local / "music-history.tsv").write_text("2026-12-12\tlaptop\n")
        remote = self.root / "usb-music"
        remote.mkdir()

        def gio(*args, capture=False):
            if args[0] == "list":
                rows = [f"{p.name}\t{p.stat().st_size}\t(regular)" for p in Path(args[-1]).iterdir() if p.is_file()]
                return "\n".join(rows) + ("\n" if rows else "")
            if args[0] == "mkdir":
                Path(args[-1]).mkdir(parents=True, exist_ok=True)
                return ""
            if args[0] == "copy":
                shutil.copyfile(args[-2], args[-1])
                return ""
            if args[0] == "cat":
                return Path(args[-1]).read_text()
            raise AssertionError(args)

        with patch.object(music, "MUSIC", local), patch.object(music, "phone_music", return_value=remote), \
                patch.object(music, "run_gio", side_effect=gio), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            music.sync(delete=False, transport="usb", dry_run=False)

        self.assertEqual((remote / "Intro/Film/Song.Intro 1.mp3").read_bytes(), b"intro audio")
        self.assertFalse((remote / "Intro/Film/script.txt").exists())
        self.assertFalse((remote / "Other/other.mp3").exists())


if __name__ == "__main__":
    unittest.main()
