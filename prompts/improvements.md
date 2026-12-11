# Project review — 10 November 2026

The executable verification gate passes. The requested retirements and clipboard consolidation are complete. The remaining priorities are complete Discourse extraction, safe concurrent context rebuilds, and music-history writer coordination.

## Coverage and limits

In the initial audit, all 281 tracked files were inventoried and searched. The review combined repository-wide static checks with manual inspection of scripts, configuration, existing tests, prompt specifications, and especially failure/data-loss paths. This is a broad audit, not a claim that every line or every external integration has been semantically verified.

- Parsed/scanned 83 non-archived Python files, including tests and extensionless Python commands; syntax-checked 33 shell scripts, Fish configuration, and tracked JavaScript.
- Ran every focused test recipe independently to expose failures hidden by the fail-fast aggregate recipe, then ran the repaired aggregate gate.
- Used temporary Git repositories, fake API responses, mock clipboard/voice tools, and synthetic archives for destructive-path checks.
- Preserved the existing LinkedIn work and `prompts/scripts.md`. The branch advanced concurrently during the initial audit. The follow-up committed the complete reviewed tree as `73d2169` before making the requested retirements.
- Did not run live archiving/deletion, send mail, change calendar events, sync phones/Plutonium, install services, rebuild the development image, or exercise paid inference. Browser tests used the existing offline fixtures. GNOME widget behavior was checked with the existing stand-ins. The follow-up updated and read back the single live Ctrl+Alt+C command; an actual desktop keypress was not simulated.

## Fixed

### Retirements and consolidation — 10 November 2026

These items are resolved by retirement from the active workflow, rather than by repairing every known limitation in the archived code. The archived files are retained unchanged as historical references.

| Completed item | Outcome and reason |
| --- | --- |
| Meet archival and its remaining identity/integrity risks | Moved `backupmeet.py` to [archive/backupmeet.py](../archive/backupmeet.py). I use ChatGPT when required, including bulk-download automation. Removed the daily job and its obsolete `--yes` caller. |
| Drive result truncation/cache concerns | Moved `gwslog.py` to [archive/gwslog.py](../archive/gwslog.py). I use ChatGPT weekly, when required, to summarize Drive activity rather than just list it. |
| Email context cache/attachment identity concerns | Moved `emailai` to [archive/emailai](../archive/emailai). I use ChatGPT because it has more context. |
| GitHub scoring reliability/completeness concerns | Moved `githubscore.py` to [archive/githubscore.py](../archive/githubscore.py). I use ChatGPT because it evaluates developers on broader, evolving criteria. |
| Duplicate Codex session listing | Moved `codexlist` to [archive/codexlist](../archive/codexlist). I use [agentlog.py](../agentlog.py). |
| CLI queries to assistant websites | Moved `q` to [archive/q](../archive/q). I do not query ChatGPT, Claude, or other assistants from the CLI. |
| Duplicate rich-text conversion wrapper | Deleted `copy-to-markdown.sh`. [rofi/rofi-clip.sh](../rofi/rofi-clip.sh) now supports `--html-to-markdown`, retaining direct conversion, failure preservation, and clipboard/primary-selection writes. Updated Ctrl+Alt+C in [setup/media-keys.dconf](../setup/media-keys.dconf); Ctrl+Alt+M retains its menu. |
| Unneeded artifacts | Deleted the misnamed DOCX `download.xml`, empty `sent.csv`, and expired one-off `archive/asu`, as requested. |
| Documentation and review organization | Documented every archive reason in [README.md](../README.md), removed stale daily-service documentation, and moved this review from the repository root into `prompts/`, preserving working relative links. |

### Earlier audit fixes

