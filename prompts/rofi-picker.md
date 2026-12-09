# rofi-picker

## Extend palette, 09 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Implement the prompt from `~/Documents/chatgpt/rofi picker command palette.md` in the writing block "Implement a system-wide command palette on Graphene...".
Ctrl + Alt + J is free. Use it.
Add tests and also actually test the changes.

Implement a system-wide command palette on Graphene, extending what I already have in `~/code/scripts/`.

I want to press a keyboard shortcut from ANY application, type something like "Connect phone audio to mic", press Enter, and have it run. These are commands that operate on my computer or my life, not on my current coding project.

Read `AGENTS.md` and relevant skills, especially `code`, `agent-friendly-cli`, and `verification-gate`.

### Reuse what exists

Inspect:

- `rofi/rofi-commands.py`
- `rofi/rofi-commands.tsv`
- `rofi-picker`
- `rofi/rofi-files.sh`
- `setup/media-keys.dconf`
- `setup.fish`
- `README.md`
- `tests/test_rofi_commands.py`
- My Fish history and existing GNOME keyboard shortcuts.

Extend the existing command palette. Don't build a separate application or introduce unnecessary dependencies.

Add a direct global shortcut to `rofi-picker c`. Try Ctrl+Alt+J if it is free. Check for conflicts. Preserve Ctrl+Alt+K followed by C and all other existing shortcuts.

### Four execution modes

**1. Background**

Run independently of the current application. Show a desktop notification on completion, including useful output if short, or the error if it failed. Log output for later inspection.

For example, `micfeed phone on` should leave me in my Google Meet window and tell me whether it worked.

**2. Terminal**

Open a new, appropriately titled GNOME Terminal window in the configured working directory. Run the command using my normal Fish environment, including mise, PATH, functions, etc.

Show live output, allow interactive prompts and Ctrl+C, display the exit status, and leave the terminal open afterwards so I can inspect the output or run another command.

Do NOT type commands into an arbitrary existing VS Code terminal. It may be running Codex, Claude, SSH, a server, or another command. Don't change the working directory or interrupt any existing shell.

Graphene has GNOME Terminal and Fish installed. Investigate the simplest reliable native launch mechanism.

Preserve the option to explicitly run in a VS Code terminal via the existing contextual action, but ensure it cannot send input to a busy terminal. If that cannot be made safe simply, disable that option for system-wide commands.

Don't change unrelated project-specific Rofi actions.

**3. Result**

Run a command and display its output in an appropriate read-only result view, with options to copy the result, dismiss it, or inspect longer output.

For example:

- Find free meeting slots.
- Show microphone sharing status.
- List failed background jobs.
- Review missing email archive documents.

Handle long, multiline, and empty output. Show useful errors. Don't silently overwrite my clipboard.

Reuse existing Rofi/clipboard/pager functionality where appropriate.

**4. Input**

Ask for the missing arguments, preferably with another searchable Rofi picker populated with real choices.

For example:

- Transcribe a Google Meet recording → pick a recent meeting.
- Transcribe a local recording → pick an audio file.
- Find free slots → pick a time zone and meeting duration.
- Create meeting notes → enter a title.

After collecting inputs, execute using background, terminal, or result mode as appropriate.

Cancel at ANY stage should do nothing.

Pass input as arguments, not interpolated shell code. Test filenames and titles with spaces, quotes, Unicode, `$`, semicolons, etc.

### Initial commands

Start with a broad set so I can discover what is actually useful. About 40–50 actions is fine.

Inspect the actual implementations to confirm syntax and behavior. The commands below are starting points, not a specification of their CLI.

Audio and music:

- Connect phone audio to mic — `micfeed phone on`
- Disconnect phone audio from mic — `micfeed phone off`
- Share computer audio through mic — `micfeed system on`
- Stop sharing computer audio — `micfeed system off`
- Show microphone sharing status — `micfeed`
- Sync music to phone — `phonemusic sync`
- Play more songs like the last one — `play-music --next`
- Copy previously played song name — `lastsong`

