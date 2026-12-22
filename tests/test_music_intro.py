from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import typer
from mutagen.id3 import ID3
from typer.testing import CliRunner

SCRIPT = Path(__file__).resolve().parents[1] / "music-intro"
loader = importlib.machinery.SourceFileLoader("music_intro", str(SCRIPT))
spec = importlib.util.spec_from_loader("music_intro", loader)
music_intro = importlib.util.module_from_spec(spec)
loader.exec_module(music_intro)

RUNNER = CliRunner()
SONGS = [
    "Thaandavam.Oru Paadhi Kadhavu.mp3",
    "Keladi Kanmani.Nee Paadhi Naan Paadhi.mp3",
    "Anandha Thaandavam.Kallil Aadum.mp3",
    "Nayagan.Nila Athu.mp3",
    "Minsara Kanavu.Vennilavae.mp3",
]
SOURCE = {"groundingMetadata": {"groundingChunks": [{"web": {"title": "wiki", "uri": "https://example.test/a"}}],
                                "webSearchQueries": ["q1", "q2"]}}
SCRIPT_USAGE = {"promptTokenCount": 1000, "candidatesTokenCount": 200}  # $0.0008 on 3.5-flash-lite
VOICE_USAGE = {"promptTokenCount": 100, "candidatesTokenCount": 25}  # $0.0006 on 3.1-flash-tts