| Area | Concrete change and evidence |
| --- | --- |
| [justfile](../justfile) | Added the existing Twitter, translation, and AI Usage tests to the complete gate. The archived Python LinkedIn test path was also repaired and now passes; that path correction is already included in the concurrent branch changes. |
| [backupchatgpt.py](../backupchatgpt.py) | Repaired `--describe` under installed Typer 0.29, which no longer exposes the old parameter `.type`. Regression asserts types, defaults, and repeated arguments. |
| [transcribe](../transcribe) | Restored default `--prompt "Transcribe"`, matching both `prompts/transcribe.md` and the existing tests. Custom prompts still work. |
| [ai-usage/format.js](../ai-usage/format.js) | Restored documented seven-day reset thresholds: amber within 24 hours, red within 12 hours. The previously omitted widget suite caught this mismatch. |
| [backupmeet.py](../archive/backupmeet.py) | Enforced the personal-account-only contract; validate fresh downloads before replacing prior local copies; re-check archive completion before deletion; regenerate stale Opus output; detect name collisions before applying `--limit`. Mocked tests prove truncated/non-DOCX downloads and incomplete archives cannot reach deletion. |
| [google_oauth.py](../google_oauth.py), [htmlemail.py](../htmlemail.py) | Shared private, atomic token writes: temporary files have mode 0600, failed replacement preserves previous credentials, and temporary files are cleaned. Existing permissive token files are secured on their next successful write. No real credentials were changed. |
| [git-stage-repo](../git-stage-repo) | Refuse to overwrite dirty separate snapshot directories by default, including untracked and ignored files. A disposable reproduction previously lost both tracked edits and an untracked file. `--force` now explicitly describes the discard behavior. |
| [gitget](../gitget) | Copy dotfiles and hidden directories, fail on clone/copy errors, reject malformed mappings, clean temporary clones on failure, and make `--help` succeed. Tested with spaces and multiple failure paths. |
| [tsv.jq](../tsv.jq) | Use the first row's header order for every row; handle empty input. Previously reversed-key objects silently put values under the wrong columns. Checked with both jq and jaq. |
| [rgb](../rgb) | Validate hexadecimal input and interpret decimal components with leading zeros correctly, including padded values; reject oversized/out-of-range input without partial stdout. |
| [chars](../chars) | Avoid crashing on unnamed Unicode code points. Checked unnamed, control, and supplementary characters. |
| Clipboard conversion | Failure-preservation coverage originally added for `copy-to-markdown.sh` now exercises the replacement direct mode in [rofi/rofi-clip.sh](../rofi/rofi-clip.sh). |
| [ask](../ask) | Pass `ask.md` as an actual system-prompt argument instead of embedding `-s` inside the user prompt; preserve multiword CLI prompts. All external tools were mocked for verification. |
| [daily-activities](../daily-activities) | Publish tab snapshots through a private temporary file. Browser/JSON failures now preserve the previous snapshot instead of truncating it. |
| [dev.test.sh](../dev.test.sh) | Register temporary directories in the parent shell, so the EXIT cleanup can actually remove them. Previously command substitutions lost every registration. Checked the actual extracted allocation/cleanup helpers. |
| [aboutmerge.py](../aboutmerge.py) | Refuse generated person headings containing path separators or NUL, preventing headings such as `../escape` from writing outside the notes directory. |
| [discourse.py](../discourse.py) | Require `--since` only for category mode; emit topics containing only an original post; include newly created original posts in category output even without replies. Tested with fake responses. |
| [backuptwitter.py](../backuptwitter.py) | Respect explicit `complete: false` even when the saved week contains no tweets, allowing incomplete empty weeks to be retried. Added an existing-module regression. |
| [emailai](../archive/emailai) | Prevent generated attachment names from colliding with real numbered names, e.g. `report.pdf`, another `report.pdf`, and `report-2.pdf`. Verified distinct names and bytes. |
| [githubscore.py](../archive/githubscore.py) | Escape strings in YAML output, send API progress to stderr, and pass test-tree cache parameters explicitly rather than depending on CLI-created globals. Checked YAML round-trip and stdout isolation. |
| [codexerrors.py](../codexerrors.py) | Honor relative `--log-dir` paths without changing cwd; recognize modern `exec_command`/`cmd` records and top-level exit codes; enforce short detail limits. Tested old and new log shapes. |
| Configuration/docs | Include `dev.dockerfile` in the hadolint filename pattern; fix six broken local links, invalid `q` examples, references to retired units, the MCP startup order/timeout text, and incomplete Plutonium sync documentation. Removed four unused test imports. |

