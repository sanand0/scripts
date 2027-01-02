# Scripts

Overall repository-level prompts.

## Clean-up, 02 Jan 2026

<!--
cd ~/code/scripts
agy --model gemini-4-neon --effort medium
-->

I save script-specific prompts in this repo under prompts/ but is there a repo-level, or generic, prompts Markdown file that I could use?

Also, what do the backup/sync-2026-12-14 and queue/agentqueue branches do and do I really need them?

---

! git branch -D backup/sync-2026-12-14

<!-- agy --conversation=ce9f7414-a215-4490-956d-3d2fa839dc31 -->

## Review, 10 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=high
-->

Read this entire project and find everything that’s broken, inconsistent, inefficient, or no longer needed. Fix what you’re sure about and list the rest for me to review.

---

Move improvements.md to prompts/improvements.md. Commit all files. Then:

- archive the following, mentioning the reason in README.md
  - backupmeet.py - I use ChatGPT when required, even to automate bulk downloads
  - emailai - I use ChatGPT because it has more context
  - codexlist - I use agentlog.py
  - githubscore.py - I use ChatGPT because it evaluates on broader (evolving) criteria
  - gwslog.py - I use ChatGPT weekly (if required) to summarize, not just list
  - q - I don't query ChatGPT / Claude / ... from the CLI
- Delete download.xml, sent.csv, archive/asu
- See if you can replace copy-to-markdown.sh with rofi-clip.sh in media-keys.dconf. If so, delete copy-to-markdown.sh and update README.md.

Then update prompts/improvements.md moving the completed items into `## Fixed` and updating other items as required.
