#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "httpx>=0.27",
#   "python-dotenv>=1.0.1",
#   "ruamel.yaml",
#   "tenacity>=8.3",
#   "typer>=0.12",
# ]
# ///
"""Render Markdown as a podcast or an audiobook with Gemini TTS, and report what it cost.

Label speakers ("Alex: words") for a podcast. For a book, put "narrator: Schedar" in the
front matter and write plain prose: headings are read out with a pause; > quotes and
<!-- comments --> are not read. Books are also transcribed to catch skipped or misread words.

Examples:
  podcast.py book.md --dry-run         # length and cost, free
  podcast.py book.md -o book.mp3
  podcast.py book.md -o book.mp3 --redo 7,12
  podcast.py notes.md --dry-run
  podcast.py notes.md --output episode.mp3
  podcast.py notes.md --output episode.opus
  podcast.py notes.md --parallel 8
  podcast.py notes.md --dry-run --format json | jaq .speaker_voices
  podcast.py --describe | jaq .
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import typer
from ruamel.yaml import YAML

SAFE_YAML = YAML(typ="safe")
from dotenv import load_dotenv
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

DEFAULT_MODEL = "gemini-3.8-flash-lite-tts"
DEFAULT_CACHE_DIR = Path("~/.cache/sanand-scripts/podcast").expanduser()
CHECK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")  # Second one only hears segments the first disputes
# USD per 1M tokens as (from date, input, output incl. thinking), paid tier, from
# aistudio.google.com/docs/pricing on 29 Dec 2026. Audio is 25 tokens a second, in or out.
PRICES = {
    "gemini-3.8-flash-lite-tts": [("2027-01-01", 1.00, 12.00), ("", 0.50, 6.00)],
    "gemini-3.8-flash-tts": [("2027-01-01", 1.00, 18.00), ("", 0.50, 9.00)],
    "gemini-3.1-flash-tts-preview": [("", 1.00, 20.00)],
    "gemini-3.8-flash": [("2027-01-01", 1.50, 7.50), ("", 0.75, 3.75)],
    "gemini-3.5-flash-lite": [("", 0.30, 2.50)],
}
AUDIO_TOKENS = 25  # A second
WORDS_PER_MINUTE = 177  # Schedar on 3.8 Flash-Lite, measured over a 9,800-word book
# Longer requests drift in voice and pace; shorter ones lose the thread of a scene.
CHUNK_WORDS = 330
RETAKES = 2  # Tries at a segment that doesn't match its text. The voice can skip a whole paragraph
LOUDNESS = -18.5  # LUFS. Segments vary by ~4 dB; a book needs one level
PAUSES = {"heading": 1.0, "before_heading": 1.8, "paragraph": 0.45, "sentence": 0.2}  # Seconds after a segment
API = "https://generativelanguage.googleapis.com/v1beta/models"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
VOICE_NAMES = [
    "Algieba",
    "Kore",
    "Orus",
    "Zephyr",
    "Achird",
    "Achernar",
    "Alnilam",
    "Aoede",
    "Charon",
    "Autonoe",
    "Enceladus",
    "Callirrhoe",
    "Fenrir",
    "Gacrux",
    "Iapetus",
    "Laomedeia",
    "Puck",
    "Leda",
    "Rasalgethi",
    "Pulcherrima",
    "Sadachbia",
    "Sulafat",
    "Sadaltager",
    "Vindemiatrix",
    "Schedar",
    "Umbriel",
    "Zubenelgenubi",
]

FRONTMATTER_RE = re.compile(r"\A---\s*\n(?P<body>.*?\n?)---\s*\n?", re.DOTALL)
SPEAKER_RE = re.compile(r"^\s*(?P<raw>\S+)\s*:\s*(?P<text>.*)$")

app = typer.Typer(add_completion=False, no_args_is_help=True, help=__doc__)


def load_environment(current_dir: Path | None = None, script_dir: Path | None = None) -> None:
    """Load current .env first, then script-directory .env for a missing Gemini key."""
    current_dir = current_dir or Path.cwd()
    script_dir = script_dir or Path(__file__).resolve().parent
    if not os.environ.get("GEMINI_API_KEY"):
        os.environ.pop("GEMINI_API_KEY", None)  # dev.sh and LocalMCP2 pass it blank, and load_dotenv won't replace that
    load_dotenv(dotenv_path=current_dir / ".env")
    if not os.environ.get("GEMINI_API_KEY"):
        load_dotenv(dotenv_path=script_dir / ".env")


load_environment()


@dataclass(frozen=True)
class Segment:
    speaker: str
    text: str
    kind: str = "paragraph"  # Books only: what the segment ends with. A key of PAUSES


CALLS: list[dict[str, Any]] = []  # Every paid call in this run: kind, model, tokens, usd


def log(message: str) -> None:
    """Write operator-facing status without polluting stdout."""
    print(message, file=sys.stderr, flush=True)


def default_output_path(markdown_path: Path) -> Path:
    """Return a default MP3 path based on the Markdown filename."""
    output_path = markdown_path.with_suffix(".mp3")
    if not output_path.exists():
        return output_path
    timestamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    return output_path.with_name(f"{output_path.stem}-{timestamp}.mp3")


def split_frontmatter(markdown: str) -> tuple[dict[str, Any], str]:
    """Return YAML front matter and Markdown body."""
    match = FRONTMATTER_RE.match(markdown)
    if not match:
        return {}, markdown
    frontmatter = SAFE_YAML.load(match.group("body")) or {}
    if not isinstance(frontmatter, dict):
        raise typer.BadParameter("YAML front matter must be a mapping")
    return frontmatter, markdown[match.end() :]


def normalize_speaker(raw: str) -> str:
    """Strip a speaker label down to letters, numbers, hyphens, and underscores."""
    return re.sub(r"[^A-Za-z0-9_-]", "", raw).strip()


def parse_segments(markdown: str) -> list[Segment]:
    """Split speaker-labeled Markdown into sequential spoken segments."""
    segments: list[Segment] = []
    current_speaker: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_speaker, current_lines
        if current_speaker is None:
            return
        text = "\n".join(current_lines).strip()
        if text:
            segments.append(Segment(current_speaker, text))
        current_speaker = None
        current_lines = []

    for line in markdown.splitlines():
        match = SPEAKER_RE.match(line)
        speaker = normalize_speaker(match.group("raw")) if match else ""
        if match and speaker:
            flush()
            current_speaker = speaker
            current_lines = [match.group("text")]
        elif current_speaker is not None:
            current_lines.append(line)

    flush()
    if not segments:
        raise typer.BadParameter('No speaker-labeled items found. For a book or essay, add "narrator: Schedar" to the front matter')
    return segments


def plain(markdown: str) -> str:
    """Drop the Markdown that a voice would stumble on: links, emphasis, line wraps."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown)
    return re.sub(r"\s+", " ", re.sub(r"[*_`]+", "", text)).strip()