## Remaining issues for review

Priorities reflect potential harm and misleading output, not implementation size. “Confirmed” means executed fixture or directly traced code behavior; integration concerns below are explicitly unverified.

### 1. Discourse completeness and edited-post semantics — confirmed code gaps

[discourse.py](../discourse.py): `collect_topic_posts()` and `stream_markdown()`.

Extraction consumes only the posts supplied in the initial topic response; it does not follow the complete post stream. Filtering uses `created_at` and topic `last_posted_at`, despite documentation promising created/edited posts. Old posts edited recently can be omitted, and the 60-old-topic stopping heuristic has no explicit completeness proof.

**Decision:** define whether the output includes creations, edits, or both, then implement full post pagination and fixture-test long topics and edits. The repaired single-post/topic CLI behavior does not solve these broader completeness issues.

### 2. Shared context rebuild temp path — confirmed concurrency hazard

[context.py](../context.py): `rebuild_database()`.

All rebuilds use the same `<database>.tmp` and unlink it at startup. Concurrent manual/scheduled rebuilds can interfere with each other's in-progress database. Rebuilding every source from scratch also repeats parsing of unchanged archives.

**Decision:** serialize rebuilds with a lock or introduce independently named temporary databases with a defined publication policy. Benchmark actual rebuild time before designing incremental indexing.

### 3. Music-history writers can race — code-level risk, not live-reproduced

[phonemusic](../phonemusic): `merge_history()`/`sync()` and [services/vlc-history.sh](../services/vlc-history.sh).

Phone sync reads and later replaces the laptop history while the VLC service appends to that same file. An append between the read and replacement can disappear. Current MP3 resume checks also verify remote size, not content, and select the first mounted MTP phone.

**Decision:** coordinate history writers or re-merge under a shared lock, then decide whether explicit device selection and content verification are needed. Requires an MTP/VLC integration test before calling the whole workflow verified.

### 4. Twitter completeness depends on upstream assumptions — integration unverified

[backuptwitter.py](../backuptwitter.py): `fetch()`, `complete_from_fetch()`, `existing_data_complete()`.

A short fetched batch is treated as exhaustion; legacy archives without completion metadata are trusted by default. The adapter subclasses a private initializer and changes a private package count constant. The explicit incomplete-empty-week bug is fixed, but current live pagination/completeness was not validated against X.

**Decision:** retain these documented shortcuts, or make completeness explicit from upstream pagination and add adapter contract tests before upgrading the dependency.

### 5. Metered-network policy differs between wrappers — confirmed inconsistency

[daily-activities](../daily-activities): `is_unmetered_connection()` returns on the first known unmetered device. [services/sync-plutonium.sh](../services/sync-plutonium.sh) rejects a known metered device even if another device is unmetered.

**Decision:** select the effective/default route, or define a consistent policy for multiple connected interfaces. Neither current check proves which interface a transfer will actually use. Live network routing was not changed.

### 6. Validation tooling needs a supported scope — confirmed

The targeted Python correctness/unused-code checks pass. The broader configured Ruff scan still reports **305 diagnostics** after these retirements, many being style suggestions, intentional Typer defaults, or explicit broad error handling. ShellCheck reports **22 warnings/errors**: ten in legacy `setup.bash`, four in `rofi-files.sh`, two each in `rofi-picker`/`codexusage`, and one each in `dev.sh`, `git-stage-repo`, `ask`, and `vlc-history.sh`.

