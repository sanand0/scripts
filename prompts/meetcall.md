# meetcall

## Improve matching, 16 Dec 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

When I run `meetscan --scan --days 30 --dry-run` I get the result currently in ~/Downloads/meetscan.md.
I've annotated each with some notes:

- #OK - I need you to process `meetcall` on these meetings
- #SAME - I already have annotated these meetings, just named them differently
- #ERROR - Created a full-fleged transcript out of an empty recording - or at least, one that I could not hear anything it!
- #SKIP - I need a mechanism to skip certain kinds of meetings

Implement the `#OK` ones and analyze the rest and recommend.

---

Proceed with the live run - I approve the transfers for the seven #OK meetings.
Proceed storing the Drive recording IDs in the note metadata and adding the one-time mapping.
Proceed to run the `call --patch` where required.
Skip handling the `#ERROR` where the audio is silent - that's a rare edge case.
Skip the option to skip certain meetings for now - that's rare and I can just ignore them.

<!-- codex resume 01a27d55-0414-7ca1-a304-135009c7615c -->

## Use anand-chrome-tools, 29 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

In `meetcall`, apart from `~/Downloads/` also search in `~/Documents/data/anand-chrome-tools/meetcaptions` for the captions.

<!-- codex resume 01a2275f-e13c-78d0-a53c-06165b56eb40 -->

## Keep videos, 27 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

Add a `meetcall --keep` option that will keep the downloaded video, transcript, chat, etc. in `~/Downloads/`, named appropriately.
The final `.opus` still needs to end up in `~/Documents/calls/` and the transcript at `~/Dropbox/notes/transcripts/` as before. It's just the downloads from Google Drive that will be kept in `~/Downloads/` instead of being deleted.
Hence, it might be better to use `~/Downloads/` as the location to download the files in the first place - at least when `--keep` is specified, but whether or not to download to `~/Downloads/` or elsewhere without `--keep` is up to you.

## Improve re-runnability, 26 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

See the `meetcall` run at `/.cache/sanand-scripts/transcribe_calls/runs/20261126T084614.966621Z-8eaa755c/`.
Such errors are frequent.
How do we (a) prevent such errors in the future, and (b) if a command needs to be re-run, provide the command easily and explicitly so I can just copy-paste it?
Maybe `call` and/or `meetcall` should be modified. Revise and test.

---

Apply this to the '2026-11-26 Innovation Team Meeting' transcript and see if it does work.

---

"Section 3 came back with timestamps that run backward..." - how do we prevent / reduce such things?

---

Fix what you’re sure about and list the rest for me to review.

---

Implement the mid-section clock resets as you suggested - i.e. with one automatic retry.
Implement narrow cleanup roles to remove recognizable draft text.
Do not switch models yet.

<!-- codex resume 01a21715-5cd6-7931-ba0e-fe5987f9d1b1 -->

## Use captions where available, 23 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

Some Google Meet recordings have embedded captions. If `--transcript` is not specified, I think we can use these captions.
Update `meetcall` to do this appropriately. Search my calendar for such recordings, test it out, and implement in the best possible way.

<!-- codex resume 01a216ed-e99f-7be2-ae75-4214ae5bf657 -->

## Transcript access, 18 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=medium
-->

I get this warning, "Skipping inaccessible transcript document."

```
❯ meetcall 'Innovation Team Meeting'
Searching s.anand@straive.com…
2026-11-18 13:30 UTC+08:00 | Innovation Team Meeting [s.anand@straive.com]
  Sources: 1 recording, 2 notes documents
  Action: Create transcript
  Audio: /home/sanand/Documents/calls/2026-11-18 Innovation Team Meeting.opus
  Note: /home/sanand/Dropbox/notes/transcripts/2026-11-18 Innovation Team Meeting.md
WARNING skipping inaccessible transcript document.
Downloading recording 1/1…
```

But the document is available at https://docs.google.com/document/d/1N0cusr_OKZfBxeeZeH8Zaeqd7muuiUHJpzr2232_47g/edit?tab=t.5ufxw8f15sbu
Is it not accessible? How do we fix this?

<!-- codex resume 01a1ed7e-6d63-76c1-8250-889aff4fb56f -->

## Captions, 16 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

Update `meetcall` to allow a `--transcript $FILE` option. Instead of downloading the meeting's transcripts, it instead passes $FILE as the transcript file (along with `## Meeting transcript context` from `~/code/blog/pages/prompts/fragments.md`) to GPT-6 Luna.

<!-- codex resume 01a1e507-6d63-79b3-872a-384a62bc8b03 -->

