# claudecli

## Ensure titles in backup, 05 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6-luna --config model_reasoning_effort=high
-->

I want `claudecli backup --verbose` updates `~/Documents/claude/` with .md files based on the title of the conversations, not the IDs, unless the title is not available.
The data is captured by `~/code/anand-chrome-tools`. Doesn't it capture the title?
I see that for the last week, there are no titles in the filenames.
If it DOES capture the titles, modify to ensure that the chat filenames include the titles.
If it does NOT capture the titles, let me know.

---

Set the file's last modified time to the chat's updated date. Re-run and verify.

<!-- codex resume 01a2446a-eb0a-7590-9eeb-afd98b6e7dfe -->

## Sort latest first, 24 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

Update `claudecli` so that `claudecli backup` sorts by latest date first, and runs far more efficiently than the current implementation.

--- <!-- interrupted -->

Update `claudecli` so that `claudecli backup` sorts by earliest date first, and runs far more efficiently than the current implementation.

<!-- codex resume 01a20d08-22b5-78a1-9f3c-8f2a47a02e79 -->

## Initial version, 23 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

Similar to `chatcli`, create a `claudecli` command line tool - for Claude instead of ChatGPT.
`~/code/anand-chrome-tools` saves the passive network traffic for that too, and I'm primarily interested in the `backup`.
Make sure that works well across scenarios.

<!-- codex resume 01a20847-1033-7c23-bba3-3b4fcc234006 -->