Some findings are intentional: Bash supplies the coprocess PID, the picker uses a literal tilde for display, and `git-stage-repo` already validates its path. The old Windows helpers do contain unquoted argument forwarding and unchecked directory changes. The pre-commit mypy/formatting hooks and the complete container build were not exercised; `just verify` is a test gate, not proof that every hook passes.

**Decision:** identify maintained shell aliases, then fix or archive those groups; define which style/type checks should gate isolated single-file scripts. Avoid a repository-wide automated formatter/fix pass without agreeing on that scope.

### 7. Integration coverage remains uneven — confirmed coverage gap

There are no dedicated persistent test modules for several substantial tools, including `activities.py`, `phonesync`, `phonemusic`, and `git-stage-repo`. The retired tools are no longer active coverage priorities. Some repaired paths were verified with disposable fixtures in this review. In particular, the large phone migration/retirement path should have retained fixture coverage before further refactoring.

**Decision:** add small, offline regression modules for the maintained tools, then selected live tests for CDP selectors, Android/MTP, GNOME, systemd, and container/image behavior. New permanent test files were not added during this review, following the repository preference.

## Retirement candidates — confirm use before deletion

- [.qdrant-initialized](../.qdrant-initialized) is an empty marker; the global ignore file mentions it. Confirm whether external tools still use it before removing it.
- [archive/viz.py](../archive/viz.py) is Python 2 code and fails Python 3 parsing. It is already archived; decide whether the repository should retain historical artifacts.
- [codexerrors.py](../codexerrors.py), [codextools.py](../codextools.py), [codextags.py](../codextags.py), and [agentlog.py](../agentlog.py) still overlap. They expose different contracts, so usage evidence is needed before further consolidation. `codexlist` has already been retired.
- [setup.bash](../setup.bash) contains many Windows/Cygwin-era aliases and one-off project commands. Archive by actual use rather than assuming all Windows support is obsolete.

## Verification evidence

### Retirement and shortcut follow-up

- `just verify`: **735 Python tests + 103 Node tests passed**, plus the offline AI Usage adapter/widget suite. No failures. Output: `/tmp/scripts-retire-verify.log`.
- All **16** focused clipboard tests passed, including direct conversion, the existing menu, failure preservation, X11/Wayland selection writes, and the dconf command.
- Ran the real shared converter on synthetic HTML; it produced `**Hello** [world](https://example.test/)` as expected. No real clipboard contents were read or changed.
- Updated only the live Ctrl+Alt+C command to `rofi/rofi-clip.sh --html-to-markdown`, read it back, and confirmed the binding remains `<Control><Alt>c`.
- Targeted Python syntax/correctness checks pass across the **78** remaining non-archived Python files. ShellCheck passes for `rofi/rofi-clip.sh` and `daily-activities`.

- Direct conversion and interactive-menu tests cover X11 and Wayland using mock clipboard/converter tools; failures preserve existing content and direct mode skips the menu.
- Archive moves preserve the six scripts byte-for-byte. Active callers and README links were checked; historical prompt specifications are retained.
- The earlier temporary fixture/metadata counts below describe the initial audit before retirement and are historical, not reruns of the archived commands.

### Initial audit, committed as `73d2169`

- `just verify`: **730 Python tests + 103 Node tests passed**, plus the offline AI Usage adapter/widget suite. No failures.
- All **17** standalone `--describe` smoke checks returned valid JSON successfully.
- **15** groups of disposable utility regressions passed, covering happy paths and preservation on failure. Git repositories and inputs were synthetic; external actions were mocked.
- Targeted static checks: `E9,F63,F7,F82,F401,F841,B006,B012,B023` passed across the 83 non-archived Python files, including extensionless commands.
- Shell/Fish/JavaScript syntax checks and ten structured configuration/asset parses passed. The apparent XML parse failure was diagnosed as the misnamed DOCX, which has since been deleted.
- `git diff --check` passed. The hadolint filename pattern was checked against `dev.dockerfile`, `Dockerfile`, and variant/nested names; the image itself was not built.

