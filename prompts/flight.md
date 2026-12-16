# flight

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
