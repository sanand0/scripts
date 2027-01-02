set fallback

python := "3.14"
pytest := "uv run --isolated --no-project --python " + python + " --with pytest"
playwright := "1.62.0"
playwright_revision := "1234"
fastmcp := "3.4.7"

# Verify the repository using its canonical test suite.
verify: test

# Run the complete test suite, failing on the first test module with an error.
test: test-accept-invites test-git-sync test-sync-twoway test-drivegit test-ntfsrename test-agentlog test-updateprompts test-ai-usage test-backup-chatgpt test-backup-google test-backup-observability test-backup-twitter test-backup-whatsapp test-wabackup test-chatgpt-space test-concur test-darwinbox test-feedlysync test-flow test-browsing-history test-fish-usage test-chatcli test-claudecli test-geminicli test-codextags test-context test-memory test-mail-archive test-daily-activities test-servicestatus test-usage test-edge test-htmlemail test-linkedin test-linkedin-api test-mcpserver test-musictag test-music-intro test-phone-wireless test-phonerecordings test-podcast test-prompt test-rofi test-run-at test-skilluse test-summarize-blog-tags test-summarize-transcript test-weekly test-citeshift test-call test-meetcall test-meetjobs test-meetprep test-callprompt test-transcribe test-translate test-timestamp

# Test safe Git reconciliation with disposable local repositories.
test-git-sync:
    {{ pytest }} pytest -q tests/test_git_sync.py

# Test the two-way folder sync with real rclone on temporary folders.
test-sync-twoway:
    {{ pytest }} pytest -q tests/test_sync_twoway.py

# Test drivegit against a disposable local rclone remote.
test-drivegit:
    {{ pytest }} pytest -q tests/test_drivegit.py

# Test ntfsrename on temporary folders, with real rclone and a local stand-in for Plutonium.
test-ntfsrename:
    {{ pytest }} --with typer pytest -q tests/test_ntfsrename.py

# Run the offline subscription usage adapters and widget tests.
test-ai-usage:
    bash ai-usage/test.sh

# Run the agentlog tests.
test-agentlog:
    {{ pytest }} --with typer pytest -q tests/test_agentlog.py

# Run the updateprompts tests.
test-updateprompts:
    {{ pytest }} --with typer --with rapidfuzz pytest -q tests/test_updateprompts.py

# Run the backup observability tests.
test-backup-observability:
    {{ pytest }} pytest -q tests/test_backup_observability.py

# Run the ChatGPT backup integrity, revisions, title, and interruption tests.
test-backup-chatgpt:
    {{ pytest }} --with typer --with websockets pytest -q tests/test_backupchatgpt.py

# Run the Google backup normalization and merge tests.
test-backup-google:
    {{ pytest }} --with typer pytest -q tests/test_backupgoogle.py

# Run the Twitter backup tests without fetching live timelines.
test-backup-twitter:
    {{ pytest }} --with httpx --with typer pytest -q tests/test_backuptwitter.py

# Run the archived CDP WhatsApp backup parser, merge, and incremental-selection tests.
test-backup-whatsapp:
    {{ pytest }} --with typer --with websockets pytest -q tests/test_backupwhatsapp.py

# Run the wacli backup preservation, incremental, and media retry tests.
test-wabackup:
    {{ pytest }} --with typer pytest -q tests/test_wabackup.py

# Run offline ChatGPT Space download-fallback and sync-resilience tests.
test-chatgpt-space:
    {{ pytest }} --with typer --with httpx --with websockets pytest -q tests/test_chatgpt_space.py

# Run offline Feedly auth, pagination, and archive tests.
test-feedlysync:
    {{ pytest }} --with typer --with httpx --with python-dotenv pytest -q tests/test_feedlysync.py

# Run the palette command runner tests. Argument tests need Fish.
test-flow:
    {{ pytest }} --with typer pytest -q tests/test_flow.py

# Run the browsing history tests.
test-browsing-history:
    {{ pytest }} --with typer pytest -q tests/test_browsing_history.py tests/test_activities.py

