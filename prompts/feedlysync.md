# feedlysync

## Initial draft, 14 Dec 2026

<!-- feedlysync script: https://chatgpt.com/c/6b1f77dc-dda0-83ec-893a-c7dcdc50a158 -->

I'd rather not use the browser or CDP for this. Is there an API, e.g. with an API key, that we can use? Else, could we retrieve the cookie from the Edge browser profile (like a few other scripts do) and use that with pure back-end interactions even if the browser's CDP is not active? Finally, could the log be more in line with how I use logs recently? It should be informative, telling me what it's doing / done, with minimal, concise but clear, stats that will be useful, and flag any errors with 🔴 (explaining what command to run or what action to take to fix) and 🟢 for success, and report in text rather than JSON unless requested.

--- <!-- Mon 14 Dec 2026, 1:00 PM SGT -->

Does Feedly have an API I can use to sync my feeds, what I've read and when, what's pending, etc.? My Feedly page is open on my browser on @LocalMCP2 via CDP on localhost:9222 - feel free to investigate and test things out.

---

@LocalMCP2 and @Remote Desktop Commander - graphene - should both be up now, so you can give it a shot.

I'd rather not increase the number of services too high. This feels like something I could include in daily-activities.sh rather than a completely new setup. I'd like to save the data in ~/Documents/data/feedly/ (but if JSONL or other human-readable files might work, that's more preferable to SQLite) - and incorporate it in my ~/Documents/activities and ~/code/scripts/context.py as well.

Implement a ~/code/scripts/feedlysync that's consistent with the rest of my recent scripts - especially the logging approaches - and test it out. Let me know what you need.

--- <!-- Mon 14 Dec 2026, 2:59 PM SGT -->

Can we cache the credentials for as long as possible, to avoid opening the browser? Maybe open it only if absolutely required?

Any other optimizations or improvements - based on how I typically prompt to improve / correct / revise scripts?

You are the owner and long-term maintainer of this codebase. Its design is up to you.
In this script and test cases, find everything that’s broken, inconsistent, inefficient, or no longer needed.
Fix what you’re sure about.

---

Commit the changes you made - not other changes in the repo. Don't push.
