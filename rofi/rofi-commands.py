#!/usr/bin/python3
"""Run Graphene's command palette and dynamic GNOME panel actions."""

from __future__ import annotations

import fcntl
import hashlib
import html
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import available_timezones

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
try:
    import sanand_observability as meeting_obs
except ModuleNotFoundError:
    meeting_obs = None
REGISTRY = Path(os.environ.get("ROFI_COMMANDS_REGISTRY", HERE / "rofi-commands.tsv"))
INPUTS = {"title": "Title", "meet": "Meet recording", "audio": "Audio file",
          "caption": "Caption file", "timezone": "Time zone", "duration": "Duration"}
DURATIONS = ["15", "25", "30", "45", "60", "90", "120"]
RECORDERS = {"audio-recording": r"^([^ ]*/)?ffmpeg .*Documents/calls/",
             "screen-recording": r"^([^ ]*/)?ffmpeg .*screenrecord-"}
FISH_TITLE = 'function fish_title; printf "%s\\n" "$ROFI_TERMINAL_TITLE"; end'
PANEL_MENU = "open-gnome-panel"
MEET_CACHE_TTL = 15 * 60
MEET_CACHE_MAX_AGE = 24 * 60 * 60


@dataclass
class Item:
    name: str
    kind: str
    x: int = 0
    y: int = 0
    mode: str = ""
    cwd: str = ""
    command: str = ""
    ident: str = ""
    host: str = ""
    inputs: tuple[str, ...] = ()
    lock: str = ""
    requires: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.ident or self.name}"


@dataclass
class Row:
    key: str  # Stable ID that remembers what the user did to this row, e.g. ignored.
    label: str
    args: list[str]


