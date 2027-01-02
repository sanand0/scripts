# Scripts

These are personal productivity utilities that simplify my workflow on Windows (Cygwin) and Linux. These are in 2 places:

| Type    | Location                                         | Windows Path          | Linux Path            |
| ------- | ------------------------------------------------ | --------------------- | --------------------- |
| Public  | [GitHub](https://github.com/sanand0/scripts)     | `C:\code\scripts\`    | `~/code/scripts/`     |
| Private | [Dropbox](https://www.dropbox.com/home/scripts/) | `C:\Dropbox\scripts\` | `/c/Dropbox/scripts/` |

**Note**: I use `/c/Dropbox` as a symlink to `C:\Dropbox` in Cygwin to standardize scripts.

## Common Setup

```bash
echo 'source ~/code/scripts/setup.fish' >> ~/.config/fish/config.fish
echo 'source ~/code/scripts/setup.bash' >> ~/.bashrc
```

See [sanand0/skills](https://github.com/sanand0/skills) for reusable agent skills and setup instructions.

## Tests

Run the complete suite with `just test`. The first run downloads the Chromium build pinned to the Playwright tests; later runs reuse it from Playwright's cache. Each test module has a focused recipe such as `just test-chatcli` or `just test-mcpserver`; list them with `just --list`. Recipes use isolated, cached uv environments, so there is no test requirements file or lockfile to maintain.

## Windows Setup

On an **Admin** command prompt, run:

```
CD /D C:\cygwin\home\Anand\
MKLINK /H .gitconfig C:\code\scripts\.gitconfig
MKLINK /D .ssh C:\Dropbox\scripts\.ssh
REM TODO: Set up `llm` keys.json on Windows
```

[Disable inherited permissions](https://stackoverflow.com/a/58275268/100904), remove all permissions,
and only add yourself with full permissions.

## System setup

Here are the setup details for my laptops.

- [Linux](setup/linux.md)
  - [ClickShare](clickshare) keeps regular Wi-Fi online while connecting Chrome Cast to the room.
  - [Media Keys](setup/media-keys.dconf): Gnome keybindings
- [Windows](setup/windows.md)
- [Android](setup/android.md)
- [Online tools](setup/online.md) replacing installed software

# Config files

- [setup.fish](setup.fish): fish config file. Symlinked to `~/.config/fish/config.fish` on Linux/Cygwin.
- [setup.bash](setup.bash): bash config file. Symlinked to `~/.bashrc` on Linux/Cygwin.
- [.gitconfig](.gitconfig): git config file. Symlinked to `~/.gitconfig` on Linux/Cygwin.
- [git-ignore](git-ignore): global git ignore file. Symlinked to `~/.config/git/ignore` on Linux/Cygwin.
- [.tmux.conf](.tmux.conf): tmux config file. Symlinked to `~/.tmux.conf` on Linux/Cygwin.
- [espanso-match-base.yml](espanso-match-base.yml): espanso match file. Symlinked to `~/.config/espanso/match/base.yml` on Linux/Cygwin.
- [touchegg.conf](touchegg.conf): touchpad gesture config file. Symlinked to `~/.config/touchegg/touchegg.conf` on Linux/Cygwin.
  - Global Gestures (Application: All)
    - Swipe up or down with 4 fingers to adjust speaker volume by 5 percentage points. Hold Ctrl to adjust the microphone. Requires the [Volume extension](volume/README.md).
    - Swipe Left/Right 4 fingers: Pause / Play on VLC
    - Tap 2 fingers: Right mouse click (Button 3) on gesture begin.
    - Tap 3 fingers: Middle mouse click (Button 2) on gesture begin.
  - Application: microsoft-edge
    - Pinch Out 2 fingers: Zoom In
    - Pinch In 2 fingers: Zoom Out
    - Swipe Left 3 fingers: Back
    - Swipe Right 3 fingers: Forward
- [volume/](volume/) adds live speaker and microphone percentages and 0–200% sliders to the GNOME panel. Install with `bash volume/install.sh`. [Setup and testing](volume/README.md)
- [redirector.json](redirector.json): config for [Redirector](https://chromewebstore.google.com/detail/redirector/lioaeidejmlpffbndjhaameocfldlhin) browser extension.

# Scripts

- [aboutmerge.py](aboutmerge.py). Updates people-specific notes from my transcripts. I run [About Updates](https://github.com/sanand0/blog/blob/45ff12dee5c617d6ef27abcd9865077877146479/pages/prompts/about-updates.md) on ChatGPT, save output in `~/Dropbox/notes/about/week-YYYY-MM-DD.md`, and run `aboutmerge.py` to merge the new notes into `~/Dropbox/notes/about/*.md`.
- [accept-invites](accept-invites). Accepts calendar invites shared between my work and personal calendars (including third-party events accepted by the other account) and cleans up the invites and acceptances. Runs in `daily-activities`; logs in `~/.cache/sanand-scripts/accept-invites/`.
- [activities.py](activities.py) generates daily activity TSVs in `~/Documents/activities/` with calendar, mail, commits, browser episodes, agent activity, usage evidence, task completions, and the food diary. It fills pending days through yesterday and refreshes recent reports. Preview with `activities.py --sources usage,food --date 2026-12-12 --dry-run`.
- [ai-usage/](ai-usage/) is the GNOME panel widget for both, with colored quotas, reset countdowns, and adjustable refresh. Install with `cd ~/code/scripts/ai-usage && ./install.sh`; see its [README](ai-usage/README.md).
- [ask](ask) records a short voice note, sends it to `llm` for custom action (transcribe, bash code, fish code, ...), copies to clipboard
- [askwin](askwin) calls [ask](ask) and pastes on window we called it from. Triggered by Ctrl + Alt + 0
- [audiosync.py](audiosync.py) syncs audio and video files using cross-correlation. Usage: `uv run audiosync.py video.mkv audio.opus output.mkv`. I use this to sync screen recordings via `videorecord` with phone audio recordings of better quality.
- [backupgoogle.py](backupgoogle.py) archives Google Mail, Calendar, and Chat from currently logged in `gws` user into `~/Documents/data/$EMAIL/{source}-YYYY-MM.jsonl`. `backupgoogle.py --since YYYY-MM-DD --until YYYY-MM-DD`. Use `--config-dir ~/.config/gws-root.node@gmail.com` for the personal account or `--config-dir ~/.config/gws-anand@study.iitm.ac.in` for IITM. `daily-activities` backs up all three accounts. Account setup and service checks: `~/Dropbox/notes/gws-cli.md`.
- [backupchatgpt.py](backupchatgpt.py) backs up rendered ChatGPT conversations via `../tools/aiscrapers/{chatgptscraper,chatgpt-sidebar-scraper}.js`. Daily: `uv run backupchatgpt.py --limit 20 --format jsonl`. Weekly: `uv run backupchatgpt.py --rescan --limit 5`. Retry: `uv run backupchatgpt.py --conversation 'https://chatgpt.com/c/UUID' --format jsonl`. Logs: `~/.cache/sanand-scripts/backupchatgpt/YYYY-MM-runs.jsonl`
- [wabackup](wabackup) incrementally backs up `wacli` messages and images into `~/Documents/data/whatsapp/`. `wabackup --conversation "Family"`.
- [browsing_history.py](browsing_history.py) syncs Microsoft Edge URL activity from `History` and recoverable `Shortcuts` records into `~/Documents/data/browsing-history.db`, then queries it as TSV, CSV, or JSON. Examples: `browsing_history.py --root ~/.config/microsoft-edge --sync-only`, `browsing_history.py --no-sync --since 6m --fields timestamp,activity_source,url,title --limit 100`. Use `--device phone --fields timestamp,device,url` to query attributed visits or `--check-devices` to check attribution.
- [ccusage](ccusage) reports Claude Code subscription quota and resets; `ccusage --json` for agents; uses the regular Claude Code login (restart Claude Code if its token expires).
- [codexusage](codexusage) reports Codex quota and resets; `codexusage --json` for agents.
- [call](call) transcribes matching paths from `~/Documents/calls` into `~/Dropbox/notes/transcripts/*.md` with cumulative timestamps. Uses [timestamp.py](timestamp.py) helpers.
  - Transcribe/resume: `call "Meeting"`; add context with `call "Meeting" --prompt "Speaker names and context"`.
  - Plan: `call "Meeting" --dry-run`; list pending/incomplete notes: `call --list-changes | moor`. Both save logs.
  - Logs are under `~/.cache/sanand-scripts/transcribe_calls/`
- [callprompt](callprompt) matches audio to automatic Google Meet captions in `~/Documents/data/anand-chrome-tools/meetcaptions/` and legacy Meet and Teams exports in `~/Downloads/` or `~/Documents/`. Run `callprompt --dry-run` to preview the matches, then use `callprompt` to update `~/Downloads/transcribe.sh`. Use `callprompt --audio IITM --caption gkz-nrnj-vhr` to select a transcript by filename or header, or pass its full path with `--caption`.
- [chars](chars) lists non-ASCII characters in files.
- [chatcli](chatcli) opens ChatGPT through a CDP browser, prepares prompts with optional files, model URL, project, connector mentions, reasoning selection, submit/no-submit modes, and `--save [TARGET]` Markdown capture. Use `chatcli --inspect --format json | jaq .` before relying on current UI labels; examples: `chatcli --save "Draft this"`, `chatcli --file report.pdf --project "Transcripts" "Analyze this"`, `cat prompt.md | chatcli --connector "Google Drive" --format json`.
  - `chatcli backup --verbose` updates `~/Documents/chatgpt/*.md` from `~/Documents/data/anand-chrome-tools/chatgpt-raw/` (including Dot chats, `Dot *.md` activity topics, and `Task *.md` scheduled tasks). It runs in `daily-activities`.
  - `chatcli backup --sync` scans the full local inventory, refreshing the latest `--limit` pending chats, incomplete Dot topics, and partial scheduled tasks in a background Edge tab.
  - `chatcli backup --reconvert --dry-run` previews safe same-version Markdown reconversion; remove `--dry-run` to apply, archiving old bytes.
  - Backup automatically checks official export shards alongside the Markdown, restores missing files by UUID, and logs the next action for coverage gaps. With the default archive, it asks for a fresh export when none is present or the local export files are 30 days old. `chatcli reconcile-export [--export-dir DIR]` gives a read-only report.
  - `chatcli open "AI Tools"` opens the latest saved conversation with a case-insensitive title match in the default Markdown app.
- [chatgpt-space](chatgpt-space) syncs ChatGPT Space files with local folders using `bisync`, `push`, and `pull` modes configured inline (`RULES`), with NTFS-safe filenames, 3-way conflict merging, `ls --by-thread`, and `rm PATH` to delete remotely while keeping local copies. Examples: `chatgpt-space sync --dry-run`, `chatgpt-space ls --by-thread`, `chatgpt-space rm ~/Documents/chatgpt-space/old.mp4`.
- [claudecli](claudecli) sends prompts and optional files through the signed-in Claude browser at CDP port 9222. Use `--no-submit` to leave a draft or `--save TARGET` to save the reply as Markdown.
  - `claudecli backup --verbose` updates `~/Documents/claude/*.md` from `~/Documents/data/anand-chrome-tools/claude-raw/` (including `Duet *.md` channels, tasks, threads, and routines). Add `--sync` to open uncaptured Duet channels and task threads in a background Edge tab. It runs in `daily-activities`.
  - `claudecli open "AI Tools"` opens the latest saved Claude conversation with a case-insensitive title match.
- [geminicli](geminicli) sends prompts, mode selection (`--model`), account selection (`--account`), UI picks (`--pick`), and optional files to Gemini through CDP port 9222 (`geminicli --inspect --format json | jaq .`, `--no-submit`, `--save [TARGET]`).
  - `geminicli backup --verbose` exports `~/Documents/data/anand-chrome-tools/gemini-raw/` into `~/Documents/gemini/*.md`, stitching paginated branches and converting Gemini widgets (Canvas, Deep Research, Maps, YouTube, Shopping, Weather cards, generated media, interactive widgets) into screen-reader friendly Markdown. It runs in `daily-activities`.
  - `geminicli open "SVD"` opens the latest saved Gemini conversation with a case-insensitive title match.
- [chatgpt-export](chatgpt-export) exports ChatGPT data dumps avoiding the 3-minute OpenAI server timeout via HTTP ranges in an authenticated Edge tab. Copy the export link from email, then run: `chatgpt-export`. <!-- https://chatgpt.com/c/6aed288f-c17c-83e8-91de-bc294d1654f9 -->
- [clean_markdown.py](clean_markdown.py) normalizes Markdown list spacing (removes extra blank lines inside lists while preserving paragraph breaks). Supports file, clipboard (`--xclip`), and self-tests (`--test`).
- [feedlysync](feedlysync) backs up Feedly subscriptions, unread/read-later snapshots, and timestamped read actions to `~/Documents/data/feedly/` via headless Feedly API credentials (`FEEDLY_TOKEN` / `FEEDLY_REFRESH_TOKEN`, Pro) or an access token in the OS keyring, opening an Edge tab only when needed. Runs before context rebuild and activities in `daily-activities`; no new service. `feedlysync --no-browser` disables CDP; `--auth browser` renews the cached session; `--auth api` requires official credentials. `feedlysync --format json`, `feedlysync --full-history`. Logs: `~/.cache/sanand-scripts/feedlysync/YYYY-MM-runs.jsonl`.
- [daily-activities](daily-activities) runs daily file refresh and backup jobs under a lock, including `activities.py`, open tab snapshots in `~/Documents/data/open-tabs/`, Google, WhatsApp, ChatGPT, Claude, and Gemini backups, mail document archiving, summarizers, and unmetered-only rsync/rclone jobs. The `daily-activities` systemd timer runs it daily.
  - `daily-activities --refresh-file-index` updates `~/.cache/sanand-scripts/files*txt` for `rofi-files.sh`.
- [dev.sh](dev.sh) runs a development container for safer experimentation.
  - [dev.dockerfile](dev.dockerfile) contains the image spec.
  - [dev.test.sh](dev.test.sh) smoke-tests the dev tool environment. By default it re-runs itself through `dev.sh`; use `--local-only` to test the current shell instead.
- [consolidate_transcripts.py](consolidate_transcripts.py) aggregates lessons from my call transcript into a unified transcripts.md.
- [meetprep.py](meetprep.py) prints a cited ~7-10k-token prep pack for a recurring 1:1: shared procedure and the person's playbook from private `$MEETPREP_NOTES` (default `~/code/notes/meeting-prep/`), next meeting, newest About notes, last meetings' questions, misses and notes to self, open loops, messages since we met, my recent work, demos seen and unseen. `uv run meetprep.py pack --who NAME` (`--asof 2026-12-14T21:00` to replay). `uv run meetprep.py live --who NAME` prints the tail of the live Meet captions with them.
- [weekly.py](weekly.py) collects one Sun–Sat week of transcripts, mail, chat, WhatsApp, calendar, AI chats, commits and Swipe into `~/Documents/data/weekly/<Sunday>/` once, for the weekly prompts. `uv run weekly.py collect`. `uv run weekly.py view qa|near_me|me|claims|meta [--src ...] [--field questions]` prints one cut as JSONL for a prompt to read; `view meta --field notes-to-self` lists what I told myself. `uv run weekly.py shipped` lists the week's commits by repo and part, talks, TIL and deeds in ~2k tokens. `uv run weekly.py bench` checks it still captures the sources behind accepted entries in questions, mistakes, demos and about notes.
- [citeshift.py](citeshift.py) keeps `transcript.md:LINE` citations in my notes accurate when a transcript's frontmatter grows. `summarize.py transcript` runs it automatically. Run `uv run citeshift.py apply --dry-run` and `apply` only after editing transcript frontmatter by other means, before pasting new citations.
- [pending-actions.py](pending-actions.py) inventories pending-action evidence, pages candidate records and checks TODO replacements. Start with `uv run pending-actions.py inventory`. Used by `~/code/blog/pages/prompts/pending-actions.md`
- [context.py](context.py) builds a deterministic SQLite FTS5 index across transcripts, profiles, messages, conversations, project assets, Innovation Team and AI Builders notes, and weekly packs, preserving source IDs and locators for follow-up reads.
  - Rebuild the index with `context.py rebuild`; query it with `context.py search "QUERY"`, `context.py entity PERSON`, or `context.py open-loops`.
  - Team sources: `innovation_team` (demos, meeting items) and `aibuilders` (notes). `weekly` has commits, coding-agent prompts, talk notes, TILs and deeds. E.g. `context.py search 'voice survey' --source innovation_team --source aibuilders`.
  - Phone sources: `phone_usage` (daily Android usage summaries), `phone_files` (last-observed file metadata), `phone_calls`, `phone_sms` (metadata, not bodies), `phone_reading` (ReadEra positions), `phone_podcast` (AntennaPod exports), `phone_music` (phone-origin player events), and `phone_settings` (selected operational settings).
  - Examples: `context.py search 'Microsoft Edge browser' --source phone_usage --since 30d`; `context.py search 'The Negotiator' --source phone_reading --source phone_files`; `context.py search 'session-start audible-start' --source phone_music`.
  - Phone records are observations, not user-authored claims. Inspect `context.py status` and the manifest/locator for freshness and coverage. File modification time is not download time, reading position is not completion, and app foreground time is not battery use. Missing exports or permissions are not evidence of zero activity. For totals, query the structured metrics in `items.extra` or the original archive rather than summing search hits.
  - The index checks each manifest-selected snapshot's SHA-256 and excludes inaccessible or invalid snapshots. Music telemetry may use the derived usage index when the original journal is unreadable; verify its event ID against the original journal where possible.
- [mail-archive](mail-archive) files selected Gmail documents using private YAML rules in `~/Dropbox/scripts/mail-archive.yaml`. Copy [the example](mail-archive.yaml.example).
  - `mail-archive` saves the last 14 days; add `--mail-actions` to also add `mail-archived` and apply inbox actions (`--allow-trash` for Trash rules). `--dry-run` previews without writing; `--all` backfills matched emails.
  - `mail-archive --mail-index --all --rule "rule name"` files indexed MBOX attachments using the same filing rules (`--dry-run` previews)
  - `mail-archive --completeness` checks what's missing. `mail-archive --queue` lists outstanding notices and gaps (JSONL includes Gmail links).
  - `mail-archive --passwords-only --all` lists encrypted PDFs/ZIPs in matching emails; `mail-archive --archived-passwords` scans existing archive PDFs and ZIPs (no Gmail access).
- [memory.py](memory.py) maintains evidence for editable Markdown memory. Validates claims and routes; never overwrites memory files. See weekly prompt: `~/code/blog/pages/prompts/memory.md`.
  - `memory.py prepare --weekly --limit 20`; `memory.py status`. Start at `~/Documents/data/memory/MEMORY.md` (syncs to Plutonium; Graphene writes, Plutonium reads). Use `--week YYYY-MM-DD` (Sunday) for one historical week.
- [concur](concur) shows, fills in and submits SAP Concur expense claims through Concur's API, using the session in Edge (`localhost:9222`). Matches receipts in `~/Documents/straive/Receipts`, copies business purposes from past claims, and names the next command for whatever is pending.
  - `concur ls`; `concur fill --dry-run`; `concur submit December`. `concur set EXPENSE --receipt FILE` fixes one expense; `concur add CLAIM FILE` adds a cash expense; `concur recall December` takes a claim back.
  - `concur mail` checks that colleagues' reimbursement emails (Gmail, via `gws`) are on a claim; `concur mail --add December` adds those that you repaid, with the invoice and emails as evidence.
- [darwinbox](darwinbox) lists and auto-approves pending Darwinbox tasks (leave, leave revocation, attendance, goal-plan approvals, etc.) directly via the backend API using Edge CDP cookies (`localhost:9222`). Examples: `darwinbox tasks`, `darwinbox approve --dry-run`, `darwinbox approve`.
- [discourse.py](discourse.py) extracts recent posts from a Discourse category or topic.
- [edge](edge) inspects and controls Microsoft Edge through session data and CDP. Examples: `edge tabs`, `edge md 'article title'`, `edge js 'WhatsApp' 'document.title'`, `edge open --reuse --window mail.google https://chatgpt.com/`. `--window` selects the window with the matching tab - else window with the most tabs.
- [edgeserver](edgeserver) + [edgeserver.html](edgeserver.html): phone remote for presenting Edge tabs at workshops. Serves on 127.0.0.1, drives Edge CDP (localhost:9222), and is exposed to the phone via `tailscale serve` HTTPS on a dedicated port (CDP is never exposed). The phone is a blind trackpad mapped onto the stage tab: drag = scroll, two fingers = aim then pinch/pan, double-tap = last checkpoint, hold-then-drag = pointer ring, bottom corners = prev/next playlist tab, swipe down from the header strip = Select (windows, tabs, playlist, lock, viewpoints).
  - `edgeserver` (or `edge serve`) starts it and prints the phone URL `https://<host>.ts.net:8765/`.
  - `edgeserver check` is the pre-talk check: CDP, server, serve config, `tailscale ping` to the phone (direct vs relayed).
  - `edgeserver --no-tailscale` serves only on 127.0.0.1.
- [edge-cdp-approve.ps1](edge-cdp-approve.ps1) keeps Plutonium's existing Edge profile accessible via CDP by opening a window and auto-approving prompts (task `EdgeCDPUnattended`); logs to `edge-cdp-approve.log` beside the script.
- [fish_usage.py](fish_usage.py) shows the most common fish commands used in the last 90 days. It counts logged invocations from `setup.fish` and uses Fish history for older dates.
- [flight](flight) ranks battery drains (H/M/L, estimated watts saved) and toggles the safe ones: Hex (dGPU), Wi-Fi, Bluetooth, Dropbox, VS Code Copilot Chat and git autofetch, Tracker, timers. `flight`, `flight status` (TSV), `flight restore` undoes all.
- [flow](flow) runs [command palette](rofi/rofi-commands.tsv) entries from any terminal, on this machine only. `flow ls` lists what works here; `flow run accept-invites` runs one; `flow choices meet-transcribe` prints its options as JSON. Give an entry the host `*` once its command works on Windows too.
- [freeslots.py](freeslots.py) suggests preferred and fallback meeting slots from Google Calendar free/busy data via `gws`, explicitly showing my time zone and the requested time zone with DST-aware abbreviations. It skips weekends for broad searches, moves recognized-holiday slots to the fallback section with the holiday name, honors explicit one-day dates, and keeps the longest 3 slots per day unless overridden. Examples: `freeslots.py --timezone UK --days 7`, `freeslots.py --timezone "San Francisco" --since tomorrow --until "next friday" --slots-per-day 2`, `freeslots.py --timezone ET --duration 45 --include-weekends --format json | jaq .`.
- [gitget](gitget) clones a git repository and copies specific paths to local directories.
- [git-size](git-size) shows the size of changes that `git add <repo-root>` would stage in net lines and total bytes. <!-- https://chatgpt.com/c/6a237662-c664-83ec-9416-97eb1a4b82a1 -->
- [git-stage-repo](git-stage-repo) stages committed files from a repo _under_ the current repo. Useful when experimenting in sub-folders with git, then squashing the changes in the parent. Same files are tracked by parent and child repos. <!-- https://chatgpt.com/c/6a1d25bf-49f4-83ec-8e02-5905a22f4fe0 -->
- [drivegit](drivegit) publishes committed files to Google Drive: `drivegit init gdrive-work:folder`, `drivegit add results/`, `drivegit commit -m results`, `drivegit sync`. `status --refresh` busts the cache; `clean --dry-run` and `repair --dry-run` preview safe cleanup.
- [git-uncommitted](git-uncommitted) lists directories not git-synced with remote.
- [git-sync](git-sync) compares live default-branch tips across Graphene, Plutonium and GitHub. `git sync` reports gaps; `git sync --missing` explains excluded checkouts and how to copy/fix them; `git sync --apply` reconciles shared repos, leaving uncommitted files alone; `git sync --apply .` (or `pullplutonium`) reconciles one.
- [googleconnections.py](googleconnections.py) lists apps connected to the Google Account in a CDP browser on port 9222, including URL, app name, access time, permissions, and connection ID. Defaults to TSV sorted by URL; use `googleconnections.py --format csv` for CSV or `googleconnections.py --format jsonl --limit 5` for a small structured sample.
- [googletasks](googletasks) exports pending Google Tasks for `@todo.md`. Use `--list notes,habits,travel` for selected lists, `--all-lists` for every list, and `--status all` for completed tasks. Use `--format jsonl` for scripts, `--account EMAIL` to switch accounts, and `--delete --dry-run` to preview cleanup across all lists. Use `--snapshot` to archive all lists and statuses. Live cleanup snapshots first.
- [histfreq](histfreq) ranks the most common commands from a NUL-delimited shell history stream. `history --null | uv run histfreq.py -n 40`.
- [htmlemail.py](htmlemail.py) renders Markdown to HTML and sends as email via Gmail API. Usage: `uv run htmlemail.py --from EMAIL --email EMAIL body.md`.
  - Initialized via `htmlemail.py --init --client-secrets google-root.node-desktop_872568319651-7pde9a28vem61qfvon8pu0d9bgijv8lf.apps.googleusercontent.com.json` with Google OAuth desktop client secrets JSON.
- [linkedin](linkedin) CLI. Sub-commands: `linkedin profile "Person"`, `linkedin activity "Person"`, `linkedin search people engineer --location Chennai --organization Tata --degree 2`, `linkedin scheduled --refresh`, `linkedin sync analytics me`, `linkedin backup me`, ... Run `linkedin COMMAND --help` for command-specific options and examples.
- [mailindex.py](mailindex.py) builds a compact, resumable SQLite FTS index for `~/Documents/Mail/*.mbox` at `~/Documents/Mail/mail-index.sqlite`. Run it on Plutonium: the archives live only there.
- [mcpserver](mcpserver) runs [mcpserver.py](mcpserver.py) in the development container, then connects it to ChatGPT (OpenAI tunnel) and to Claude and Gemini (`https://mcp.s-anand.net/mcp2428`, OAuth approved with `MCPSERVER_KEY`). Pass `dev.sh` options directly, for example `mcpserver -p ~/code/talks,~/Downloads,~/code:ro,~/r2:ro`; do not add `-- mcpserver.py`. See the [LocalMCP2 setup and operations guide](setup/localmcp.md).
- [mcpserver.py](mcpserver.py) exposes an MCP server at `http://127.0.0.1:2428/mcp2428` that lets LLMs run Bash commands and transfer files. Every request needs `MCPSERVER_KEY` or an OAuth login. It runs through `dev.sh` for a consistent container environment, but this is not a hard security boundary: `dev.sh` has default host mounts, including the Docker socket, in addition to explicit `-p` mounts. See the setup guide before granting access.
- [mcpserver.ps1](mcpserver.ps1) turns `@Plutonium` on or off: [mcpserver.py](mcpserver.py) running directly on Windows, as administrator, for ChatGPT, Claude and Gemini. Usage: `ssh plutonium powershell -nop mcpserver on`, `off` or `status`. See [Turn on and off](setup/localmcp.md#turn-on-and-off).
- [meetcall](meetcall) downloads recordings from my Google calendar and transcribes them with `call`. For speaker context it checks `--transcript`, a Google Docs transcript, matching Meet captions in `~/Downloads/` and `~/Documents/data/anand-chrome-tools/meetcaptions/`, then embedded speech captions. Usage: `meetcall "Call name"`, `meetcall --scan --days 3 --dry-run`, `meetcall TDS --after "2 months ago" --before yesterday`, `meetcall TDS --transcript gmeet-*.md`.
  - Run `meetcall "Call name" --keep` to keep Drive downloads in `~/Downloads/` with the meeting date and title in their filenames.
- [meetjobs](meetjobs) reports meeting stages, retries, and transcript delay. Run `meetjobs report`.
- [micfeed](micfeed). Connect phone bluetooth to laptop. Then `micfeed phone on` merges phone and laptop audio like they're in the same room listening to each other. `micfeed phone out` for laptop → phone mic, `off` for neither. Use `micfeed system on|off` to share Linux playback through Mic Feed.
- [musictag.py](musictag.py) manages MP3 ID3 tags from `~/Music/musicdump.csv`, with dry-run cleanup diffs, CSV dump/apply parity, managed tag columns, and preserved personal `POPM`/clean long `USLT` frames. Examples: `musictag.py dump`, `musictag.py fix "Album.Title.mp3"`, `musictag.py fix --write --genre Tamil --year 2014 --composer Ilayaraja *.mp3`, `musictag.py check | moor`.
  - `musictag.py dump` from `~/Music` exports top-level MP3/MP4 files. `musictag.py apply ~/Music/musicdump.csv` from any directory applies MP3/MP4 tags: supplied blank cells clear fields, omitted columns stay unchanged, and comments are deleted. File mtimes are preserved.
  - `musictag.py search *.mp3` searches to fill missing tags.
- [ntfsrename](ntfsrename) renames files that Windows can't store (such as `Q: why?.docx`) on this laptop, in Google Drive (for `drivegit` folders) and on Plutonium. Run `ntfsrename --dry-run` to preview `~/Documents`, then `ntfsrename`. `sync-plutonium.sh` suggests it when it finds such names.
- [patch-vscode-remote-ssh.py](patch-vscode-remote-ssh.py) monkey-patches VS Code Remote SSH extension to cache the process list. <!-- https://chatgpt.com/c/6b0554be-0f0c-83ec-891b-04b91a98fc7d -->
- [play-music](play-music) plays a selected MP3 in VLC followed by 10 random MP3s from `~/Music`; `rofi-files.sh` uses it for MP3s opened from the file picker.
- [phonemusic](phonemusic) syncs top-level `~/Music/*.mp3`, `~/Music/Intro/**/*.mp3` (preserving paths), `.m3u` playlists recursively, `musicdump.csv`, and merged `music-history.tsv` to Android over USB or configured SSH. Other nested MP3s and non-MP3 files are skipped; unrelated phone files stay untouched. Run `phonemusic sync --help` for scope, or `phonemusic path` for the mounted Music folder. Extra top-level phone MP3s are warned about and kept unless `phonemusic sync --delete` removes them. Event journals are merged/archived locally.
- [phonerecordings](phonerecordings) names a screen or audio recording on the phone, saves its audio in `~/Documents/calls` and transcribes it with `call`. Run `phonerecordings` to pick one, or `phonerecordings latest --title "Course ideation"`. The phone extracts the audio, so only a small file is sent, and the recording stays there. Works on Graphene and Plutonium. To move the original files to `~/Downloads`, use the Fish function `phonerecordings-move`.
- [phonesync](phonesync) incrementally backs up Android data via ADB to `~/Documents/data/phone-DEVICE-ID/`. Run `phonesync` regularly and inspect the archive with `phonesync verify`. See [automatic app-usage capture](setup/linux.md#android-app-usage-archive).
- [prompt](prompt) shows Markdown prompts and skills, lets you pick one via rofi, or prints the closest fuzzy match when given a filter. Triggered by Ctrl + Alt + P; `prompt git-commit` is suitable for shell pipelines.
- [rgb](rgb) converts RGB to hex and vice versa.
- [rofi-picker](rofi-picker) opens the picker with **Ctrl+Alt+K**. Press **F** for files, **W** for windows, **D** for directories, **B** or **T** for browser tabs, **P** for prompts, **M** for clipboard transforms, or **C** for commands. **Ctrl+Alt+F** opens files directly. File and directory actions can still open project-specific VS Code terminals using the [terminal-focus binding](setup/linux.md).
- [Command palette](rofi/rofi-commands.tsv) opens directly with **Ctrl+Alt+J** or `rofi-picker c`. Search by description or command, such as `micfeed phone on`, and press Enter. Rows show the command and mark actions that prompt with **INPUT** and the fields they ask for. Open **GNOME panel controls…** to list live panel actions. Ctrl/Alt+Enter offers a new terminal, command copy, registry editing, or logs. In the recording, audio and caption lists it offers **Ignore** / **Un-ignore**; ignored rows stay marked at the bottom. Run `rofi/rofi-commands.py --usage` for counts, failures and Fish history candidates, or add `--json`. Logs live under `~/.local/state/sanand-scripts/rofi-commands/` by default. The registry still supports four-column Bash entries.
- [rofi-clip.sh](rofi/rofi-clip.sh) opens a rofi clipboard transform menu (text/Markdown/Rich text/URL/date utilities), applies the selected transform, and writes back to clipboard. Triggered by Ctrl + Alt + M (since it's mostly Markdown related). Ctrl + Alt + C runs `rofi/rofi-clip.sh --html-to-markdown` directly, converting clipboard HTML to Markdown in both the clipboard and primary selection.
- [rss-archive-page](rss-archive-page) is called by `uvx feed2exec fetch` via `~/.config/feed2exec.ini` to download RSS feeds into `~/Documents/rss/$FEED/*.html` as single-page HTMLs.
- [run-at](run-at) runs a command at a specific time, setting up systemd timers. Example: `run-at '2026-08-15 14:00' bash -c "echo 'hello' > /tmp/hello.txt"`.
- [skilluse.py](skilluse.py) scans Codex, Claude, and Copilot logs for agent skill usage. Examples: `skilluse.py --agent codex --skill "github:*"`, `skilluse.py --format json | jaq .`, `skilluse.py --describe | jaq .`.
- [slide.py](slide.py) creates slides from Markdown files. Usage: `slide.py presentation.md`
- [summarize.py](summarize.py) adds AI-generated metadata (summary, keywords, people, actions, and from 18 Oct 2026 questions, claims, shown and noticed, and from 1 Nov 2026 notes-to-self, i.e. TODOs and takeaways I said aloud, for transcripts; description and keywords for blog posts) to Markdown files. Already-processed files are skipped. Transcript runs shift line citations in my notes via citeshift.py.
  - New transcripts: `summarize.py transcript "/home/sanand/Dropbox/notes/transcripts/2026-04-*.md"` (edit `2026-04` to the target month)
  - New blog posts: `ug -rl '^date: "?2026-04' /home/sanand/code/blog/posts/ | xargs summarize.py blog` (edit `2026-04` to the target month)
  - Use ChatGPT plan with `summarize.py blog post.md --provider chatgpt`. `summarize.py login chatgpt` logs in. Session saved at `~/.cache/sanand-scripts/summarize/chatgpt/`.
  - Use [local CLIProxyAPI](services/README.md#cliproxyapi) with `summarize.py blog post.md --proxy` (GPT-6 Luna) or `summarize.py transcript transcript.md --provider gemini --proxy` (Gemini 3.5 Flash-Lite). The proxy uses `CLI_PROXY_API_KEY` from the environment or `~/code/scripts/.env`. Use `--model` to select another model ID from the proxy catalog. Proxy runs report tokens with `cost_usd: null` in JSON.
- [timers](timers) picks a systemd user timer with `fzf`, sorted by its most recent run, then follows the activated service's journal.
- [timestamp.py](timestamp.py) repairs timestamps in older/ambiguous transcripts; new `call` output already uses cumulative timestamps. It idempotently makes timestamps cumulative across legacy chunks. Bare names resolve to the latest descending filename match under `~/Dropbox/notes/transcripts`; use `--chunk-starts 0,25,50` for ambiguous chunk boundaries. Examples: `timestamp.py Naveen`, `timestamp.py Naveen Ankor --dry-run`, `timestamp.py "2026-09-01 GIPCL" --chunk-starts 0,30,60,90,120`, `timestamp.py --describe | jaq .`.
- [transcribe](transcribe) transcribes audio files into adjacent `.md` files, skipping existing files. Example: `transcribe a.mp3 /x/b.opus`. Supports `--prompt`, `--model`. Retries empty responses at `medium`, then `high` thinking
- [translate](translate) creates a virtual mic that translates what I say into any other language. Useful for Google Meet, etc.
- [usage.py](usage.py) indexes local usage. Run `usage.py tools --days 90` or `usage.py coverage`.
- [vscode.cmd](vscode.cmd) launches VS Code on remote server via IPC. E.g. Open Plutonium as a VS Code remote SSH window from graphene with a psmux terminal. Type `vscode.cmd $FILE` inside psmux to open the file on graphene's VS Code session.

## AI coding agent scripts

- [agentlog.py](agentlog.py) reads logs from all AI coding agents: Codex, Claude, Copilot, and Antigravity.
- [updateprompts.py](updateprompts.py) adds new and continued agent sessions to `prompts.md`, keeping my edits. Preview with `updateprompts.py ~/code/blog --dry-run`; add a chat with `updateprompts.py FILE --session URL`.
- [opencodelog.jq](opencodelog.jq) converts OpenCode session logs to Markdown (from `opencode export sessionID`) but I rarely use it since I don't use OpenCode much.
- [codextools.py](codextools.py) lists tools used by Codex
- [codexerrors.py](codexerrors.py) lists tool errors by Codex
- [music-intro](music-intro) makes an RJ-style Tamil intro for a song in `~/Music`, saved as `~/Music/Intro/Film.Song.Intro N.mp3` with script in lyrics. Cost: ~9c/song, mostly the script research. `--text-only` prints the script without voicing or saving it.
- [podcast.py](podcast.py) renders Markdown with Gemini TTS, cached per segment for cheap resumes. Speaker labels make a podcast; `narrator: Schedar` in the front matter makes an audiobook. Logs: `~/.cache/sanand-scripts/podcast/`.
  - `podcast.py notes.md --dry-run` (length and cost)
  - `podcast.py notes.md --output episode.mp3`
  - `podcast.py book.md --redo 7,12`

## jq scripts

- [jsonpaths.jq](jsonpaths.jq) lists all unique JSON paths in a JSON/NDJSON file
- [tsv.jq](tsv.jq) converts a JSON array of objects into TSV
- [whatsappthread.jq](whatsappthread.jq) converts https://tools.s-anand.net/whatsappscraper/ JSON into LLM-friendly JSONL + thread_id + urls[]

## Others

- [generate/](generate/) has scripts to generate data.
- [pdbhook/](pdbhook/) runs Python debugger on error. Usage: `PYTHONPATH=~/code/scripts/pdbhook uv run script.py`

## Services

`services/` has systemd services that are installed by [`services/setup.sh`](services/setup.sh).

Current services are:

- `daily-activities.*`: Refresh Rofi file indexes and run daily activity reports, open tab snapshots, metadata summarizers, WhatsApp, ChatGPT, and Claude backups, and unmetered-only personal backup/sync jobs
- `trending-repo-weekly.*`: Update trending GitHub repos
- `vlc-history.service`: Log VLC playback paths with timestamps to `~/Music/music-history.tsv`

[servicestatus](servicestatus) shows one 🟢/🟡/🔴 line per service + job from the journal, with the most informative error, hiding failures that repeat identically for 3+ days. The `servicestatus.timer` user timer saves new alerts hourly for Fish to display once.
  - `servicestatus` - did last night's jobs run OK?
  - `servicestatus --days 4 --no-ok` - problems since I last looked
  - `servicestatus -d 3 --all` - complete log: every run on its own line, nothing hidden

## Archive

- [backupwhatsapp.py](archive/backupwhatsapp.py): Replaced by [wabackup](wabackup), which uses `wacli` instead of CDP.
- [backupmeet.py](archive/backupmeet.py): I use ChatGPT when required, including to automate bulk downloads. Removed from the daily jobs.
- [emailai](archive/emailai): I use ChatGPT because it has more context.
- [codexlist](archive/codexlist): I use [agentlog.py](agentlog.py).
- [githubscore.py](archive/githubscore.py): I use ChatGPT because it evaluates developers on broader, evolving criteria.
- [gwslog.py](archive/gwslog.py): I use ChatGPT weekly, when required, to summarize Drive activity rather than just list it.
- [q](archive/q): I do not query ChatGPT, Claude, or other assistants from the CLI.

- [backuplinkedin.py](archive/backuplinkedin.py) is the archived backup implementation. Use `linkedin backup me`; the native CLI preserves the existing blog-compatible JSONL archive.
- [daydream](archive/daydream) fuses recalled concepts into radical ideas. Example: `daydream -c llm -c oblique-strategies "web app"`
- [gmail.py](archive/gmail.py): Gmail search CLI. Uses OAuth tokens from [google_oauth.py](google_oauth.py). Archived in favor of `gws`.
- [linkedin.py](archive/linkedin.py) is a CLI for LinkedIn that uses CDP to fetch profiles, etc. `linkedin.py profile sanand0` fetches my profile. Replaced by `linkedin`.
- [livetranscribe](archive/livetranscribe) watches a growing `.opus` recording and streams timestamped transcription via the Gemini Live API. Examples: `livetranscribe ~/Documents/calls/meeting.opus`, `livetranscribe meeting.opus --output notes.txt --prompt "Technical meeting"`, `livetranscribe meeting.opus --dry-run`.
- [recall](archive/recall) shows a random note bullet. Example: `recall` or `recall talks`
- [unbrace.js](archive/unbrace.js) unwraps single-statement JavaScript blocks.
- [viz.py](archive/viz.py) embeds CSV files a HTML templates. This is the script that started [Gramener](http://gramener.com/) in 2011.
- `rename_receipts.py` renames PDF receipts to `YYYY-MM-DD Service $0.00 Card-1234.pdf` by extracting date, vendor, amount, and last-4 card details from invoice text. Moved to receipts folder.