# Run the Fish function/script usage tests.
test-fish-usage:
    {{ pytest }} pytest -q tests/test_fish_usage.py tests/test_fish_logging.py

[private]
playwright-install:
    test -x "${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}/chromium_headless_shell-{{ playwright_revision }}/chrome-headless-shell-linux64/chrome-headless-shell" || uv run --isolated --no-project --python {{ python }} --with 'playwright=={{ playwright }}' playwright install chromium

# Run the chatcli tests, installing their matching Chromium build if needed.
test-chatcli: playwright-install
    {{ pytest }} --with typer --with 'playwright=={{ playwright }}' pytest -q tests/test_chatcli.py

# Run Claude backup and prompt validation tests without browser or network access.
test-claudecli:
    {{ pytest }} --with typer pytest -q tests/test_claudecli.py

# Run Gemini CLI browser UI, widget conversion, and backup tests.
test-geminicli: playwright-install
    {{ pytest }} --with typer --with 'playwright=={{ playwright }}' pytest -q tests/test_geminicli.py

# Run the Codex tag-index tests.
test-codextags:
    {{ pytest }} --with bashlex --with orjson --with typer pytest -q tests/test_codextags.py

# Run the deterministic cross-source context index tests.
test-context:
    {{ pytest }} --with ijson --with ruamel.yaml --with typer pytest -q tests/test_context.py

# Run the local memory pilot tests without model calls.
test-memory:
    {{ pytest }} --with typer pytest -q tests/test_memory.py

# Run mail archiving, password detection and non-destructive filing tests.
test-mail-archive:
    {{ pytest }} --with pyyaml --with ruamel.yaml --with 'pypdf[crypto]' --with pyzipper pytest -q tests/test_mail_archive.py

# Run daily backup scheduling and failure reporting tests without live jobs.
test-daily-activities:
    {{ pytest }} pytest -q tests/test_daily_activities.py

# Run the servicestatus journal parsing and persistence tests.
test-servicestatus:
    {{ pytest }} --with typer pytest -q tests/test_servicestatus.py

# Run the usage archive, Google Tasks snapshot, and music event merge tests.
test-usage:
    {{ pytest }} --with typer pytest -q tests/test_usage.py

# Rebuild the local cross-source context index.
context-rebuild:
    uv run context.py rebuild

# Run the Edge CLI tests.
test-edge:
    {{ pytest }} --with beautifulsoup4 --with httpx --with markdownify --with markdown-it-py --with 'linkify-it-py<3' --with websocket-client pytest -q tests/test_edge.py

# Run the HTML email tests using their PEP 723 environment.
test-htmlemail:
    uv run --python {{ python }} tests/test_htmlemail.py -q

# Run archived Python LinkedIn CLI regressions using their PEP 723 environment.
test-linkedin:
    uv run --python {{ python }} tests/test_linkedin.py -q

# Run the standalone LinkedIn API/cache/backup tests with isolated Chromium DOM fixtures.
test-linkedin-api: playwright-install
    node --test tests/test_linkedin.mjs

# Run the MCP server tests against the ToolResult contract they require.
test-mcpserver:
    {{ pytest }} --with 'fastmcp=={{ fastmcp }}' --with 'pygments<3' pytest -q tests/test_mcpserver.py

# Run the music tag tests.
test-musictag:
    {{ pytest }} --with beautifulsoup4 --with mutagen --with typer pytest -q tests/test_musictag.py

# Run the music intro tests without Gemini calls.
test-music-intro:
    {{ pytest }} --with httpx --with mutagen --with python-dotenv --with tenacity --with typer pytest -q tests/test_music_intro.py

# Run phone SSH/USB sync tests against an isolated phone filesystem.
test-phone-wireless:
    {{ pytest }} --with typer pytest -q tests/test_phone_wireless.py

# Run phone recording naming, saving and resume tests without a phone or Gemini calls.
test-phonerecordings:
    {{ pytest }} --with typer --with tzdata pytest -q tests/test_phonerecordings.py