@pytest.fixture
def music(tmp_path: Path) -> Path:
    for name in SONGS:
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "musicdump.csv").write_text(
        "filename,TCON,TDRC,TALB,TIT2,TCOM,TPE1,TEXT\n"
        "Thaandavam.Oru Paadhi Kadhavu.mp3,Tamil,2012,Thaandavam,Oru Paadhi Kadhavu,G. V. Prakash Kumar,"
        "\"Haricharan, Vandana Srinivasan\",\n",
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.parametrize(
    "query, expected",
    [
        ("oru paadhi", "Thaandavam.Oru Paadhi Kadhavu.mp3"),
        ("ORU PAADHI", "Thaandavam.Oru Paadhi Kadhavu.mp3"),
        ("oru-paadhi", "Thaandavam.Oru Paadhi Kadhavu.mp3"),
        ("nee paadhi", "Keladi Kanmani.Nee Paadhi Naan Paadhi.mp3"),
        ("thaandavam", "Thaandavam.Oru Paadhi Kadhavu.mp3"),  # Earlier word hit beats "Anandha Thaandavam"
        ("nila ath", "Nayagan.Nila Athu.mp3"),  # Word prefixes
        ("Nayagan.Nila Athu.mp3", "Nayagan.Nila Athu.mp3"),  # Pasted .mp3 filename
        ("vennilave", "Minsara Kanavu.Vennilavae.mp3"),  # Fuzzy spelling
    ],
)
def test_find_song_best_case_insensitive_match(music: Path, query: str, expected: str) -> None:
    assert music_intro.find_song(query, music).name == expected


def test_find_song_ignores_intros_and_reports_closest(music: Path) -> None:
    (music / "Nayagan.Nila Athu.Intro 1.mp3").write_bytes(b"")
    (music / "Intro").mkdir()
    (music / "Intro" / "Nayagan.Nila Athu.Intro 2.mp3").write_bytes(b"")
    assert music_intro.find_song("nila athu", music).name == "Nayagan.Nila Athu.mp3"
    with pytest.raises(typer.BadParameter, match="Closest"):
        music_intro.find_song("zzzz qqqq", music)


def test_intro_path_goes_in_intro_dir_past_highest_existing(music: Path) -> None:
    song = music / "Thaandavam.Oru Paadhi Kadhavu.mp3"
    assert music_intro.intro_path(song) == music / "Intro" / "Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3"
    (music / "Intro").mkdir()
    (music / "Intro" / "Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3").write_bytes(b"")
    (music / "Thaandavam.Oru Paadhi Kadhavu.Intro 3.mp3").write_bytes(b"")  # Older intro next to the song
    assert music_intro.intro_path(song) == music / "Intro" / "Thaandavam.Oru Paadhi Kadhavu.Intro 4.mp3"


def test_voice_alternates_across_intros(music: Path) -> None:
    first = music_intro.pick_voice(music)
    (music / "Intro").mkdir()
    (music / "Intro" / "Nayagan.Nila Athu.Intro 1.mp3").write_bytes(b"")
    assert {first, music_intro.pick_voice(music)} == {"Sulafat", "Achird"}


def test_song_tags_merge_filename_and_musicdump(music: Path) -> None:
    tags = music_intro.song_tags(music / "Thaandavam.Oru Paadhi Kadhavu.mp3")
    assert tags["composer"] == "G. V. Prakash Kumar"
    assert tags["singers"] == "Haricharan, Vandana Srinivasan"
    assert "lyricist" not in tags  # Blank cells are not passed as facts
    assert music_intro.song_tags(music / "Nayagan.Nila Athu.mp3") == {"film": "Nayagan", "song": "Nila Athu"}


def test_script_payload_insists_on_search_and_preferences() -> None:
    payload = music_intro.build_script_payload({"film": "Nayagan", "song": "Nila Athu"}, "Achird")
    assert payload["tools"] == [{"google_search": {}}]
    assert "generationConfig" not in payload  # First try is the cheap one, without thinking
    system = payload["systemInstruction"]["parts"][0]["text"]
    for rule in ("Tamil", "Hook + ID", "Skip stats and credits", "trivia about the song beats trivia about the film",
                 "not on the song's name", "Zero FM-radio clichés", "Length follows the material",
                 "count the genuinely interesting trivia", "about 20 words to name the film and song",
                 "about 35 words for each piece of trivia", "never pad", "always"):
        assert rule in system
    user = payload["contents"][0]["parts"][0]["text"]
    assert "male" in user and "Search Google first" in user and '"Nayagan Nila Athu Tamil song making interview"' in user


@pytest.mark.parametrize("seconds, words", [(15, "45 to 55 words"), (60, "178 to 218 words")])
def test_script_payload_fixed_length_and_thinking(seconds: int, words: str) -> None:
    payload = music_intro.build_script_payload({"film": "Nayagan", "song": "Nila Athu"}, "Sulafat", seconds, think=True)
    system = payload["systemInstruction"]["parts"][0]["text"]
    assert f"{seconds} seconds" in system and words in system
    assert payload["generationConfig"] == music_intro.THINKING


@pytest.mark.parametrize("value, expected", [("auto", "auto"), ("AUTO", "auto"), ("45", 45), (60, 60)])
def test_parse_seconds_accepts_auto_or_whole_seconds(value, expected) -> None:
    assert music_intro.parse_seconds(value) == expected


@pytest.mark.parametrize("value", ["5", "200", "half", "30.5"])
def test_parse_seconds_rejects_others(value) -> None:
    with pytest.raises(typer.BadParameter):
        music_intro.parse_seconds(value)


def test_parse_script_cleans_text_and_collects_sources() -> None:
    result = {"candidates": [{"content": {"parts": [{"text": '"**வணக்கம்**\n  நண்பர்களே"'}]}, **SOURCE}]}
    assert music_intro.parse_script(result) == ("வணக்கம் நண்பர்களே", [{"title": "wiki", "uri": "https://example.test/a"}])
    with pytest.raises(RuntimeError):
        music_intro.parse_script({"candidates": [{"content": {"parts": []}}]})


def test_resolve_sources_swaps_google_redirects_for_real_pages(monkeypatch) -> None:
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
    broken = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/broken"

    def fake_get(url: str, **kwargs):
        assert kwargs["follow_redirects"] is False  # Never download the source page itself
        if url == broken:
            raise music_intro.httpx.ConnectError("offline")
        return music_intro.httpx.Response(302, headers={"location": "https://en.wikipedia.org/wiki/Nayakan"},
                                          request=music_intro.httpx.Request("GET", url))

    monkeypatch.setattr(music_intro.httpx, "get", fake_get)
    sources = [{"title": "wikipedia.org", "uri": redirect}, {"title": "x", "uri": broken},
               {"title": "y", "uri": "https://example.test/a"}]
    assert [s["uri"] for s in music_intro.resolve_sources(sources)] == [
        "https://en.wikipedia.org/wiki/Nayakan", broken, "https://example.test/a"]  # Failures keep the link


def test_dry_run_makes_no_api_calls(music: Path, monkeypatch) -> None:
    monkeypatch.setattr(music_intro.httpx, "post", lambda *a, **k: pytest.fail("API called in dry run"))
    result = RUNNER.invoke(music_intro.app, ["oru paadhi", "--music-dir", str(music), "--dry-run",
                                             "--seconds", "60", "--format", "json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["status"] == "dry-run" and payload["seconds_target"] == 60
    assert payload["output"].endswith("Intro/Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3")
    assert not (music / "Intro").exists()  # Dry runs create nothing


def fake_gemini(calls: list, searches: list[bool] | None = None):
    """Script calls return grounded text unless `searches` says that try skipped the search."""
    searches = list(searches or [])

    def fake(model: str, payload: dict) -> dict:
        calls.append((model, "generationConfig" in payload))
        if "tools" in payload:
            searched = searches.pop(0) if searches else True
            return {"candidates": [{"content": {"parts": [{"text": "இது ஒரு சோதனை."}]}, **(SOURCE if searched else {})}],
                    "usageMetadata": SCRIPT_USAGE}
        pcm = b"\x00\x10" * 24000  # 1 s of 24 kHz mono 16-bit PCM
        return {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(pcm).decode()}}]}}],
                "usageMetadata": VOICE_USAGE}
    return fake