Initial-audit temporary evidence, available for this session:

- `/tmp/scripts-review-final-verify.log`: final canonical test output.
- `/tmp/scripts-review-fixtures.py` and `.log`: executable disposable regressions and results.
- `/tmp/scripts-review-describe.json`: CLI metadata smoke-test results.
- `/tmp/scripts-review-final-shellcheck.json`: remaining shell diagnostics with exact locations.

For reproduction, use `just verify` for the durable test gate. The temporary fixture runner declares its required packages in the review tool invocation rather than adding a test requirements file to this repository.

# 2026-11-27 — Reliability follow-up

## Call failures

The 26 Nov 23:38 UTC run stopped after Gemini returned `MALFORMED_RESPONSE` on section 1. The audio probe, all three splits and the first upload succeeded. Gemini reported 38,051 input tokens, no output tokens and no prompt feedback. Estimated cost was $0.037913. The 23:41 UTC run used the identical saved request for section 1 and finished all three sections. The earlier 16 Oct occurrence used `gemini-3-flash-preview`. Its SDK also warned that the finish reason was unrecognized. The November SDK recognized it and the generation still failed.

The 288 available run summaries show 221 successful exits, 65 failed exits and two still marked running. Successful exits include skips and dry runs. The response log contains two malformed responses, 15 `OTHER` blocks without candidates, three `MAX_TOKENS` responses and two empty `STOP` responses. Twelve chunk outcomes reported non-monotonic timestamps. There are separate traces for DNS failures, a 503, and a 400 upload-finalization size mismatch. These counts describe different stages and do not sum to the number of failed runs.

`call` now retries an empty malformed generation once on the same request. It also retains the existing bounded retry for `OTHER` blocks. The default model, audio windows and prompt are preserved. File splitting runs only when a section needs a request and the retry reuses that local audio. On a persistent failure, the printed command patches from the recorded windows and the logs distinguish attempted failures or review items from pending sections. For a token limit, the console explains that a smaller `--chunk` needs a rebuild with `--force`. The currently complete note stays in place during an unsuccessful replacement of its source audio.

Start with the run's `summary.json` for retry count, section outcomes and cost. Use `events.jsonl` for upload and generation timing, provider status, response ID, finish detail and receipt paths. An interrupted generation with no billing response has unknown cost. New JSONL logs are private by default on Unix.

## Remaining decisions

- **Call fallback policy.** Benchmark smaller windows or another model on recurring `OTHER`, token-limit and timestamp failures before automating any change to the transcription request. Compare verbatim fidelity, timestamps and spend. Keep explicit provider safety blocks out of automatic replay.
- **Call billing and cache retention.** A patch using a different request key can replace the old estimate for that section in the note. Run receipts retain the individual costs. The CLI also requires the pricing feed when it has no cached rates. Decide whether to allow unknown estimates, how to present cumulative spend across models and prompts, and how long to keep raw receipts. Review permissions on legacy cache files and the aggregate log.
- **Concurrent writes.** `call` can be launched concurrently on the same output. Atomic replacement protects individual files, but two processes can pay for the same chunk and the last save can supersede the first. `phonemusic` and the VLC service still use an uncoordinated read/replace and append on the same history. Define the ownership or locking behavior where these jobs can overlap.
- **External completeness.** Discourse still uses the initial `post_stream.posts` and creation timestamps. Decide whether edits belong in the export. Twitter still infers completion from a short batch and legacy metadata. Validate both with fixtures and live pagination before changing archive contracts.
- **Metered transfers.** `daily-activities` uses the first recognized interface and `sync-plutonium.sh` rejects any recognized metered interface. Choose an effective-route policy for machines with simultaneous connections.
- **Retirement.** `setup/touchegg.conf` is empty and the setup instructions use the root copy. Confirm there is no external reference before removing it. The earlier review also identified `.qdrant-initialized`, archived Python 2 code, overlapping Codex log utilities and Windows-era setup aliases.