# Run the podcast tests.
test-podcast:
    {{ pytest }} --with httpx --with python-dotenv --with ruamel.yaml --with tenacity --with typer pytest -q tests/test_podcast.py

# Run the complete Rofi picker, clipboard, and command tests.
test-rofi:
    {{ pytest }} pytest -q tests/test_rofi_*.py

# Run only the Rofi clipboard tests.
test-rofi-clip:
    {{ pytest }} pytest -q tests/test_rofi_clip.py

# Run the prompt picker and filtered-output tests.
test-prompt:
    {{ pytest }} pytest -q tests/test_prompts.py

# Run the delayed-command tests.
test-run-at:
    {{ pytest }} pytest -q tests/test_run_at.py

# Run the skill-use scanner tests.
test-skilluse:
    {{ pytest }} --with typer pytest -q tests/test_skilluse.py

# Run the blog metadata summarizer tests without contacting paid APIs.
test-summarize-blog-tags:
    OPENAI_BASE_URL=http://127.0.0.1:9/v1 OPENAI_API_KEY=test {{ pytest }} --with typer --with google-genai --with 'openai>=3.28' --with 'pyjwt[crypto]' --with python-dotenv --with pyyaml --with ruamel.yaml --with rich --with pydantic --with tenacity pytest -q tests/test_summarize_blog_tags.py

# Run the transcript metadata summarizer tests.
test-summarize-transcript:
    OPENAI_BASE_URL=http://127.0.0.1:9/v1 OPENAI_API_KEY=test {{ pytest }} --with typer --with google-genai --with openai --with python-dotenv --with ruamel.yaml --with rich --with pydantic --with tenacity --with pyyaml pytest -q tests/test_summarize_transcript.py

# Run the weekly collector view tests (synthetic ledger, no archives).
test-weekly:
    {{ pytest }} --with typer --with ruamel.yaml pytest -q tests/test_weekly.py

# Run the transcript citation shift tests (temp folders only).
test-citeshift:
    {{ pytest }} --with typer pytest -q tests/test_citeshift.py

# Run the call transcription tests.
test-call:
    {{ pytest }} --with google-genai --with python-dotenv --with ruamel.yaml --with typer pytest -q tests/test_call.py

# Run the simple audio transcription CLI tests (no API calls).
test-transcribe:
    {{ pytest }} --with typer --with python-dotenv pytest -q tests/test_transcribe.py

# Run transcript timestamp normalization tests.
test-timestamp:
    {{ pytest }} --with typer pytest -q tests/test_timestamp.py

# Run translate tests
test-translate:
    {{ pytest }} --with 'websockets>=15,<17' --with python-dotenv pytest -q tests/test_translate.py

# Run calendar meeting ingestion contracts without Google or model requests.
test-meetcall:
    {{ pytest }} --with typer --with dateparser --with google-genai --with python-dotenv --with ruamel.yaml pytest -q tests/test_meetcall.py

# Run meeting job reporting, attempt tracking, and backfill tests.
test-meetjobs:
    {{ pytest }} --with typer pytest -q tests/test_meetjobs.py

# Run meeting prep person-matching, noise filtering, and text clipping tests.
test-meetprep:
    {{ pytest }} --with typer --with ruamel.yaml pytest -q tests/test_meetprep.py

# Run caption matching and safe transcription queue contracts without model requests.
test-callprompt:
    {{ pytest }} --with typer --with dateparser --with google-genai --with python-dotenv --with ruamel.yaml pytest -q tests/test_callprompt.py

# Run Concur CLI tests without live HTTP or CDP calls.
test-concur:
    {{ pytest }} --with typer --with httpx --with websocket-client --with pymupdf pytest -q tests/test_concur.py

# Run Darwinbox CLI tests without live HTTP or CDP calls.
test-darwinbox:
    {{ pytest }} --with typer --with httpx --with websocket-client pytest -q tests/test_darwinbox.py

# Run accept-invites reconciliation tests without live Google API calls.
test-accept-invites:
    {{ pytest }} --with typer pytest -q tests/test_accept_invites.py
