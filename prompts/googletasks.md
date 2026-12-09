# googletasks

## Agent-friendly CLI, 09 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

Convert the fish function, `googletasks`, in setup.fish into an agent-friendly CLI.

```bash
# Fetch all Google Tasks in a way that I can directly copy and paste into ~/Dropbox/notes/@todo.md
googletasks
# Delete all completed tasks
googletasks --delete
```

See ~/code/tools/googletasks/ for an early attemt, where the Copy to Markdown was trying to do this.
See if any elements of that approach help, given my actual usage of Google Tasks and @todo.md.
Leverage `gws` and by default, work with my `root.node@gmail.com` account but allow account switching.

---

By default, fetch only pending tasks, but include an option to fetch all tasks (including completed ones) or only the completed ones.

---

By default, fetch only for the first task list in the order in which I have lists ("Notes" in my case, but that may change).
Add intuitive options to select multiple task lists easily, e.g. `--list Notes,habits,trav` would match Notes, Habits, and Travel.

<!-- codex resume 01a2593a-3213-7a71-b841-e7de8c9b54e3 -->