def panel_items() -> list[Item]:
    if os.environ.get("ROFI_COMMANDS_NO_PANEL"):
        return []
    try:
        import gi

        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi

        desktop = Atspi.get_desktop(0)
        shell = next((desktop.get_child_at_index(i)
                      for i in range(desktop.get_child_count())
                      if desktop.get_child_at_index(i).get_name() == "gnome-shell"), None)
        if shell is None:
            return []
        window = shell.get_child_at_index(0)
        root = window.get_child_at_index(0)
        screen = root.get_extents(Atspi.CoordType.SCREEN)

        def children(node):
            for index in range(node.get_child_count()):
                yield node.get_child_at_index(index)

        def box(node):
            r = node.get_extents(Atspi.CoordType.SCREEN)
            return r.x, r.y, r.width, r.height

        def visible(node):
            x, y, w, h = box(node)
            return (8 <= w <= screen.width and 8 <= h <= screen.height
                    and x >= screen.x and y >= screen.y
                    and x + w <= screen.x + screen.width
                    and y + h <= screen.y + screen.height)

        # Find the panel by its geometry, not its index in GNOME's accessible tree.
        candidates = []
        for node in children(root):
            x, y, w, h = box(node)
            if w >= screen.width * 0.7 and 20 <= h <= 80 and (
                    y <= screen.y + 80 or y + h >= screen.y + screen.height - 80):
                candidates.append(node)
        if not candidates:
            return []
        panel = candidates[0]
        while panel.get_child_count() == 1:
            child = panel.get_child_at_index(0)
            if box(child) != box(panel):
                break
            panel = child

        entries = []

        def names(node, depth=0):
            if depth > 9 or not visible(node):
                return []
            role = node.get_role_name()
            name = node.get_name()
            if name and role in ("menu", "toggle button", "push button"):
                x, y, w, h = box(node)
                return [Item("Activities / Workspaces" if name == "Activities" else name,
                             "panel", x + w // 2, y + h // 2)]
            found = []
            for child in children(node):
                found.extend(names(child, depth + 1))
            return found

        def labels(node, depth=0):
            if depth > 8 or not visible(node):
                return []
            result = [node.get_name()] if node.get_role_name() == "label" and node.get_name() else []
            for child in children(node):
                result.extend(labels(child, depth + 1))
            return result

        for section in children(panel):
            if not visible(section):
                continue
            # The AppIndicator container groups unrelated controls; handle each
            # child separately so anonymous indicators such as Vitals survive.
            parts = (list(children(section)) if section.get_child_count() >= 8
                     else [section])
            for part in parts:
                if not visible(part):
                    continue
                section_items = names(part)
                if section_items:
                    entries.extend(section_items)
                    continue
                text = " ".join(labels(part))
                x, y, w, h = box(part)
                if re.search(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b", text):
                    entries.append(Item("Date and Time", "panel", x + w // 2, y + h // 2))
                elif sum(bool(re.search(r"\d", v)) for v in labels(part)) >= 3:
                    entries.append(Item("Vitals", "panel", x + w // 2, y + h // 2))
                elif x + w >= screen.x + screen.width - 1 and 0 < w <= 20:
                    entries.append(Item("Show Desktop", "panel", x + w // 2, y + h // 2))

        counts = {}
        for item in entries:
            counts[item.name] = counts.get(item.name, 0) + 1
            if counts[item.name] > 1:
                item.name += f" ({counts[item.name]})"
        return sorted(entries, key=lambda item: -item.x)
    except Exception as error:
        print(f"GNOME panel unavailable: {error}", file=sys.stderr)
        return []


def configured_items() -> list[Item]:
    if not REGISTRY.is_file():
        return []
    entries, seen = [], set()
    for number, line in enumerate(REGISTRY.read_text().splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        name, mode, cwd, command, ident, host, inputs, lock, requires = (fields + [""] * 9)[:9]
        types = tuple(filter(None, inputs.split(",")))
        dependencies = tuple(requires.split())
        if (len(fields) not in (4, 6, 7, 8, 9) or not all((name, cwd, command))
                or any(ord(char) < 32 for char in name)
                or mode not in ("terminal", "background", "result")
                or (len(fields) > 4 and not all((ident, host)))
                or not all(re.fullmatch(r"[\w.-]+", word) for word in (*dependencies, *filter(None, (ident, lock))))
                or not set(types) <= INPUTS.keys()):
            print(f"Invalid command in {REGISTRY}:{number}", file=sys.stderr)
            continue
        item = Item(name, "command", mode=mode, cwd=cwd, command=command,
                    ident=ident, host=host, inputs=types, lock=lock, requires=dependencies)
        if item.key in seen:
            print(f"Duplicate command in {REGISTRY}:{number}", file=sys.stderr)
            continue
        entries.append(item)
        seen.add(item.key)
    return entries


def find_item(key: str) -> Item:
    source = configured_items() if key.startswith("command:") else panel_items()
    match = next((item for item in source if item.key == key), None)
    if match is None:
        raise ValueError(f"Item is no longer available: {key}")
    return match


def state_dir() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "sanand-scripts/rofi-commands"


def journal(item: Item, mode: str, status: str, run: str, start: float, code: int | None = None) -> None:
    folder = state_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = time.time()
    record = dict(action=item.key, mode=mode, status=status, run=run, start=start,
                  end=None if status == "launched" else now, exit_status=code,
                  duration=None if status == "launched" else round(now - start, 3))
    fd = os.open(folder / "usage.jsonl", os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    with os.fdopen(fd, "wb", buffering=0) as handle:
        handle.write((json.dumps(record) + "\n").encode())


def meeting_job_for_rofi(item: Item, args: list[str]) -> tuple[str, str] | None:
    if item.ident != "meet-transcribe":
        return None
    event_arg = next((value.partition("=")[2] for value in args if value.startswith("--event-id=")), None)
    if event_arg:
        rows, _ = cached_meetings()
        for row in rows:
            if any(value.partition("=")[2] == event_arg for value in row.get("args", []) if value.startswith("--event-id=")):
                note = Path(row.get("note", ""))
                if re.match(r"^\d{4}-\d{2}-\d{2} .+", note.stem):
                    return note.stem, event_arg
    return None


def events() -> Iterator[dict]:
    path = state_dir() / "usage.jsonl"
    if path.is_file():
        with path.open() as handle:
            for line in handle:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue  # A partially written line must not disable the picker.


def ordered(items: list[Item], history: list[dict], now: float) -> list[Item]:
    scores: defaultdict[str, float] = defaultdict(float)
    for row in history:
        if row["status"] == "launched":
            scores[row["action"]] += 0.5 ** (max(0, now - row["start"]) / (14 * 86400))
    return sorted(items, key=lambda item: -scores[item.key])


def pick(prompt: str, rows: list[str] | None = None, *, message: str = "") -> int | str | None:
    args = ["rofi", "-dmenu", "-p", prompt]
    if rows is not None:
        if not rows:
            raise ValueError(f"{prompt}: no choices available")
        args += ["-no-custom", "-format", "i"]
    if message:
        args += ["-mesg", html.escape(message)]
    choice = subprocess.run(args, input="\n".join(rows or ()), text=True, capture_output=True)
    if choice.returncode == 1:
        return None
    if choice.returncode:
        raise ValueError(f"{prompt}: Rofi exited with status {choice.returncode}.")
    value = choice.stdout.removesuffix("\n")
    if rows is None:
        return value or None
    return int(value) if value.isdecimal() and int(value) < len(rows) else None


def copy(content: str) -> None:
    # xclip serves subsequent clipboard requests after its parent exits.
    subprocess.run(["xclip", "-selection", "clipboard", "-in"],
                   input=content, text=True, stdout=subprocess.DEVNULL, check=True)


def notify(title: str, message: str) -> None:
    subprocess.run(["notify-send", "--", title, html.escape(message)], check=False)


def audio_files() -> list[Path]:
    suffixes = {".aac", ".flac", ".m4a", ".mp3", ".oga", ".ogg", ".opus", ".wav", ".webm"}
    return [p for p in (Path.home() / "Documents/calls").glob("*")
            if p.suffix.lower() in suffixes and p.is_file()]


def caption_files() -> list[Path]:
    directories = ("Downloads", "Documents", "Documents/data/anand-chrome-tools/meetcaptions")
    return [p for folder in directories for pattern in ("gmeet*.md", "teams*.md")
            for p in (Path.home() / folder).glob(pattern) if p.is_file()]


def transcript_complete(path: Path) -> bool:
    """Hide finished notes in pickers even when their source list is cached."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    if text.startswith("---\n"):
        metadata = text.partition("\n---\n")[0]
        if re.search(r'(?m)^transcription_status:\s*[\'"]?incomplete\b', metadata):
            return False
    match = re.search(r'(?ms)^##[ \t]+Transcript[ \t]*\n(.*?)(?=^##\s+|\Z)', text)
    body = match[1].strip() if match else ""
    return bool(body and body != "[Transcription pending: rerun call to resume.]")


def completed_audio_notes(folder: Path) -> set[str]:
    """Scan transcript headers in bulk before listing local audio files."""
    if not folder.is_dir():
        return set()

    def matching(pattern: str) -> set[str]:
        result = subprocess.run(["rg", "-l", "-U", "-P", "--null", "--glob", "*.md", "--", pattern,
                                 str(folder)], text=True, capture_output=True)
        if result.returncode not in (0, 1):
            raise ValueError(result.stderr.strip() or "Could not check local transcripts.")
        return {Path(path).stem for path in result.stdout.split("\0") if path}

    present = matching(r"^##[ \t]+Transcript[ \t]*\r?\n(?:[ \t]*\r?\n)*[ \t]*(?!##\s+|\[Transcription pending:)\S")
    incomplete = matching(
        r'(?s)\A---\r?\n(?:(?!^---[ \t]*\r?$).)*?^transcription_status:[ \t]*[\'"]?incomplete\b'
    )
    return present - incomplete


def fish(code: str, *args: str) -> list[str]:
    title = ["-C", FISH_TITLE] if "ROFI_TERMINAL_TITLE" in os.environ else []
    return ["fish", *title, "-c", code, "--", *args]


def meet_cache() -> Path:
    return (Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
            / "sanand-scripts/rofi-commands/meet-recordings-v2.json")


def cached_meetings() -> tuple[list[dict], float]:
    path = meet_cache()
    try:
        with path.open() as handle:
            age = time.time() - os.fstat(handle.fileno()).st_mtime
            return json.load(handle), age
    except (OSError, ValueError):
        return [], float("inf")


def refresh_meetings() -> None:
    path = meet_cache()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if cached_meetings()[1] < MEET_CACHE_TTL:
            return
        result = subprocess.run(fish("meetcall --scan --days 14 --list-pending"),
                                text=True, capture_output=True, timeout=90, check=True)
        choices = json.loads(result.stdout)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(choices, handle)
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def ignored_path() -> Path:
    return state_dir() / "ignored.json"


def ignored_keys() -> set[str]:
    path = ignored_path()
    return set(json.loads(path.read_text())) if path.is_file() else set()


def set_ignored(key: str, ignore: bool) -> None:
    keys = ignored_keys()
    (keys.add if ignore else keys.discard)(key)
    path = ignored_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(sorted(keys), indent=1))
    temporary.replace(path)


def row_actions(row: Row) -> list[tuple[str, Callable[[], None]]]:
    """Ctrl+Enter menu for any pick_row() list. Add new actions here."""
    ignored = row.key in ignored_keys()
    return [("Un-ignore" if ignored else "Ignore", lambda: set_ignored(row.key, not ignored))]


def pick_row(prompt: str, load: Callable[[], tuple[str, Iterable[Row | None]]],
             *options: str) -> Row | str | None:
    """Pick a row, or typed text if options allow it. Ctrl+Enter opens row_actions(), then the list again.

    load() returns a message and rows, which may arrive slowly; None means "still waiting".
    Ignored rows are held back until the others have loaded, so they stay at the bottom.
    """
    selected = 0
    while True:
        message, source = load()
        ignored, rows, stop = ignored_keys(), [], threading.Event()
        args = ["rofi", "-dmenu", "-p", prompt, "-format", "i:s", "-selected-row", str(selected),
                "-kb-accept-alt", "", "-kb-accept-custom-alt", "", "-kb-accept-custom", "Shift+Return",
                "-kb-custom-1", "Control+Return,Alt+Return",
                "-mesg", html.escape(f"{message} Ctrl+Enter: ignore or un-ignore.".strip()), *options]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as menu:
            def feed_rows() -> None:
                def show(row: Row, prefix: str = "") -> None:
                    rows.append(row)
                    menu.stdin.write(prefix + " ".join(row.label.replace("\0", "").split()) + "\n")
                    menu.stdin.flush()

                held = []
                try:
                    with menu.stdin:
                        for row in source:
                            if stop.is_set():
                                return
                            if row and row.key in ignored:
                                held.append(row)
                            elif row:
                                show(row)
                        for row in held:
                            show(row, "🚫 IGNORED  ·  ")
                except BrokenPipeError:
                    pass  # The user chose or cancelled while the list was loading.

            feeder = threading.Thread(target=feed_rows)
            feeder.start()
            try:
                value = menu.stdout.read().removesuffix("\n")
                status = menu.wait()
            finally:
                stop.set()
                feeder.join()
        if status == 1:
            return None
        if status not in (0, 10):
            raise ValueError(f"{prompt}: Rofi exited with status {status}.")
        index, _, text = value.partition(":")
        row = rows[int(index)] if index.isdecimal() and int(index) < len(rows) else None
        if status == 0:
            return row or text.strip() or None
        if row:
            selected = int(index)
            actions = row_actions(row)
            if (choice := pick("Action", [label for label, _ in actions], message=row.label)) is not None:
                actions[choice][1]()


def meeting_rows(cached: list[dict], age: float) -> Iterator[Row | None]:
    """Yield cached recordings, then any new ones once the background refresh finishes."""
    seen = set()

    def fresh(choices: list[dict]) -> Iterator[Row]:
        for choice in choices:
            key = tuple(choice["args"])
            if key in seen or choice.get("note") and transcript_complete(Path(choice["note"])):
                continue
            seen.add(key)
            # The event ID is the same in every account's calendar.
            event = next((arg for arg in key if arg.startswith("--event-id=")), " ".join(key))
            yield Row(f"meet:{event.removeprefix('--event-id=')}", choice["label"], choice["args"])

    if age < MEET_CACHE_MAX_AGE:
        yield from fresh(cached)
    deadline = time.monotonic() + 95
    while age >= MEET_CACHE_TTL and time.monotonic() < deadline:
        yield None
        time.sleep(0.15)
        cached, age = cached_meetings()
        if age < MEET_CACHE_TTL:
            yield from fresh(cached)


def pick_meeting() -> list[str] | None:
    def load() -> tuple[str, Iterator[Row | None]]:
        cached, age = cached_meetings()
        message = "Choose a recording, or type a title. Shift+Enter uses exactly what you typed."
        if age >= MEET_CACHE_TTL:
            detach("--refresh-meet")
            message += " Recent and ignored recordings load in the background."
        return message, meeting_rows(cached, age)

    choice = pick_row("Meet recording", load, "-matching", "fuzzy")
    return choice.args if isinstance(choice, Row) else ["--", choice] if choice else None


def collect_inputs(item: Item) -> list[str] | None:
    args = []
    for kind in item.inputs:
        prompt = INPUTS[kind]
        if kind == "title":
            value = pick(prompt, message="Enter a title, or press Esc to cancel.")
            if not value or not value.strip():
                return None
            if "/" in value or any(ord(char) < 32 or ord(char) == 127 for char in value):
                raise ValueError("Use a title without slashes or control characters.")
            args.append(value.strip())
            continue
        if kind == "meet":
            if (selection := pick_meeting()) is None:
                return None
            args.extend(selection)
            continue
        if kind in ("audio", "caption"):
            paths = audio_files() if kind == "audio" else caption_files()
            if kind == "audio":
                completed = completed_audio_notes(Path.home() / "Dropbox/notes/transcripts")
                paths = [path for path in paths if path.stem not in completed]
            paths.sort(key=lambda path: path.stat().st_mtime, reverse=True)
            if not paths:
                raise ValueError(f"{prompt}: no choices available")
            rows = [Row(f"{kind}:{p}", f"{p.name}  ·  {p.parent.relative_to(Path.home())}", [str(p)]) for p in paths]
            choice = pick_row(prompt, lambda rows=rows: ("", rows), "-no-custom")
            if not isinstance(choice, Row):
                return None
            args.extend(choice.args)
            continue
        values = sorted(available_timezones() - {"localtime", "posixrules"}) if kind == "timezone" else DURATIONS
        index = pick(prompt, values)
        if index is None:
            return None
        args.append(values[index])
    return args


def preview(path: Path) -> str:
    with path.open(encoding="utf-8", errors="replace") as handle:
        return handle.read(4000)


def show_result(item: Item, path: Path, status: int) -> None:
    text = preview(path)
    lines = text.splitlines()
    summary = "\n".join(line[:135] for line in lines[:12]) or "(No output)"
    if len(lines) > 12 or len(text) == 4000 or any(len(line) > 135 for line in lines):
        summary += "\n… Open full output to read more."
    while True:
        choice = pick(f"{item.name} · exit {status}", ["Dismiss", "Copy output", "Open full output"],
                      message=summary)
        if choice == 1:
            copy(path.read_text(errors="replace"))
            return
        if choice != 2:
            return
        subprocess.run(["zenity", "--text-info", "--width=850", "--height=600",
                        "--title", item.name, "--filename", str(path)], check=False)


def command_argv(item: Item, args: list[str]) -> list[str]:
    if not item.ident:
        # Existing four-column registries contain trusted Bash snippets.
        return ["bash", "-lc", 'if command -v mise >/dev/null; then eval "$(mise env -s bash)"; fi\n'
                + item.command]
    checks = "".join(f"type -q -- {name}; or begin; echo 'Missing command: {name}' >&2; exit 127; end\n"
                     for name in item.requires)
    return fish(checks + item.command, *args)


def terminal_command(item: Item, args: list[str]) -> str:
    """Show a Fish-pasteable command without changing how the job is executed."""
    if item.ident and not args:
        return item.command
    simple = item.ident and re.fullmatch(r'[-\w./]+(?: +(?:[-\w./]+|\$argv|"\$argv\[[1-9]\d*\]"))*',
                                         item.command)
    values = args if simple else [item.command, *args]
    quoted = subprocess.run(["fish", "--no-config", "-c", "string escape -- $argv", "--", *values],
                            check=True, capture_output=True, text=True).stdout.rstrip("\n").split("\n")
    if not item.ident:
        return f"bash -lc {quoted[0]}"
    if not simple:
        return f"fish -c {quoted[0]} -- {' '.join(quoted[1:])}"

    def expand(match: re.Match[str]) -> str:
        if match[1] is None:
            return " ".join(quoted)
        index = int(match[1]) - 1
        return quoted[index] if index < len(quoted) else "''"

    return re.sub(r'"\$argv\[([1-9]\d*)\]"|\$argv', expand, item.command)


def worker(item: Item, mode: str, args: list[str]) -> int:
    start, run = time.time(), uuid.uuid4().hex
    journal(item, mode, "launched", run, start)
    rofi_job = meeting_job_for_rofi(item, args) if meeting_obs else None
    rofi_start = datetime.now().astimezone().isoformat()
    try:
        rofi_attempt = (meeting_obs.append_meeting_stage(rofi_job[0], "rofi", "running",
                        start=rofi_start, calendar_event_id=rofi_job[1])["attempt"] if rofi_job else None)
    except OSError:
        rofi_attempt = None
    path = state_dir() / f"{run}.log"
    status = 1
    lock = None
    # Keep the supervisor alive while its foreground command handles Ctrl+C.
    # Python resets caught signals to defaults when starting the child.
    interrupted = False
    process = None

    def interrupt(signum: int, _frame: object) -> None:
        nonlocal interrupted
        interrupted = True
        if process and signum != signal.SIGINT:
            process.send_signal(signum)

    previous = {sig: signal.signal(sig, interrupt)
                for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)}
    try:
        output_file = (os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w")
                       if mode != "terminal" else nullcontext(None))
        with output_file as output:
            try:
                if item.lock:
                    name = item.lock
                    if name == "audio-transcription" and args:
                        # WAV and Opus copies with the same basename target the same note.
                        name += "-" + hashlib.sha256(Path(args[0]).stem.encode()).hexdigest()
                    lock = (state_dir() / f"lock-{name}").open("a")
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        raise ValueError(f"A {item.lock} action is already running.") from None
                if pattern := RECORDERS.get(item.lock):
                    recorder = subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", pattern],
                                              stdout=subprocess.DEVNULL, check=False)
                    if recorder.returncode == 0:
                        raise ValueError("A recording is already running in another terminal.")
                    if recorder.returncode != 1:
                        raise ValueError("Could not check for an existing recording.")
                cwd = Path(item.cwd).expanduser()
                if not cwd.is_dir():
                    raise ValueError(f"Directory not found: {cwd}")
                if item.host not in ("", "*", socket.gethostname()):
                    raise ValueError(f"Available on {item.host}.")
                if mode == "terminal":
                    print(f"Running in {cwd}\n{terminal_command(item, args)}\n", flush=True)
                with subprocess.Popen(command_argv(item, args), cwd=cwd,
                                      stdin=subprocess.DEVNULL if output else None, stdout=output,
                                      stderr=subprocess.STDOUT if output else None) as process:
                    status = process.wait()
            except (OSError, ValueError) as error:
                print(error, file=output or sys.stderr)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if lock:
            lock.close()
        outcome = "interrupted" if interrupted or status < 0 or status in (129, 130, 143) else "failed" if status else "completed"
        journal(item, mode, outcome, run, start, status)
        if rofi_job and rofi_attempt is not None:
            try:
                meeting_obs.append_meeting_stage(rofi_job[0], "rofi",
                    "cancelled" if interrupted or status in (130, 143) else "failed" if status else "complete",
                    start=rofi_start, end=datetime.now().astimezone().isoformat(),
                    calendar_event_id=rofi_job[1], error=f"exit status {status}" if status else None,
                    attempt=rofi_attempt)
            except OSError:
                pass
    if mode == "terminal":
        print(f"\n{item.name} · exit {status}", flush=True)
    elif mode == "result":
        show_result(item, path, status)
    else:
        if not status and item.ident.startswith(("mic-phone-", "mic-system-")):
            (state_dir() / "micfeed.json").unlink(missing_ok=True)
            detach("--refresh-audio")
        text = preview(path).strip()
        if len(text) > 360:
            text = (text[:350] if not status else text[-350:]) + "\n…"
        notify(item.name, f"{outcome.capitalize()} · exit {status}\n{text}\n{path}".strip())
    return status


def activate(item: Item, action: str = "run") -> None:
    if action == "copy":
        copy(item.command if item.kind == "command" else item.name)
    elif item.kind == "panel":
        if action not in ("run", "right"):
            raise ValueError(f"Unknown panel action: {action}")
        subprocess.run(["xdotool", "mousemove", "--sync", str(item.x), str(item.y),
                        "click", "3" if action == "right" else "1"], check=True)
    elif action == "edit":
        subprocess.Popen(["code", "--reuse-window", str(REGISTRY)], start_new_session=True)
    elif action == "logs":
        folder = state_dir()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.Popen(["xdg-open", str(folder)], start_new_session=True)
    elif action in ("terminal", "run"):
        mode = "terminal" if action == "terminal" else item.mode
        if item.host not in ("", "*", socket.gethostname()):
            raise ValueError(f"{item.name} is available on {item.host}.")
        started = time.time()
        try:
            args = collect_inputs(item) if item.inputs else []
        except (ValueError, OSError, subprocess.SubprocessError):
            journal(item, mode, "failed", uuid.uuid4().hex, started, 1)
            raise
        if args is None:
            journal(item, mode, "cancelled", uuid.uuid4().hex, started)
        elif mode == "terminal":
            cwd = Path(item.cwd).expanduser()
            if not cwd.is_dir():
                raise ValueError(f"Directory not found: {cwd}")
            # The supervisor starts inside this terminal, with a real TTY.
            process = subprocess.run(
                ["gnome-terminal", "--window", "--title", item.name, "--working-directory", str(cwd),
                 "--", sys.executable, str(Path(__file__).resolve()), "--worker", mode, item.key, *args],
                start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if process.returncode:
                journal(item, mode, "failed", uuid.uuid4().hex, started, process.returncode)
                raise ValueError(process.stderr.strip() or f"GNOME Terminal exited with {process.returncode}.")
        else:
            detach("--worker", mode, item.key, *args)
    else:
        raise ValueError(f"Unknown command action: {action}")


def action_menu(key: str) -> None:
    item = find_item(key)
    options = ([("Click", "run"), ("Right-click", "right"), ("Copy name", "copy")]
               if item.kind == "panel" else
               [("Run", "run"), ("Run in new terminal", "terminal"),
                ("Copy command", "copy"), ("Edit command registry", "edit"), ("View logs", "logs")])
    index = pick(item.name, [label for label, _ in options])
    if index is not None:
        activate(item, options[index][1])


def detach(*args: str) -> None:
    subprocess.Popen([sys.executable, __file__, *args], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def close_picker() -> None:
    file = os.environ.get("ROFI_PICKER_PIDFILE", "")
    if file and Path(file).is_file():
        value = Path(file).read_text().strip()
        if value.isdigit():
            try:
                os.kill(int(value), signal.SIGTERM)
            except ProcessLookupError:
                pass


def audio_state(refresh: bool = False) -> dict:
    path = state_dir() / "micfeed.json"
    try:
        if time.time() - path.stat().st_mtime < 45:
            return json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    if not refresh:
        detach("--refresh-audio")
        return {}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path.parent / "micfeed-status.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {}
        if path.exists() and time.time() - path.stat().st_mtime < 45:
            return {}
        result = subprocess.run(fish("micfeed --format json"), text=True, capture_output=True, timeout=5)
        feeds = json.loads(result.stdout).get("feeds", {}) if result.returncode == 0 else {}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(feeds))
        temporary.replace(path)
        return feeds


def usage_report(as_json: bool) -> None:
    items = configured_items()
    history = list(events())
    finished = [row for row in history if row["status"] != "launched"]
    history_counts = Counter((row["action"], row["status"]) for row in finished)
    launched = Counter(row["action"] for row in history if row["status"] == "launched")
    actions = []
    for item in items:
        counts = {status: history_counts[item.key, status]
                  for status in ("completed", "failed", "cancelled", "interrupted")}
        actions.append(dict(id=item.key, label=item.name, launched=launched[item.key], **counts))
    actions.sort(key=lambda row: -row["launched"])
    failures = [row for row in finished if row["status"] == "failed"][-10:][::-1]
    represented = set()
    for item in items:
        represented.update(re.findall(r"(?:^|[;|\n]\s*)(?:\./)?([\w.-]+)", item.command))
    candidates = []
    try:
        result = subprocess.run([str(HERE.parent / "fish_usage.py")], text=True, capture_output=True, check=True)
        for row in result.stdout.splitlines()[1:]:
            count, _, kind, name = row.split("\t")
            if int(count) and name not in represented:
                candidates.append(dict(name=name, count=int(count), kind=kind))
    except (OSError, subprocess.CalledProcessError):
        print("Fish history summary unavailable. Run fish_usage.py to diagnose.", file=sys.stderr)
    if as_json:
        print(json.dumps(dict(actions=actions, recent_failures=failures, history_candidates=candidates[:15])))
        return
    print("Launched\tCompleted\tFailed\tCancelled\tInterrupted\tAction")
    for row in actions:
        print(*(row[key] for key in ("launched", "completed", "failed", "cancelled", "interrupted", "label")), sep="\t")
    print("\nRecent failures")
    for row in failures:
        stamp = datetime.fromtimestamp(row["start"]).astimezone().isoformat(timespec="seconds")
        print(stamp, row["action"], row["exit_status"], row["run"], sep="\t")
    print("\nFish history candidates (last 90 days)")
    for row in candidates[:15]:
        print(row["count"], row["name"], sep="\t")


def picker_rows() -> Iterator[str]:
    yield "\0use-hot-keys\x1ftrue\n\0no-custom\x1ftrue\n\0markup-rows\x1ftrue\n"
    if os.environ.get("ROFI_COMMANDS_PANEL_ONLY"):
        yield "\0prompt\x1fGNOME panel\n"
        for item in panel_items():
            yield f"{html.escape(item.name)}\0info\x1f{item.key}\n"
        return
    yield "\0prompt\x1fCommands\n"
    items = configured_items()
    feeds = audio_state() if any(item.ident.startswith("mic-") for item in items) else {}
    host = socket.gethostname()
    for item in ordered(items, list(events()), time.time()):
        label = html.escape(item.name)
        if item.inputs:
            prompts = " + ".join(INPUTS[kind] for kind in item.inputs)
            label = f"<b>INPUT</b> {html.escape(prompts)}  ·  {label}"
        feed = item.ident.split("-")[1] if item.ident.startswith(("mic-phone-", "mic-system-")) else ""
        if state := feeds.get(feed, {}).get("state"):
            label += f"  ·  {html.escape(state.upper())}"
        if item.host not in ("", "*", host):
            label += f"  ·  {html.escape(item.host)} only"
        command = "".join(char if char.isprintable() else " " for char in item.command)
        preview = command[:115] + "…" if len(command) > 115 else command
        label += f'  <span font_family="monospace" alpha="72%">  {html.escape(preview)}</span>'
        yield f"{label}\0info\x1f{item.key}\x1fmeta\x1f{command}\n"
    if not os.environ.get("ROFI_COMMANDS_NO_PANEL"):
        yield f"GNOME panel controls…\0info\x1f{PANEL_MENU}\n"


def main() -> None:
    args = sys.argv[1:]
    if args[:1] in (["--activate"], ["--menu"]) and len(args) == 2:
        # Wait for the original Rofi window to release its keyboard grab.
        if file := os.environ.pop("ROFI_PICKER_PIDFILE", ""):
            for _ in range(50):
                if not Path(file).exists():
                    break
                time.sleep(0.02)
        if args[1] == PANEL_MENU:
            launcher = HERE.parent / "rofi-picker"
            os.execv(launcher, [str(launcher), "panel"])
        elif args[0] == "--menu":
            action_menu(args[1])
        else:
            activate(find_item(args[1]))
    elif args[:1] == ["--worker"] and len(args) >= 3 and args[1] in ("terminal", "background", "result"):
        mode, key, *values = args[1:]
        item = find_item(key)
        if mode == "terminal":
            os.environ["ROFI_TERMINAL_TITLE"] = item.name
        status = worker(item, mode, values)
        if mode == "terminal":
            os.execlp("fish", "fish", "-i", "-C", FISH_TITLE)
        sys.exit(status if status >= 0 else 128 - status)
    elif args in (["--usage"], ["--usage", "--json"]):
        usage_report("--json" in args)
    elif args == ["--refresh-audio"]:
        audio_state(refresh=True)
    elif args == ["--refresh-meet"]:
        refresh_meetings()
    elif args == ["--dump"]:
        for item in panel_items() + configured_items():
            print(f"{item.kind}\t{item.name}\t{item.x},{item.y}\t{item.mode}\t{item.command}")
    elif args == ["--help"]:
        print(__doc__)
        print("  rofi-picker c                   Open the palette")
        print("  rofi/rofi-commands.py --dump     List configured and panel actions")
        print("  rofi/rofi-commands.py --usage    Show usage and Fish history candidates")
        print("  rofi/rofi-commands.py --usage --json | jaq .recent_failures")
    elif args and "ROFI_RETV" not in os.environ:
        raise ValueError("Unknown arguments. See rofi-commands.py --help.")
    elif os.environ.get("ROFI_RETV", "0") == "0":
        sys.stdout.buffer.write("".join(picker_rows()).encode())
    else:
        # Rofi also passes the display label as an argument. Use the opaque row ID.
        key = os.environ.get("ROFI_INFO", "")
        if key:
            detach("--menu" if int(os.environ["ROFI_RETV"]) >= 10 else "--activate", key)
            close_picker()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"rofi-commands: {exc}", file=sys.stderr)
        if sys.argv[1:2] in (["--activate"], ["--menu"], ["--worker"]):
            notify("Rofi commands", str(exc))
        sys.exit(1)
