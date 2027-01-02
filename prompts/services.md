# services

## daily-activities - fix context-rebuild, 02 Jan 2027

<!--
cd ~/code/scripts/
agy --model gemini-4-neon --effort medium
-->

servicestatus reports this error:
daily-activities  context-rebuild        ParserError: while parsing a flow sequence (after: Rebuilding context index at ...
If the error still exists, fix it, ideally in a way that prevents recurrance. Let me know why it happened and how it can be prevented.

---

This feels like a specific fix... is the more generic one to switch all scripts to use a YAML 1.2 parser?

---

Yes, switch readers to ruamel.yaml (YAML(typ="safe")) while keeping the PyYAML-safe quoting in summarize.py.
Test. Clean up unnecessary files, config, code, etc. Commit (including the prompts file I'm updating) and push.

<!-- agy --conversation=ca57fcef-2cde-41ad-b3e2-60630d70c0b8 -->

## sync-plutonium - fix different-upstream, 02 Jan 2027

<!--
cd ~/code/scripts/
agy --model gemini-4-hydrogen --effort medium
-->

Why does services/sync-plutonium.sh report "status=skipped reason=different-upstream" for tds, notes, and infra repos?
Irrespective of whether it's a git or a HTTPS URL, if the endpoints are equivalent, we should be able to sync, right?
Unless that's not a good idea, make the minimal fix to allow this. Run and test.

--- <!-- /model gemini-4-neon -->

Any risks in this fix that we should factor in?

---

Given this, let's switch back to the older behavior but a clearer reason, e.g. "different-upstream graphene:branch=main, plutonium:branch=something" or something like that? The aim is to make it clear to me what I should do to fix it.
That apart, I'll go with your recommendations on what else to do that'll reduce unnecessary warnings.

---

Clean up unnecessary files, config, code, etc. Commit (including the prompts file I'm updating) and push.

<!-- agy --conversation=82120b43-31db-43ae-813d-d759928544f7 -->

## Wireless phone archive timer, 14 Dec 2026

<!-- ChatGPT: https://chatgpt.com/c/6b1cd298-aeb4-83ec-a603-a1009ce9a1b4 -->

See [the P1 request](phonesync.md#wireless-sync-1214-dec-2026): extend the existing three-hour phone archive timer, collect music events without syncing the full library, and measure battery consumption.

---

From graphene:

```text
❯ ssh termux-phone 'date; uptime'
ssh: connect to host 100.120.219.30 port 8022: Connection refused
```

See [setup](setup.md#termux-background-ssh-and-battery-1214-dec-2026) for the subsequent recovery and on/off control prompts.

## Fix sync, 14 Dec 2026

<!--
cd ~/code/scripts/
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

sync-plutonium.sh fails with a "Unsafe Windows name or case collision:" but does not show the full filename. Make sure it does. If there are multiple filenames that are not NTFS-compatible, list all. Ideally, provide the closest matching rename suggestion for each.

<!-- codex resume 01a27297-7502-7cd3-a16c-121761c80672 -->

## Review servicestatus error messages, 11 Dec 2026

<!--
cd ~/code/scripts/
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

I checked `servicestatus --all --days 10`.

I see this error: `phonesync-usage app-usage skipped: phone unavailable or unauthorized` a few times. What are possible causes for this? Do we need this? I mean, if the phone is not available or authorized, is there a specific reason I should know about it and is there an action I should take because of that?

I also see: `sync-plutonium sync-plutonium.sh WAIT reason=network-metering-unknown timeout=30s`. Why does this happen? What can I do about it?

---

Proceed with your suggestion for phonesync-usage. Make sure the log clearly says what happened and what to do.
For sync-plutonium and other network checks in daily-activities, let's use exponential backoff: 1s, 2s, 4s, ... 512s to look for a network.

<!-- codex resume 01a2651b-6d29-7e43-8509-5f2d241112a2 -->

## Sync additional directories, 06 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Update `services/sync-plutonium.sh` to sync `~/Documents/{landmark,iimb,iitm,data/applog}/` to Plutonium. Run and test.
If it already does that, let me know.
From the code comments - at least in the first 50 lines, it wasn't clear what's getting mirrored.
Can we restructure the code so that the top part makes it clear what gets synced, and easy to change - like the change I'm making?

<!-- codex resume 01a24ad8-6a11-7181-8353-8ddfdb0f63f0 -->

## Faster sync, 04 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

How can we speed up `services/sync-plutonium.sh` as much as possible?
It shouldn't take so long to transfer files incrementally.
What's taking time? What's the best (native, minimally invasive) way to speed it up?

---

I prefer the fastest hourly runs - so use the change list.
Also, locally, just scan git repos updated since the last successful remote pull.
Implement and test.

<!-- codex resume 01a23eaa-79fc-7150-aa21-bf1416448854 -->

## Service status logs, 04 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

`servicestatus` did not show the following rows that sync-plutonium.sh reported:

🟠 2026-12-04T09:25:14+08:00 REPO repo=scripts status=skipped reason=dirty-checkout
🟠 2026-12-04T09:25:14+08:00 REPO repo=private-research status=skipped reason=dirty-checkout
🟠 2026-12-04T09:25:14+08:00 REPO repo=chatgpt-to-markdown status=skipped reason=dirty-checkout
🟠 2026-12-04T09:25:14+08:00 REPO repo=tds-network-games status=skipped reason=dirty-checkout
🟠 2026-12-04T09:25:14+08:00 REPO repo=exam status=skipped reason=dirty-checkout
🟠 2026-12-04T09:25:14+08:00 REPO repo=tools status=skipped reason=different-upstream
🟠 2026-12-04T09:25:14+08:00 REPO repo=infra status=skipped reason=dirty-checkout
🟠 2026-12-04T09:25:14+08:00 REPO repo=blog status=skipped reason=dirty-checkout

I would like it to have shown the same lines, re-formatted, like this:

🟠 Fri 4 Dec 2026, 09:25:14 am SGT\tsync-plutonium\trepo=scripts status=skipped reason=dirty-checkout

---

Rather than using tabs use the same alignment servicestatus used before. I want it to look like a single seamless table. See if this can help simplify the code.

<!-- codex resume 01a23eab-36ed-75d0-ae79-1f0cc8a8d777 -->

## Sync repos, 04 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Modify `services/sync-plutonium.sh` to safely `git pull` repos pushed from `~/code` since the commit.
Log errors in a single line that `servicestatus` can report in a single 🔴 line.

---

Create the upstream and checkout if required.

<!-- codex resume 01a23e7e-4b41-7bb3-8105-dc3d6bf041e6 -->

## Sync Twitter CLI auth to Plutonium

<!--
cd ~/code/scripts
claude --model opus --effort medium
-->

Read `~/Documents/chatgpt/Check Twitter CLI Plutonium.md` and update services/sync-plutonium.sh to use twitter-cli to generate a .twitter-auth file in some temp directory and copy it to plutonium:~ with the right permissions.

<!-- claude --resume 894cb793-b01a-4684-b74f-ffae69b25ffd -->

## Speed up servicestatus, 23 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Speed up `servicestatus` - especially in the form that appears in the fish prompt - to be almost instant.
Sometimes, maybe after a few hours, it takes a few seconds. I'd like to avoid that.
Optimize as much as you can. Algorithms may help more than micro-optimizations.
I'm also OK with some feature simplification as long as it's aligned with my intent - see `prompts/services.md` to understand that.

---

Is there a better approach than running in the background?

---

What if the services themselves update the status in a log? Would that be hard to maintain and therefore not as good an idea as an hourly script? Or makes no difference? Or better? Pros and cons? What do you suggest?

---

Should we have an hourly-activities script similar to daily-activities, and include this and other scripts?
Or is it better to keep them independent, even though that increases the number of files considerably (a service and timer file for each task)?

---

OK, implement, run and test the servicestatus timer.

<!-- codex resume 01a20833-2277-7e93-b332-49e277981414 -->

## cliproxyapi, 23 Nov 2026

<!--
cd ~/code/private-research/cli-proxy-api  # Migrated
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

I'd like to set up CLIProxyAPI using mise. For now, without installation. This command works:

```bash
mise x github:router-for-me/CLIProxyAPI -- cli-proxy-api
```

... but reports "failed to load config".

I'd like to keep a config file in this directory for now, and then move it later.

Set this up. Tell me how I can log in with different coding agents, and how I can use it after moving the config file to a different directory.

---

FYI: this worked, and I logged in via Antigravity.
I ran `mise use -g github:router-for-me/CLIProxyAPI` - so `/home/sanand/.local/share/mise/shims/cli-proxy-api` is available.
I would like the config.yaml to reside at `~/Dropbox/scripts/cli-proxy-api/config.yaml`. `~/.cli-proxy-api/` to store the logged-in keys, etc. is fine.
The installation script for Linux is at https://raw.githubusercontent.com/router-for-me/cliproxyapi-installer/refs/heads/master/cliproxyapi-installer but I'd rather not use that directly, but rather, learn from it.
I'd like to run this as a service on my system in a simple, elegant, minimal and robust way.
Implement this in `~/code/scripts/services/`

---

What's the default path cli-proxy-api looks for the config.yaml? Let me know, and create a symlink from `~/Dropbox/scripts/cli-proxy-api/config.yaml` to that path.
Update the service script to not require the `--config` option.

---

Woah, ~/config.yaml isn't a good idea. Undo that change: delete the symlink, restore the unit.

<!-- codex resume 01a2076e-b24f-7bf3-97a9-a96b1d49eea1 -->

## Merge daily prompts, 23 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

See services/ - the update-files-daily service runs daily and so does the daily-activites service.
I'd like to merge the two. Maybe keep only 1 service, run via the daily-activities script and service.
Use this as an opportunity to reduce the number of scripts. For example, maybe update-files can be merged into daily-activites.
Also, clean-up updated-files and related code to remove anything redundant, wrong, or unnecessary.

<!-- codex resume 01a206c2-01f4-73c0-949f-eddbbdf11a99 -->

## Service status, 18 Nov 2026

<!--
cd ~/code/scripts
claude --model opus --effort medium
-->

Create a script `servicestatus` that checks the status of the recently run services in `services/`.

For example, I'd like to know when `daily-activities`, `sync-plutonium.sh`, etc. ran, and if any failed, WHICH ones failed. For example, daily-activities has multiple scripts and I'd like to know which scripts failed and which succeeded. I'd like a succinct error message from the logs to be printed - pick the most informative one.

My aim is to see this automatically first thing in the morning when I use the system - so, for example, a small hook in the fish prompt to see if there's an update and show it might be helpful. But keep in mind that

- I might be busy or need something done urgently and miss it - so I should be able to run it manually any time.
- I might be ignoring it for a few days - so I should be able to easily see the results for a number of days, e.g .`--days 4` for the last 4 days
- It might distract me - so keep it consise, e.g. 1 line per service + command (e.g. daily-activities service might have multiple commands) beginning with 🟢 or 🟡 or 🔴 and mentioning the time (e.g. Wed 18 Nov 2026, 11:55:23 am SGT), service, command, error/warning (none required if 🟢)

Go through past logs and see WHAT I would want to know about. Mainly, I'm keen on:

- Did it run OK?
- If it errored, what do I need to do about it?

If an error or warning is persistent and I probably won't do anything about it, I probably don't need to see it.

When I run it manually, I would want to see 🟢 as well but when it appears for me in the morning as part of a fish prompt trigger, I might want to skip the 🟢 messages (or not -- I might go back on this, so make this an easy CLI option.)

--- <!-- steering -->

See how you can keep this future-proof when I add more services and/or commands to daily-activities.

---

I fixed `backupgoogle.py`.
I would like `servicestatus --all` to report the results of all runs over a period. For example, if `servicestatus --days 3 --all` has 3 instances of daily-activities I'd like to see each as a separate line. I'd also like `--all` to show network outages, etc. This is like a complete log, without skipping anything.
Also, `servicestatus --days 30 --all` shows only `backupgoogle` had 22/29 failures, the rest are OK. So, to confirm, NONE of the services or commands had even a SINGLE error or warning that I need to know about in the last 30 days? Sure?

---

Yes, fix vlc-history and add the sleep 60 to the two weekly units.

<!-- claude --resume b372dc4a-f0c1-4d41-b424-078054a8d7ae -->

## Fix Windows ACL 403, 18 Nov 2026

<!-- Fix Windows ACL 403: https://chatgpt.com/c/6afd209d-920c-83ec-9abf-0bf0c902b2a5 (2026-11-18T13:02:08+08:00) -->

When connecting to plutonium via tailscale I am able to browse `https://plutonium.tail87dc61.ts.net/~/code/exam/.private/` but not access `https://plutonium.tail87dc61.ts.net/~/code/exam/.private/ga4-q4-roe-ideas-review-2026-11-16-revised.md` - it gives me a HTTP 403. Why? What do I need to do to fix it? Feel free to use @Remote Desktop Commander

---

This was created by a recent chat on @LocalMCP2 and sync-ed via sync-plutonium.sh in ~/code/scripts/services/

How do I prevent a recurrance?

---

Make the change

## Sync r2, 18 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Why isn't sync-plutonium.sh syncing? Fix it.

<!-- codex resume 01a1ecab-c26a-78c0-a230-cc7d18375849 -->

## Sync r2, 12 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

Update services/sync-plutonium.sh to sync ~/r2 from graphene to Plutonium. Follow the existing style and principles. Run and test.

<!-- codex resume 01a1cd4d-bc36-7b41-93b1-9179eb0825e2 -->

## Fix sync, 11 Nov 2026

<!-- Sync Plutonium Graphene Agent Sessions and .env: https://chatgpt.com/c/6ae843eb-9774-83ec-9192-bac0a4d58897 (2026-11-04T16:26:49+05:30) -->

Fix this and similar issues. What's a smart way to do this?

🔴 2026-11-11T11:44:36+08:00 ERROR NTFS-compatibility Unsafe symlink target: /home/sanand/code/exam/.private/face-expressions/.venv-pyfeat/lib64 -> /home/sanand/code/exam/.private/face-expressions/.venv-pyfeat/lib
🔴 2026-11-11T11:44:36+08:00 END status=failed mode=apply elapsed=2s source_files=0 transferred_files=0 transferred_data=0B sent=0B received=0B

## Sync more files, 02 Nov 2026

<!-- Sync Plutonium Graphene Agent Sessions and .env: https://chatgpt.com/c/6ae843eb-9774-83ec-9192-bac0a4d58897 (2026-11-04T16:26:49+05:30) -->

I plan to update ~/code/scripts/services/sync-plutonium.sh on @LocalMCP2 to sync more files from Graphene to Plutonium. Specifically:

- .env files
- ~/.codex/ and ~/.claude/ session logs
- working files from specific directories, like ~/code/tds-network-games/.private/

A few questions:

Q1. Where should the .codex and .claude session logs be stored on Plutonium? `~/.codex/` and `~/.claude/` already use the existing Codex and Claude sessions, but I think my scripts mostly just need the session logs in ~/.codex/sessions/ and ~/.claude/sessions/ and if I just copy these files, will it be OK? I don't need Codex / Claude to resume from these sessions. They're just there for backup. If it disrupts Codex / Claude in the future I can always move them elsewhere. As long as it doesn't disrupt them NOW I guess I should be fine. Do you think otherwise? Also, is there something else - based on ~/code/scripts/ or any other code I use that references these directories - that I should sync?

Q2. What's an easy way to list a set of directories like ~/code/tds-network-games/.private/ that I should sync - so that they're present at the top of sync-plutonium.sh and I can edit them easily?

Q3. What working directories from ~/code/ that have been updated in the last 2 months and I have .gitignored should be copied to Plutonium? I need things that an agent would need to work effectively on Plutonium (e.g. .env) and cannot recreate (e.g. node_modules, .venv, etc.) and is actually required for analysis or coding that I might (e.g. .private/ is required for exam evaluations while on the go.)

---

I prefer C:\graphene\ as the root instead of ~/graphene-backup/

I agree with the .codex and .claude files you suggest I copy, as well as the GitHub Copilot archive.

I would rename LOGS_DIRS to GRAPHENE_DIRS which are backed up in C:\graphene
I would rename WORK_DIRS to SYNC_DIRS which are copied as-is
I would rename WORK_FILES to SYNC_FILES

Let's sync all of ~/code/tds-network-games/.private/ and ~/code/exam/{dumps,.private} as directories. Let's sync these files:

exam/{.env,.dev.vars}
tds-network-games/.dev.vars
scripts/.env

Update sync-plutonium.sh accordingly.

---

🟢 2026-11-02T14:21:14+05:30 START mode=dry-run targets=C:/Documents/,C:/graphene/,C:/code/ policy=update-no-delete
🔴 2026-11-02T14:21:14+05:30 ERROR NTFS-compatibility Unsafe Windows name or case collision: /home/sanand/Documents/data/agents/post-mortem-2026-11-02T07:14:30+00:00.md
🔴 2026-11-02T14:21:14+05:30 END status=failed mode=dry-run elapsed=0s source_files=0 would_transfer_files=0 would_transfer_data=0B sent=0B received=0B

## Change VLC history path, 05 Oct 2026

<!--
cd ~/code/scripts
codex --model gpt-6-luna --config model_reasoning_effort=medium
-->

Change the services/vlc-history.service and related scripts to log VLC history at
~/Music/music-history.tsv instead of ~/.local/share/sanand-scripts/vlc-history.tsv.

Also change the format to just log the filename - not full path - URL decoded. For example,
"file:///home/sanand/Music/Dalapathi.Sundari%20Kannal%20Oru.mp3" becomes
"Dalapathi.Sundari Kannal Oru.mp3"

Add a third column for the tool that's logging. In this case, it should be "vlc".

Copy the existing log file to the new location and update history to reflect the new format.

Play and test that the new script works as expected.

Let me know if I need to restart the service.

---

Rename ~/Music/history.tsv to ~/Music/music-history.tsv wherever required.
Move the file as well.

---

Revise the script so that the full path is preserved UNLESS it's in ~/Music/
So, for a file in /tmp/x.mp3 the path would be "//x.mp3" (or whatever it is.)
But for `~/Music/x.mp3` it would be just `x.mp3`.
Update the migration from ~/.local/share/sanand-scripts/vlc-history.tsv based on this.
I don't mind losing any new history in music-history.tsv - just migrate the old file.

<!-- codex resume 01a1098e-4121-7041-8469-fea611aacd7f -->

## Fix VLC history tracking, 12 Sep 2026

<!--
cd ~/code/scripts
codex --model gpt-5.6-sol --config model_reasoning_effort=medium
-->

I'm running services/vlc-history.service which is supposed to track songs I play on VLC and log them to ~/.local/share/sanand-scripts/vlc-history.tsv.
It doesn't work consistently. Right now, it's not working when I open an MP3 file - which opens VLC (via play-music), nor when I click on a song in VLC.
Debug and fix.

---

I opened a song via rofi Ctrl+Alt+F which calls play-music. Nothing was logged. I double-clicked a song in VLC. Nothing was logged.

--- <!-- steering -->

FYI - I have a VLC instance playing. You're welcome to close it.

---

I did. It still didn't update the TSV.

---

I did. It still didn't update the TSV. But when I opened VLC directly and opened a file, it updates every time I open a file or double-click a file. It just doesn't update when I open a file via the rofi script triggered by Ctrl+Alt+F

---

No, the same issue persists.

--- <!-- steering -->

BTW, maybe it's working for you because VLC is running inside a sandbox or something? Could you try opening VLC in MY environment? That way, I'll be able to see it and confirm that it's the same instance?

--- <!-- steering -->

Yeah, I can hear the song.

--- <!-- steering -->

I opened another song in VLC. Then I clicked on another song.

--- <!-- steering -->

The songs I opened don't appear yet in ~/.local/share/sanand-scripts/vlc-history.tsv

---

I did

---

We made a number of changes. Which of these were really required? Is there an opportunity to refactor the scripts into smaller code?

<!-- codex resume 01a09653-bbf0-7d51-b0a5-91d037a3a833 -->

## VLC History, 12 Sep 2026

<!-- https://chatgpt.com/c/6aa56019-6438-83ec-a973-5ae1bc5c9fac -->

Is there a way by which I can configure VLC media player on my Linux machine to log all the files that it plays along with a timestamp in some location? What's the canonical way to do it? What's the easiest way to do this?

---

Isn't running a systemd service permanently an overhead? Or... how light is it?

---

OK, create the systemd script like you originally suggested. I have a set of systemd files in ~/code/scripts/services - keep this script there and adopt conventions that are relevant. Update the relevant docs, setup scripts, etc. Finally, let me know how to set it up / run it.

---

I'm keeping logs at ~/.local/share/sanand-scripts/ - is there a reason to avoid that in favor of ~/.local/state/...? And even if so, would I be OK using ~/.local/state/sanand-scripts/vlc-history.tsv?

If ~/.local/share/sanand-scripts/vlc-history.tsv is fine, let's go with that.
Else ~/.local/state/sanand-scripts/vlc-history.tsv

---

I ran setup.sh.
I clicked on a song in VLC and it logged it in ~/.local/share/sanand-scripts/vlc-history.tsv
After that, it's not logging anything.

I'm running it in the host machine - @LocalMCP has access only to the container, so the service isn't running there.

What might be the problem? How can I debug it?

---

```
$ systemctl --user stop vlc-history.service

bash -x ~/code/scripts/services/vlc-history.sh
+ set -euo pipefail
+ data_dir=/home/sanand/.local/share/sanand-scripts
+ log=/home/sanand/.local/share/sanand-scripts/vlc-history.tsv
+ mkdir -p /home/sanand/.local/share/sanand-scripts
+ last_key=
+ format='{{status}} {{mpris:trackid}} {{xesam:url}}'
+ playerctl --player=vlc --follow metadata --format '{{status}} {{mpris:trackid}} {{xesam:url}}'
+ IFS=' '
+ read -r status track url
^C
```

Note: No output produced above when songs were played.

## Check logs, 15 Aug 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

Check the logs of the `daily-activities` timer / systemd service.
Why do I see:

```
Aug 15 07:15:48 graphene systemd[1802]: daily-activities.service: Failed with result 'exit-code'.
Aug 15 07:15:48 graphene systemd[1802]: Failed to start daily-activities.service - Run daily activity and backup jobs.
```

Are there any errors that need fixing? Even independent of the above message, explore the nature of failures.
If there are any OBVIOUS fixes that will not worsen anything and clearly must be fixed, go ahead.
For the rest, report to me and let me decide what to fix.

<!-- codex resume 01a00342-2304-73d2-88a4-43058be72165 -->

## Capture browser tabs, 05 Jul 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

Update `daily-activities` to run the equivalent of:

`uv run ~/code/scripts/edge_tabs.py --json | jaq -c '.timestamp as $t | .windows[] | .id as $w | .tabs[] | {timestamp:$t, window:$w, title, url}' > ~/Documents/data/browser-tabs/$(date +%F).jsonl`

Make sure paths work fine, even when run from a systemd service context. Test it.
This can run even without an Internet connection.
This is fairly fast. It can run right after `activities.py`.

---

Write to ~/Documents/data/open-tabs/ instead of browser-tabs. Rename existing directory. Rename variables / functions / ... if required. Update README.md.

<!-- codex resume 019f322a-3e1d-7de3-93e2-4c9a6dae9894 -->

## Archive unused, 07 Jun 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

I no longer need the services/consolidate-transcripts-daily service/timer. Minimally disable it - maybe moving it into a services/archive/ directory - or is there a better way, maybe just marking it disabled? Update services/README.md accordingly.

<!-- codex resume 019ea0d5-c489-7283-9d76-db0e34f9c53d -->

## Speed up, 06 Jun 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

`services/daily-activities.service` takes a long time and has an initial preloading step that takes a long time. Maybe others. Review the logs, see what are the steps that take the longest time, and suggest the top 5 fixes that have the highest time reduction impact with the least effort and functional impact.

List these for me to review. Help me pick by sharing the extent of the change (e.g. LOC, simple/complex) and impact (risks) of the change

---

Implement #1 and #3. Run and test.

<!-- codex resume 019e9b99-7036-7772-ae94-44f3dc23ccf9 -->

## Back up personal GMail, 31 May 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

`daily-activities` runs backupgoogle.py. This backs up my email from s.anand@gramener.com.
Add another activity to run it with `--config-dir` as `/home/sanand/.config/gws-root.node@gmail.com` so that it'll back up my personal email as well.

## Handle errors, 21 May 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

Go through the logs from `daily-activities` via `journalctl --user -u daily-activities.service`.
What errors did it face - especially today?
Is there an easy way to fix that error? If it's a simple fix with just a few lines of code change, go ahead. Else let me know and I'll decide whether to fix it now or later.

---

The problem may be that the network is not fully active as soon as my laptop wakes. A cleaner fix would be to wait for a minute after the laptop wakes before triggering the service - rather than gws retries.

<!-- codex resume 019e47b7-2f4d-7423-993c-eb0a9c3a7e77 -->

## Improve logging, 19 May 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

The logs emitted by the `daily-activities` scripts are too verbose. At least when run from inside `daily-activities`, don't log all skipped blogs, skipped transcript summaries, skipped meeting backups, etc.

Also, see how `gws` can suppress the `Using keyring backend: keyring` logs and implement them in the scripts that use `gws`.

Re-run the daily-activities service and check to ensure that the logs are genuinely useful and not too verbose.

## Update backup scripts, 19 May 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

Append the following sync commands to `daily-activities`:

```bash
export _RCLONE_BISYNC_OPTIONS='--create-empty-src-dirs --slow-hash-sync-only --fast-list --size-only --checkers 16 --transfers 8 --resilient --metadata --fix-case --exclude "**/node_modules/**" --exclude "**/__pycache__/**" --exclude "**/localdata/**" --verbose --progress'

rsync -avzP \
  ~/Documents/audio \
  ~/Documents/bcg \
  ~/Documents/books \
  ~/Documents/calls \
  ~/Documents/comics \
  ~/Documents/data \
  ~/Documents/gitlab \
  ~/Documents/infy \
  ~/Documents/linkedin \
  ~/Documents/screenplays \
  ~/Documents/talks \
  ~/Pictures \
  hetzner:/home/
rclone bisync ~/r2/files r2:files $_RCLONE_BISYNC_OPTIONS
rclone bisync ~/r2/private r2:private $_RCLONE_BISYNC_OPTIONS
rclone bisync ~/r2/redirect r2:redirect $_RCLONE_BISYNC_OPTIONS
```

These currently work only if the right configurations are exposed in the environment. Make sure they are exposed.

Ensure that these scripts, as well as any other scripts currently in `daily-activities` that requires a lot of bandwidth, are only run when on an unmetered connection.

Run and test in the services environment. Make sure that failures do not prevent the rest of the scripts from running, and errors are logged in an intuitive way.

Update docs, setup, etc.

---

Go ahead and run the real systemd job as a test.

<!-- codex resume 019e3e15-fa03-7fb1-9afa-d9b3875c9db9 -->

## Add daily services and docs, 19 May 2026

<!--
cd ~/code/scripts
codex --model gpt-5.5 --config model_reasoning_effort=medium
-->

Add a `daily-activities` shell script that runs the following scripts:

/home/sanand/code/scripts/activities.py (which effectively runs browsing_history.py, so we don't need to run that again - just document this)
/home/sanand/code/scripts/backgoogle.py
/home/sanand/code/scripts/backupmeet.py
/home/sanand/code/summary.py

... and add a `services/daily-activities.{service,timer}` that runs it every day at a reasonable time.

Make sure that errors or unexpected situations are logged, but the failure of one script should not prevent the others from running.

See `services/consolidate-transcripts-daily.{service,timer}`, etc. to understand how Python scripts are run from systemd services. Remember that the environment you run in may be very different from the user's systemd services environment (env variables, paths, permissions, etc.)

Add a services/README.md documenting the services I have set up, how to check logs, how to set troubleshoot, how to set up new timers and services, what to watch out for, etc. See ~/code/infra/timers/ for related documentation.

Run and test.

---

Add these two additional commands to daily-activities:

```bash
summarize.py blog
summarize.py transcript
```

... and update relevant docs, setup, etc. Test it.

---

Check two things:

1. When run in a services context, will all the scripts pick up the API keys and any other environment variables from /home/sanand/code/scripts/.env?
2. Is it harmless to re-run `daily-activities`? That is, a second run would merely update things incrementally and it can be re-run multiple times?

If not, modify the scripts minimally to do so. Then run run the full daily wrapper, ideally in a services context, and check that it works end to end.

---

Modify backupmeet.py to log in a more intuitive way consistent with the others. Re-run and test.

<!-- codex resume 019e3daa-ae80-7a01-96ed-a47a87791be8 -->

## Bidirectional Git reconciliation, 14 Dec 2026

Agents commit on both Graphene and Plutonium. Discover gaps against live GitHub default branches efficiently. Treat both machines' committed changes equally; preserve published history, rebase only unpublished linear changes, verify the combined tree, retain original commit tips, and never force-push or overwrite dirty/ignored files. Skip conflicts and unrelated branches. Reuse the same reconciliation command in the hourly sync and pullplutonium; keep push-based creation/adoption of new checkouts.