def narrator_segments(markdown: str, limit: int = CHUNK_WORDS) -> list[Segment]:
    """Split prose into even chunks of up to ~limit words, at paragraph ends where possible."""
    sections: list[list[tuple[str, bool]]] = [[]]  # (text, starts a paragraph)
    headings: list[str | None] = [None]
    for block in re.split(r"\n\s*\n", re.sub(r"<!--.*?-->", "", markdown, flags=re.DOTALL)):
        block = block.strip()
        if not block or block.startswith(">") or re.fullmatch(r"([-*_]\s*){3,}", block):
            continue
        if match := re.fullmatch(r"#{1,6}\s+(.+?)\s*#*", block):
            headings.append(plain(match[1]))
            sections.append([])
            continue
        text = plain(block)
        if len(text.split()) > limit:
            pieces = re.findall(r".+?[.!?…][\"'”’)]*(?=\s|$)\s*|.+$", text)
        else:
            pieces = [text]
        sections[-1] += [(piece.strip(), i == 0) for i, piece in enumerate(pieces)]

    segments: list[Segment] = []
    for heading, pieces in zip(headings, sections):
        if heading:
            segments.append(Segment("narrator", heading if heading[-1] in ".!?" else f"{heading}.", "heading"))
        total = sum(len(text.split()) for text, _ in pieces)
        left = math.ceil(total / limit)  # Chunks still to fill; the last takes all that remains
        chunk, words = "", 0
        for i, (text, starts) in enumerate(pieces):
            chunk += ("\n\n" if starts else " ") * bool(chunk) + text
            words += len(text.split())
            following = len(pieces[i + 1][0].split()) if i + 1 < len(pieces) else 0
            if not following or (left > 1 and words + following / 2 > total / left):
                kind = "paragraph" if not following or pieces[i + 1][1] else "sentence"
                segments.append(Segment("narrator", chunk, kind))
                total, left = total - words, left - 1  # Re-aim, so that rounding doesn't pile up in the last chunk
                chunk, words = "", 0
    if not segments:
        raise typer.BadParameter("Nothing to read: the file has no prose outside comments and > quotes")
    return segments


