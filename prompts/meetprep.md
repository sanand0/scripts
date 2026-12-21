# meetprep

## Lean meeting prep, 21 Dec 2026

<!--
https://claude.ai/duet?pane=tasks&task=u9a167b6c8b69d34cc5eb8f43e301e30b
People's names are replaced with PERSON, PERSON2, ... because this folder is public.
-->

Create a skill / prompt that will help me prepare for meetings with PERSON using as few tokens as possible with the highest quality - i.e. that PERSON leaves getting what he needs / wants and is very happy with the outcome of our discussion

Go through ~/Dropbox/notes/transcripts/ and ~/Documents/chatgpt/ for my transcripts and meeting prep with PERSON. Feel free to go through any other content required. There are many chats where I've asked ChatGPT to research what PERSON prefers - that could be useful input.

To the extent that we can deterministically delegate what's required, e.g. summaries of discussions with PERSON, past TODOs, what's happened recently, etc. and these can be extracted from scripts like ~/code/scripts/{weekly.py,context.py} etc. or from any new script(s) you'd like to create, that will be a great way of optimizing tokens.

FYI: I will be likely running the prompt on ChatGPT with GPT 6.2 Sol (Medium).

---

It looks like meetprep.py can be used to prepare for meetings with anyone - and that's powerful. Verify for some of the other common high-impact meetings I have (PERSON2, PERSON3, maybe others) so that meetprep.py works across these people.

~/code/scripts/ is public, so avoid anything private / sensitive in the code - e.g. mentions of names.

Similarly, I would like the person-specific meeting notes to be private. ~/code/notes/ can be used for that. It's accessible via LocalMCP2 and Remote Desktop Commander, so we can use that directory. The meeting-prep skill need not even refer to it.

See if you can prepare a ~/code/notes/meeting-prep/{person,person2,person3,...}.md

--- <!-- steering -->

Oh, it might be a good idea if the meeting-prep skill mentioned that we should look at ~/code/notes/meeting-prep/ to check for individual-specific meeting preps.

---

Running `meetprep.py` should explain how to use it - without mentioning a specific name. Also add a ~/code/scripts/prompts/meetprep.md with the prompts I gave you in this session, with a similar structure as the rest of prompts/*.md and with the URL https://claude.ai/duet?pane=tasks&task=u9a167b6c8b69d34cc5eb8f43e301e30b in the comments.