## Revisions, 12 Nov 2026

This meeting does not have a video recording or transcript, so `--scan` shouldn't even list it: `2026-11-07 20:00 UTC+05:30 | TDS - Workshop`. Or does it have one?

---

Why does `thought` appear at the start of the transcript? If it's generated by Gemini, OK, but if `call` or `meetcall` is adding it, we should remove it.

---

Yes, fix it please.

---

Maybe we should remove any line before the first speaker line? What do you think?

---

Yes, add an extensible filler list.

---

Clean the notes. Improve the prompt to reduce preambles.

---

Actually, transcribe-call-recording.md is a better place for the prompt change.

<!-- claude --resume ca550f12-3e3d-4aa9-a3bc-9a5a18bde696 -->

## Initial draft, 12 Nov 2026

<!--
cd ~/code/scripts/
codex --model gpt-6.1-sol --config model_reasoning_effort=medium
-->

There are a few meetings that I have set up as recurring on my calendar. One of them is a daily innovation team meeting (s.anand@straive.com calendar). Another is a weekly TDS Wednesday meetings (anand@study.iitm.ac.in calendar). There are one off meetings as well.

Many of these meetings have a recording as well as a transcript. Some may be missing a transcript - e.g. the TDS weekly meetings. Some may be missing recordings but have a transcript.

Create a `meetcall` script such that when I run `meetcall TDS` it will search (via `gws`) for the most recent meeting on my calendars that match the phrase I entered (use the same matching approach that `call` uses).

If it has a recording

- download it, convert to opus using the same approach as the `opus` function in setup.fish, and save it in ~/Documents/calls/ using the file convention in that folder
- if it has a transcript, use the `## Meeting transcript context` prompt from `~/code/blog/pages/prompts/fragments.md` and pass it to GPT 6 Luna (high thinking) to create a prompt
- pass it to `call` to transcribe it

If it has only a transcript, get the Markdown version of the summary and transcript and create a file in ~/Dropbox/notes/transcripts/ following the name and content convention as closely as possible.

- Include minimal relevant YAML metadata
- Skip all the cruft these transcripts often have
- Do preserve the most useful part of the call summary

If it doesn't have a recording OR transcript, report an error.

If the file already exists, follow/reuse the approach `call` uses

- if the transcript section is empty, update it
- if the transcript section is not empty, skip it

Test this on a few different kinds of meetings, check if they're consistent with what we have in ~/Dropbox/notes/transcripts/ and ~/Documents/calls/
Add and run tests as required - maybe before coding.

--- <!-- steering -->

Think about how to make it easy to specify a recurring meeting on a specific date or before or after. Maybe --before and --after flags that accepts a flexible date format? Or is there a better way?
Do include a --dry-run.

--- <!-- steering -->

I prefer --date over --on

--- <!-- steering -->

Include chat messages (where available) in the transcript - and the prompt sent to Luna for summarization.

--- <!-- steering -->

Sometimes chat may not be downloadable. Allow specifying a file with the chat messages in the CLI.

---

Stop searching on the first match and process it. No need to search all my accounts.

See ~/Dropbox/notes/transcripts/2026-11-12 Innovation Team Meeting.md and notice how line 20 includes the first line of transcript mid-line - fix this and such errors.

`meetcall TDS` reported `error[api]: File not found: 1x9uFZwiqIx_-0lMKPGFV4iK938mh-d1W.` - fix this and such errors.

Run meetcall on a few videos I don't have transcripts for in the last few weeks to test. Fix any errors you find.

Update test cases with realistic scenarios we need to unit-test for.

--- <!-- steering -->

Compare `~/Dropbox/notes/transcripts/2026-10-29 AI Builders Network (Biweekly).md` with `~/Dropbox/notes/transcripts/2026-10-29 AI Builders Network.md`. Not the exact transcript, but strucurally. What can be improved?

--- <!-- steering -->

Don't worry about fixing the duplicate title detection enhancement. That's not too important.

---

Add and test an option to scan all my calendars for meetings that have a recording but no local transcript (by default, for the last 7 days, but this should be configurable) and processes them.

---

Rather than printing the JSON `{"meeting": "...", "start": "...", ...}`, print a human-readable summary.
`--scan` should print all pending meetings first, and then process one by one.

---

Create the transcript file scaffold without the transcript first (but with heading, prompt metadata, etc). That will allow me to run `call $FILE` and transcribe independently if the first attempt fails.

<!-- codex resume 01a1cf99-7300-7e73-9caf-b937bc81e011 -->
