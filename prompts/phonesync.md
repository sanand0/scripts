# Phone sync

## Wireless sync, 12–14 Dec 2026

<!-- ChatGPT: https://chatgpt.com/c/6b1cd298-aeb4-83ec-a603-a1009ce9a1b4 -->

How much of what `~/code/scripts/phonesync` and `~/code/scripts/phonemusic sync` can be done wirelessly via termux? If I run a command on graphene, can it sync everything? If not, would it work if we built a lightweight native app running on my phone and had it ssh into graphene and update the content? Without wireless debugging, what's the lightest way of being able to sync any time?

---

OK, implement and test the P0 features and test. Once that works, and you've seen what's possible, guide me on next steps.

---

The fingerprint matches. Complete the live wireless sync. Implement the P1 recommendations. Guide me on the next steps - beyond what you have in P2 / P3.

---

Can you find the position of books I have read in ReadEra? How about Foliate on graphene? Can you sync the position of The Negotiator, the book I am reading?

Can you check the listening positions and stats on AntennaPod? Can you edits feeds?

Can you review my settings and tell me what is suboptimal?

Let me know what's possible now and what's possible after installing stuff.

See also [phonemusic](phonemusic.md), [context](context.md), [services](services.md), and [setup](setup.md).

## Add apps

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Update phonesync to back up:

- App usage history (dumpsys usagestats, or the UsageStatsManager events via the helper)
- AntennaPod data: I think it has an automated database export. See if you can get the subscriptions, history, etc. in a human-readable format.
- ReadEra data: highlights, progress, usage, ...

--- <!-- steering -->

My preference is to implement what's possible without having to read the screen, etc. Is that possible?

<!-- codex resume 01a20c59-99f8-7521-8b22-0710c9db644d -->

## Initial version, created in infra/phone-sync, 25 Oct 2026

<!--
cd ~/code/infra/phone-sync
codex --model gpt-6.1-sol --config model_reasoning_effort=high
-->

My phone is connected via adb. I'd like to incrementally sync all useful information (list of all messages, call logs, etc.) in full detail to my laptop - saving results in ~/Documents/data/

- What can be fetched? (If you need permissions, feel free to ask.)
- How best to store it, keeping in mind that:
  - I want efficient incremental updates
  - will certainly add more data, apps and features to back up over time
  - might change phones at some point, and
  - probably won't change accounts or back-up other phones?

Test this out. Create a portable script similar to what's in ~/code/scripts/ to sync. Test the script. I will move it later to ~/code/scripts/

My aim is that I'll run this one agent-friendly CLI, e.g. `phonesync`, on a daily or weekly basis to sync all useful data.

---

Could we explore an alternate file format that's easy for me to browse through as well as for the script to update? I don't want to duplicate, but I want it atomic.

--- <!-- steering -->

For images, image files are fine. Basically, I want to be able to double click them on any file explorer and see the results. Or grep them where relevant.

---

OK, proceed to update phonesync and test - including incremental updates.

--- <!-- steering -->

Let's make it flatter. ~/Documents/phone-DEVICE-ID/...

--- <!-- steering -->

Sorry, ~/Documents/data/phone-DEVICE-ID/

<!--  codex resume 01a170c7-7c09-75b3-bc8f-c326b17c8dad -->