def test_make_intro_writes_mono_mp3_in_intro_dir_and_reuses_cache(music: Path, tmp_path: Path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls))
    cache = tmp_path / "cache"
    args = {"music_dir": music, "model": "m", "tts_model": "tts", "voice": "Sulafat", "cache_dir": cache,
                "dry_run": False, "text_only": False, "bitrate": "16k"}
    first = music_intro.make_intro("oru paadhi", **args)
    output = Path(first["output"])
    assert output == music / "Intro" / "Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3" and output.exists()
    assert first["script"] == "இது ஒரு சோதனை." and first["seconds"] == 1.0 and first["sources"]
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,channels",
                            "-of", "json", str(output)], check=True, capture_output=True, text=True).stdout
    assert json.loads(probe)["streams"][0] == {"codec_name": "mp3", "channels": 1}
    assert calls == [("m", False), ("tts", True)]
    id3 = ID3(output)
    assert [str(f) for f in id3.getall("USLT")] == ["இது ஒரு சோதனை."]  # The script, as the lyrics
    assert "wiki: https://example.test/a" in str(id3.getall("COMM:Sources:eng")[0])

    second = music_intro.make_intro("oru paadhi", **args)  # Intro 2: new script, new audio
    assert second["output"].endswith("Intro/Thaandavam.Oru Paadhi Kadhavu.Intro 2.mp3")
    assert calls[2:] == [("m", False)]  # Same script text reuses the cached audio
    assert not list((music / "Intro").glob(".music-intro-*"))


def test_default_keeps_an_unsourced_script_after_one_call(music: Path, tmp_path: Path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls, searches=[False]))
    kept = music_intro.make_intro("nila athu", music, "m", "tts", None, tmp_path, False, True, "16k")
    assert kept["script"] == "இது ஒரு சோதனை." and kept["sources"] == [] and calls == [("m", False)]


def test_audio_logging_is_compact_and_reports_cents(music: Path, tmp_path: Path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls))
    result = RUNNER.invoke(music_intro.app, ["oru paadhi", "--voice", "Sulafat", "--music-dir", str(music),
                                             "--cache-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Thaandavam.Oru Paadhi Kadhavu.mp3 -> Intro/Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3 " \
           "(voice: Sulafat, duration: auto)" in result.output
    assert "script: 3 words (~1 s spoken), 1 sources" in result.output
    assert "🟢 Intro/Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3 (1.0 s, " in result.output
    assert "c (script " in result.output and "c, voice " in result.output
    assert "ok\t" not in result.output and "🟢 saved" not in result.output and "🟢 cost:" not in result.output


def test_must_search_thinks_and_retries_until_gemini_searches(music: Path, tmp_path: Path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls, searches=[False, True]))
    result = music_intro.make_intro("nila athu", music, "m", "tts", None, tmp_path, False, True, "16k",
                                    must_search=True)
    assert result["sources"] and calls == [("m", True), ("m", True)]


def test_must_search_saves_nothing_when_gemini_never_searches(music: Path, tmp_path: Path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls, searches=[False] * 3))
    result = RUNNER.invoke(music_intro.app, ["nila athu", "--music-dir", str(music), "--cache-dir", str(tmp_path),
                                             "--must-search"])
    assert result.exit_code == 1 and "didn't search the web" in result.output
    assert [think for _, think in calls] == [True, True, True]
    assert not (music / "Intro").exists() and not list(tmp_path.glob("script-*"))  # Nothing saved or cached


