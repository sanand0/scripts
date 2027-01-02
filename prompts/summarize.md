# Summarize

## Capture notes to self, 02 Jan 2027

<!--
cd ~/code/scripts
claude --model opus --effort high
-->

In my conversations, especially face-of-face ones where I don't have the opportunity to take notes, I mention a few things like notes to myself. Like "What I'm taking away is" or "What I should do is" ... or that sort of thing.

I'd like summarize.py to capture these. 14 recent conversations are in ~/Downloads/conversations-with-verbal-notes.md. In these cases, I didn't have an opportunity to take notes (I was on a call or meeting face to face). So I likely would have said things that are more for myself to remember.

I'm not sure how best to capture it. For example:
A separate learnings metadata section? Or is that an overkill? Should it go in the `ideas:` section?
Are we already capturing it, and maybe all it needs is an explicit ⭐ star or some flag?

I'm also not sure how well these translate into TODOs.
Does ~/code/blog/pages/prompts/pending-actions.md capture my semi-explicit TODOs to myself? Does it need improvement?

Feel free to research, experiment. Fix what you’re sure about and list the rest for me to review.

---

Backfill fo all of Dec. See what it misses and fix.
Save all missing TODOs in a @todo.md compatible format at ~/Downloads/@todo-additions.md.
Show these in weekly.py, meetprep.py.
Refresh the `context.py` archive.

---

Proceed to backfill all of Nov as well. See what it misses and fix.
Save all missing TODOs in a @todo.md compatible format at ~/Downloads/@todo-additions.md.
Update any related scripts.
Clean up unnecessary files, config, code, etc. Commit (including prompts/summarize.md) and push.

--- <!-- steering -->

De-duplicate transcripts and ~/Documents/calls/ sensibly.

---

For each of the duplicates, I'd like you to take a call and make sure there's one copy.

Which one has the more complete or better quality recording / transcript?
Can we merge relevant material to create a better unified transcript?
How should we (re)name the file for consistency?

Think about these. Apply fixes at your discretion to get rid of the duplicates.

---

Clean up unnecessary files, config, code, etc. Commit (including prompts/summarize.md) and push.

---

Fix the edge version problem.

---