The earlier context-index temp-file race has since been addressed. The current rebuild uses a unique temporary directory and publishes with an atomic replacement. Rebuilding still parses every source. [Context index implementation](../context.py)

# 2026-12-10 — Tool observability

- **`browsing_history.py`** keeps Edge's raw sync fields and a canonical visit key, so usage queries can group by device and collapse duplicate synced copies.
  - The live backfill attributed 129,289 archived visits to Graphene, 8,095 to the phone, and 781 to Plutonium. A further 52,048 older rows had no matching retained Edge record.
  - The live check matched 1,159 of 1,160 phone-tagged visits to an Android Edge resume within five minutes.
  - Use `browsing_history.py --no-sync --device phone --fields timestamp,device,url` or `browsing_history.py --check-devices`. Name additional device GUIDs in `~/.config/sanand-scripts/edge-devices.json`.
  - The 10 December TSV has three phone-tagged browser rows and preserves the three-column format.
- **`setup.fish`** and **`fish_events.py`** log every Fish command to `~/.local/share/sanand-scripts/shell/fish-YYYY-MM.jsonl` with its timestamp, working directory, exit status, pipeline statuses and duration. Start a new Fish session to enable it.
  - Leading-space commands and secret lookups are excluded, and sensitive inline assignments are masked. The hook averaged about 3.8 ms across 1,000 calls.
  - `fish_usage.py 30` and `rofi/rofi-commands.py --usage` count invocations from the log, falling back to Fish history for older dates.
  - `activities.py` marks failed commands in the activity digest. Use failed log rows to retrieve the working directory and original invocation for a regression test.
- **`usage.py`** builds the private SQLite usage index from [usage.toml](../usage.toml).
  - `usage.py tools --days 90 --until 2026-12-10` counted 75 meeting-pipeline days, 61 Music days, and 77 blog days.
  - `usage.py coverage --format json` lists all sources, including on-demand title changes and Copilot sessions and the pending Music and Chats feeds.
  - The phone Edge join inferred 49 installed-PWA Music resumes versus 1 tab, 30 versus 10 for Swipe, and 8 versus 86 for Chats.
  - `servicestatus --name usage` shows sources with a freshness cadence.
- **`daily-activities`** merges the latest skill-use scan into the skill ledger, snapshots all Google Tasks lists and statuses, and refreshes the usage index.
  - Coverage flagged the old skill ledger as stale and showed it fresh after the refresh. The merged ledger contains 2,080 observations, including all 1,906 pre-refresh rows recovered from the original index. The 64 undated observations stay in the TSV.
  - `googletasks --snapshot` takes a manual checkpoint, and a live `googletasks --delete` takes one before cleanup. The first personal snapshot captured four lists and 168 tasks, 74 completed.
