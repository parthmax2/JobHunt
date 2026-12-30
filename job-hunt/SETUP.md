# Setup

You need Windows, Python 3.12 or newer, and Chrome. Open your own terminal in the folder with `AGENTS.md` and run:

```
python job-hunt/scripts/setup.py start
```

Use your first name. Press Enter to leave Telegram, Gmail or starting at login for later. Run the same command again to finish. Setup shows the dashboard link and the sentence to give Claude or Codex with your resume. In the commands below, replace `asha` with your name.

To update, run `python job-hunt/scripts/setup.py update`. In a zip copy, look in `share/before-update-…` for earlier files. Copy them back to the same places to undo a replacement.

Passwords are typed hidden in your own terminal and saved in `private/config.json`. Never paste them into a chat. The sections below explain each step.

## 1. Telegram
`setup.py person asha telegram`. Paste the token from **@BotFather** (`/newbot`), then open the link it shows and press Start. That connects the chat; there is no number to copy.

## 2. Email (Gmail)
`setup.py person asha email`. Turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords while signed in to the same Gmail address. The script checks it with Gmail before saving. It gives access to the mailbox, so keep `private/` to yourself.

## 3. LinkedIn
1. Each person runs `python job-hunt/scripts/linkedin_open.py <person>` once and logs in by hand in the Chrome window that opens. That profile is saved in `private/chrome/<person>` and reused.
2. In LinkedIn's settings, keep email notifications for accepted invitations on, going to the Gmail address above. Otherwise tap **Accepted** yourself.

After you approve, **Open on computer & copy** opens the profile and copies the text. You always click Connect or Send. The limit is 10 requests a day (`daily_connects`, never above 15). Test mode covers email only: a LinkedIn message you send is real.

`private/chrome` holds your LinkedIn login. Never share or upload it.

## Resume compiler
`python job-hunt/scripts/setup.py install` gets everything. Without the compiler, a built-in maker draws the same design. By hand: `python -m pip install pypdf`, then put `tectonic.exe` from https://github.com/tectonic-typesetting/tectonic/releases in `tools/tectonic/`. The look lives in `max-resume/assets/resume_template.tex`. Rebuild a master with `python job-hunt/scripts/resume.py <person>`.

## Form filler
`python job-hunt/scripts/setup.py install` gets the form filler and its browser.

It fills names, contact details, links, city, country, the resume and answers you gave before, on most job sites. Everything else is outlined in yellow for you: dates, consent boxes, long answers and personal questions. Workday needs you to sign in first; SmartRecruiters may not load in it, so fill that one in your own browser.

## 4. Test, then go live
`test_mode` is `true`: approved emails go to your own inbox. Approve a few and read them. When you're happy, set `test_mode` to `false`, then turn a tested message back into a draft with `python job-hunt/scripts/jh.py requeue <person> <message>`.

## Daily use
- **Saw a job post?** Send its screenshot or text to the bot. Several pictures of one post: send them together as an album. A draft and resume come back in a few minutes. LinkedIn links alone don't work, because the system never opens LinkedIn.
- Posts are read by the Codex extension in VS Code, locked to web search only. It uses your Codex plan.
- New jobs for your roles and cities arrive on their own, up to 8 a day. The bot checks Ashby, Greenhouse, Lever, SmartRecruiters, Workable and the free Himalayas feed hourly, and Workday every six hours. The company boards are in `job-hunt/assets/boards.json`. Add your own in `data/boards.json`, or put `"off": true` on one there to stop checking it. To check now and see why jobs were left out: `python job-hunt/scripts/boards.py`.
- **Bot said a job isn't for you?** Tap **Prepare it anyway**, or reply with what it got wrong, such as "I can relocate". Ask "any update?" at any time.
- **Type to the bot:** "what did I miss?", "prepare Bolna", "skip Vertex", "I applied to Rezifi", "my notice period is 15 days", in English or Hinglish. It shows what it understood and changes nothing until you tap Yes. `/pending` lists everything waiting or missed.
- **Look through jobs:** `/jobs` opens one list with tabs (New, Ready, No match, Applied). Tick the ones you want and choose Prepare, Apply or Skip for all of them at once.
- **Held back jobs** show what is missing and why. Prepare it anyway, tell the bot what you do have, or ask how to close the gap. `/gaps` does that for all recent jobs together.
- **Mail alerts (off by default):** add `"mailAlerts": true` under `jobSearch` in your `profile.json`. Every few minutes the bot looks at new inbox mail and tells you about interviews, offers, rejections and mail Gmail marks as important. It never changes your mail or repeats login codes, and simple rules on your computer do the sorting, not an AI. The subject and a few lines go to your Telegram chat. `/mail` shows the last 14 days.
- **Interview prep** arrives when an interview is recorded or a matching invite comes in. Use `/prep` to pick a job, practise one question at a time, or save the pack as a text file.
- **Apply on job sites from Telegram (off by default):** add `"applyOnSite": true` under `jobSearch` in your `profile.json`. The bot opens the form on your computer, fills it, asks you what it doesn't know and shows every answer with a picture. It presses Submit once, only after you tap **Submit application**, and never twice for the same job. The computer must be on. Sign-ins and "I'm not a robot" checks are yours to do, and LinkedIn is never opened. Some sites receive the resume file as soon as it is attached.
- One schedule is enough. While the bot runs, don't also make a daily job search in ChatGPT, Codex or another app: you'd get the same jobs twice.
- Codex or Claude, opened in this folder: "run the daily job hunt for asha"
- Bot and dashboard: `python job-hunt/scripts/run.py` runs both and restarts them if they stop. `run.py status` and `run.py stop` do what they say. Dashboard: http://127.0.0.1:8765. Nothing is sent while the computer is off or asleep.
- Start at login: `setup.py autostart on`, or `off`.
- Give the skill to someone: `setup.py share` makes a zip in `share/` without your data, passwords or resumes. It refuses if it finds a name, contact or private term from your files.
- Job form: press **Fill the form** on a job in the dashboard, or run `python job-hunt/scripts/form_fill.py open asha "https://job-link"`. It fills what it knows and remembers what you type. You check and submit.
- Tests: `python job-hunt/tests/test_flow.py`. They need pypdf and the form filler.
