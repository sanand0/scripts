# Prompts

## Build weekly collector, 19 Dec 2026

<!--
Claude Duet task: https://claude.ai/duet?pane=tasks&task=uce4b9f29ffdcb4f07cb7790bb812bb6e
Plan: ~/code/notes/weekly-prompts-distillation.md
-->

I run these prompts every week. See theme on graphene.

- ~/code/blog/pages/prompts/fragments.md: `## Fact check mistakes I made`
- ~/Dropbox/notes/questions-i-am-asked.md
- ~/code/blog/pages/prompts/fragments.md: `## Half-life fact check`
- ~/code/blog/pages/prompts/about-updates.md
- ~/Dropbox/notes/demos.md
- ~/Dropbox/notes/daily-deeds.md
- ~/Dropbox/notes/unreasonable-gestures.md
- ~/code/notes/preferences/review.md
- ~/code/blog/pages/prompts/memory.md
- ~/code/blog/pages/prompts/cio-newsletter.md

I used to run these on ChatGPT with GPT 6.2 Sol (High). My aim is to run these with lower token cost and intelligence, but without reducing reliability.

What can I do to reduce the AI work?

One thought I had is: make as much of the work as deterministic as possible. For example, ~/code/scripts/pending-actions.py simplifies ~/code/blog/pages/prompts/pending-actions.md. How best can we do this?

And it doesn't have to be just information gathering. It could be gathering signals of various kinds. The point is that we use a highest intelligence (smart, diligent model) to distill and train a lower intelligence ( code, ML models, maybe even Gemma on Ollama, or a few calls to GPT-6-Luna which is quite cheap) to solve the bulk of the problem and build on top of that where smarter judgement is required.

In the light of this, how would you suggest I structure my weekly execution of these prompts?

---

Proceed. See past weekly conversations in ~/Documents/chatgpt/ to understand what needs to be captured; how I've actually implemented / acted on it and what's been effective, e.g. using transcripts, emails, chats, coding agent sessions, etc. Use that to improve weekly.py collect. Iterate as required. It might help to have a sense of what constitutes good quality (a benchmark, of sorts, perhaps) that we can test this context against, before we implement the collection script - but of course, it's important to also iterate on the definition of good quality as we learn more.

---

If there are improvements in other processes, e.g. the metadata written to my transcripts that could be enhanced via other scripts in ~/code/scripts/ or metadata in ~/code/blog/ or other similar workflows I have, we can delegate some of the work to those, too, making it more effective not just for these weekly activities but other things I could use them for.
