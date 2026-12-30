<img src="assets/icon.webp" alt="job-hunt icon" width="96">

# job-hunt: overview

Helps an AI engineer get noticed by the right people. AI does the research and writing. **Nothing goes out until you approve it.**

1. **Find:** ask Claude or Codex to "run the daily job hunt for <name>", or send a job post to the Telegram bot. Start from the [company list](references/companies.md).
2. **Check:** is the company real, is the job live, does it fit you?
3. **Reach out**
   - Email: approve it in Telegram and the bot sends it, with a resume when it's for a job.
   - LinkedIn: the dashboard opens the profile and copies the text. You send it.
   - Forms: press **Fill the form**. It fills the basics, adds your resume and reuses your earlier answers. You check and submit. If you switch it on, the bot can do this from Telegram and submit once, after you tap **Submit application** under the exact answers.
4. **Follow up:** drafts arrive on day 3 and day 7, ready to approve, then stop. When someone replies, tap **Draft my answer**.
5. **Prepare:** `/prep` gives you likely interview questions, your best stories and a practice round.
6. **Learn:** the dashboard counts replies, runs one A/B test at a time and keeps your lessons.

**It never** sends without approval, submits a form you haven't approved, automates LinkedIn, guesses an email address or invents a fact about you.

Your profile, messages, answers and passwords stay in `data/` and `private/`. To give the skill to someone, run `python job-hunt/scripts/setup.py share`: it makes a clean zip without them.

To start, run `python job-hunt/scripts/setup.py start` and answer a few questions. To update, run `python job-hunt/scripts/setup.py update`. Details: [SETUP.md](SETUP.md). For the full rules, see [SKILL.md](SKILL.md).