Meetings and transcription:

- Create meeting notes and record audio — `meeting TITLE`
- Start audio recording — `record`
- Transcribe a Google Meet recording — `meetcall TITLE`
- Transcribe a local audio recording — `call TITLE`
- Find untranscribed meetings — `meetcall --scan --days 3 --dry-run`
- List pending or incomplete transcripts — `call --list-changes`
- Prepare pending transcription prompts — `callprompt`
- Preview pending transcription matches — `callprompt --dry-run`
- Prepare a specific transcription — pick audio and caption inputs for `callprompt`
- Find free meeting slots this week — `freeslots.py --days 7`
- Find free meeting slots for someone — select timezone and duration
- Show recent meeting action items — `actions`
- Show recent ideas from meetings — `ideas`
- Show upcoming meetings — `agenda`
- Show open Google Tasks — `googletasks`

Sync and backup:

- Backup Android phone — `phonesync`
- Verify Android phone backup — `phonesync verify`
- Backup WhatsApp — `wabackup` (already configured)
- Sync Graphene to Plutonium — start `sync-plutonium.service`
- Run all daily backup jobs — start `daily-activities.service`
- Publish website files — `filessync`
- Publish website media — `mediasync`
- Sync Straive documents — `straivesync`
- Sync Straive demos — `demosync`

System and maintenance:

- Check failed background jobs — `servicestatus --days 4 --no-ok`
- Check all background jobs — `servicestatus`
- Inspect scheduled job logs — `timers`
- Review email archive queue — `mail-archive --queue`
- Check email archive completeness — `mail-archive --completeness`
- Preview calendar invitation reconciliation — `accept-invites --dry-run`
- Refresh personal context index — `context.py rebuild`
- Refresh Rofi file index (already configured)
- Check Tailscale connectivity — `tailscale status`
- Show disk usage — `gdu ~`
- Open scripts in VS Code (already configured)
- Open Plutonium in VS Code — `codepl`
- Open Plutonium terminal — `plutonium`

Presentations and AI:

- Start presentation phone remote — `edgeserver`
- Check presentation remote readiness — `edgeserver check`
- Connect to meeting room display — `clickshare` (retain its safety confirmation)
- Screenshot after 3 seconds — `flameshot gui --delay 3000`
- Start screen recording — `screenrecord`
- Show Claude subscription usage — `ccusage`
- Show Codex subscription usage — `codexusage`
- Create a blog post — `blog TITLE`

Feel free to add other high-value candidates from my history, scripts, and notes. Avoid duplicating convenient existing shortcuts unless palette access adds something useful.

Prioritize commands by impact × frequency × feasibility. Make reasonable choices. Don't ask me to approve every entry.

### Design

Keep it fast and simple.

- Use human-readable action names, not CLI names. Searching for "phone", "audio", "mic", "meeting", "backup", etc. should find relevant actions.
- Use a declarative registry. Extend the existing TSV if adequate, or migrate to a more suitable format only if it materially simplifies parameterized commands. Preserve existing entries and document the schema.
- Keep command definitions separate from execution logic.
- Specify working directories and host requirements explicitly.
- Remember that Fish abbreviations aren't callable functions in non-interactive execution. Use their actual expansions or refactor them minimally where appropriate.
- Make the environment consistent whether launched via GNOME, Rofi or the CLI.
- Preserve Enter to run and Ctrl/Alt+Enter for contextual actions such as copy command, edit registry, view logs, or run in a terminal.
- For stateful commands, show the current state where cheaply available. E.g. show whether phone or system audio is off, enabled but waiting for audio, or actually being shared. Don't block the entire palette on slow status checks.
- Disable or explain unavailable actions, e.g. phone not connected. Don't silently fail.
- Don't auto-confirm destructive operations, bypass safeguards, start duplicate recording jobs, or run concurrent syncs that conflict. Reuse existing locks and network checks.
- Preserve the existing GNOME panel actions.
- No arbitrary shell command execution from untrusted input.

### Learn from usage

Record usage locally, preferably as JSONL under `~/.local/state/sanand-scripts/`.

