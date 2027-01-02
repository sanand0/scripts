# setup

Prompts for setup.{fish,bash}, setup/*

## Preserve metadata, 02 Jan 2027

<!--
cd ~/code/scripts/prompts
agy --model gemini-4-neon --effort medium
-->

How can I modify the `avif` shortcut in setup.fish to retain metadata (e.g. from JPEG camera photos) by default, but provide an intuitive CLI option to remove it for maximal compression?

---

Update `avif` to support the the `--strip` option and retain the metadata by default. Test.
Clean up unnecessary files, config, code, etc. Commit (including the prompts file I'm updating) and push.

<!-- agy --conversation=5a3ec0a7-12fc-467d-95eb-dfeb9c07247b -->

## Skip the cm- file in Dropbox SSH, 02 Jan 2027

<!--
cd ~/Dropbox/scripts/.ssh
agy --model gemini-4-carbon --effort medium
-->

This directory ~/Dropbox/scripts/.ssh is symlinked from ~/.ssh on this machine (graphene).

❯ dropbox status
Syncing "cm-d7e9cac851361eae6...67c68a9"
Indexing "cm-d7e9cac851361eae6...67c68a9"...

This keeps appearing.

Why?
It's a bit distracting. How can I avoid this, robustly, canonically?

---

Yes, run ssh -O exit plutonium, apply that edit to config:27-38, and verify dropbox status clears.
Also apply the deeper cleanup: ~/.ssh as a real local 0700 directory (keeping per-machine config local) with ~/.ssh/config: Include ~/Dropbox/scripts/ssh/config.
Update setup/{linux.md,windows.md,...} docs to reflect this - retaining the spirit and style of the docs.

--- <!-- steering -->

Wait, if the deeper cleanup means we can simplify the config, please do what's best.

---

I'd like you to apply this on Plutonium as well.
Do you have access to the Plutonium MCP connector? It's basically ~/code/scripts/mcpserver.py running on Plutonium.
It might help you set up .ssh by giving you an alternate connection method - and will be useful in the future as well.
Can you set it up persistently for yourself and let me know how you set it up and how to use it? Else let me know what help you need.
Then, apply the .ssh setup to Plutonium.
When done, clean up unnecessary files, config, code, etc. Commit (including prompts files). Don't push yet.

---

I prefer not duplicating keys, i.e. keeping as much in ~/Dropbox/scripts/ssh/ as possible. What do you recommend?

---

I'd like known_hosts and authorized_keys to be in ~/Dropbox/scripts/ssh as well.
Given this, do you think it's better to revert to the earlier state where we symlinked, and just kept cm-* elsewhere?

---

Yes, apply this. Test.

---

Clean up unnecessary files, config, code, etc. Commit relevant files (including prompts/setup.md) and push.

<!-- agy --conversation=73e102d0-7f54-4081-95f5-d7bbf4de6455 -->

## Taildrive and phone files on graphene, 24 Dec 2026

<!--
cd ~/code/infra/plutonium
claude --model opus --effort medium
-->

Plutonium runs taildrive. I'd like that to appear on Graphene in Gnome. How do I do that? Can you test it out and give me a CLI I can run that'll enable it - so I can add it to ~/code/scripts/setup.fish?

---

Update setup.fish with this change.

---

Similarly, I have Tailscale set up on my phone and phonesync connects with it via WiFi. Termux is also running and `ssh termux-phone` works.
What's the cleanest, most robust way to add a bookmark that shows the files on my phone?

---

In case I prefer avoiding Termux (hypothetically), what's the next best alternative given my setup? I mean, if termux is not running for some reason?
What's more efficient for GNOME?

---

Update setup.fish with the bookmark.

<!-- claude --resume 623e9155-8c75-4a7f-a5af-aeb3153a7005 -->

## Sync screen recorder, 22 Dec 2026

<!--
cd ~/code/scripts
claude --model opus --effort medium
-->

Add a fish function `phonerecordings` in setup.fish that uses rsync command to move (copy and delete) all non-hidden files
from `termux-phone:~/storage/dcim/ScreenRecorder/*`
and `termux-phone:~/storage/shared/Recordings/*`
to `~/Downloads/`.
Test it.

<!-- claude --resume 93011f98-c793-4ada-a1a1-c4a9b10a82a6 -->

## Termux background SSH and battery, 12–14 Dec 2026

<!-- ChatGPT: https://chatgpt.com/c/6b1cd298-aeb4-83ec-a603-a1009ce9a1b4 -->

Does keeping Termux running consume much battery? Can you give me a comparable?

---

So what apps consume my battery in the last few hours?

---

I have connected my phone to graphene via USB and USB debugging is enabled. Make these changes for me and let me know where I need to do something.

---

I have unplugged the phone and locked it. I will test SSH from graphene after some time.

Even if I exit the Termux shell, will I be able to SSH into it?

Does this consume more battery? How much? Give it to me in intuitive terms, e.g. minutes of battery life, comparable app usage, etc. Let me know how I can reduce this on demand, that is, how can I turn off and turn back on the SSH-ability with ease, ideally, just one click somewhere, if I want to get on a flight and maximize battery life?

What changes, if any, are required in ~/code/scripts/setup/? Document those. Keep changes minimal - I mean, the documentation as well as the actual changes made should be minimal - so feel free to redo things if you feel they can be more lightweight in terms of resources, lines of code, lines of docs, etc.

What I'd like is to revise the history of ~/code/scripts/ so that the prompts used in this session, as well as the link (https://chatgpt.com/c/6b1cd298-aeb4-83ec-a603-a1009ce9a1b4) are included in the relevant ~/code/scripts/prompts/ files as documentation. Update accordingly.

## Improve serviceusage logs, 13 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

`serviceusage` reported `🟡 Fri 11 Dec 2026, 09:05:55 am SGT  usage  services  latest event 2.01 days ago`.
What does this mean? What should I do?
Could the log message explain both, concisely?

---

If this warning did not require an action, did we need this warning? If yes, rather than check usage-build give me the actual command to run. Else revise to warn when required.

<!-- codex resume 01a26d32-3b24-7500-bf7d-012d50a1163b -->

## Document Android, 12 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Update my setup/android.md in line with intent and format you can infer from setup/*. My aim is to make the apps and configurations reproducible in my next install while also maintaining an archive of what I've done in the past.

Feel free to use other context about me (see ~/code/skills/anand-laptops/ - and since you're running on graphene, no MCPs required to access stuff) to understand my preferences, when required.

--- <!-- steering -->

~/code/infra/ has a few directories with Android experiments that might be relevant.

<!-- codex resume 01a2689a-1870-7661-9a83-37579b3e39b3 -->

## Always on top, 04 Dec 2026

<!-- GNOME Always On Top Shortcut: https://chatgpt.com/c/6b128656-7fb8-83ec-b91a-6f561cf15a5a -->

Does GNOME have a global shortcut of some kind that can make a window stay always on top? If not, what're the canonical ways to do this?

---

On @LocalMCP2 modify ~/code/scripts/setup/media-keys.dconf to set Super+T (no shift) to bind to always-on-top

---

OK, do that for me via @Remote Desktop Commander

---

Wait a sec. A few clarifications. I want you to just modify ~/code/scripts/setup/media-keys.dconf on @Remote Desktop Commander - graphene. Set it up in a way so that when I run:

gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "[]"
dconf reset -f /org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/
dconf load /org/gnome/settings-daemon/plugins/media-keys/ < ~/code/scripts/setup/media-keys.dconf

... these will get loaded - but I'll do that myself.

## pullplutonium, 04 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

In `setup.fish`, alongside the `plutonium` abbr, add a `pullplutonium` abbr that pulls the current repo on Plutonium.
Make sure CWD is a git repo under ~/code/ with a github remote. Use `ssh plutonium` to pull the repo there, under ~/code/ (same as `C:\code\`).

---

Push the repo locally if required. But don't commit anything.

---

No no, what I meant is, the `pullplutonium` function should push from the cwd if required.

<!-- codex resume 01a24033-67bc-7662-b943-f89cf553854c -->

## Fix accept-invites on Plutonium, 02 Dec 2026

<!-- Diagnose GWS Authentication Failure: https://chatgpt.com/c/6b0fea92-9bf4-83ec-88f2-440896234010 (Wed 2 Dec 2026, 5:55 PM SGT) -->

On @Remote Desktop Commander Plutonium, see the tmux session named scripts. accept-invites has failed there. But I think gws is working fine. What went wrong?

---

How do I safely switch gws to a file based credentials backend just on Plutonium?

--- <!-- Wed 2 Dec 2026, 9:46 PM SGT -->

PS C:\Users\Anand\AppData\Local\gws-backup-20261202-205440> set -gx GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND file
Set-Variable: A parameter cannot be found that matches parameter name 'gx'.
PS C:\Users\Anand\AppData\Local\gws-backup-20261202-205440> tmux set-environment -g GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND file

That was an error I saw when running the commands. Right now accept-invites is not working and the error is weird. See the scripts tmux session on Plutonium

--- <!-- Wed 2 Dec 2026, 11:03 PM SGT -->

OK, that worked.

Let's do two things. What's the minimal change required on @LocalMCP2 ~/code/scripts/setup/windows.md to reflect the gws change to use file credentials and make sure the rest of it works? I want it as a documentation for future WIndows machines. Make sure every change is minimal and necessary.

Second, what's an elegant way to ensure that all my scripts in ~/code/scripts that might run into this uv problem will still work in cygwin fish in Plutonium seamlessly? My preference is some kind of elegant change on Plutonium without affecting the scripts in the first place. But you should ideate, think hard, push back if required, use relevant skills, and recommend what's best.

---

Also, check out the tmux session for the error

zoneinfo._common.ZoneInfoNotFoundError: 'No time zone found with key Asia/Singapore'

What's the fix for that?

---

On @LocalMCP2 do the following:

Create ~/code/scripts/uv-cygwin which has the script you mentioned.
Update ~/code/scripts/setup/windows.md on as you suggested. Also add a one-line instruction to create a symlink from /usr/local/bin/uv to the uv-cygwin script.
Update accept-invitesm freeslots.py, etc. with the tzdata fix.

Commit, push, pull on @Remote Desktop Commander and check if everything's working fine.

If not, revise, fix, and test. When it's working, make sure that you rewrite history to ensure that there's only one commit for this change - in case you had to make multiple commits.

## Super+0 to Mute Google Meet, 30 Nov 2026

<!-- Google Meet Toggle Setup: https://chatgpt.com/c/6b0d2916-a0d0-83ec-8d0c-e1bde7d7908d (Mon 30 Nov 2026, 3:44 PM SGT) -->

On @LocalMCP2 / @Remote Desktop Commander - graphene - I'd like Super+0 to find the Google Meet window that's open (~/code/scripts/edge or something might help) and mute or unmute it as a toggle. How would I do this with the least changes, least effort, and as "natively" as possible?

---

The trouble with the native GNOME microphone toggle, I think, is that Google Meet automatically mutes itself after a minute or so when it doesn't hear audio and I need to unmute it explicitly. Can you check that by opening a new Google Meet session? Or give me a command I can run on the CLI to mute at a Gnome level and I'll test it?

---

Let's go with the Edge approach. See how (in ~/code/scripts/) I have set up shortcut keys on @LocalMCP2 and implement this for me.

## Set up tailscale ssh and tmux on graphene, 29 Nov 2026

<!-- Configure Graphene SSH tmux: https://chatgpt.com/c/6b0bf51e-02ac-83ec-96e5-f4be2c5982d7 -->

On @Remote Desktop Commander plutonium I have ssh set up that works with tailscale. See ~/code/scripts/setup/windows.md and see how it works. I'd like a similar setup on graphene to be able to ssh into graphene, e.g. from my redmi phone. Let me know the minimal setup required for this that I can add to ~/code/scripts/setup/linux.md. Don't make the change - I'll run the commands to set it up.

---

That worked. How do I set it up so that fish is the default shell?

---

How do I change the shell just for ssh?

---

How can I configure haven so that it'll create/connect to the same tmux session by default, which runs fish?

---

I' thinking of copying the psmux settings from windows.md here. Ideally, as a single ~/code/scripts/tmux.conf that can be used for psmux as well. Is there something for Windows I should not carry over to Linux, or vice versa? Does tmux.conf support imports in that case?

## Improve actions, 27 Nov 2026

<!--
cd ~/code/scripts
copilot --model fusion
-->

Convert the `actions` abbreviation in setup.fish into a function that accepts a filter. For example, `actions Anand:` will show only actions with "Anand:" in them. Use relevant skills.

<!-- copilot --resume=cb36d77e-a412-4117-804f-cb6b8e7b2c3f -->

## Improve plutoniun setup, 25 Nov 2026

The Herdr app in installed on this Windows machine. Remove it, and all related data, settings, etc.

---

How many Claude Codes are installed on this system? I think there's one installed via winget, one installed via npm somehwere, many multiple npm installations. Locate all and identify their versions. Similarly for codex, agy, copilot (GitHub) and pi.

---

Implement your suggestion #1 - delete old mise folder, etc. Remove C:\Apps\nodejs. Re-install pi and copilot CLI with Node A's npm as you suggested. Delete the two leftover .codex-* folders. Give me the command to remove the winget Claude code and I'll do that. Update ~/code/scripts/setup/windows.md with the instructions to set up this configuration on a new laptop.

---

I ran step 1. Check if that worked. After that, I'll exit this process and run winget uninstall --id Anthropic.ClaudeCode --exact

---

PS C:\Windows\System32> winget uninstall --id Anthropic.ClaudeCode --exact
Found Claude Code [Anthropic.ClaudeCode]
Starting package uninstall...
An unexpected error occurred while executing the command:
remove: Access is denied.: "C:\Users\Anand\AppData\Local\Microsoft\WinGet\Packages\Anthropic.ClaudeCode_Microsoft.Winget.Source_8wekyb3d8bbwe\claude.exe"
Uninstall failed with exit code: 0x8a150003 : Executing command failed

But now you're a different Claude instance. See if you can uninstall the winget one.

---

On VS Code when I run `bash` from Cygwin's fish, I get this error: `Error: cannot operate on non-existent file "C:\\c\\Dropbox\\scripts\\.env"`.
How do I fix this? Ideally, I want to use C:\Dropbox\scripts\.env. And it should continue working on graphene - my Linux machine - as it currently is.

---

I'll fix the copilot and opencode abbreviations myself.
I added $env:APPDATA/sops/age/keys.txt and was able to decrypt the Dropbox/scripts/.env file.
But now bash reports this error:
could not read config file: open /home/Anand/Dropbox/scripts/.sops.yaml: The system cannot find the path specified.

<!-- claude --resume d5799600-2d53-4f21-99ed-0476c31e6421 -->

## Remove herdr, 25 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Herdr was installed via `curl -fsSL https://releases.herdr.dev/app/install.sh | sh` and run. Remove the app and all related settings, data, etc.

<!-- claude --resume 1dd0ac47-b8b3-432d-a271-9b436f915369 -->

## Plutonium skills, 25 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

You can `ssh plutonium` to the Plutonium server.
See ~/code/skills/INSTALLATION.md for how to set up agents.
Update `setup/windows.md` with the agent setup instructions for Windows on Plutonium.
Apply the instructions and verify for codex, agy, claude, and pi. (If you're actually using agents, choose the cheapest models - gpt-6-luna, claude-haiku-5.5, etc.)

---

FYI: I deleted the plugin (just to test), renamed it to "Anand Skills", and added it again.
https://chatgpt.com/plugins/Plugin_250a6b65220081918c8ddc5236fff181
This has an upload new version button. To use that, does the ZIP need to have a different version number? If so, `just new-version zip` should increment the version number (just the minor version) and create the zip.
Test it.

<!-- codex resume 01a2104b-74c9-73f1-92bd-16a6362aa03d -->

## Avif fix, 16 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

See `setup.fish` for the `avif` function. It currently fails with the following error on ~/Downloads/

```
❯ avif --width 1024 --quality 20 --speed 0 Pocket\ Professor’s\ Tenure\ Test.png
[yuv4mpegpipe @ 0x62c5eb0ae4c0] ERROR: yuv4mpeg can only handle yuv444p, yuv422p, yuv420p, yuv411p and gray8 pixel formats. And using 'strict -1' also yuv444p9, yuv422p9, yuv420p9, yuv444p10, yuv422p10, yuv420p10, yuv444p12, yuv422p12, yuv420p12, yuv444p14, yuv422p14, yuv420p14, yuv444p16, yuv422p16, yuv420p16, yuva444p, gray9, gray10, gray12 and gray16 pixel formats. Use -pix_fmt to select one.
[out#0/yuv4mpegpipe @ 0x62c5eb0b1b80] Could not write header (incorrect codec parameters ?): Invalid data found when processing input
[vf#0:0 @ 0x62c5eb0b4b00] Error sending frames to consumers: Invalid data found when processing input
[vf#0:0 @ 0x62c5eb0b4b00] Task finished with error code: -1094995529 (Invalid data found when processing input)
[vf#0:0 @ 0x62c5eb0b4b00] Terminating thread with return code -1094995529 (Invalid data found when processing input)
[out#0/yuv4mpegpipe @ 0x62c5eb0b1b80] Nothing was written into output file, because at least one of its streams received no packets.
frame=    0 fps=0.0 q=0.0 Lsize=       0KiB time=N/A bitrate=N/A speed=N/A elapsed=0:00:00.08
```

What's the cleanest, future-proof, elegant fix? Update `setup.fish` accordingly.

---

When I use `avifenc -q 20 --speed 0 --jobs (nproc) image.png` on `~/Downloads/image.png` it created `~/Downloads/image.avif` which is larger than what https://squoosh.app/editor created - see `~/Downloads/squoosh-image.avif`.
Squoosh is open on my browser (see devtools skill - CDP localhost:9222) if you want to compare settings.
How do I get `avif` to reproduce the same settings minimally?

--- <!-- steering -->

Feel free to check the source code for squoosh and see if you can optimize further in line with how squoosh does.

<!-- codex resume 01a1e375-c7a3-75d2-bfb7-cee993fcdf17 -->

## Videocompress fix, 12 Nov 2026

<!--
cd ~/code/infra/videocompress
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

I tried this in ~/Downloads/:

```
❯ videocompress 'WIDE SHOT FULL.MP4'
Started videocompress (PID 366193): /home/sanand/Downloads/wide-shot-full.webm
Stop encoding: kill -TERM 366193
Ctrl+C stops viewing progress, not encoding. Log: /home/sanand/.cache/videocompress/videocompress.0CPcO5Cm.log
[av1_nvenc @ 0x630814e3fac0] No capable devices found
[vost#0:0/av1_nvenc @ 0x630814e40dc0] [enc:av1_nvenc @ 0x630814db4bc0] Error while opening encoder - maybe incorrect parameters such as bit_rate, rate, width or height.
[vf#0:0 @ 0x630814e41b40] Error sending frames to consumers: Generic error in an external library
[vf#0:0 @ 0x630814e41b40] Task finished with error code: -542398533 (Generic error in an external library)
[vf#0:0 @ 0x630814e41b40] Terminating thread with return code -542398533 (Generic error in an external library)
[vost#0:0/av1_nvenc @ 0x630814e40dc0] [enc:av1_nvenc @ 0x630814db4bc0] Could not open encoder before EOF
[vost#0:0/av1_nvenc @ 0x630814e40dc0] Task finished with error code: -22 (Invalid argument)
[vost#0:0/av1_nvenc @ 0x630814e40dc0] Terminating thread with return code -22 (Invalid argument)
[out#0/webm @ 0x63081482e780] Nothing was written into output file, because at least one of its streams received no packets.
frame=    0 fps=0.0 q=0.0 Lsize=       0KiB time=N/A bitrate=N/A speed=N/A elapsed=0:00:00.78
FFmpeg failed
```

videocompress is defined in ~/code/scripts/setup.fish.

What's the problem? How do I fix it?

---

Is this change always good? I mean, for some of the other videos in ~/Downloads/ is this good from a quality and size perspective?

---

I use videocompress to compress videos to ultra-short file sizes, with quality something that deteriorates acceptably. My quality choice reflects that. Make sure your change aligns with that philosophy.

---

These WIDE SHOT videos are rare and I'm OK to treat that as exceptions.

<!-- codex resume 01a1cd24-583e-7ad2-aa5a-6cfe2ded7019 -->
