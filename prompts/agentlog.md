# Prompts

## Extend to agy, 20 Dec 2026

<!--
cd ~/code/scripts
agy --model gemini-4-neon --effort medium
-->

`agentlog.py agy` should work with Gemini Antigravity sessions, similar to the codex, claude, copilot subcommands. Enable this, handling all scenarios from the docs as well as logs.
Write sensible tests and update as you learn.

---

Speed up agentlog.py claude.
Ensure that steering prompts are captured. For example, ~/code/scripts/prompts/flight.md lists my actual prompts, and steering prompts like "Of course, if it can be done without needing to restart the host, even better." are missing in `agently.py claude prompts e2e920cd-3c49-4a35-af92-9290ca3b8a44`.
Similarly, check for steering prompts for codex and copilot and agy sessions and ensure they're captured as well.
Use `--- <!-- steering -->` instead of `---` as the separator for steering prompts.

<!-- agy --conversation=3681dc96-7250-4757-a53d-9ba785a56eec -->

## Update copilotlog, 27 Nov 2026

<!--
cd ~/code/scripts/
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Review recent `agentlog.py copilot` sessions. I haven't used copilot much recently, but will be starting.
Are there any changes required, e.g. for compatibility with codex / claude or for newer features in copilot?

Also, for the `md` sub-command:

- Change the `--open-details` flag to `--details=open|closed|none` and `--details=none` is the new default.
- In the help, show valid options for --kind (research them as required)

<!-- codex resume 01a21bf1-5c55-75e0-859d-0ef979df54fb -->

## Update claudelog, 24 Nov 2026

<!--
cd ~/code/scripts/
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

`agentlog.py claude ls` doesn't list Claude sessions after 2026-09-01 though I've had several. Fix this and any related issues.

<!-- codex resume 01a20cec-68a6-72d3-b764-a1e328fdbc5d -->

## Prompts sub-command, 03 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-terra --config model_reasoning_effort=medium
-->

Minimally modify `agentlog.py` to add a `prompts` sub-command that extracts just the prompts as Markdown. It's just like the `md` sub-command, but returns the prompts in this format:

<OUTPUT-FORMAT>
First user prompt

---

Second user prompt

---

...

<!-- codex resume $ID -->
</OUTPUT-FORMAT>

If a user prompt contain `---` or Markdown headings, wrap that user prompt block inside a Markdown code block.
For `agentlog.py codex md` the last line contains the codex resume command. For Claude, use `<!-- claude --resume $ID -->` and similarly for GitHub Copilot, etc.
Replace $ID with the actual session ID.

<!-- codex resume 01a1a1f7-fc47-74d1-b275-f08f97b31bb5 -->

## Find missing Codex sessions, 24 Sep 2026

<!-- Assess pstack insights: https://chatgpt.com/c/6adc1f35-504c-83ec-a88b-b1bd264fb8e2?src=history_search (2026-10-25T12:33:54+08:00) -->

Read the TDS WhatsApp group. What are the most hilarious messages or exchanges? Many are images... So you may not be able to read them. Skip if so. Use [LocalMCP2](/plugins/plugin_asdk_app_6ab0b6c561508191882e58b23665db3e)

---

What would it take to modify ~/code/scripts/backupwhatsapp.py to export the images? What's the best way of storing them? Try it on the TDS chats and see if it can be made a simple, elegant and robust change.

---

Make downloading images a default with an option to turn it off. Run and test. Update tests as required. Make the docs changes MINIMAL, like a few words.

## Find missing Codex sessions, 08 Sep 2026

<!--
cd ~/code/scripts/
dev.sh -- codex --yolo --model gpt-5.6-luna --config model_reasoning_effort=medium
-->

`agentlog.py codex ls` doesn't list session 01a05c7a-3806-7b22-be3e-74de0971b68e but `agentlog.py codex md ...` processes it fine.
What's the minimal fix? Update tests as required.

<!-- codex resume 01a08099-54ef-7012-a0eb-cdd89ddf1301 --yolo -->

## Improve Claude log, 07 Sep 2026

<!-- https://chatgpt.com/c/6a9e51ee-a824-83ec-9bbe-651e1cff1fb4 -->

On @LocalMCP `~/code/talks/2026-09-06-how-to-build-ai-products/football-analysis-claude-session.md` has the output of `~/code/scripts/agentlog.py claude md 4fd11be8-2846-47be-b5a7-0de29fac6972` -- you can see the Claude sessions in \~/.claude/

One thing that's confusing is that sub-agents are also marked `## user`. That apart, there may be some other useful / important information in the session logs that's missing in the Markdown export.

Take a look. Review multiple session logs to get a sense of what to do. Then, based on the top changes you identify, update agentlog.py (and tests) appropriately. Minimize the code you add. Keep it future proof. Use relevant skills.

## Refactor

<!--

cd ~/code/scripts/
dev.sh
codex --yolo --model gpt-5.4 --config model_reasoning_effort=medium

-->

Currently, ./claudelog helps list an read Claude logs.

Create a ./copilotlog that does the same for GitHub Copilot logs from ~/.copilot/

The information and format of claudelog is fine - but adding colors to `copilotlog ls` (in case the output is not piped) would help make the output more readable.

