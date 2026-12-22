# tests

## Fix failing tests, 22 Dec 2026

<!--
cd ~/code/scripts/
claude --model opus --effort medium
-->

Run `just test`. See why tests are failing. Fix them thoughtfully.

---

OK

<!-- claude --resume 099f94b5-aa7b-4dc3-8806-afd64f846363 -->

## Finish app observability, 11 Dec 2026

<!--
cd ~/code/scripts/
claude --model opus --effort medium
-->

Continue and finish the observability work by codex session 01a25ed4-b760-74a2-9c6a-a53460bfab4c. The source is `~/Documents/claude/Log my tools better.md`, prompts 2, 4 and 5. Skip the private-research prompt. Keep README changes minimal, preserve unrelated edits, and commit locally without pushing.

- **Finish Music in `~/code/tools`.** The implementation is already applied in four uncommitted files under `music/`, on top of `bff949a`. Review that diff and check it against prompt 4. A real Chrome run with disposable WAV files already showed cold start, audible start, skip, natural end, forced decode error and device renaming. That run preceded the final fix for blank JSONL lines and redundant search work. Run the final `npm test` and repeat the cheap browser check with `node /tmp/music-events-work/browser-check.mjs` if the helper is still present and matches the working code. It uses fake directory handles, real browser audio, and recreates only `/tmp/music-events-disposable`. Verify that every line in the fresh event file parses as JSON and that real music files remain untouched. Commit the four Music files. The `phonemusic` merge and usage-index mapping are already committed.
- **Personal Apps is deployed.** Local commits `db1c851` and `413957b` add durable Chats edit and access journals, shared browser names across the launcher, Chats and Swipe, and names on new Swipe decisions. The final `just deploy`, including Windows staging and `just smoke`, passed. An isolated Edge profile verified the shared name and rename. A live health request appeared in the access journal. The final deployment log is `/tmp/swipe-observability-deploy.log`. Avoid redeploying unless a concrete defect requires it.
- **Phone sync is USB-only.** The udev rule and three-hour timer are installed. A real attach triggered the service before ADB was ready. Scripts commit `340b0ad` fixes that race, and both the delayed-ADB fixture and a real service run passed. If a post-fix physical reconnect is already visible in the journal, verify it. The infra README is committed as `455e096`.

The dated status is in `~/code/scripts/prompts/improvements.md`. Preserve the unrelated `rofi/rofi-commands.tsv` edit. Report what passed and any remaining live verification gap. Keep the work focused on finishing Music and checking the saved status.

---

Make sure the time taken to save (music-events.jsonl) is measured and logged. If it's a trivial change to make the save safely incremental, implement that in any case.

---

I played a couple of songs on the phone and re-connected the USB. Verify and let me know if you need me to perform any actions.

---

I purged the Cloudflare cache and refreshed the Music app. I played songs, skipping them. I also reconnected the USB. You may check now.

---

USB debugging is enabled on the phone and the Music app is playing. You may deploy, bust the Cloudflare cache (and/or change the caching rules - your call), refresh, investigate, test, and optimize if required. But at the end of it, I'd rather that the changes for event logging, starting with and including the current un-pushed commit, get committed via a single commit eventually - and you can feel free to force-push if you like. If you think there's nothing that needs change, that's perfectly fine too.

---

cf sould be logged in . Else you can ask me.

---

Rewrite the last two sections in prompts/improvements.md (for yesterday and today) to have each bullet begin with the tool (script file name, else repo path relative to ~/code/) that was changed, and what changes were made. Use sub-bullets where there are multiple changes.

---

