# drivegit

## Initial version, 11 Dec 2026

<!-- Review Straive Sync: https://chatgpt.com/c/6b1b9739-f5b4-83ec-98d9-7acc373e43fe (Fri 11 Dec 2026, 2:25 PM SGT) -->

I would like to keep my "straive" folder on Google Drive:

https://drive.google.com/drive/u/1/folders/1g4B508ylc7dX5XW6Q4lyCl5OWLmbwu53

synced on graphene at ~/Documents/straive

Look at the current state of the sync.
See what redundant stuff can be deleted.
I have a straivesync in ~/code/scripts/setup.fish. See how that can be modified to ensure nothing that doesn't need archiving goes into Google Drive.

My aim is to keep ~/Documents/straive/ as my working directory (and can contain .venv or node_modules or working files, etc.) and the Google Drive as the shared version for the results - sort of like what we would git commit - in fact, I'm happy to re-use .gitignore and keep all of these as local git repos, except that something like a git push would sync each directory on Google Drive in the relevant sub-folder.

Use @Remote Desktop Commander - graphene and all relevant skills and all material about my workflows, preferences, etc. and suggest an approach for me.

--- <!-- Fri 11 Dec 2026, 5:04 PM SGT -->

OK, agreed, proceed with P0 items.

Also, I prefer a single drivegit CLI with git-like sub-commands that I can use with any Google Drive. I would treat all of ~/Documents/straive/ as a single monolith drivegit repo and run drivegit push or drivegit pull or drivegit status etc. from anywhere in that tree. Implement and test this.

Then update the anand-laptops/SKILL.md file - but with a much smaller line consistent with the above.

---

driveigit status reports:

❯ drivegit status
Reading remote inventory...
...

This isn't helpful. See how I've designed the logging for recent commands. I need something that tells me if things are 🟢 OK or 🔴 not, concise one-line (ideally aligned) text that explains what happened or what I need to do (e.g. the command I need to run.)

Think about it. Implement accordingly. If you can fix any conflicts, please do so.

---

Explain each of the 🔴 and 🟡 commands. What's causing that? What will running the recommended command do? How do I prevent recurrance?

---

Delete the broken shortcuts and the ignored files still on Drive for me.

I ran drivegit status --files cleanup.
I ran drivegit add . and a commit and a push (which is still running).

Revise the CLI as you suggested. I like the sync sub-command - make sure it's recommended when I run status. Also: how can we speed this up? It's very slow. I would especially like repeated usage within a short span of time to be fast. Some caching is OK as long as I can bust the cache. But even better would be if we can really speed up the actual process.