def assign_voices(segments: list[Segment], configured: dict[str, Any]) -> dict[str, str]:
    """Assign configured voices first, then the first unused pre-built voices."""
    speakers = list(dict.fromkeys(segment.speaker for segment in segments))
    voice_map: dict[str, str] = {}
    used_voices = set()

    for speaker in speakers:
        voice = str(configured.get(speaker, "")).strip()
        if voice:
            if voice not in VOICE_NAMES:
                raise typer.BadParameter(f"Unknown voice {voice!r} for speaker {speaker!r}")
            voice_map[speaker] = voice
            used_voices.add(voice)

    unassigned = (voice for voice in VOICE_NAMES if voice not in used_voices)
    for speaker in speakers:
        if speaker in voice_map:
            continue
        try:
            voice_map[speaker] = next(unassigned)
        except StopIteration as exc:
            raise typer.BadParameter("More speakers than available pre-built voices") from exc
    return voice_map


def build_gemini_payload(segment: Segment, voice: str, style: str = "") -> dict[str, Any]:
    """Build one Gemini TTS request payload. Gemini 3.8 TTS speaks all the text, so style goes in speechMetadata."""
    part: dict[str, Any] = {"text": segment.text.strip()}
    if style:
        part["speechMetadata"] = {"style": style}
    return {
        "contents": [{"role": "user", "parts": [part]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "responseFormat": {"audio": {"mimeType": "AUDIO_L16", "sampleRate": 24000}},
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}},
            },
        },
    }


def audio_format(output_path: Path) -> str:
    """Return the output audio format from the filename suffix."""
    suffix = output_path.suffix.lower()
    if suffix in {".mp3", ".opus"}:
        return suffix.removeprefix(".")
    raise typer.BadParameter("--output must end in .mp3 or .opus")


def codec_args(format_name: str, book: bool = False) -> list[str]:
    """Return ffmpeg args tuned for compact mono voice audio, or for an hour's comfortable listening."""
    if book:
        codec = ["libopus", "-b:a", "32k"] if format_name == "opus" else ["libmp3lame", "-b:a", "48k", "-ar", "24000"]
        return ["-c:a", *codec, "-ac", "1"]
    if format_name == "opus":
        return [
            "-c:a",
            "libopus",
            "-b:a",
            "12k",
            "-ac",
            "1",
            "-application",
            "voip",
            "-vbr",
            "on",
            "-compression_level",
            "10",
        ]
    if format_name == "mp3":
        return [
            "-c:a",
            "libmp3lame",
            "-b:a",
            "16k",
            "-ac",
            "1",
            "-ar",
            "22050",
        ]
    raise typer.BadParameter(f"Unsupported audio format: {format_name}")


def cache_key(segment: Segment, voice: str, model: str, style: str = "") -> str:
    """Cache Gemini PCM losslessly, independently of the final output codec."""
    payload = {
        "model": model,
        "voice": voice,
        "text": segment.text,
        "prompt_version": 2,
        "cache_audio": "flac",
        "pcm": {"format": "s16le", "rate": 24000, "channels": 1},
    }
    if style:
        payload["style"] = style
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def cleanup_cache(cache_dir: Path) -> None:
    """Delete cached segments older than one day. Keep the cost log beside them."""
    if not cache_dir.exists():
        return
    cutoff = time.time() - timedelta(days=1).total_seconds()
    for path in (cache_dir / "segments").rglob("*"):
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink()


