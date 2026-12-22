# flight

## Improve detection, 22 Dec 2026

<!--
cd ~/code/scripts
agy --model gemini-4-hydrogen --effort medium
-->

`flight` needs to improve detection of Hex dictation. For example, hex is running now (I started it via GNOME Apps) but is shown as "Hex dictation (quit) stopped".
Doesn't matter how Hex was started - allow `flight` to toggle it.

<!-- agy --conversation=a2c3a939-829e-4d32-abda-d301007bcd1b -->

## Check processes, 16 Dec 2026

Check what's eating up my battery. Include the ability to turn on/off the high battery consuming features that are safe to do so. Maybe Hex, /usr/libexec/tracker-miner-fs-* are a few. But should do something about gnome-shell, Xorg, ... and why is its CPU use high? Anything else that consumes battery, e.g. due to GPU or other non-CPU drains?

--- <!-- steering -->

I suggest implementing this in ./flight

--- <!-- steering -->

Let's add an option to just turn hex on or off - I don't need hex running on flights all the time.

--- <!-- steering -->

You can also turn hex back to using dGPU and turn it off for now while measuring.

--- <!-- steering -->

Improve the design of the TUI.
Include the battery usage (if possible) of the features list.
Else, at least include a prioritization (H/M/L) based on current / past measurements.

---

I've opened VS Code and Edge browser. What can `flight` enable/disable in these apps, similarly?
On Edge, I have the TabNotes extension on a tab - extension://dopejnliofiijpahnjgmmngjmaiehikf/sidepanel.html (source: ~/code/tabnotes/) - that lets me put any tab to sleep. How much of a difference does that make? (Be judicious - don't put all the tabs to sleep, the ChatGPT ones are a bit finicky.)
On VS Code, can we turn extensions on/off without needing a reload? What exactly is burning up my battery in VS Code?
Analyze and update `flight`.

--- <!-- steering -->

I'm happy to update ~/notes.code-workspace to filter out large folders I'm unlikely to use, or include only folders I'm likely to use.

--- <!-- steering -->

Perhaps because notes.code-workspace is in ~? Maybe not, just thought I'd flag that...

---

That command killed the Claude window when restarting code. I'm now running claude in a separate terminal. Continue.

--- <!-- steering -->

I'm happy to move notes.code-workspace to ~/code/scripts/notes.code-workspace if that helps.

--- <!-- steering -->

FYI: It's fine to restart VS Code as often as you like, since claude is running outside of it.

--- <!-- steering -->

Frankly, I need fast Markdown formatting for large Markdown files. Beyond that, I don't use dprint.
Happy to use `flight` to toggle GitHub Copilot or any other extensions that take up a lot of battery - especially if they don't need an extension host reload, or if an extension host reload is not a big deal, e.g. restarting it won't take up a surge of battery for too long.
I'd like to update docs (setup/linux.md, etc.) to reflect any changes we make, e.g. dprint.jsonc symlinks.

--- <!-- steering -->

After VS Code optimizations, take a look at Edge and see what can be done there. Features, extensions, tabs to sleep, ...

---

When I toggled the VS Code Copilot option, VS Code closed and didn't open after that. Also, I want to make sure that any terminal apps (claude, codex, etc.) aren't killed.

--- <!-- steering -->

Yes, I ran flight inside VS Code terminal and that's what I want to do.

--- <!-- steering -->

My preference is to just disable the extension and let me know to restart the host, or something like that.

--- <!-- steering -->

Of course, if it can be done without needing to restart the host, even better.

---

Let's drop the VS Code option in flight - I can close VS Code easily myself, if required. Anything else that can reduce VS Code battery consumption?

---

Trim the workspace as you suggested - e.g. I won't edit generated files, virtual environments, media directories, etc. Add a flight setting for the git autofetch period. I'll leave copilot off in general.

---

The only copy I want is the latest notes.code-workspace you've set up, and make sure it's at ~/code/scripts/

---

Delete the spare copies. Clean up unnecessary files, config, code, etc. Commit (including prompts.md, VS Code workspace, etc.).

--- <!-- steering -->

I meant: including flights.md.

<!-- claude --resume e2e920cd-3c49-4a35-af92-9290ca3b8a44 -->

## Investigate processes, 13 Dec 2026

<!--
cd ~/code/infra/battery
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Here's a kworker/... process and a tracker-... process. They, sometimes, take up a decent bit of CPU. What are these? Where do they come from? How can I control them, i.e. turn them off / on as required?

---

From our last investigation (see README.md), Edge, VS Code were taking up a fair bit of CPU. We were exploring ways of reducing battery usage.
I'd like to create a script (which I'll eventually move into ~/code/scripts/) that I can run that would reduce my battery usage by safely turning off what isn't required.
For example, sleeping edge tabs, disabling VS code extensions, sleeping VS Code tabs (if possible), pausing Dropbox, etc.
It would be great if this were a TUI that I can toggle services on/off when I run it, so I can decide which ones to turn on/off.
I'd also like the script to log battery usage (without consuming battery usage too much!) to recommend which processes / services / configurations to safely toggle.
The whole point is: before I get on a flight, or even during a flight when my battery is low or need to conserve power, I should be able to run this script and toggle things off.
Whenever I need to use one of these, I should be able to toggle it back on. And it should be easy to toggle them all back on once I am close to a power socket.
How would we go about doing that?

--- <!-- steering -->

Keep in mind there may be new, unseen processes I'd need to consider in the future. It would help to understand what they are and their impact.
witr helps and potentially other tools will help too. Better to re-use than re-invent.

---

I ran `flight`. A few observations / suggestions:

- Add a status icon on the left with 🟢 for enabled and 🔴 for disabled. Toggling will change the state
- Make the toggling more responsive, e.g. change the state to 🟡 and change the state in the background and refresh. That's because turning Dropbox back on took a long time.
  Also, `dropbox start` timed out after 12s - what happened there?
- I would like some indication of how much CPU usage each of the "power profile" things might save, so I can compare whether to focus on the MS Edge / Code PIDs or look these first.
- `i` for inspect PID doesn't seem useful. It expects me to remember the PID... let's drop this. Show the PIDs and I can inspect them in another tab.
- What I'd like to see in the display on top is: Watts consumed, % battery left (1 decimal, e.g. 93.4%, if possible), hours left (e.g. 4h 12m).
- It might be worth logging things - what I do as, what happened, and what we need to know to notice new things.
  Move the script to ~/code/scripts/ and see how the scripts there - especially recent ones - do logging. Keep this similar.
  Keep in mind that I want this script to be very CPU efficient, too!
- Review what's taking up my battery usage - and might take up battery usage in the future - and improve as required.

<!-- codex resume 01a26e26-5e03-70a1-b051-a359ac65e9ee -->
