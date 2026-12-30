"""Commands picker: dynamic panel entries, registry parsing and action routing."""
import importlib.util
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "rofi" / "rofi-commands.py"
SPEC = importlib.util.spec_from_file_location("rofi_commands", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.registry = self.home / "commands.tsv"
        self.registry.write_text(
            "# label\tmode\tdirectory\tcommand\n"
            "Backup\tterminal\t~/code/scripts\t./backupwhatsapp.py\n"
            "Refresh\tbackground\t~/code/scripts\t./daily-activities --refresh-file-index\n"
        )
        self.previous_registry = MODULE.REGISTRY
        MODULE.REGISTRY = self.registry
        self.addCleanup(setattr, MODULE, "REGISTRY", self.previous_registry)

    def test_registry_is_extensible_and_handles_invalid_rows(self):
        self.registry.write_text(self.registry.read_text() + "Bad line\n")
        with patch("sys.stderr"):
            entries = MODULE.configured_items()
        self.assertEqual(["Backup", "Refresh"], [x.name for x in entries])
        self.assertEqual("terminal", entries[0].mode)
        self.assertEqual("./backupwhatsapp.py", entries[0].command)
        self.assertEqual("command:Backup", entries[0].key)

    def test_command_lookup_does_not_enumerate_panel(self):
        with patch.object(MODULE, "panel_items", side_effect=AssertionError("slow panel scan")):
            self.assertEqual("Backup", MODULE.find_item("command:Backup").name)

    def test_terminal_opens_a_new_gnome_window(self):
        item = MODULE.configured_items()[0]
        with patch.object(MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            MODULE.activate(item)
        arguments = run.call_args.args[0]
        self.assertEqual(["gnome-terminal", "--window"], arguments[:2])
        self.assertIn("--worker", arguments)
        self.assertIn("command:Backup", arguments)
        self.assertNotIn("xdotool", arguments)

    def test_terminal_meet_command_displays_exact_copyable_arguments(self):
        item = MODULE.Item("Meet recording", "command", ident="meet", command="meetcall $argv")
        title = "TDS Ω 'quoted' $HOME; C:\\Audio\\meeting"
        args = ["--", title]
        display = MODULE.terminal_command(item, args)
        self.assertTrue(display.startswith("meetcall -- "))
        result = subprocess.run(["fish", "--no-config", "-c",
                                 "function meetcall; printf '%s\\n' $argv; end; " + display],
                                text=True, capture_output=True, check=True)
        self.assertEqual(args, result.stdout.splitlines())

    def test_terminal_command_displays_indexed_arguments_and_legacy_bash(self):
        item = MODULE.Item("Prepare", "command", ident="prepare",
                           command='callprompt --audio "$argv[1]" --caption "$argv[2]"')
        self.assertEqual("callprompt --audio 'audio clip.opus' --caption 'meet captions.md'",
                         MODULE.terminal_command(item, ["audio clip.opus", "meet captions.md"]))
        legacy = MODULE.Item("Legacy", "command", command="printf '%s' hello | cat")
        display = MODULE.terminal_command(legacy, [])
        self.assertTrue(display.startswith("bash -lc "))
        result = subprocess.run(["fish", "--no-config", "-c", display],
                                text=True, capture_output=True, check=True)
        self.assertEqual("hello", result.stdout)

    def test_background_executes_legacy_shell_and_logs_output(self):
        self.registry.write_text("Work\tbackground\t~\tprintf 'one\\ntwo\\n' | tail -1\n")
        with patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home)}):
            with patch.object(MODULE, "notify") as notify:
                self.assertEqual(0, MODULE.worker(MODULE.configured_items()[0], "background", []))
                self.assertIn("two", notify.call_args.args[1])
            self.assertEqual("two\n", next(MODULE.state_dir().glob("*.log")).read_text())
            self.assertEqual(["launched", "completed"], [r["status"] for r in MODULE.events()])

    def test_context_actions_for_panel_and_commands(self):
        p = MODULE.Item("System", "panel", 1700, 1170)
        with patch.object(MODULE, "find_item", return_value=p), patch.object(MODULE.subprocess, "run") as run, patch.object(MODULE, "activate") as activate:
            run.return_value = subprocess.CompletedProcess([], 0, stdout="1\n")
            MODULE.action_menu("panel:System")
            self.assertIn("Right-click", run.call_args.kwargs["input"])
            activate.assert_called_once_with(p, "right")
        cmd = MODULE.configured_items()[0]
        with patch.object(MODULE, "find_item", return_value=cmd), patch.object(MODULE.subprocess, "run") as run, patch.object(MODULE, "activate") as activate:
            run.return_value = subprocess.CompletedProcess([], 0, stdout="1\n")
            MODULE.action_menu("command:Backup")
            self.assertIn("Run in new terminal", run.call_args.kwargs["input"])
            activate.assert_called_once_with(cmd, "terminal")

    def test_panel_click_uses_live_coordinates(self):
        item = MODULE.Item("Date and Time", "panel", 1650, 1180)
        with patch.object(MODULE.subprocess, "run") as run:
            MODULE.activate(item)
        self.assertEqual(["xdotool", "mousemove", "--sync", "1650", "1180", "click", "1"],
                         run.call_args.args[0])

    def test_input_cancellation_at_every_stage(self):
        self.registry.write_text("Free slots\tresult\t~\tprintf '%s\\n' $argv\tslots\t*\ttimezone,duration\n")
        item = MODULE.configured_items()[0]
        for choices in ([None], [0, None]):
            with patch.object(MODULE, "pick", side_effect=choices), patch.object(MODULE, "detach") as detach:
                with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.home)}):
                    MODULE.activate(item)
                detach.assert_not_called()
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.home)}):
            self.assertEqual(["cancelled", "cancelled"], [r["status"] for r in MODULE.events()])

    def test_meet_cache_reuses_success_and_keeps_it_if_refresh_fails(self):
        choices = [{"label": "Meeting Ω", "args": ["--event-id=one", "--date=2026-12-01", "--account=test"]}]
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.home)}), patch.object(
            MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(choices))
        ) as scan:
            MODULE.refresh_meetings()
            self.assertEqual(choices, MODULE.cached_meetings()[0])
            self.assertEqual(0o600, MODULE.meet_cache().stat().st_mode & 0o777)
            MODULE.refresh_meetings()
            scan.assert_called_once()
            os.utime(MODULE.meet_cache(), (1, 1))
            scan.side_effect = subprocess.CalledProcessError(1, ["meetcall"])
            with self.assertRaises(subprocess.CalledProcessError):
                MODULE.refresh_meetings()
            self.assertEqual(choices, MODULE.cached_meetings()[0])

    def test_meet_input_forwards_typed_title_as_a_single_literal_argument(self):
        item = MODULE.Item("Transcribe", "command", inputs=("meet",))
        value = ["--", "--literal Ω; $HOME 'quoted'"]
        with patch.object(MODULE, "pick_meeting", return_value=value):
            self.assertEqual(value, MODULE.collect_inputs(item))
        with patch.object(MODULE, "pick_meeting", return_value=None):
            self.assertIsNone(MODULE.collect_inputs(item))

    def test_meet_job_uses_cached_note_title_and_ignores_bad_cache(self):
        item = MODULE.Item("Transcribe", "command", ident="meet-transcribe")
        rows = [{"note": "/tmp/2026-12-01 Meeting Ω.md",
                 "args": ["--event-id=one", "--date=2026-12-01", "--account=test"]}]
        with patch.object(MODULE, "cached_meetings", return_value=(rows, 0)):
            self.assertEqual(("2026-12-01 Meeting Ω", "one"),
                             MODULE.meeting_job_for_rofi(item, rows[0]["args"]))
        with patch.object(MODULE, "cached_meetings", return_value=([], float("inf"))):
            self.assertIsNone(MODULE.meeting_job_for_rofi(item, rows[0]["args"]))

    def test_local_transcription_lock_allows_a_different_output(self):
        item = MODULE.Item("Local audio", "command", mode="background", cwd="~",
                           command="true", ident="local", lock="audio-transcription")
        key = hashlib.sha256(b"Same meeting").hexdigest()
        with patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home)}):
            MODULE.state_dir().mkdir(parents=True)
            with (MODULE.state_dir() / f"lock-audio-transcription-{key}").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch.object(MODULE, "notify"):
                    self.assertEqual(1, MODULE.worker(item, "background", ["Same meeting.wav"]))
                    self.assertEqual(0, MODULE.worker(item, "background", ["Another meeting.opus"]))

    def test_result_preserves_arguments_and_working_directory(self):
        self.registry.write_text("Echo\tresult\t~\tpwd; printf '%s\\n' $argv\techo\t*\ttitle\n")
        value = "A 'quote' \"Unicode Ω\" $HOME; touch injected"
        with patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home)}):
            with patch.object(MODULE, "show_result") as show:
                result = MODULE.worker(MODULE.configured_items()[0], "result", [value])
            self.assertEqual(0, result)
            log = show.call_args.args[1]
            self.assertEqual(f"{self.home}\n{value}\n", log.read_text())
            self.assertNotIn(value, (MODULE.state_dir() / "usage.jsonl").read_text())
            self.assertFalse((self.home / "injected").exists())

    def test_input_paths_only_use_selected_rows(self):
        calls = self.home / "Documents/calls"
        calls.mkdir(parents=True)
        filename = calls / "Audio $; Ω 'single' \"double\".opus"
        filename.touch()
        captions = self.home / "Downloads"
        captions.mkdir()
        caption = captions / "gmeet file.md"
        caption.touch()
        item = MODULE.Item("Prepare", "command", inputs=("audio", "caption"))
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            def first(prompt, load, *options):
                return next(iter(load()[1]))

            with patch.object(MODULE, "pick_row", side_effect=[MODULE.Row("a", "a", ["a"]), None]):
                self.assertIsNone(MODULE.collect_inputs(item))
            with patch.object(MODULE, "pick_row", side_effect=first):
                self.assertEqual([str(filename), str(caption)], MODULE.collect_inputs(item))

    def test_missing_command_and_failed_device_are_reported(self):
        with patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home)}):
            with patch.object(MODULE, "notify") as notify:
                for requires, result, message in [
                    (("rofi-test-command-does-not-exist",), 127, "Missing command"),
                    ((), 7, "Connect/unlock the phone"),
                ]:
                    item = MODULE.Item("Phone", "command", mode="background", cwd="~",
                                       ident="phone", requires=requires,
                                       command="echo 'Connect/unlock the phone' >&2; exit 7")
                    self.assertEqual(result, MODULE.worker(item, "background", []))
                    self.assertIn(message, notify.call_args.args[1])
            failures = [row for row in MODULE.events() if row["status"] == "failed"]
            self.assertEqual([127, 7], [row["exit_status"] for row in failures])

    def test_result_copy_is_explicit_and_preserves_complete_output(self):
        log = self.home / "out.log"
        output = "line <tag>\n" * 500
        log.write_text(output)
        item = MODULE.Item("Result", "command")
        with patch.object(MODULE, "copy") as copy, patch.object(MODULE, "pick", side_effect=[None, 1]) as pick:
            MODULE.show_result(item, log, 0)
            copy.assert_not_called()
            MODULE.show_result(item, log, 1)
            self.assertIn("Open full output", pick.call_args.kwargs["message"])
            copy.assert_called_once_with(output)
        log.write_text("")
        with patch.object(MODULE, "pick", return_value=0) as pick:
            MODULE.show_result(item, log, 7)
            self.assertEqual("(No output)", pick.call_args.kwargs["message"])
            self.assertIn("exit 7", pick.call_args.args[0])

    def test_recency_and_frequency_rank_launches_without_counting_lifecycle_twice(self):
        first, second = MODULE.configured_items()
        now = 2_000_000
        history = [
            {"status": "launched", "action": first.key, "start": now - 30 * 86400},
            {"status": "launched", "action": second.key, "start": now - 60},
            {"status": "failed", "action": second.key, "start": now - 60},
            {"status": "completed", "action": first.key, "start": now},
        ]
        self.assertEqual([second, first], MODULE.ordered([first, second], history, now))
        self.assertEqual([first, second], MODULE.ordered([first, second], [], now))

    def fake_rofi(self, *replies):
        """Install a Rofi that logs each menu's rows and answers with (exit status, output)."""
        for index, (status, output) in enumerate(replies):
            (self.home / f"reply{index}").write_text(output)
            (self.home / f"status{index}").write_text(str(status))
        rofi = self.home / "rofi"
        rofi.write_text(f"""#!/bin/bash
cd '{self.home}'; n=$(ls menu* 2>/dev/null | wc -l)
cat > "menu$n"; cat "reply$n"; exit "$(cat "status$n")"
""")
        rofi.chmod(0o755)
        return patch.dict(os.environ, {"PATH": f"{self.home}:{os.environ['PATH']}", "XDG_STATE_HOME": str(self.home)})

    def menu(self, index):
        return (self.home / f"menu{index}").read_text().splitlines()

    def test_ctrl_enter_ignores_and_restores_rows(self):
        rows = [MODULE.Row(f"meet:{name}", name, [name]) for name in ("A", "B", "C")]
        load = lambda: ("Choose", iter(rows))  # noqa: E731
        # Ignore A, then cancel its action menu, then restore it, then choose the first row.
        with self.fake_rofi((10, "0:A"), (0, "0"), (10, "2:A"), (1, ""), (10, "2:A"), (0, "0"), (0, "0:A")):
            self.assertEqual(rows[0], MODULE.pick_row("Pick", load))
            self.assertEqual(set(), MODULE.ignored_keys())
        self.assertEqual(["A", "B", "C"], self.menu(0))
        self.assertEqual(["Ignore"], self.menu(1))
        self.assertEqual(["B", "C", "🚫 IGNORED  ·  A"], self.menu(2))
        self.assertEqual(["Un-ignore"], self.menu(3))
        self.assertEqual(self.menu(2), self.menu(4))
        self.assertEqual(["A", "B", "C"], self.menu(6))

    def test_ignored_meetings_stay_below_late_arrivals_and_remain_selectable(self):
        old, new = ({"label": name, "args": [f"--event-id={name}", "--account=x"]} for name in ("old", "new"))
        with self.fake_rofi((0, "1:old")), patch.object(MODULE, "detach"), patch.object(
            MODULE, "cached_meetings", side_effect=[([old], MODULE.MEET_CACHE_TTL), ([old, new], 0)]
        ):
            MODULE.set_ignored("meet:old", True)
            self.assertEqual(old["args"], MODULE.pick_meeting())
        self.assertEqual(["new", "🚫 IGNORED  ·  old"], self.menu(0))

    def test_meeting_picker_returns_typed_title(self):
        with self.fake_rofi((0, "-1: New: title ")), patch.object(MODULE, "cached_meetings", return_value=([], 0)):
            self.assertEqual(["--", "New: title"], MODULE.pick_meeting())

    def test_audio_picker_hides_complete_notes_and_keeps_incomplete_ones(self):
        notes = self.home / "Dropbox/notes/transcripts"
        notes.mkdir(parents=True)
        (notes / "Completed.md").write_text("## Transcript\n\nSome speech.\n")
        (notes / "Partial.md").write_text("---\ntranscription_status: incomplete\n---\n\n## Transcript\n\nSome speech.\n")
        records = [self.home / f"{name}.opus" for name in ("Completed", "Partial", "Missing")]
        for path in records:
            path.touch()
        with patch.dict(os.environ, {"HOME": str(self.home)}), patch.object(
            MODULE, "audio_files", return_value=records
        ), patch.object(MODULE, "pick_row", return_value=None) as pick:
            MODULE.collect_inputs(MODULE.Item("Audio", "command", inputs=("audio",)))
        labels = [row.label for row in pick.call_args.args[1]()[1]]
        self.assertEqual({"Partial.opus", "Missing.opus"}, {label.split()[0] for label in labels})

    def test_checked_in_registry_has_unique_ids_and_valid_fish(self):
        with patch.object(MODULE, "REGISTRY", SOURCE.with_suffix(".tsv")):
            with patch("sys.stderr") as stderr:
                entries = MODULE.configured_items()
            stderr.write.assert_not_called()
        self.assertGreaterEqual(len(entries), 45)
        self.assertEqual(len(entries), len({item.key for item in entries}))
        self.assertEqual({"terminal", "background", "result"}, {item.mode for item in entries})
        for item in entries:
            subprocess.run(["fish", "--no-config", "-n", "-c", item.command], check=True)

    def test_script_lists_command_rows_without_gnome(self):
        env = dict(os.environ, ROFI_RETV="0", ROFI_COMMANDS_NO_PANEL="1", XDG_STATE_HOME=str(self.home))
        result = subprocess.run([str(SOURCE)], env=env, check=True, capture_output=True)
        self.assertIn(b"Backup WhatsApp", result.stdout)
        self.assertIn(b"\x00info\x1fcommand:whatsapp-backup", result.stdout)
        self.assertIn(b"Refresh Rofi file index", result.stdout)
        self.assertNotIn(b"GNOME panel controls", result.stdout)

    def test_picker_shows_input_and_command_without_enumerating_panel(self):
        self.registry.write_text(
            "Find <slots>\tresult\t~\tprintf '%s' $argv | cat & true\tfind\t*\ttimezone,duration\n"
        )
        with patch.dict(os.environ, {}, clear=True), patch.object(
            MODULE, "panel_items", side_effect=AssertionError("slow panel scan")
        ), patch.object(MODULE, "events", return_value=iter(())):
            output = "".join(MODULE.picker_rows())
        self.assertIn("\0markup-rows\x1ftrue", output)
        self.assertIn("<b>INPUT</b> Time zone + Duration  ·  Find &lt;slots&gt;", output)
        self.assertIn("cat &amp; true</span>", output)
        self.assertIn("\0info\x1fcommand:find\x1fmeta\x1f", output)
        self.assertIn(f"\0info\x1f{MODULE.PANEL_MENU}", output)

    def test_panel_submenu_lists_only_live_panel_actions(self):
        with patch.dict(os.environ, {"ROFI_COMMANDS_PANEL_ONLY": "1"}), patch.object(
            MODULE, "panel_items", return_value=[MODULE.Item("Sound & Power", "panel")]
        ), patch.object(MODULE, "configured_items", side_effect=AssertionError("unneeded registry read")):
            output = "".join(MODULE.picker_rows())
        self.assertIn("Sound &amp; Power\0info\x1fpanel:Sound & Power", output)

    def test_rofi_selection_uses_info_with_display_label_argument(self):
        with patch.object(sys, "argv", ["rofi-commands.py", "Command: Backup"]), patch.dict(
            os.environ, {"ROFI_RETV": "10", "ROFI_INFO": "command:Backup"}
        ), patch.object(MODULE, "detach") as detach, patch.object(MODULE, "close_picker") as close:
            MODULE.main()
        detach.assert_called_once_with("--menu", "command:Backup")
        close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
