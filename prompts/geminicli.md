# geminicli

## Prevent name collision and speed up sync-plutonium, 23 Dec 2026

<!--
cd ~/code/scripts/
claude --model opus --effort medium
-->

See the sync-plutonium logs. There's an error:

[24/24 not ok] ERROR NTFS-compatibility Unsafe Windows name or case collision: '/home/sanand/Documents/gemini/...

Resolve these sensibly and see if you can prevent their recurrance, e.g. with better naming in `geminicli backup`.

---

If a similar change is required in chatcli / claudecli, make the change.
Clean up unnecessary files, config, code, etc. Commit (including prompts/geminicli.md).

---

Did the task complete? Succeed / fail?

---

What are the most effective ways to dramatically speed up this sync in the future?

---

Stop the script safely and proceed with 1, 3, and 4. Test as required.

---

The system rebooted mid-way. Continue.

---

Clean up unnecessary files, config, code, etc. Commit (including prompts/geminicli.md) and push.

<!-- claude --resume 0c6ea8eb-50eb-4b5e-a0ff-f9a037f72786 -->

## Initial version, 21 Dec 2026

<!--
cd ~/code/scripts
agy --model gemini-4-hydrogen --effort high
-->

Create and test a `geminicli` that matches the functionality of `chatcli` and `claudecli`.
`geminicli backup` should use the raw logs from `~/Documents/data/anand-chrome-tools/gemini-raw` to export Markdown into `~/Documents/gemini/`.
Keep in mind that Gemini may have different kinds of widgets than Claude or ChatGPT.
Convert them intuitively into (screen-reader friendly) Markdown.

---

Incorporate into daily-activities and update services/README.md.
Clean up unnecessary files, config, code, etc. Commit (including prompts/geminicli.md) and push.

<!-- agy --conversation=fee939e9-278f-49cd-9ab0-69f5fb4c2baf -->
