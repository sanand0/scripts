# flow

## Start workflows from the phone, 30 Dec 2026

<!-- Claude chat -->

I'd like to build a simple, really lightweight mobile application that does the following. I have a bunch of recordings that I save in my recordings folder or screen recorder folder. I would like these to be transcribed in line with my workflow in ~/code/scripts on Plutonium. In other words, these files would need to be transferred to Plutonium or Graphene, and I want to be able to switch, but Plutonium would be the default, and get transcribed through this workflow and be saved in the respective locations. ... The core theme of the application would be to allow me to very easily initiate workflows that capture data on mobile or are based on data that is available on mobile, and apply the processes which may be transformation, like transcribing or archiving in the right locations or summarizing, etc.

---

I would also like to be able to initiate flows that I currently initiate via Ctrl+Alt+J on rofi-picker. Maybe not all, but at least meetcall, accept-invites, and a few others.

I would also like to reuse what is currently in scripts/ rather than create new phoneflows/ unless required - or at least keep things minimal. Same command across systems is nice.

If I'm running it on graphene, it should not depend on plutonium. If I'm running it locally on plutonium, it should not run on graphene. Only if I'm running through a web interface, either via my phone or graphene or even plutonium, should it depend on the personal apps on plutonium.

I will need an interface to name it.

I would also like safe two-way sync for specific folders like ~/Documents/calls

Factor that in as well. Is this possible? Test what you need and let me know how you'd go about it.

---

Yes, proceed with that [flow and phonerecordings] first. Graphene isn't available right now, but take it as far as you can on plutonium and test it out.
