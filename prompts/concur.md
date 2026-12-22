# concur

## Initial draft

<!--
cd ~/code/scripts/
claude --model opus --effort high
-->

Create and test an agent-friendly `concur` CLI that fills out Concur expenses, similar to other scripts in this repo, like `darwinbox`.

I submit expenses on Concur (https://us2.concursolutions.com/nui/expense) - currently logged in on Edge on CDP localhost:9222 - use devtools skill, prefer background browsing.
See ~/Documents/straive/Receipts/prompts.md and read the Codex / ChatGPT session transcripts at ~/.codex and ~/Documents/chatgpt/ to understand how I've filled them out in the past and the scenarios to handle.
Assume Concur is logged in - else raise an 🔴 error for me to log in.
Prefer using APIs over the browser - use the browser minimally, e.g. to fetch credentials.

The script output needs to be human-friendly, allowing me to see what expenses are submitted, pending, what their status is, etc. For example, the output of these should clearly show the status and what's pending - ideally the command to run to progress each.

```bash
concur ls   # list expenses, receipts, and status
concur submit 'December'  # Submits the claim matching the phrase "December"
```

Keep it robust: sites might change their DOM. Perhaps the accessibility tree, or an API or some other reliable mechanism is preferable.

Run and test. Feel free to submit expenses and even create dummy claims, items, etc. But ensure you clean up dummy items.

---

`concur ls` lists "🟡 Receipts from the last 90 days that are on no claim. To claim one: concur add CLAIM FILE". Do that and add those files to the December claims.

Also check and ensure that claims from these GMail IDs (via gws) are claimed - if they have not been claimed already. Extend `concur` as required to make this process as easy as possible for humans and agents.

FMfcgzQjhTCBzsTcNnhZLPqLMjQPFgSH
FMfcgzQjhSzrxMRnWbczrcvSCFBKkVrW
FMfcgzQjgqSRnzRbHXWKsmXfVGpmJBrN
FMfcgzQhWnztbzBwcwwmXckwvHJdHzdK

---

Avoid PII in committed code. Clean up unnecessary files, config, code, etc. Commit (including prompts/concur.md). Don't push.

---

Update ~/Documents/straive/Receipts/AGENTS.md to guide agents concisely on how to full receipts, covering
how fetch, rename, and save receipts;
how to use mail-archive, concur, and other helper scripts;
etc.

See ~/Documents/straive/Receipts/prompts.md and read the Codex / ChatGPT session transcripts at ~/.codex and ~/Documents/chatgpt/ to understand how I've filled them out in the past and the scenarios to handle.

Focus on what an agent is unlikely to know (my scenarios, context, setup, etc.) rather than explaining how to do what's obvious or easily inferrable.

<!-- claude --resume 3e33242e-0b48-4138-a9d8-af72e9af6210 --
