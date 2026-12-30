<p align="center">
<a href="docs/demo.mp4"><picture>
<source media="(prefers-reduced-motion: reduce)" srcset="docs/poster.jpg">
<source type="image/webp" srcset="docs/demo.webp">
<img src="docs/poster.jpg" alt="JobHunt, an AI job search assistant for AI engineers: Claude checks companies, you approve a draft in Telegram, a job form is filled and a reply arrives" width="100%">
</picture></a>
<br><sub>One job from start to finish, with sample data. <a href="docs/demo.mp4">Watch in full quality</a>.</sub>
</p>

<h1 align="center">JobHunt: AI job search assistant for AI engineers</h1>

<p align="center">Created by <a href="https://github.com/parthmax2">Saksham Pathak</a></p>

<p align="center">Finds companies, writes personal outreach, tailors your resume to each job and fills application forms.<br><b>You review every message and application before it goes out.</b></p>

<p align="center"><a href="https://jobhunt-assistant.vercel.app">Website</a> · <a href="#try-it-in-one-minute">Try it</a> · <a href="#quick-start">Quick start</a> · <a href="#how-it-works">How it works</a> · <a href="#every-day-in-telegram">Daily use</a> · <a href="#faq">FAQ</a> · <a href="job-hunt/SETUP.md">Full setup guide</a></p>

