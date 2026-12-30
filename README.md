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

<p align="center">Finds companies, writes personal outreach, tailors your resume to each job and fills application forms.<br><b>You approve every message and submit every application.</b></p>

<p align="center"><a href="https://jobhunt-assistant.vercel.app">Website</a> · <a href="#try-it-in-one-minute">Try it</a> · <a href="#quick-start">Quick start</a> · <a href="#how-it-works">How it works</a> · <a href="#faq">FAQ</a> · <a href="job-hunt/SETUP.md">Full setup guide</a></p>

JobHunt is a job search tool that runs on your own computer with [Claude Code](https://claude.com/claude-code) or OpenAI Codex. It is made of two AI agent skills, a Telegram bot and a local dashboard. It is built for AI, GenAI, LLM and voice AI engineers, and its starter list covers 60+ AI companies, mostly ones hiring in India or building voice AI.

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
| **Finds companies and jobs** | Checks that a company is real, the job is live and it fits you. Watches Ashby, Greenhouse and Lever job boards every hour. |
| **Writes outreach** | Drafts cold emails, LinkedIn notes and follow-ups from real details about the company and real facts about you. |
| **Tailors your resume** | Makes a one-page LaTeX resume and PDF for each job. Every line must come from your own profile. |
| **Fills job application forms** | Fills your details, attaches the right resume and cover letter, and remembers your answers. Tried on live Ashby, Greenhouse and Zoho Recruit forms. |
| **Tracks everything** | Spots email replies and bounces, reminds you to follow up on day 3 and day 7, and shows what gets answers. |

## How it works

1. **Find.** Say "run the daily job hunt for asha" in Claude Code or Codex, or send a screenshot of a job post to your Telegram bot.
2. **Review.** You get a draft message and resume. Approve, edit or skip it.
3. **Send.** Approved emails go out from your Gmail. For LinkedIn, the dashboard opens the profile and copies the text, and you press send.
4. **Apply.** Press **Fill the form**, check it, and submit it yourself.
5. **Follow up and learn.** Reminders arrive on time, and simple A/B tests show which messages work.

## Quick start

You need Windows 10 or 11, Python 3.12+, Chrome, and Claude Code or Codex. The easiest way is to paste this into Claude Code or Codex, in an empty folder:

> Clone https://github.com/parthmax2/JobHunt, run `python job-hunt/scripts/setup.py install` in it, then help me get started.

Or do it yourself:

```bash
git clone https://github.com/parthmax2/JobHunt.git
cd JobHunt
python job-hunt/scripts/setup.py install         # gets pypdf and the resume compiler
python job-hunt/scripts/setup.py                 # what is ready, and the next step
python job-hunt/scripts/setup.py person asha     # add yourself, using your own first name
python job-hunt/scripts/run.py start             # start the dashboard (and the bot) and print the link
```

Then open the folder in Claude Code or Codex and say:

> Use max-resume to build the profile for asha from my resume.

> Run the daily job hunt for asha.

It starts in test mode, so approved emails go to your own inbox until you switch it off. [SETUP.md](job-hunt/SETUP.md) covers Telegram, Gmail, the resume compiler and the form filler.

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
- Submit an application for you
- Click, read or scrape LinkedIn
- Guess an email address
- Invent a fact about you

## FAQ

### Is this an auto-apply bot?
No. It prepares the application and fills the form, but you check it and press Submit. That keeps wrong answers and spam out of your name.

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