def is_retryable(exc: BaseException) -> bool:
    """Return True for transient Gemini failures."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS_CODES
    return isinstance(exc, httpx.TransportError)


def raise_for_status_with_body(response: httpx.Response) -> None:
    """Raise HTTP errors after echoing useful response text."""
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError:
        body = response.text.strip()
        if body:
            log(body[:2000])
        raise


def extract_audio_data(result: dict[str, Any]) -> str:
    """Return base64 audio data from a Gemini response."""
    return result["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]


@retry(
    retry=retry_if_exception(is_retryable),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
def gemini(kind: str, model: str, payload: dict[str, Any]) -> httpx.Response:
    """POST one generateContent request and record what it cost, whether or not the result is usable."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise typer.BadParameter(
            "GEMINI_API_KEY is not set in the environment, current .env, or script-directory .env"
        )

    response = httpx.post(
        f"{API}/{model}:generateContent",
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json=payload,
        timeout=300,
    )
    raise_for_status_with_body(response)
    usage = response.json().get("usageMetadata", {})
    tokens_in = usage.get("promptTokenCount", 0)
    tokens_out = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    CALLS.append({"kind": kind, "model": model, "in": tokens_in, "out": tokens_out,
                  "usd": price(model, tokens_in, tokens_out)})
    return response


def price(model: str, tokens_in: float, tokens_out: float, today: str | None = None) -> float | None:
    """USD at the rate in effect today, or None if PRICES doesn't list the model."""
    today = today or f"{datetime.now():%Y-%m-%d}"
    for since, rate_in, rate_out in PRICES.get(model, []):
        if since <= today:
            return (tokens_in * rate_in + tokens_out * rate_out) / 1e6
    return None


def request_gemini_audio(segment: Segment, voice: str, model: str, style: str = "") -> bytes:
    """Call Gemini and return raw PCM audio bytes. Gemini sometimes returns no audio (e.g. SAFETY); asking again works."""
    payload = build_gemini_payload(segment, voice, style)
    for attempt in range(3):
        response = gemini("voice", model, payload)
        try:
            return base64.b64decode(extract_audio_data(response.json()))
        except (KeyError, IndexError, TypeError):
            log(f"🟡 No audio (attempt {attempt + 1}/3) for {segment.text[:60]!r}: {response.text}")
    raise RuntimeError(f"Gemini response did not include inline audio data for {segment.text[:60]!r}. "
                       "Reword that passage or try another voice")


def words_of(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", re.sub(r"['’]", "", text))


def misheard(text: str, heard: str) -> list[tuple[int, int, str]]:
    """Where a transcript differs from the text, as (start word, end word, description).

    Ignores spelling: names, British/American, one word or two, digits spoken as words. Anything that sounds alike passes.
    """
    a, b = words_of(text), words_of(heard)
    found = []
    for op, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal" or re.search(r"\d", "".join(a[i:j])) or difflib.SequenceMatcher(None, "".join(a[i:j]), "".join(b[k:m])).ratio() >= 0.65:
            continue
        before = max(0, i - 3)
        found.append((i, j, f"text: “{' '.join(a[before:j + 2])}” | heard: “{' '.join(b[max(0, k - 3):m + 2])}”"))
    return found


def transcribe_segment(path: Path, model: str) -> str:
    """Transcribe a cached segment, or reuse its cached transcript."""
    cached = path.with_suffix(f".{model}.txt")
    if not cached.exists():
        mp3 = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-b:a", "64k", "-f", "mp3", "-"],
                             check=True, capture_output=True).stdout
        prompt = ("Transcribe this literally: exactly the sounds spoken, including repeated or stray words, even where "
                  "they make no sense. Spell numbers as words. Output only the transcript, with no timestamps.")
        audio = {"mimeType": "audio/mpeg", "data": base64.b64encode(mp3).decode()}
        response = gemini("check", model, {"contents": [{"role": "user", "parts": [{"text": prompt}, {"inlineData": audio}]}]})
        parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        cached.write_text("".join(part.get("text", "") for part in parts), encoding="utf-8")
    return cached.read_text(encoding="utf-8")


def check_segment(segment: Segment, path: Path) -> list[str]:
    """Return differences that two transcribers both hear. One alone is usually the transcriber's mistake."""
    first = misheard(segment.text, transcribe_segment(path, CHECK_MODELS[0]))
    if not first:
        return []
    second = misheard(segment.text, transcribe_segment(path, CHECK_MODELS[1]))
    return [what for i, j, what in second if any(i <= y + 1 and x <= j + 1 for x, y, _ in first)]


def retake(task: dict[str, Any], issues: list[str]) -> list[str]:
    """Regenerate a segment that doesn't match its text. Keep the best take, and return what is still wrong with it."""
    path = task["segment_path"]
    trial = path.with_name(f"{path.stem}-retake.flac")
    for _ in range(RETAKES):
        if not issues:
            break
        log("\n".join(f"🟡 {task['index']}/{task['total']} retaking {issue}" for issue in issues))
        generate_segment(**{**task, "segment_path": trial})
        found = check_segment(task["segment"], trial)
        better = len("".join(found)) < len("".join(issues))
        for old in path.parent.glob(f"{path.stem}.*" if better else f"{trial.stem}.*"):
            old.unlink()
        if better:
            issues = found
            for new in path.parent.glob(f"{trial.stem}.*"):
                os.replace(new, new.with_name(new.name.replace("-retake", "", 1)))
    return issues


def render_pcm_to_flac(audio_pcm: bytes, output_path: Path) -> None:
    """Cache Gemini's 24kHz mono PCM losslessly; publish only complete segments."""
    if not audio_pcm or len(audio_pcm) % 2:
        raise ValueError("Gemini audio must contain whole 16-bit PCM samples")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".podcast-", dir=output_path.parent) as temp:
        pcm_path = Path(temp) / "segment.pcm"
        flac_path = Path(temp) / "segment.flac"
        pcm_path.write_bytes(audio_pcm)
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "s16le",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-i",
                str(pcm_path),
                "-c:a",
                "flac",
                str(flac_path),
            ],
            check=True,
        )
        os.replace(flac_path, output_path)