def test_cost_counts_only_calls_made_this_run(music: Path, tmp_path: Path, monkeypatch) -> None:
    assert music_intro.DEFAULT_MODEL == "gemini-4-hydrogen" and music_intro.DEFAULT_MODEL in music_intro.PRICES
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls))
    args = {"music_dir": music, "model": "gemini-3.5-flash-lite", "tts_model": "gemini-3.1-flash-tts-preview",
                "voice": "Sulafat", "cache_dir": tmp_path / "cache", "dry_run": False, "text_only": False, "bitrate": "16k"}
    first = music_intro.make_intro("oru paadhi", **args)["cost"]
    assert first["script_usd"] == pytest.approx(0.0008) and first["voice_usd"] == pytest.approx(0.0006)
    assert first["usd"] == pytest.approx(0.0014) and first["searches"] == 2 and first["unpriced"] == []
    second = music_intro.make_intro("oru paadhi", **args)["cost"]  # New script, same text, so cached voice
    assert second["usd"] == pytest.approx(0.0008) and second["voice_usd"] == 0
    assert "0.08c (script 0.08c, voice 0.00c)" in music_intro.describe_cost(second)
    assert "2 searches (free up to 5,000 a month, then 1.4c)" in music_intro.describe_cost(second)
    assert music_intro.cost_summary([{"kind": "script", "model": "new-model", "usage": SCRIPT_USAGE,
                                      "searches": 0}])["unpriced"] == ["new-model"]


def test_several_songs_in_one_run_and_one_failure_does_not_stop_the_rest(music: Path, tmp_path: Path,
                                                                          monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls))
    result = RUNNER.invoke(music_intro.app, ["oru paadhi", "zzzz qqqq", "nila athu", "--text-only",
                                             "--music-dir", str(music), "--cache-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "# Thaandavam.Oru Paadhi Kadhavu.mp3" in result.output and "# Nayagan.Nila Athu.mp3" in result.output
    assert "1 of 3 songs failed" in result.output and len(calls) == 2


def test_text_only_does_not_voice_or_save(music: Path, tmp_path: Path, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(music_intro, "gemini", fake_gemini(calls))
    result = music_intro.make_intro("nila athu", music, "m", "tts", None, tmp_path, False, True, "16k")
    assert result["status"] == "text-only" and calls == [("m", False)]
    assert not list(music.glob("*Intro*"))


def test_tts_safety_retries_then_falls_back_to_alternate_voice(music: Path, tmp_path: Path, monkeypatch) -> None:
    tts_voices: list[str] = []
    pcm = b"\x00\x10" * 24000

    def fake(model: str, payload: dict) -> dict:
        if "tools" in payload:
            return {"candidates": [{"content": {"parts": [{"text": "இது ஒரு சோதனை."}]}, **SOURCE}],
                    "usageMetadata": SCRIPT_USAGE}
        voice = payload["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"]
        tts_voices.append(voice)
        if voice == "Achird":
            return {"candidates": [{"finishReason": "SAFETY", "index": 0}], "usageMetadata": VOICE_USAGE}
        return {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(pcm).decode()}}]}}],
                "usageMetadata": VOICE_USAGE}

    monkeypatch.setattr(music_intro, "gemini", fake)
    result = RUNNER.invoke(music_intro.app, ["oru paadhi", "--voice", "Achird", "--music-dir", str(music),
                                             "--cache-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert tts_voices == ["Achird", "Achird", "Sulafat"]
    assert "🟡 TTS SAFETY (Achird, attempt 1/2); retrying" in result.output
    assert "🟡 TTS SAFETY with Achird; falling back to voice Sulafat" in result.output
    assert (music / "Intro" / "Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3").exists()


def test_tts_safety_exhaustion_fails_song_without_aborting_batch(music: Path, tmp_path: Path, monkeypatch) -> None:
    pcm = b"\x00\x10" * 24000

    def fake(model: str, payload: dict) -> dict:
        if "tools" in payload:
            text = payload["contents"][0]["parts"][0]["text"]
            return {"candidates": [{"content": {"parts": [{"text": f"ஸ்கிரிப்ட்: {'fail' if 'Oru Paadhi' in text else 'ok'}"}]}, **SOURCE}],
                    "usageMetadata": SCRIPT_USAGE}
        if "fail" in payload["contents"][0]["parts"][0]["text"]:
            return {"candidates": [{"finishReason": "SAFETY", "index": 0}], "usageMetadata": VOICE_USAGE}
        return {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(pcm).decode()}}]}}],
                "usageMetadata": VOICE_USAGE}

    monkeypatch.setattr(music_intro, "gemini", fake)
    result = RUNNER.invoke(music_intro.app, ["oru paadhi", "nila athu", "--music-dir", str(music),
                                             "--cache-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "🔴 oru paadhi: Gemini TTS returned no audio (SAFETY after retries and voice fallback)" in result.output
    assert "1 of 2 songs failed" in result.output
    assert (music / "Intro" / "Nayagan.Nila Athu.Intro 1.mp3").exists()
    assert not (music / "Intro" / "Thaandavam.Oru Paadhi Kadhavu.Intro 1.mp3").exists()