- **`services/phonesync-usage.*`** archives Android app usage every three hours and on USB attach.
  - The three-hour `phonesync-usage.timer` is active. The first scheduled run completed at 18:01 SGT, and the absent-phone check skipped cleanly.
  - Graphene’s USB-attach rule is installed and matched the connected phone in `udevadm test`. [Android app usage setup](../setup/linux.md#android-app-usage-archive)
  - `servicestatus` allows an active timer to reach its first scheduled run. Phone-event freshness warns at six days and turns red at eight.
  - `infra/phone-sync/README.md` documents which tool owns app usage capture.
- **`meetjobs`** reports each meeting's stage attempts and transcript delay: `meetjobs report --since 2026-11-01`.
  - `call`, `callprompt`, `meetcall`, `transcribe` and `timestamp.py` record their stages through `sanand_observability.py`.
  - November backfill recovered 372 inferred events from local recordings, transcripts, run receipts, Meet cache, and captions. Six jobs had a calendar end and a transcript timestamp. A second backfill found zero additional events.
- **`mcpserver.py`** (LocalMCP2) accepts a short optional `purpose` on every tool.
  - `mcpserver.py report --month 2026-11` shows scripts called, errors, and captured purposes.
  - Compressing 24 closed logs shrank the log directory from 1.9 GB to 545 MB.
  - The HTTP test recorded a purpose and supplied client and conversation IDs. The connected ChatGPT schema still needs to reload before it can supply purposes.
- **`phonemusic`** `sync` merges any `music-events.jsonl` it finds by event ID and sorts by timestamp.

# 2026-12-11 — App observability follow-up

- **`services/phonesync-usage.sh`** waits up to 15 seconds for ADB when the configured phone is already visible on the USB bus. A physical USB attach had launched the service before ADB finished enumerating.
  - An absent phone still skips immediately.
  - The retry path passed a delayed-ADB fixture, and the patched service completed a real sync. Physical reconnects at 08:52 and 08:58 on 11 Dec each synced on the first attempt.
- **`personal-apps/`** journals Chats edits and access, and names browsers across apps.
  - `acv.py` preserves accepted Chats edits in a monthly journal before updating SQLite. The access journal records status, latency, serving host and staleness for chat fetches.
  - `shared/device.js` lets you name a browser once in the launcher, Chats or Swipe settings, and rename it whenever needed. An isolated Edge profile verified one shared name across both ports.
  - `swipe_store.py` records the registered name on new Swipe decisions at acceptance and keeps their original device ID for undo.
  - An overwrite test passed on Windows, and the live smoke check produced a Plutonium access record. `usage.py build` uses the recorded device names when the journals reach Graphene.
- **`tools/music/`** appends a listening event log, `music-events.jsonl`, beside `music-history.tsv`.
  - Events cover library readiness, searches, playback requests with their trigger, audible starts, skips, stalls, errors and stop reasons. Set the browser label in Help.
  - Inspect recent rows with `music.getEvents({limit: 50})`. Pair `play-request` with `audible-start` by request ID to measure delay to sound. `session-start.ms_to_load` measures library load without any permission prompt; `ms_to_ready` counts from page load.
  - File System Access copies the whole file per save, so events raised during a save share the next one. Each save's first row records `log_bytes_before`, `prev_save_ms` and `prev_save_events`; watch those on the phone as the journal grows.
  - Event saves use their own chain and never delay history writes.
  - A real browser verified cold start, skip, natural end and a decode error using disposable audio. On the phone, songs logged 344–456 ms to sound (about 1 s when resuming mid-song) and 0.8–5 s per save at under 10 KB.
  - `phonemusic sync` merges the event journals by ID, and `usage.py build` reads the timing and correlation fields.

# 2026-12-11 — Observability P0 follow-up

- Fish records pre-execution cwd and post-execution cwd_after. Existing interactive shells need to reload setup.fish or restart. Earlier records have only post-execution cwd.
- usage.py tools counts Android foreground resumes, not background notifications or standby events; raw events are unchanged.
- Music v2 includes file access in request-to-playing latency. Its per-event local outbox exports immutable batches of at most 100 events every minute and on reconnect/visibility changes. The v1 file is preserved; compare playback latency by app version. phonesync-usage archives the new batches and the old journal one-way via phonemusic events.
- PWA attribution sensitivity (5/30/60/300 seconds): Music PWA 22/35/41/54 vs tab 2/2/2/3; Swipe PWA 12/17/18/33 vs tab 3/6/7/10; Chats PWA 4/6/7/9 vs tab 42/64/71/86. Direction stable, absolute counts uncertain. Keep inference unchanged for now.
- Suggested review: 2026-12-21. Check actual v2 phone events, request/file latency, failed or duplicate exports by event ID, outbox size and storage-provider delays, Fish failures and cwd, collector/index freshness, and MCP purposes. Reconstruct actual jobs without reading application code first; identify only evidence gaps that change the reconstructed requirements.