def level_segment(source: Path, target: Path, pause: float) -> None:
    """Copy a segment at the book's loudness, followed by a pause."""
    measured = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(source), "-af", "ebur128", "-f", "null", "-"],
                              check=True, capture_output=True, text=True, errors="replace").stderr
    loudness = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", measured)[-1])
    gain = max(-6.0, min(6.0, LOUDNESS - loudness)) if loudness > -50 else 0.0  # Under 0.4 s reads as silence
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-af",
                    f"volume={gain:.2f}dB,alimiter=limit=0.7:level=0,apad=pad_dur={pause}",
                    "-ar", "24000", "-c:a", "flac", str(target)], check=True)


def stitch_book(segments: list[Segment], paths: list[Path], output_path: Path, format_name: str, tags: dict[str, str]) -> None:
    """Level each segment, add pauses, and encode the book once."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".podcast-", dir=output_path.parent) as temp:
        levelled = [Path(temp) / f"{i:04d}.flac" for i in range(len(paths))]
        kinds = [segment.kind for segment in segments]
        ends = ["before_heading" if following == "heading" != kind else kind for kind, following in zip(kinds, kinds[1:] + [""])]
        with ThreadPoolExecutor() as executor:
            list(executor.map(level_segment, paths, levelled, [PAUSES[end] for end in ends]))
        stitch_segments(levelled, output_path, format_name, book=True, tags=tags)


def stitch_segments(segment_paths: list[Path], output_path: Path, format_name: str, book: bool = False,
                    tags: dict[str, str] | None = None) -> None:
    """Concatenate lossless FLAC segments, then encode the podcast only once."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".podcast-", dir=output_path.parent) as temp:
        list_path = Path(temp) / "segments.txt"
        staged_path = Path(temp) / f"podcast.{format_name}"
        with list_path.open("w", encoding="utf-8") as f:
            for segment_path in segment_paths:
                escaped_path = str(segment_path.resolve()).replace("'", "'\\''")
                f.write(f"file '{escaped_path}'\n")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                *codec_args(format_name, book),
                *(arg for key, value in (tags or {}).items() for arg in ("-metadata", f"{key}={value}")),
                str(staged_path),
            ],
            check=True,
        )
        os.replace(staged_path, output_path)


def generate_segment(
    *,
    index: int,
    total: int,
    segment: Segment,
    voice: str,
    model: str,
    segment_path: Path,
    style: str = "",
) -> Path:
    """Generate one uncached segment and return its path."""
    log(f"{index}/{total} generating {segment.speaker} ({voice})")
    audio_pcm = request_gemini_audio(segment, voice, model, *([style] if style else []))
    render_pcm_to_flac(audio_pcm, segment_path)
    return segment_path