We already have a ./copilotlog.jq and ./copilotlist that don't quite do the job. Read but feel free to ignore what's irrelevant.

The Copilot logs are stored for a month in a SQLite DB but older history is available in the logs. Prefer the DB and use the logs only for the rest of the history.

Do not edit anything in ~/.copilot/ - only read from it.

Run and test.

---

Similarly, synthesize codexlist and codexlog.jq into a single codexlog that lists sessions and converts to Markdown.

There will be overlap in code between codexlog, copilotlog, and claudelog.
Rewrite to maximize reuse.
Rewrite to standardize interface and features across all three tools.
Move all common code into a shared Python script in this directory. Ensure that it gets imported wherever the script is run from.

Run and test.

<!-- codex resume 019d4779-5f10-75b2-bf71-38e9d72454b1 -->

## Optimize

<!-- copilot --yolo --model gpt-5.4 --effort medium -->

codexlog ls is VERY slow. How can we have it send responses as it reads instead of processing everything?
The same principle applies for `copilotlog ls` and `claudelog ls`, too.
Benchmark and optimize whatever takes more than a second to start responding.
Run and test.

---

Wow - almost the entire code is in sessionlog.py. So let's do this.
Rename `sessionlog.py to` `agentlog.py`.
Make sure `agentlog.py claude ls` etc. work from the CLI.
Modify tests accordingly.
Then I will delete codexlog, claudelog and copilotlog and just use agentlog.py instead.

--- <!-- 06 Apr 2026 -->

Add a `--kind user,system` filter to `agentlog.py`. Any combination of "kind" is possible: user, assistant, system, any future value.
`--kind user --kind system` should do the same.

---

Allow `agentlog.py md` to accept multiple session IDs and combine them into a single Markdown output.

Also allow `agentlog.py ls --search REGEX` to only list sessions that match the regex anywhere in their content.

Keep changes minimal and run and test.

---

This is too slow: `agentlog.py codex ls --search auth`. Make sure its faster AND that it streams results.

Modify --search so that `/auth./i` does a case-insensitive regex search for "auth." but `--search /auth./` does a case-sensitive regex search for "auth" and "--search auth." does a fast substring search for "auth." (case-insensitive).

---

`--search` should output (instead of the current user content) only lines with matching content (indented as they are currently). If the lines are too long, truncate with ellipses to fit in 80 characters (customizable with `--width`). Make sure this is fast, too.

--- <!-- 15 Apr 2026 -->

Copilot logs do not include tool calls and other such details. Find and incorporate these as collapsed `<details>`. Run and test.

<!-- copilot --resume=5fa5faac-c23e-4ba4-8e0f-f7e312080ca2 -->

## Skill use, 11 Apr 2026

<!--
cd ~/code/scripts/
dev.sh
copilot --resume=5fa5faac-c23e-4ba4-8e0f-f7e312080ca2 --yolo --model gpt-5.4 --effort medium
-->

Create a script `skilluse` that detects which SKILL.md files were read in which session by which agent. The output should include:

- agent name (claude, codex, copilot)
- session date (e.g. 13 Mar 2026)
- folder name of the SKILL.md file read, relative to ~/code/scripts/agents/ (the ~ could map to /home/sanand or /home/vscode or anything else) or absolute path if the file is outside that directory
- session ID

Keep in mind that we want to check if the SKILL.md file was read, not just mentioned. Explore the different patterns of how a SKILL.md file can be read and make sure to cover all of them - and avoid false positives where the file is mentioned but not read.

Follow agent-friendly CLI skill design.
Make sure it's efficient.
Run and test.

---

Make sure that if the user `sanand` runs the script, it will still count the SKILL.md files under `/home/vscode/` and vice versa. The key is if it's reading something under code/scripts/agents/ - we want to capture that regardless of the user.

Does skilluse have much in common with agentlog.py? If a lot of code is shared, should we make skilluse a subcommand of agentlog.py? Or is it better to keep it separate and import shared code? Or something else? Recommend options with enough information (e.g. rough net reduction in LoC, complexity, etc. across options) for me to make a decision.

<!-- Recommendation: keep skilluse separate for now. The overlap with agentlog.py is real but small -->

---

Stream the output of skilluse instead of waiting for it to complete.
Scan the most recent files first.
My aim is that it should start showing results within a second even if there are thousands of sessions and SKILL.md files.
Allow a CLI option to filter for specific skills. For example, `skilluse --skill "agent-*"` should only output sessions with `agent-*/SKILL.md` files read. Support glob patterns.

---

Add a --agent filter to skilluse, so that `skilluse --agent claude` only shows sessions from the claude agent. Support multiple --agent options.
Use claude, then copilot, then codex as the default order for scanning: codex is the slowest.

I am sure Claude reads more skills than the very few that are shown in the output. Review that VERY carefully and capture them all.

---

Modify the third column so that it prints the folder name just before SKILL.md. Don't bother checking the full path, home directory, etc. - simplify the logic. For example, if the path is `**/x/SKILL.md`, just print `x` in the third column.
Convert skilluse.py into an executable script like agentlog.py. Delete skilluse.
