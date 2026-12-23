# git-sync

## Flexible sync, 23 Dec 2026

<!--
cd ~/code/scripts/
claude --model opus --effort medium
-->

Modify git-sync to be more accommodative of discrepancies and do its best to sync with Plutonium.
For example, if there are uncommitted files on either side, but the sync won't disrupt those files, go ahead and sync the commits, branches, etc.
If a merge can be safely done via a rebase, do so and make sure they're in sync.
Warn if there are uncommitted files, like you currently do, but it shouldn't be treated as an error.
If this is already happening, fine, just let me know.

<!-- claude --resume b1157cc3-e5fc-4f89-bd7d-afb7addedba0 -->

## Cross-machine Git reconciliation, 14 Dec 2026

<!-- Git divergence report: https://chatgpt.com/c/6b1fa7a3-3304-83ec-a660-dec75d49861a (Mon 14 Dec 2026, 4:24 PM SGT) -->

Check the recent scripts in ~/code/ I committed / pushed to on [$remote-desktop-commander](app://asdk_app_6a057d268ebc81919918d37eec718425) in graphene and Plutonium and make sure their histories align, linearly and I don't lose information, and both versions are in sync with each other and GitHub. Ask me if unsure.

---

Proceed with the tds-network-games push and sync.
Leave the agentqueue branch untouched.

Is there an efficient way to write a command that I can run on graphene to discover repos that have a gap, and a safe way of doing this kind of sync-ing repeatedly? My aim is that ~/code/scripts/sync-plutonium.sh as well as the pullplutonium function in ~/code/scripts/setup.fish apply this mechanism rather than giving up when there are deterministically reconcileable differences. Agents operate on both my computers and, generally, changes made to the default branch on either machine is probably equally valid.

---

Improve the reporting.

- Log as you scan, so I can see the results live.
- Don't give me the remotes. Tell me WHAT to do, i.e. if there's a command I can run, or specific thing to check, etc. Use the least, simple & intuitive words to explain what's happened and what I need to do - ideally just a copy-paste command if possible.
- Align columns if possible, e.g. the repo begins at a different column because GAP is 3 chars and REPO is 4. In fact, rather than repo= just show the repo name and what needs to be done.
- Include a prompts/git-sync.md that has the prompts in this chat and a link to https://chatgpt.com/c/6b1fa7a3-3304-83ec-a660-dec75d49861a - similar to other prompts that have a chatgpt.com link in prompts/

Don't commit yet. I'll test first.

---

Many of them report something like this:

🔴 pinterest                               Check repository access: gh auth status

It would help to know if I should check the status on plutonium or graphene or both.

Some logs are redundant, like "Checked X/Y shared repos" since that's pretty fast and scanning is what takes time. Also, if the "Scanning Plutonium: X repos" could rewrite the same line safely when running on a terminal that's good.

Update prompts/git-sync.md with this prompt.

---

The initial "Scanning Graphene and Plutonium..." message is now redundant.
There's a lot of space after the repos - do we need that much? Maybe we can be reasonable and align by shifting to the next line, indented, if the space is not enough?

Also, can you see if you can fix any of the pending changes and if they're trivial? For example, if it's moving shields, lock files, etc. that don't really matter too much, I'm happy for you to take a call on how to fix it and go ahead. If an obvious remote needs to be added or fixed, go ahead and add it. But for larger changes like private-research, research, etc. let it be and I'll take a call.

There are only 151 shared repos though graphene has 328 and plutonium has 266. Why is that? Any others that are worth copying? Can you analyze, explain what needs to be synced or copied, so I can take a call?

Finally, add this prompt to git-sync.md.

---

Copy the repos you're sure of AND have a remote.

Implement `git sync --missing`. After `git sync` runs, crisply edit the footer (that reports X in sync, Y to sync, Z need attention, etc.) adding `sync --missing` at the right place. This should list all repos at either end, explain which is on which system, why it's not sync-ed nor sync-able, and what to do about it (as best as you can figure out and as helpful to me as possible.)

---

GitHub and Plutonium are intended to be backups and I'd like to make sure anything useful (not throwaway repos, not ultra-private things that should not even go to GitHub, not ultra-massive repos I don't want to commit) are persisted in both. From that perspective, what are the obvious actions to make in bulk across the `--missing` repos? Can you execute the ones you're sure of?
