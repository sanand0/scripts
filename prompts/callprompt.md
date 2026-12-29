# callprompt

## Fix mis-spellings, 27 Dec 2026

<!--
cd ~/code/scripts/prompts
claude --model opus --effort medium
-->

Update `callprompt` to use ~/Dropbox/notes/spellings.md similar to how `call` uses it - making sure it generates the right spellings.
Reuse code where possible - unless it's not worth it.

---

Avoid mentioning private information (company / person name) in the code (e.g. tests).
Clean up unnecessary files, config, code, etc. Commit (including prompts/callprompt.md) and push.

<!-- claude --resume 620ad594-cf99-4090-9de7-a8959b33b952 -->

## Match Teams captions in meetcaptions folder, 21 Dec 2026

Search `~/Documents/data/anand-chrome-tools/meetcaptions/` for `teams*.md` alongside `gmeet*.md`, and treat files as incomplete stubs only when they contain `<!-- meet-recording:` without `Last observed`.

## Discover automatic Meet captions, 28 Nov 2026

Search the extension’s default `~/Documents/data/anand-chrome-tools/meetcaptions/` folder alongside the legacy Google Meet and Teams locations. Match recovered transcripts using their recorded timestamps even when the file is written later. Leave ambiguous repeated meetings for `--caption`. Verify discovery and matching with `callprompt --dry-run` without model calls or queue writes.

## Allow filename explicitly, 27 Nov 2026

<!--
cd ~/code/scripts
copilot --model fusion
-->

Modify `callprompt` so that `--caption $CAPTION` matches the filename first. That is, if --caption is a filename / path that exists, just read the file.
Else treat it as a search for the caption like it currently does.
Update tests first. Use relevant skills.

<!-- copilot --resume=b3fe139a-cee6-4efe-a573-08fbdaf6f2b8 -->

## Allow filename, 16 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

Modify `callprompt` so that `--caption $CAPTION` looks for $CAPTION in the filename OR in the first few lines, not just in the first few lines.

--- <!-- steering -->

Also, in transcribe.sh, just use the filename rather than the full path, e.g. `call 'xxx.opus'` instead of `call '/home/sanand/Documents/calls/xxx.opus'`.

<!-- codex resume 01a1e50f-82cd-7570-9d7f-f0f29e09afe0 -->

## Initial draft, 13 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

Create and test an agent-friendly CLI `callprompt` that will:

- Lists untranscribed calls in ~/Documents/calls (`call --list-changes` does this - try reusing what's possible)
- Finds the latest corresponding captions for these in `~/{Downloads,Documents}/{gmeet*.md,teams*.md}` - usually created by `~/code/tools/meetcaptions/`, so check the code
  - Think about a robust way to match. Call titles may not match exactly with the file name but might offer a hint. File creation / modification dates might be a reasonable way.
  - Let the user intuitively provide a match. For example `callprompt IITM` might find the latest call with IITM in the .opus filename (like how `call` does) as well as the meeting title. Or `callprompt --audio IITM --caption gkz-nrnj-vhr` might pick the latest matching filename like `call` and the latest caption file that matches that text in the first few lines.
- Creates a prompt from the captions, just like `meetcall` does, using Luna and the same prompt template, i.e. `## Meeting transcript context` prompt from `~/code/blog/pages/prompts/fragments.md`.
- Prepends a line to `~/Downloads/transcribe.sh` as `call $FILE --prompt "$PROMPT"` - just like the lines already there, but un-commented, so I can run and then comment it out.

If the file has already been transcribed or added to ~/Downloads/transcribe.sh, it should be skipped.

---

Just running `callprompt` or `callprompt --dry-run` should skip unmatched entries.
The /home/sanand/documents/calls/ prefix can be skipped when printing the output.

<!-- codex resume 01a1d411-014d-7671-b699-ae6731a550d7 -->