JobHunt is a job search tool that runs on your own computer with [Claude Code](https://claude.com/claude-code) or OpenAI Codex. It is made of two AI agent skills, a Telegram bot and a local dashboard. It is built for AI, GenAI, LLM and voice AI engineers, and its starter list covers 100+ companies, mostly ones hiring in India or building voice AI.

Mass applying gets ignored. JobHunt helps you send fewer, better messages to the right people, then follow up on time.

## Try it in one minute

No accounts and nothing to install except Python 3.12+. The people and companies are invented, and nothing is sent.

```bash
git clone https://github.com/parthmax2/JobHunt.git
cd JobHunt
python job-hunt/scripts/demo.py
```

## What it does

| | |
|---|---|
| **Finds companies and jobs** | Checks that a company is real, the job is live and it fits you. Checks 100+ companies on Ashby, Greenhouse, Lever, SmartRecruiters, Workable and Workday boards, newest first, and shows the experience each job asks for. |
| **Writes outreach** | Drafts cold emails, LinkedIn notes and follow-ups from real details about the company and real facts about you. |
| **Tailors your resume** | Makes a one-page LaTeX resume and PDF for each job. Every line must come from your own profile. |
| **Fills job application forms** | Fills your details, attaches the right resume and cover letter, and remembers your answers. If a listing site wants a sign-in, it looks for the company's own form. Tried on live Ashby, Greenhouse and Zoho Recruit forms. |
| **Tracks everything** | Spots email replies and bounces, drafts your answers and your day 3 and day 7 follow-ups for approval, and shows what gets answers. |
| **Prepares you for interviews** | Likely questions, your best stories, honest answers for gaps, and a practice round in Telegram. |

## How it works

1. **Find.** Say "run the daily job hunt for asha" in Claude Code or Codex, or send a screenshot of a job post to your Telegram bot.
2. **Review.** You get a draft message and resume. Approve, edit or skip it.
3. **Send.** Approved emails go out from your Gmail. For LinkedIn, the dashboard opens the profile and copies the text, and you press send.
4. **Apply.** Press **Fill the form**, check it, and submit. If you turn on applying from Telegram, the bot can submit once after you tap **Submit application** under the exact answers. This is off by default.
5. **Follow up and learn.** Drafts arrive on time for you to approve, and simple A/B tests show which messages work.

## Quick start

You need a Windows 10 or 11 computer. In the steps, use your own first name instead of `asha`.

### Step 1: Install these first

| App | Why |
|---|---|
| [Python 3.12 or newer](https://www.python.org/downloads/) | Runs JobHunt. Tick **Add python.exe to PATH** in its installer |
| [Git](https://git-scm.com/downloads) | Downloads JobHunt |
| [Chrome](https://www.google.com/chrome/) | Opens LinkedIn pages for you |
| [Claude Code](https://claude.com/claude-code) or OpenAI Codex | Does the research and writing |

Want to send job posts to the Telegram bot? That part uses Codex: install the Codex extension in [VS Code](https://code.visualstudio.com/) and sign in.

### Step 2: Download and set up

Open **PowerShell** from the Start menu, go to the folder where you want to keep JobHunt, and run these one at a time:

```bash
git clone https://github.com/parthmax2/JobHunt.git
cd JobHunt
python job-hunt/scripts/setup.py start
```

The first run downloads what it needs, which can take a few minutes. Then it asks about four things:

1. **You:** your name, the jobs and places you want, notice period, lowest pay and current employer
2. **Telegram:** approve everything from your phone (optional)
3. **Gmail:** send the emails you approve and spot replies (optional)
4. **Start with Windows:** so you never have to start it yourself (optional)

Press **Enter** to skip anything optional. Run the same command again later to add it.

### Step 3: Build your profile

Open the `JobHunt` folder in Claude Code or Codex, give it your resume, and say:

> Use max-resume to build the profile for asha from my resume.

Answer its questions as fully as you can. Every resume and message is written from this profile.

### Step 4: Find your first jobs

Say this in the same chat:

> Run the daily job hunt for asha.

Then open your dashboard at http://127.0.0.1:8765, or send `/jobs` to your Telegram bot. Nothing goes out until you approve it. To begin with, approved emails go only to your own inbox, so you can practise safely. [Go live when you're ready](job-hunt/SETUP.md#4-test-then-go-live).

### Step 5: Apply

Press **Fill the form** on a job in the dashboard. Check the answers, add anything that is missing, and submit.

Prefer to do it from your phone? Tell Claude or Codex: "Turn on applying from Telegram for asha." The bot then fills the form, shows you every answer, and submits it once, only after you tap **Submit application**.

## Every day in Telegram

| Send | To |
|---|---|
| `/today` | See your plan for the day |
| `/jobs` | Look through jobs, then prepare, apply or skip |
| `/pending` | See everything that is waiting for you |
| `/prep` | Get ready for an interview |
| `/help` | See all commands |

You can also send a screenshot of a job post, or just type "what did I miss?". Keep the computer on and awake: the bot can't work while it's off or asleep.

## How to update

In the JobHunt folder, run:

```bash
python job-hunt/scripts/setup.py update
```

It gets the newest version, keeps your data, and restarts the bot if it was running.

## If something doesn't work

| Problem | Try this |
|---|---|
| `python` is not found | Install Python again with **Add python.exe to PATH** ticked, then open a new PowerShell window |
| Not sure what is missing | `python job-hunt/scripts/setup.py` lists what is ready and the next step for the rest |
| The bot doesn't answer | Check that the computer is awake and online, then run `python job-hunt/scripts/run.py start` |
| A form can't be filled | Tap **Open it on my computer** in Telegram and finish it there |
| Gmail refuses the password | It needs an app password, not your normal one. See the [setup guide](job-hunt/SETUP.md#2-email-gmail) |

Still stuck? [Open an issue](https://github.com/parthmax2/JobHunt/issues), but leave out passwords and personal details.

## The two skills

- **[job-hunt](job-hunt/README.md)** runs the daily search: companies, contacts, messages, follow-ups, forms and tracking.
- **[max-resume](max-resume/README.md)** builds a fact-checked career profile, then a tailored resume for each job. It works for any profession.

Only want the resume skill? Install it on its own, in Claude Code, Codex and other agents:

```bash
npx skills add parthmax2/JobHunt --skill max-resume
```

job-hunt needs the whole project. If only its folder gets installed, it says so and `setup.py install` fetches the rest.

## What it never does

- Send a message you haven't approved
- Submit an application without your approval of the exact answers
- Click, read or scrape LinkedIn
- Guess an email address
- Invent a fact about you

## FAQ

### Is this an auto-apply bot?
No, not a mass-apply one. You choose each application and check the answers. Submit the form yourself, or switch on applying from Telegram and tap **Submit application** for that form.

### Can it get my LinkedIn account banned?
JobHunt never controls or reads LinkedIn. It opens a profile in normal Chrome and copies your text, and you do the rest by hand. It also limits you to 10 connection requests a day by default.

### Is my data private?
Your profile, messages, resumes and passwords stay in folders on your computer that git ignores. To write drafts and check job posts, the AI tool you use (Claude or Codex) does read your profile details and the post. Emails go through your Gmail, and approval cards go through Telegram.

### What does it cost?
JobHunt has no fee. You need your own Claude Code or Codex access. Telegram, Gmail and the resume compiler are free.

### Does it work on Mac or Linux?
Not fully yet. The full setup is built and tested on Windows. The demo uses only standard Python, so try it on your system and open an issue if it fails.

### Can I use it if I'm not an AI engineer?
Yes, for other tech roles. The starter company list and job board filters are aimed at AI jobs, so change them to suit you. The `max-resume` skill works for any field.

### Will it write fake experience to match a job?
No. Resumes use only facts from your profile, and missing skills are shown to you as gaps.

## Contributing

Issues and pull requests are welcome, especially new companies for [companies.md](job-hunt/references/companies.md), job boards, and forms that don't fill properly. Before you commit, turn on the check that looks for personal details:

```bash
git config core.hooksPath job-hunt/hooks
python job-hunt/tests/test_flow.py
```

## Author

**Saksham Pathak** (Parthmax), Generative AI engineer working on voice AI, LLMs and agents. [GitHub](https://github.com/parthmax2) · [Hugging Face](https://huggingface.co/parthmax)

## Licence

[MIT](LICENSE)