Fix any other problems in the tests.
Clean up unnecessary files, config, code, etc. Commit (including the prompts file I'm updating) and push.

<!-- claude --resume 9fc34e74-c7f1-428d-ad35-706f76d9fe0c -->

## CLIProxyAPI support, 23 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

cli-proxy-api runs as a service at http://localhost:8317/ providing an OpenAI/Gemini/Claude/Codex/Grok compatible API using coding agent logins.
CLI_PROXY_API_KEY is available in .env for you to test.
I believe we can use this to modify summarize.py to optionally use this base URL for the Gemini as well as OpenAI APIs.
Is the best way to add a new provider? Or an option to provide a base URL? Or something else?
Given that different models are available on cli-proxy-api, and their cost is (practically) free, how do we handle models?
Given the actual use of summarize.py (see logs, fish history, etc. and also `~/code/blog/justfile` and other ways of infering usage), what scripts / aliases / defaults (provider, model, base URL, etc.) would you recommend changing?
Test it out. See what works well and feels natural.
Implement the changes in summarize.py and any other changes within this repo that you're SURE about. List the rest for me to review.

---

Test again with Gemini 3.8 Flash.

---

Try gemini-4-hydrogen on Copilot. Does that work for the audio?

<!-- codex resume 01a207a7-c5b0-76e2-9f83-dc2a154dbe75 -->

## Migrate to SIWC, 22 Nov 2026

<!--
cd ~/code/scripts
codex --model gpt-6.2-sol --config model_reasoning_effort=high
-->

Update summarize.py to add `chatgpt` as a login, which implements Sign in with ChatGPT: https://developers.openai.com/siwc/token-sharing-open-source.
Test it. Pause when you need me to sign in and let me know how to - and I'll do it.
Make sure remote non-UI flows are possible, e.g. If I ssh into this machine or want a CLI agent to log in, it should pass a URL allowing me to log in from a different device and paste the code back or approval automatically happens - that sort of thing.
Save tokens, etc. thoughtfully in a guessable canonical location that also aligns with this repo's conventions.
Modify `daily-activities` and `~/code/blog/justfile` to use `--provider chatgpt` and don't specify the model, so the latest default (currently GPT 6 Luna) is used.
Update tests. Test manually to make sure common flows work.

<!-- codex resume 01a203c2-92ce-7132-ba7c-1a48a2aa5316 -->

## Improve speaker identification, 02 Sep 2026

<!-- Skip names like All, Unsure, Attendee, etc. in people: https://chatgpt.com/c/6a97cdc6-1dc8-83ec-89e9-a523cafe7258 -->

## Improve blog summarization, 21 Aug 2026

<!-- https://chatgpt.com/c/6a87fc22-51d0-83ee-8381-200ce9144a72 -->

On @LocalMCP in ~/code/blog/ I'd like to upgrade `just update` which uses gemini-2.5-flash to summarize posts to use gpt-5.6-luna instead, and upgrade the prompt to produce better results, i.e. rewrite the prompt so that it produces better results with gpt-5.6-luna and ideally these should be even better than the results we got so far.

In order to do this, only modify the `~/code/blog/justfile` and `~/code/scripts/summarize.py` and required related files (e.g. tests, maybe docs).
Only modify the portions related to the `blog` sub-command, not the `transcript` sub-command.
If `~/code/blog/.env` needs an OPENAI_API_KEY copy the key from `~/code/scripts/.env`.

Pick a few reasonably diverse blog posts. Test with variations of the prompt until you are happy that the results are as good as it gets.
Use relevant skills. Plan thoughtfully. Execute efficiently (i.e. don't take up too much cost, cache what you need, etc.)

---

Look, I'd like YOU to be the judge, not some judge model you run code to evaluate with. Meaning, take a bunch of posts, whatever you've taken could be fine, have different prompts come up with the results, and YOU evaluate them along the criteria that you think are important. Maybe you're already doing that (did you?), but if not, do so now.

Also, keep in mind that the descriptions and tags serve two purposes: one, for people to read the description and instantly understand whether they should read the content, what they will get from it, etc.; and second, for machines, that could be from a search engine optimization perspective or from an LLM agent perspective, to understand what that content contains in a way that will be good both for search as well as for understanding whether to read the rest of the post. Tags similarly serve two purposes: for humans to be able to click on one of those and see related topics. So obviously we want it to be both evocative, that is they will understand what the topic is about, and at the same time, for machines to be able to get a reasonably well-clustered list of topics against which they can tag posts. Keeping these in mind, what should the criteria be? And what would be good blog posts to evaluate these against? No need to pick more than five, but if you need to pick different ones, that's perfectly fine, and if you can rerun the analysis and optimize against that, it would be great.

---

Give me a summary of the different prompts that you tried, specifically highlighting the changes across each of those, and tell me how they performed and what you decided to change and why. It will be interesting and useful for me to also understand whether these changes had any side effects, like regressions, that you had to correct in a different way. Also tell me the cost of each experiment using the OpenAI API pricing and the time taken (~/.local/share/sanand-scripts/mcpserver/ might help with this). My aim is to get an intuitive understanding of the implications and non-obvious mechanics of prompt changes. So use relevant skills and share what might be useful, even if I haven't asked for it here.

What would the cost of re-running with a `--force` be, approximately, if I ran it for 2026? 2025? 2024? All of 2020? Until 2010? All my posts? With a budget of about $5, what can I run?

---

OK, correct the Luna pricing. Change the default workers to something reasonable. Give me the command I should run to refresh all 2026 posts.

Also give me actual prompts used and responses for each stage. I don't need all - just one or two representative ones. Use THIS to tell me how the prompts evolved and the most useful mechanics. The actual inputs and outputs explain a lot more than concepts.

---

For wikipedia-citation-impact, we originally had "I analyzed Wikipedia citation data to identify the most critical domains. While the Internet Archive is cited most often, niche sites like Statistics Poland or sports-reference.com are the sole references for tens of thousands of unique pages." looks pretty good to me.

Currently, it reads: "An interactive analysis of Wikipedia citations models the impact of deleting an entire source domain, distinguishing total citation volume from pages that rely solely on one site and identifying the domains whose disappearance would undermine the most content."

Here's my problem with that:

- First person is SO MUCH more friendly - and in line with the spiring of my blog.
- Simple language, short sentences, active voice - these are helpful. Phrases like "distinguishing total citation volume" is too dense!
- Mentioning Statisics Poland is specific, and specifics are good! In fact, even in this conversation, when you didn't give me examples, I had to ask for them, and once you gave me spceifics, I was able to make much more sense of it. Maybe the example isn't exhaustive, but indicative is evocative - I mean, I get to form a clear mental picture from that.

So, a few questions:

1. Assuming we go with a version that addresses my problems above, and that's what I want humans to read, is it worth having a different version for humans vs for agents? Or would the same work for both? Feel free to expiment if you need to and try it out. Ask me questions as you need with full comparable outputs.
2. If we decide to go for separate versions (and answer this part only if it's clear that we should have two different versions)
   - Should search engines see the human version or the agent version? I mean, do we need separate metadata tags for agents vs Google snippets?
   - Given the structure of the blog, what's the CLEANEST, MINIMAL CHANGE way to organize and build these tags?

---

Run this on 3 more blog posts and show me the current vs new version. I'll give you feedback.
Pick posts that will help you get maximum information - e.g. on COMMON patterns where I might DISAGREE with the output.

---

things-i-learned-29-mar-2026.md: I prefer the current one too - it feels less dense. Fewer examples is good.

using-browser-history-as-memory.md: Completely agree with you.

misconceptions-spread-by-textbooks.md - I prefer "I found a page that collects common scientific misconceptions in textbooks: the ocean is blue because water itself is blue, the sky because air is blue, etc." I'd rather we said "I found a page". And again, fewer examples is good.

Now think about what that means, how we need to revise the prompts, run as many rounds as it takes for you to be convinced (with these and/or any other posts), come back to me with what you have, and present the current vs new ones. Let me know what I can help clarify for you.

---

1. things-i-learned-29-mar-2026.md - I like the new one. Agree with your choice - choose distinctive/personal x surprising more than important
2. using-browser-history-as-memory.md - I like the new one too. Concrete is good.
3. misconceptions-spread-by-textbooks.md - OK with the new. If we give too many examples tailored to the posts we're evaluating, that'd be overfitting, maybe? But your call...
4. wikipedia-citation-impact.md - I like the new one.
5. using-codex-as-my-os.md - I like the new one.

agent-experience-is-the-new-user-experience.md - I like the new one. "I think..." is a nice touch. A single example, shorter comma separated items - these are nice.

yahoo-buzz-game.md - I like the new one, and I'm OK with two examples.

what-can-ai-not-do.md - I like neither particularly since both are a bit tough to read - the new one has too many numbers and complex facts but the first uses bigger words and complex concepts. So yeah, I agree with your distinction.

So let's do this. Try out the variations you'd like to try out further, any other holdouts, etc. take it as far as you think it can go, and put it into summarize.py and the tests and anywhere else.

## Fix what-i-missed, 22 Jul 2026

<!--
cd /home/sanand/code/scripts
dev.sh -p ~/Dropbox/notes/transcripts,~/code/blog -- claude --dangerously-skip-permissions --model fable
-->

I noticed that `summarize.py transcript` puts in empty `what-i-missed` sections in the YAML metadata.
I'm not sure that in the last few conversations, it really should have been empty.
Find out why this happened and fix it.
Review conversations from 20 Jul 2026 and update the `what-i-missed` section in the YAML metadata.

<!-- claude --resume acc0df4c-b7db-46bf-828c-4d12d5c1c958 --dangerously-skip-permissions -->
<!-- I undid this change and used my old prompt from ~/code/blog/content/prompts/analyze-call-recording.md -->

## Add what-i-missed, update actions, 20 Jul 2026

<!-- https://chatgpt.com/c/6a5de3a1-e084-83e8-8665-87886a6bef8e -->

## Add ideas to transcripts, 26 Jun 2026

<!--
cd /home/sanand/code/scripts
dev.sh -p ~/Dropbox/notes/transcripts,~/code/blog -- claude --dangerously-skip-permissions --model opus
-->

When running `summarize.py transcripts`, add an `ideas:` section to the YAML metadata. This should be a list of idas extracted from the transcript content AND any ideas or experiments that I could try that emerge from the transcript. Go through past transcripts (at least 10) to see where I have manually marked `#IDEA` in the transcripts, understand their nature and how they help me, and how they might emerge from the context of the transcript. Based on this, craft the prompt to extract ideas from the transcript content.

Test on 5 transcripts that have `#IDEA` items AND transcript content, generating the `ideas` list. Review the output. See how well it aligns with my intent, how best to improve the prompt, and revise and iterate once. Then share the same 5 updated transcripts for my review.

--- <!-- steering -->

You can use the GEMINI_API_KEY in ~/code/scripts/.env

---

Update the models to include gemini-3.5-flash, gemini-3.1-flash-lite, gemini-3.1-pro-preview and update their prices. Use gemini-3.5-flash as the default model.

Update all `2026-06-*.md` transcripts to include an `ideas:` section.

<!-- claude --resume d6893bf0-1684-43f5-bb4c-cf7892163a09 --dangerously-skip-permissions -->

## Don't summarize SKILL.md, 20 Jun 2026

<!--
cd /home/sanand/code/scripts
dev.sh -p ~/Dropbox/notes/transcripts,~/code/blog
claude --dangerously-skip-permissions
-->

Update `summarize.py blog` to skip SKILL.md files.

<!-- claude --resume 69a829ec-e6de-48e8-bb17-1967c387d9f9 --dangerously-skip-permissions -->

## Summaries are lists, 10 Jun 2026

<!--
cd /home/sanand/code/scripts
dev.sh -p ~/Dropbox/notes/transcripts,~/code/blog
claude --dangerously-skip-permissions
-->

/model fable

---

I changed `summarize.py` line 291-292 to make the `summary` field a list rather than a string.
Verify that the change is right. Make any related changes required.
Go through the existing summaries (transcript AND blog) and update them to be lists of who-said-what summaries, breaking it up by sentence.
Since this is a one-off change, write a temporary script, test it on a few samples, inspect, fix what's required, run on a larger sample, fix what's required, ... and update them all.
Use sub-agents as required.

---

Correction - this should not apply to blog description. Only transcript summary.

<!-- claude --resume 6c46d604-88f9-4a6e-a705-c7bf7136225c -->

## Quieter, 25 May 2026

<!--
cd /home/sanand/code/scripts
dev.sh -v /home/sanand/Dropbox/notes/transcripts:/home/sanand/Dropbox/notes/transcripts \
  -v /home/sanand/code/blog:/home/sanand/code/blog
claude --dangerously-skip-permissions
-->

Modify `summarize.py` to be quieter. Unless requested, don't print what was skipped. run and test.

## More tweaks, 20 May 2026

<!--
cd /home/sanand/code/scripts
dev.sh -v /home/sanand/Dropbox/notes/transcripts:/home/sanand/Dropbox/notes/transcripts \
  -v /home/sanand/code/blog:/home/sanand/code/blog
claude --dangerously-skip-permissions
-->

Modify `summarize.py` minimally so that:

1. It processes the latest files (whether blog posts or transcripts) first. For example, instead of going in this order:

SKIP 2026-05-17 ...
SKIP 2026-05-18 ...
UPDATED 2026-05-19 ...
UPDATED 2026-05-20 ...

... it should go in the reverse order. By latest, I mean based on file name in the case of transcripts and directory name in the case of blogs.

2. It does not summarize transcripts that have an empty `## Transcript` section or anything under, say, 200 characters.

Run and test.

<!-- claude --resume 1e7df57c-d2bf-480b-984e-3a397685b21b -->

## Refactor, 01 May 2026

<!--
cd /home/sanand/code/scripts
dev.sh -v /home/sanand/Dropbox/notes/transcripts:/home/sanand/Dropbox/notes/transcripts \
  -v /home/sanand/code/blog:/home/sanand/code/blog
claude --dangerously-skip-permissions
-->

Convert `summarize_transcripts.py` into `summarize.py` that can summarize not just transcripts at `/home/sanand/Dropbox/notes/transcripts/` but also blog posts and pages under `/home/sanand/code/blog/{posts,pages}/`.

Transcripts and blogs require different schema.

- Transcripts
  - summary: str - 1-2 sentences naming key speakers and what they argued or decided.
  - keywords: list[str] - 5-15 topics, names, tools, and concepts for keyword search.
  - people: list[str] - First names of clearly identified speakers only. Empty list if none.
  - actions: list[str] - Action items as "Owner: Details" e.g. "Alok: Test GCS buckets". Empty list if none.
- Blogs
  - description: str - 20-40 word main point or most useful takeaway. Prefer concrete ideas over framing. Include distinctive methods, domains, tools, or concepts when central.
  - keywords: list[str] - 4-8 lower-case topics (names, tools, concepts) for keyword search. No generic tags, redundant synonyms.

They require different prompts. For blog, the prompt may just need to be: "Generate a description and keywords for this blog post's metadata." followed by the content.

Currently, for transcripts, the content to pass is `Transcript:` followed by the extracted `## Transcript` section. Let's simplify this and pass the entire content of the transcript file - including YAML metadata. Do the same for blog posts, too.

Restructure the code so that the prompts and the schema and other content-set related config / code sits together and more such content-sets can be easily added in the future. For example, extracting speakers is relevant only for transcripts, not for blogs.

Document (in the code) how to add a new content set.

Assume the base path to be `.` and allow overriding it via absolute globs. For example `2026-04-*.md` processes `./2026-*.md` and `/notes/2026-04-*.md` processes `/notes/2026-04-*.md`.

Remove redundant code that won't be needed after restructuring - e.g. transcript extraction, perhaps repair code that was needed earlier. Simplify the code elegantly.

Run for a batch of ~5 blog posts 5 transcripts. Pick good examples as diverse test cases to check edge cases. For blog posts, see if the output matches the intent. For transcripts, see if the revisions are structurally identical and the content is broadly similar to existing content (if any) and matches the intent. Iterate as required.

Let me know which ones were processed, and await my feedback.

---

Revise the prompts to that the `description:` reflects these preferences:

1. This is fine: Fast, Thinking, and Pro are best treated as task-specific Gemini modes rather than generic quality tiers, because each one fits a different kind of job.
2. Instead of: Migrating from Python and Tornado to Node.js simplifies corporate recruitment while maintaining asynchronous performance. Benefits include superior execution speed compared to Rhino, shared client-server codebases, and a robust event-based model similar to Nginx.
   I prefer: I migrated from Python and Tornado to Node.js. This simplifies recruitment (only one language) and maintains asynchronous performance. It's also faster than Rhino, lets you share client-server code, and has a robust Nginx-like event model.
3. This is fine: Extend Python Markdown using the markdown-customblocks library to create complex nested HTML structures like Bootstrap columns or custom audio tags. This method allows for flexible content layouts without writing raw HTML code.
4. Instead of: Visualizes IMDb data using a grid mapping user ratings against vote counts. This heatmap approach identifies popular high-rated movies, tracks personal viewing progress, and filters by genre to discover recommendation outliers beyond the standard Top 250 list.
   I prefer: I visualized IMDb data as a grid of user ratings against vote counts. This lets me find popular high-rated movies by genre, track my viewing progress beyond the standard Top 250 list, and find outliers.
5. Instead of: Using the coding agent Claude Code, the author identified ten notable individuals whose names begin and end with 'AI' by searching over 24,000 Wikipedia entries, demonstrating creative pattern analysis through automated LLM-assisted scripting and data extraction.
   I prefer: Using Claude Code, I found 10 famous people whose names begin and end with 'AI' across 24,000 Wikipedia entries. Automated LLM-assisted scripting can perform creative pattern analysis.

For blogs, new tags should be added AFTER existing YAML tags. But for transcripts, it should be BEFORE. Make that configurable, too.

Run for the same batch and iterate until you get close enough to the intended result. Run for 5 more diverse examples as test cases and check if they match the intent. Then list which ones were processed and await my feedback.

---

Document this in README.md as a one-line bullet.
Add sub-bullets explaining how to run it for new transcripts and blog posts. Basically, I will just run the two code snippets you give me blindly - maybe daily, weekly, or monthly or anywhere in-between. The same snippet should work seamlessly.
Since re-running on content that already has the meta tags is harmless, it's OK to prefer simplicity over exactness. For example, you could give me a script that'll run all transcripts with a glob of 2026-04* and I can modify that easily; or a `ug -l '^date: 2026-04'` piped via xargs for blogs. Or any other simple, easy-to-edit mechanism.

---

/compact

---

In `/home/sanand/code/blog` there are a few metadata formatting issues. For example:

- `pages/notes/gemini-immune-system.md` and other pages replaces `build: { list: never, render: always }` with `build: {list: never, render: always}`
- `pages/prompts/fake-data.md` and other pages have no indentation under `sources:`
- `posts/1999/punctuation-is-critical.md` and other pages have no indentation under `categories:`

Update `summarize.py` using as guidance to preserve the formatting.
Also, review `/home/sanand/code/blog` to make sure that all changed files have the correct formatting - and no file is changed purely because of formatting.

---

/effort medium

---

Why do I get this error on just these two posts?

❯ summarize.py blog posts/2000/more-gale-trouble.md posts/2000/train-delays.md
ERROR train-delays.md: RetryError[<Future at 0x721b167e6b10 state=finished raised ValueError>]
ERROR more-gale-trouble.md: RetryError[<Future at 0x721b169afec0 state=finished raised ValueError>]

Fix only if it REALLY needs fixing and it won't increase summarize.py lines of code by more than 3 lines.

---

Give me the description and keywords to paste.

<!-- claude --resume 1d3b01c8-87e8-4a39-b9d6-e7a347204717 --dangerously-skip-permissions -->