Record action ID, start/end timestamps, exit status, duration, and execution mode. Distinguish launched, completed, failed, cancelled and interrupted operations.

Don't log secrets or unnecessary private argument values.

Use frequency + recency to improve ordering, similar to zoxide. Initially use the priority above. Keep fuzzy search predictable.

Where practical, preserve Fish history, but don't rely on Fish history alone for recording palette invocations. Don't introduce fragile shell keystroke injection just to populate history.

Add a simple usage report that shows:

- Most-used and least-used palette actions.
- Success/failure counts.
- Recent failures.
- Frequent standalone commands from Fish history that aren't in the palette yet.

Reuse `fish_usage.py` or `histfreq` where useful. The last report is for discovering candidates, not automatically turning shell history into executable palette entries.

### Test and finish

Read and extend the existing tests before writing new ones.

Test:

- All four modes, including exit-status and failure handling.
- Launching while VS Code has a busy terminal.
- Launching while no VS Code window is open.
- Two concurrent terminal jobs.
- Cancellation at each input stage.
- Correct argument handling and working directories.
- Missing dependencies and unavailable devices.
- Notifications, result copying, logging and ordering.
- Registry validity and backward compatibility.
- Existing Rofi menus and shortcuts.

Use harmless stand-in commands to test execution. Don't actually launch backups, recording, publishing, email/calendar mutations, audio routing, or other consequential commands just to test the dispatcher.

Test the actual Rofi interaction on Graphene with harmless entries. Install the chosen shortcut without overwriting unrelated GNOME settings.

Update `README.md`, relevant setup files, and the command registry. Save this implementation prompt alongside my other prompts in the repo, following existing conventions.

Keep changes minimal. Commit relevant changes after verifying them.

Report the final shortcut, commands added by mode, any omitted commands and why, tests run, and remaining limitations. I should be able to start using it immediately.

## VTT to text, 13 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

Update rofi-picker to support a clipboard transformation "VTT to text". This should accept as input a VTT file generated by `youtube-subtitles` in `setup.fish` (see ~/Downloads/z3teNNUP2Yw.vtt for a sample) and generate a text file, removing timestamps, duplicates, and other such artifacts, generating simple text.

If there are ways of getting better subtitles (e.g. that might be more accurate, better formatted, with speaker information, structured into paragraphs or sections, etc.) and modifying `youtube-subtitles` is the right solution, you may do so.

Try this out on a few other videos, e.g. TED talks, education lectures, etc. that may have better subtitles vs auto-generated ones.

Save results for a few samples in ~/Downloads/subtitles/${video_id}.txt.

<!-- codex resume 01a1d551-8e78-7a93-9775-b45c74793938 -->

## Change hotkeys, 13 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6-luna --config model_reasoning_effort=high
-->

Let Ctrl+Alt+F be the hotkey for what is currently Ctrl+Alt+F followed by `f`, i.e. for files.
Let Ctrl+Alt+G be the hotkey for the current Ctrl+Alt+F - i.e. the main rofi picker.
That's because my fingers are trained to use Ctrl+Alt+F for files, and I want to keep that muscle memory.

<!-- Later changed to Ctrl+Alt+K manually -->
<!-- codex resume 01a1d321-5531-74d1-a78f-866994265338 -->

## Refactor, 03 Nov 2026

<!-- Rofi keyboard shortcuts refactor: https://chatgpt.com/c/6ae8995b-0ac0-83ec-8b96-972d8dcb7e99 (2026-11-03T12:13:23+05:30) -->

I saw how Omarchy Linux uses keyboard shortcuts for most OS actions. That's pretty interesting!

I run a lot of commands on the terminal (see my fish history on @LocalMCP2 if you can), and would love to have the relevant ones available via keyboard shortcuts.

Some ideas:

