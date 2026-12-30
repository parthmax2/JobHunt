# JobHunt

Two skills live in this folder. Read the matching file before starting:
- Job search, companies, outreach, follow-ups, replies, "what should I do today": `job-hunt/SKILL.md`
- Resumes and applications: `max-resume/SKILL.md` (this copy, not an installed one). Workspace: `data/<person>/`
- Fill a job form: run exactly `python job-hunt/scripts/form_fill.py open <person> <link>` and tell the person what it says is left. Never write your own browser code for this, and never answer the leftover questions for them.
- Applying on a site from Telegram is off unless a person's `profile.json` has `jobSearch.applyOnSite: true`. Turn it on only when that person asks. The program then submits a form once, after that person taps Submit under the exact answers. You never run `form_fill.py apply`, approve or submit yourself.

People are the folders in `data/`. If it's unclear who a request is for, ask. For guided setup, they run `python job-hunt/scripts/setup.py start` in their own terminal. To add an empty profile from chat: `python job-hunt/scripts/setup.py new <name> "<Full Name>"`.
Before the first task in a chat, run `python job-hunt/scripts/setup.py` and fix what is missing with `setup.py install`. Never replace a missing part with your own script or design.
Never open, print or edit `private/`. Never send, approve or submit anything for a person. `data/` and `resumes/` are private: don't publish or commit them.
Never control or read LinkedIn with any browser tool, script or extension. People do every LinkedIn action by hand.
