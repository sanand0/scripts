"""Two-way sync between two local folders with real rclone."""
import importlib.util
import json
import os
import shutil
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "services/sync-twoway"
SPEC = importlib.util.spec_from_loader("sync_twoway", SourceFileLoader("sync_twoway", str(SOURCE)))
ST = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ST
SPEC.loader.exec_module(ST)
pytestmark = pytest.mark.skipif(not (shutil.which(ST.RCLONE) or Path(ST.RCLONE).exists()), reason="rclone is not installed")
OLD = 1_790_000_000  # Long enough ago to count as finished


@pytest.fixture
def pair(tmp_path, capsys):
    class Pair:
        left, right, state = tmp_path / "left", tmp_path / "right", tmp_path / "state"

        def write(self, side, name, text="x", age=0):
            path = getattr(self, side) / name
            path.write_text(text)
            os.utime(path, (OLD + age, OLD + age))

        def sync(self, **options):
            options = dict(dry_run=False, force=False, resync=False) | options
            return ST.sync(str(self.left), str(self.right), str(tmp_path / "right-backup"), self.state, **options)

        def names(self, side):
            return {path.name for path in getattr(self, side).iterdir()}

        def same(self):
            read = lambda side: {path.name: path.read_text() for path in getattr(self, side).iterdir()}
            return read("left") == read("right")

    p = Pair()
    for folder in (p.left, p.right, p.state):
        folder.mkdir()
    for index in range(30):
        p.write("left", f"Call {index}.opus", str(index))
    p.sync()
    assert p.same()
    return p


def test_first_sync_merges_without_deleting(tmp_path, pair):
    shutil.rmtree(pair.state), pair.state.mkdir()
    pair.write("left", "only left"), pair.write("right", "only right")
    pair.sync()
    assert pair.same() and {"only left", "only right"} <= pair.names("left")


def test_adds_renames_and_deletes_go_both_ways(pair):
    pair.write("left", "New here"), pair.write("right", "New there")
    (pair.right / "Call 1.opus").rename(pair.right / "Renamed.opus")
    (pair.left / "Call 2.opus").unlink()
    pair.sync()
    assert pair.same()
    assert {"New here", "New there", "Renamed.opus"} <= pair.names("left") and not {"Call 1.opus", "Call 2.opus"} & pair.names("left")
    assert list(pair.state.glob("backup/*/Call 1.opus"))  # Deleted here, but recoverable


@pytest.mark.parametrize("side", ["left", "right"])
def test_a_case_only_rename_keeps_the_file_and_the_new_name(pair, side):
    folder = getattr(pair, side)
    (folder / "Call 3.opus").rename(folder / "CALL 3.opus")
    pair.sync(), pair.sync()
    assert pair.same() and "CALL 3.opus" in pair.names("left") and "Call 3.opus" not in pair.names("left")


def test_names_windows_cannot_store_stay_put_and_do_not_block_others(pair, capsys):
    pair.write("left", "Q: why [1]?.opus"), pair.write("left", "Same.opus"), pair.write("left", "same.opus"), pair.write("left", "Fine.opus")
    assert pair.sync() == 3
    assert "Fine.opus" in pair.names("right") and not {"Q: why [1]?.opus", "Same.opus", "same.opus"} & pair.names("right")
    assert "Q: why [1]?.opus" in pair.names("left")


def test_edits_on_both_sides_are_both_kept(pair, capsys):
    pair.write("left", "Call 4.opus", "from left", 100), pair.write("right", "Call 4.opus", "from right!", 200)
    pair.sync()
    assert pair.same() and {path.read_text() for path in pair.left.glob("Call 4*")} == {"from left", "from right!"}
    assert "CONFLICT" in capsys.readouterr().out


def test_mass_deletion_needs_force(pair):
    for index in range(20):
        (pair.right / f"Call {index}.opus").unlink()
    with pytest.raises(ST.SyncError, match="--force"):
        pair.sync()
    assert len(pair.names("left")) == 30
    pair.sync(force=True)
    assert pair.same() and len(pair.names("left")) == 10


def test_an_empty_side_stops_the_sync(pair):
    for path in pair.right.iterdir():
        path.unlink()
    with pytest.raises(ST.SyncError, match="is empty"):
        pair.sync()
    assert len(pair.names("left")) == 30


def test_waits_for_a_recording_in_progress(pair, capsys):
    (pair.left / "Recording.opus").write_text("now")
    pair.sync()
    assert "Recording.opus" not in pair.names("right") and "WAIT" in capsys.readouterr().out


def test_dry_run_changes_nothing(pair, capsys):
    pair.write("left", "New here")
    (pair.right / "Call 3.opus").rename(pair.right / "CALL 3.opus")
    pair.sync(dry_run=True)
    assert "New here" not in pair.names("right") and "Call 3.opus" in pair.names("left")


def test_silent_loss_is_reported(pair, monkeypatch):
    real = ST.rclone

    def lossy(*args):
        result = real(*args)
        if args[0] == "bisync":
            (pair.right / "Call 5.opus").unlink()
        return result
    monkeypatch.setattr(ST, "rclone", lossy)
    with pytest.raises(ST.SyncError, match="still differ"):
        pair.sync()