- Ctrl+Alt+F binds to ~/code/scripts/rofi-files.sh. Maybe Ctrl + Enter on a file opens a second menu that lets me copy the file, open the directory, open in VS code, ... actually, what would be a good set of options for Ctrl + Enter given my usage of Ctrl + Alt + F? Check the logs and explore.
- I'd love to activate some of the Gnome Panels items - like open the popup that shows the system commands, open the box that shows the time and notifications, click on other items on my gnome taskbar

But that apart, Omarchy Linux - and perhaps other tools out there - have better ideas, and I'd like you to research these!

Suggest what would be most impactful x frequent x easy to implement for me.
Use  and relevant skills. I'm keen to test out possibility-scan too.

---

FYI: I haven't really used the Ctrl, Alt, or Ctrl+Alt modifiers on rofi-files.sh because I can't remember what they're for, so I'd rather bind them all to the same - which opens a secondary menu that lets me do different things with the selected file.

Ctrl+Alt+G is not bound to anything globally. But I'd rather modify Ctrl+Alt+F if possible, i.e. the project palette and file picker can all be folded into one. Do you think that's a bad idea?

~/.local/share/fish/ is now available. Use this to revise your recommendations.

---

So, in my existing setup, is there something in fish that I can type after `cd ` so that it will show me a rofi-style searchable interface? It doesn't have to be a popup, but I should be able to type any part of the path, and it should show me the options that I can move up and down with, and change to that directory. I suspect I have one or more things already that do this - ~/code/scripts/setup/linux.md might have some hints. Tell me how I can do this.

Similarly, I'd love to have a fuzzy-searchable list that I can pick from after typing git or code. Again, I suspect something already exists - and perhaps even frecency sorted.

This apart, implement your recommendations in rofi-files.sh (and related files) as per the revised priorities.

---

When I press Ctrl+Enter I see the browser windows and tabs first, before I see the project controls.

For the project commands, rather than use a new terminal, I'd rather use the current VS Code terminal. Is that possible? If so, implement it.