Squash and make a single commit for changes to this repo so far, post 0acab73. Include prompts/* and rofi/* in the commit.

<!-- claude --resume 71a98939-b2c2-4e14-b2e8-411368d7a004 -->

## Improve observability, 10 Dec 2026

<!--
cd ~/code/scripts/
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->
<!-- https://claude.ai/chat/c45a6354-1f6c-47f2-ace5-77183438d8ca -->

Go through `~/Documents/claude/Log my tools better.md` for the prompts begining with the line
`### 1. `~/code/scripts`: record which device each browser visit came from (labels are expiring daily)`
and subsequent prompts meant for `~/code/scripts` and implement them to improve the observability of my tools.
The conversation has more context if you need.
If you think subagents are relevant for this, feel free.

--- <!-- steering -->

When done, create a datestamped section in `improvements.md` (datestamping the previous section as well) of what changed, the impact, and how to leverage this.

---

Please continue. FYI, servicestatus reported:

🟡 Tue 17 Nov 2026, 07:34:11 pm SGT  usage      01a25ed4-b760-74a2-9c6a-a53460bfab4c01a25ed4-b760-74a2-9c6a-a53460bfab4c      extension-titles  latest event 22.85 days ago
🟡 Tue 1 Dec 2026, 11:36:20 pm SGT   usage            copilot           latest event 8.68 days ago
🟡 -                                 phonesync-usage  -                 timer never ran
🟡 -                                 usage            music-events      no indexed events
🟡 -                                 usage            chats             no indexed events

---

Proceed with the other prompts - except that we don't need to update private-research. That's just research.

---

Pause everything - we've hit the 5h limit

---

Continue

---

These tasks are consuming too many tokens. Wrap up, and create a single prompt that I can run in a new session to continue from where we left off and complete the tasks and prepend it to prompts/tests.md. I will run in a single new session without sub-agents.

<!-- codex resume 01a25ed4-b760-74a2-9c6a-a53460bfab4c -->

## Run on plutonium, 26 Nov 2026

<!--
cd ~/code/scripts
claude --model opus --effort medium
-->

The tests in this repo run mostly fine on graphene (one test is skipped) but fails on plutonium.
See ~/code/scripts/setup/{windows,linux}.md for the setup. Feel free to use @Remote Desktop Commander to inspect the setup on graphene. You're running on plutonium.

What changes in the environment are required to get the tests to run?
This is a step towards my aim to have the plutonium environment match graphene - even though plutonium is Windows and graphene is Linux. I prefer native Windows stuff where possible, over Cygwin, over WSL, over Docker, etc.

Fix what you’re sure about and list the rest for me to review.

---

I don't care about testing Linux-only code on plutonium - like rofi, xclip, etc. So I guess the rest of it is skippable for now. No action required.

<!-- claude --model opus --effort medium --resume 465c91c9-b1bd-42ae-80da-bd97a0999b69 # plutonium -->

## Fix all tests, 11 Aug 2026

<!--
cd ~/code/scripts
codex --model gpt-5.6-sol --config model_reasoning_effort=medium
-->

I ran `uv run --with pytest --with ruamel.yaml --with mutagen --with playwright --with frontmatter --with fastmcp --with premailer pytest` and that reported a series of errors.

A few questions:

- Is this how I should be running the tests? Or is there a better way to run them?
- Which of these are failing test cases that are failing because the code is wrong? Can we fix it? How easy or difficult is it?
- Which of these are failing test cases where the test is wrong and the code is right? prompts/*.md and git history can help diagnose this.
- Which of these are failing test cases where the environment is failing, but the code and tests are both right? Is there a way to reduce brittleness?
- Which of these are failing test cases that can be optimized to avoid API calls that incur a cost? Is there a way to mock it?
- Any other categories to consider?

Just diagnose and catalog these as a first step. Document your findings in tests/diagnosis.md. Then, we can work on fixing them.

--- <!-- steering -->

Use sub-agents as required to conserve context window.

---

I'd rather not have a tests/requirements.lock - that'll require maintenance.
Instead, create a `justfile` with a `just test` command that runs all the tests. One line per test script is fine - each pinned to their version where required. If you think a separate `just test-...` for each script is a good idea, go ahead. Document this in README.md.

Fix these:

1. Stop unintended paid calls
2. Fix the environment for Playwright as required.
3. Fix the failures in the test cases when they are outdated or wrong.

Let me know if there are pending errors.

<!-- codex resume 019ff07d-e257-72c0-b704-c1b1f4ce6daa -->
