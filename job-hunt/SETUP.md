# Setup

You need Windows, Python 3.12 or newer, and Chrome. In a terminal opened in this folder's parent (the one with `AGENTS.md`):

```
python job-hunt/scripts/setup.py install          gets pypdf and the resume compiler
python job-hunt/scripts/setup.py                  what is ready, and the next step for what isn't
python job-hunt/scripts/setup.py person asha      add a person: asks for links, Telegram and Gmail
python job-hunt/scripts/setup.py autostart on     start the bot and dashboard at every login
python job-hunt/scripts/run.py start              start them now and print the dashboard link
```

Then give Claude or Codex your resume and say: "use max-resume to build the profile for asha from my resume". Messages and resumes use only facts from that profile.

Passwords are typed hidden in your own terminal and saved in `private/config.json`. Never paste them into a chat. The sections below explain each step.

## 1. Telegram
1. In Telegram, open **@BotFather**, send `/newbot`, and put the token in `telegram_token`.
2. Start the bot: `python job-hunt/scripts/run.py`
3. Each person sends `/start` to the new bot. It replies with a number. Put it in that person's `telegram_id`. No restart needed.

## 2. Email (Gmail)
1. Turn on 2-Step Verification, then create an app password at https://myaccount.google.com/apppasswords
2. Put it in `app_password`. Each person should enter their own. It gives access to the mailbox, so keep the file private.

## 3. LinkedIn
1. Each person runs `python job-hunt/scripts/linkedin_open.py <person>` once and logs in by hand in the Chrome window that opens. That profile is saved in `private/chrome/<person>` and reused.
2. In LinkedIn's settings, keep email notifications for accepted invitations on, going to the Gmail address above. Otherwise tap **Accepted** yourself.

After you approve, **Open on computer & copy** opens the profile and copies the text. You always click Connect or Send. The limit is 10 requests a day (`daily_connects`, never above 15). Test mode covers email only: a LinkedIn message you send is real.

`private/chrome` holds your LinkedIn login. Never share or upload it.

## Resume compiler
`python job-hunt/scripts/setup.py install` gets everything. Without the compiler, a built-in maker draws the same design. By hand: `python -m pip install pypdf`, then put `tectonic.exe` from https://github.com/tectonic-typesetting/tectonic/releases in `tools/tectonic/`. The look lives in `max-resume/assets/resume_template.tex`. Rebuild a master with `python job-hunt/scripts/resume.py <person>`.

## Form filler
`pip install playwright`, then `python -m playwright install chromium`.

## 4. Test, then go live
`test_mode` is `true`: approved emails go to your own inbox. Approve a few and read them. When you're happy, set `test_mode` to `false`, then turn a tested message back into a draft with `python job-hunt/scripts/jh.py requeue <person> <message>`.

## Daily use
- **Saw a job post?** Send its screenshot or text to the bot. Several pictures of one post: send them together as an album. A draft and resume come back in a few minutes. LinkedIn links alone don't work, because the system never opens LinkedIn.
- Posts are read by the Codex extension in VS Code, locked to web search only. It uses your Codex plan.
- New AI jobs from the boards in `data/boards.json` arrive on their own, checked every hour while the bot runs.
- Codex or Claude, opened in this folder: "run the daily job hunt for asha"
- Bot and dashboard: `python job-hunt/scripts/run.py` runs both and restarts them if they stop. `run.py status` and `run.py stop` do what they say. Dashboard: http://127.0.0.1:8765. Nothing is sent while the computer is off or asleep.
- Start at login: `setup.py autostart on`, or `off`.
- Give the skill to someone: `setup.py share` makes a zip in `share/` without your data, passwords or resumes. It refuses if it finds a name, contact or private term from your files.
- Job form: press **Fill the form** on a job in the dashboard, or run `python job-hunt/scripts/form_fill.py asha "https://job-link"`. It fills what it knows and remembers what you type. You check and submit.
- Tests: `python job-hunt/tests/test_flow.py`. They need pypdf and the form filler.