def audio_minutes(paths: list[Path]) -> float:
    seconds = 0.0
    for path in paths:
        seconds += float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                         "default=nk=1:nw=1", str(path)], check=True, capture_output=True, text=True).stdout)
    return seconds / 60


def estimate(segments: list[Segment], model: str, check: bool) -> dict[str, Any]:
    """Length and cost before generating anything."""
    words = sum(len(segment.text.split()) for segment in segments)
    audio = words / WORDS_PER_MINUTE * 60 * AUDIO_TOKENS
    usd = price(model, words * 1.35, audio)
    if usd is not None and check:
        # Measured on a 5,700-word book: the second model hears most segments, and about a fifth get a retake
        usd = 1.2 * (usd + price(CHECK_MODELS[0], audio, words * 1.35) + price(CHECK_MODELS[1], audio, words * 1.35) * 0.75)
    return {"words": words, "minutes": round(words / WORDS_PER_MINUTE, 1), "usd": usd and round(usd, 3)}


def log_cost(cache_dir: Path, result: dict[str, Any], calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Add this run to the monthly cost log. Return its cost, and the cost of all runs of this file so far."""
    cost: dict[str, Any] = {"usd": 0.0, "voice_usd": 0.0, "check_usd": 0.0}
    for call in calls:
        cost["usd"] += call["usd"] or 0
        cost[f"{call['kind']}_usd"] += call["usd"] or 0
    if unpriced := sorted({call["model"] for call in calls if call["usd"] is None}):
        cost["unpriced"] = unpriced
    now, markdown = datetime.now().astimezone(), Path(result["input"]).name
    row = {"time": f"{now:%Y-%m-%dT%H:%M:%S%z}", **{k: result.get(k) for k in ("status", "input", "output", "model", "minutes")},
           "words": result["estimate"]["words"], **cost}
    cache_dir.mkdir(parents=True, exist_ok=True)
    with (cache_dir / f"{now:%Y-%m}-runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    rows = [json.loads(line) for path in cache_dir.glob("*-runs.jsonl") for line in path.read_text(encoding="utf-8").splitlines()]
    cost["file_total_usd"] = sum(r["usd"] for r in rows if Path(r["input"]).name == markdown)  # Paths differ inside dev.sh
    return cost


def render_podcast(
    markdown_path: Path,
    output_path: Path,
    model: str,
    cache_dir: Path,
    dry_run: bool,
    parallel: int,
    check: bool = True,
    redo: tuple[int, ...] = (),
) -> dict[str, Any]:
    """Parse Markdown, generate cached segments, and stitch the final audio."""
    if parallel < 1:
        raise typer.BadParameter("--parallel must be at least 1")
    cleanup_cache(cache_dir)
    frontmatter, body = split_frontmatter(markdown_path.read_text(encoding="utf-8"))
    configured_speakers = frontmatter.get("speakers", {})
    if configured_speakers is None:
        configured_speakers = {}
    if not isinstance(configured_speakers, dict):
        raise typer.BadParameter("front matter `speakers` must be a mapping")

    narrator, style = str(frontmatter.get("narrator") or ""), str(frontmatter.get("style") or "")
    check = check and bool(narrator)  # Podcasts are short and chatty enough to skip it
    segments = narrator_segments(body) if narrator else parse_segments(body)
    voice_map = assign_voices(segments, {"narrator": narrator} if narrator else configured_speakers)
    if bad := [index for index in redo if not 1 <= index <= len(segments)]:
        raise typer.BadParameter(f"--redo {bad[0]}: pick from 1 to {len(segments)}")
    format_name = audio_format(output_path)
    result = {
        "status": "dry-run" if dry_run else "ok",
        "input": str(markdown_path.resolve()),
        "output": str(output_path.resolve()),
        "audio_format": format_name,
        "model": model,
        "cache_dir": str(cache_dir.resolve()),
        "parallel": parallel,
        "item_count": len(segments),
        "speaker_voices": voice_map,
        "estimate": estimate(segments, model, check),
        "items": [
            {
                "index": index,
                "speaker": segment.speaker,
                "voice": voice_map[segment.speaker],
                "chars": len(segment.text),
            }
            for index, segment in enumerate(segments, start=1)
        ],
    }

    log("Speaker voices: " + ", ".join(f"{speaker}={voice}" for speaker, voice in voice_map.items()))
    log(f"Items to generate: {len(segments)}")
    log(f"Parallel workers: {parallel}")
    guess = result["estimate"]
    log(f"Estimate: {guess['words']:,} words, {guess['minutes']} min, "
        + (f"${guess['usd']:.2f}" if guess["usd"] is not None else f"unknown cost: add {model} to PRICES"))
    if dry_run:
        return result

    first_call = len(CALLS)
    result["status"] = "failed"  # Until it isn't: a failed run still costs money
    try:
        generate(result, segments, voice_map, model, style, cache_dir, output_path, parallel, check, redo, narrator, frontmatter, body)
    finally:
        cost = result["cost"] = log_cost(cache_dir, result, CALLS[first_call:])
        log(f"{'🟢' if result['status'] == 'ok' else '🔴'} Cost ${cost['usd']:.3f} (voice ${cost['voice_usd']:.3f}, "
            f"check ${cost['check_usd']:.3f}). All runs of this file: ${cost['file_total_usd']:.3f}"
            + (f". Not counted, no price in PRICES: {', '.join(cost['unpriced'])}" if "unpriced" in cost else ""))
    return result


def generate(result: dict[str, Any], segments: list[Segment], voice_map: dict[str, str], model: str, style: str, cache_dir: Path,
             output_path: Path, parallel: int, check: bool, redo: tuple[int, ...], narrator: str, frontmatter: dict[str, Any],
             body: str) -> None:
    """Generate missing segments, check them if asked, and stitch. Updates result."""
    format_name = result["audio_format"]
    segment_dir = cache_dir / "segments"
    segment_paths = []
    missing_tasks: dict[Path, dict[str, Any]] = {}
    for index, segment in enumerate(segments, start=1):
        voice = voice_map[segment.speaker]
        segment_path = segment_dir / f"{cache_key(segment, voice, model, style)}.flac"
        segment_paths.append(segment_path)
        if index in redo:
            for path in segment_dir.glob(f"{segment_path.stem}.*"):
                path.unlink()
        if segment_path.exists():
            log(f"{index}/{len(segments)} cache hit {segment.speaker} ({voice})")
            continue
        missing_tasks.setdefault(
            segment_path,
            {
                "index": index,
                "total": len(segments),
                "segment": segment,
                "voice": voice,
                "model": model,
                "segment_path": segment_path,
                "style": style,
            },
        )

    with ThreadPoolExecutor(max_workers=parallel) as executor:
        futures = [executor.submit(generate_segment, **task) for task in missing_tasks.values()]
        for future in as_completed(futures):
            future.result()

    if check:
        log(f"Checking {len(segments)} segments against the text")
        with ThreadPoolExecutor(max_workers=parallel) as executor:
            found = list(executor.map(check_segment, segments, segment_paths))
            # Only new segments: a difference that survived earlier retakes shouldn't cost more on every run
            retakes = {i: executor.submit(retake, task, found[i]) for task in missing_tasks.values() if found[i := task["index"] - 1]}
            for i, future in retakes.items():
                found[i] = future.result()
        result["check"] = {str(index): issues for index, issues in enumerate(found, start=1) if issues}
        for index, issues in result["check"].items():
            log("\n".join(f"🟡 {index}/{len(segments)} {issue}" for issue in issues))
        log(f"🟡 Listen to these, or rerun with --redo {','.join(result['check'])}" if result["check"]
            else f"🟢 All {result['estimate']['words']:,} words heard")

    log(f"Stitching {len(segment_paths)} segments -> {output_path}")
    if narrator:
        title = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        tags = {"title": plain(title[1]) if title else output_path.stem, "artist": str(frontmatter.get("author") or ""), "genre": "Audiobook"}
        stitch_book(segments, segment_paths, output_path, format_name, tags)
    else:
        stitch_segments(segment_paths, output_path, format_name)
    result["minutes"] = round(audio_minutes([output_path]), 1)
    result["status"] = "ok"


def describe() -> dict[str, Any]:
    """Return a compact machine-readable CLI contract."""
    return {
        "name": "podcast.py",
        "description": __doc__,
        "input": "One Markdown file with speaker labels like `Alex: words`, or prose with `narrator: VOICE` in its front matter.",
        "frontmatter": {"speakers": "Speaker: Voice map", "narrator": "Voice for a book", "style": "Optional short delivery note, never read out", "author": "MP3 artist"},
        "environment": ["GEMINI_API_KEY"],
        "options": {
            "markdown_file": "Required path to the input Markdown file.",
            "--output": "Output audio path. Defaults to MARKDOWN-BASENAME.mp3, with a timestamp if that exists. Use .opus for Opus.",
            "--model": f"Gemini TTS model. Default: {DEFAULT_MODEL}.",
            "--parallel": "Number of parallel segment generators. Default: 4.",
            "--no-check": "Books only: skip transcribing the audio to compare it with the text.",
            "--redo": "Segment numbers to generate again, e.g. 7,12.",
            "--dry-run": "Parse and report work, length and cost without calling Gemini or ffmpeg.",
            "--format": "text or json.",
        },
        "cost_log": str(DEFAULT_CACHE_DIR / "YYYY-MM-runs.jsonl"),
        "examples": [
            "podcast.py notes.md --dry-run",
            "podcast.py notes.md --output episode.mp3",
            "podcast.py notes.md --output episode.opus",
            "podcast.py notes.md --parallel 8",
            "podcast.py notes.md --dry-run --format json | jaq .speaker_voices",
        ],
    }


@app.command()
def main(
    markdown_file: Path | None = typer.Argument(None, dir_okay=False, help="Input Markdown file."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output .mp3 or .opus path."),
    model: str = typer.Option(DEFAULT_MODEL, "--model", help="Gemini TTS model."),
    cache_dir: Path = typer.Option(DEFAULT_CACHE_DIR, "--cache-dir", help="Cache directory."),
    parallel: int = typer.Option(4, "--parallel", "-j", help="Parallel segment generators."),
    check: bool = typer.Option(True, "--check/--no-check", help="Books: transcribe the audio and compare it with the text."),
    redo: str = typer.Option("", "--redo", help="Segments to generate again, e.g. 7,12."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report length and cost; do not call Gemini or ffmpeg."),
    output_format: str = typer.Option("text", "--format", help="text or json."),
    show_describe: bool = typer.Option(False, "--describe", help="Print machine-readable CLI contract."),
) -> None:
    """Render Markdown as a podcast (speaker labels) or an audiobook (narrator: VOICE in the front matter).

    Examples:
      podcast.py book.md --dry-run
      podcast.py book.md -o book.mp3 --redo 7,12
      podcast.py notes.md --dry-run
      podcast.py notes.md --output episode.mp3
      podcast.py notes.md --output episode.opus
      podcast.py notes.md --parallel 8
      podcast.py notes.md --dry-run --format json | jaq .speaker_voices
      podcast.py --describe | jaq .
    """
    if show_describe:
        print(json.dumps(describe(), indent=2))
        return
    if markdown_file is None:
        raise typer.BadParameter("markdown_file is required unless --describe is used")
    if not markdown_file.exists():
        raise typer.BadParameter(f"{markdown_file} does not exist")
    if output_format not in {"text", "json"}:
        raise typer.BadParameter("--format must be text or json")
    if not re.fullmatch(r"(\d+(,\d+)*)?", redo):
        raise typer.BadParameter("--redo takes segment numbers, e.g. --redo 7,12")

    result = render_podcast(
        markdown_file,
        output or default_output_path(markdown_file),
        model=model,
        cache_dir=cache_dir.expanduser(),
        dry_run=dry_run,
        parallel=parallel,
        check=check,
        redo=tuple(int(index) for index in redo.split(",") if index),
    )
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        usd = result["cost"]["usd"] if "cost" in result else result["estimate"]["usd"]
        print(f"{result['status']}\t{result['output']}\t{result['item_count']} items\t"
              f"{result.get('minutes', result['estimate']['minutes'])} min\t{'cost unknown' if usd is None else f'${usd:.3f}'}")


if __name__ == "__main__":
    app()