[![Image](https://files.openai.com/content?id=file_00000000fb9881f99f77ad57947232ae&cdn=1&cp=pi&ma=31190400&ts=0&p=pi&cid=8&sig=b9da986568361f3300fc047ef19ef27b2e275443189ff9886f609f394642bbde&v=0)Remote Desktop Commander](/plugins/plugin_asdk_app_6a057d268ebc81919918d37eec718425) - graphene - is now available, so you should be able to apply the changes directly in ~/code/scripts. I already applied the 4 relevant file changes.

---

A few suggestions. One, instead of "Terminal: Focus Terminal" I changed it to "Terminal: Focus on Terminal View" since sometimes the former goes to "Terminal: Focus Next Terminal Group". Second, right now, here's what happens. If I select "Project: scripts" and ask it to open a Terminal in VS code, it opens the terminal but types into the editor - even if I increase the sleep 0.25 to sleep 1, that's what happens. We need a fix there. Also, if it's possible to reduce the timing and STILL be more robust, that's ideal. What is possible? Any alternate approaches or options?

---

Currently, the command that gets pasted is "source ~/.cache/sanand-scripts/rofi-vscode-command.fish" - could we paste the actual command instead so that it gets logged in the fish history?

What other similar improvements can be made so that the workflow behaves more canonically?

Is there an opportunity to shorten and simplify the code to be more elegant in the process?

---

What would it take to remove the 200 ms Rofi action menu transition delay? Is that really necessary? Does that also apply to Ctrl+Alt+P and Ctrl+Alt+M or any other rofi menus I currently use? I would like all of them to be as fast as possible while still remaining robust.

---

Based on my actual usage, see where the best opportunity to reduce the Ctrl+Alt+F startup time is. Are there large classes or subsets of files (or other things) we can remove to speed this up much more without missing any of the kinds of uses I have in the past? If there are obvious improvements, make them.

---

Could we restructure it this way:

Ctrl+Alt+F opens something. I just type 1 character, e.g. w for windows, f for files, b or t for browser tabs, p for project, and as soon as I type that character, it sub-selects the relevant list and shows it? Then I can press enter to execute it or Ctrl/Alt + Enter to open the relevant context menu.

Does rofi natively have this functionality? Is it possible to do this in a clean, elegant way?

---

OK, let's go with Option 2. Graphene is back online. Implement and test.

I might request Option 1 because Option 2 requires two extra keystrokes - the ! and the space, I think. So plan for that.

---

The current approach still takes some time to load the list - maybe because it still pings Chrome, lists, windows, etc. every time, which might be slow.

I think Option 1 will eliminate that delay. I don't need a single picker across all of these.

This could give me an opportunity to integrate the Ctrl+Alt+P and Ctrl+Alt+M functionality into a single one. So, here's what I'd like.

Ctrl+Alt+F shows a list of options:

f for files
w for windows
d for directories (let's rename them from projects - right across the scripts)
b for browser tabs
t also for browser tabs - an alias
p for prompts (what Ctrl+Alt+P does)
m for transforMations (what Ctrl+Alt+M does)

Ctrl+Alt+P is the equivalent of pressing Ctrl+Alt+F and then p.
Ctrl+Alt+M is the equivalent of pressing Ctrl+Alt+F and then m.

Use this as an opportunity to simplify, shorten code, canonicalize.

---

Currently, Alt+Enter opens windows actions. But these are contextual actions too. I always want Ctrl+Enter or Alt+Enter to do the same thing, and that is to open contextual actions. Unify these.

I would also like to add a c for Commands at the top level. This should include selecting (i.e. the equivalent of clicking) on any of the Gnome Taskbar items. Currently, I have (from the right)
The power, volume and network indicator.
The date and time indicator.
Individual app icons, like system restart required, Dropbox, Flameshot, Claude (and these may change), my Claude / Codex usage plugin, Emoji picker, Vitals, ...
Show Apps
Show Desktops

The list may change - so is there an easy way to get this dynamically and list them for rofi to use? Also, in the future, I might add other commands that might not be just on this taskbar list. Commands of any kind - workflow automations, even CLI scripts that I might way to run, e.g. ~/code/scripts/backupwhatsapp.py to run in VS code, etc. (Do you have any suggestions?) Make sure it's easy to add such commands as well.

Don't update the README.md - I've done that to suit my taste already.

---

Currently, the list of directories via Ctrl+Alt+F - d doesn't show non code/ directories even though on my shell, zoxide query -ls lists lots of directories and so does ROFI_PROVIDER=directories exec "$(dirname "$0")/rofi-files.sh"

Also, when I pres Ctrl+Alt+F, now I just see the letters f, w, ... and not the explanation (Files, Windows, etc.) which was really useful.

Why does that happen? Are there any other bugs like this that you weren't able to spot earlier?

---

There are several rofi related files. Reorganize them to move what won't be directly invoked and won't need to be in the PATH into ~/code/scripts/rofi/

My guess is only rofi-picker might be needed - or maybe even THAT won't be needed in the PATH. That might be an opportunity to remove the rofi- prefix for the files - but it might be better to leave it for clarity.

---

File actions should include the following in order (as applicable)

- Open file
- Open directory (even if it's a file)
- Open file in VS Code
- Open terminal in VS Code
- Copy filename (new)
- Copy absolute path
- Copy Git-relative path
- Copy file contents
- Copy Markdown link

Drop:

- Open containing directory in VS Code
- Copy file for pasting in Files
- Show Git diff in VS Code terminal


That apart, what does Omarchy Linux (or other tools) offer keyboard shortcuts for that I ought to incorporate into my rofi-picker mechanism?

---

Add these commands:

Tile Bottom: Reduce size of currently focused window to half the screen size (minus taskbar, etc.) aligned to the bottom.
Tile Top: Same but aligned to the top. A window that's "Tile bottom" should sit JUST above "Tile top" and fill the vertical height. I plan to Win + Right/Left and then Tile Top / Bottom to occupy a quarter of the screen.

Also add a just test-... command appropriate for testing the rofi commands.

---

On second thought, I used the Gnome Tiling Assistant extension for this. Sorry. Please remove all tiling related changes (code, tests, docs). Let the justfile and any other changes / fixes stay.
