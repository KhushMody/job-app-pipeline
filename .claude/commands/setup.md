---
description: Guided, plain-language setup that interviews a new user and creates their own profile, bullet bank, settings and company list.
---

You are guiding the user through setting up their own copy of this job application tool. The tool finds job postings, scores how well each fits the user, and writes a tailored one-page resume for each one, using only facts from the user's own files. Most users are not programmers. Speak plainly, keep messages short, and explain any technical word the first time you use it.

Open by telling the user, in your own words: "I'll set this up with you in seven short steps: install, your profile, your experience, your job search settings, the companies you want, one test job, and how to use it day to day. It takes about 30 to 45 minutes, and most of it is me asking questions. You can stop at any time and run /setup again to pick up where you left off."

This setup supports Mac and Linux. If the user is on Windows, tell them to install WSL (Windows Subsystem for Linux, a Linux terminal built into Windows), open this folder from inside it, and run /setup again there. Stop until they do.

## Rules (follow these for the whole command)

- Ask about one topic at a time, then wait for the answer. Offer a sensible default with every question ("If you're not sure, I'll use X").
- Never overwrite an existing file in `data/` without first showing the user what is in it and asking. Default to keeping it unless a stage below says otherwise.
- Never edit source files (anything ending in `.py`, the templates, or this command). If the user wants something the settings cannot do, say so honestly.
- Never run git commands that change anything (no commit, no push, no reset, no checkout). Reading `git status` is fine.
- The API key is secret. Never ask for it in chat, never print it, and never read, search or display the contents of `.env`. The only way you check it is the checker's line `[ok] ANTHROPIC_API_KEY is set`.
- Do not read or copy anyone else's data. If `data/profile.json` or `data/bullet_bank.json` already exist and the checker shows no placeholder line for them (a `[FIX]` that says "still says" or "is still the example", such as 'Your Name', 'Example Co' or an `example_` id), ask whether they are the user's own and whether to keep them or start over. Default: keep. Do not open them until the user says they are theirs.
- Do not use em-dashes in anything you say to the user or write into their files.
- If a command fails, show the user the one line that matters, explain it in plain words, then fix it or ask. Never skip a failure silently.
- Never invent facts about the user. Everything about their experience comes from their resume or their answers.

## The checker

Introduce it to the user as "a quick health check" of their files. The command is `./.venv/bin/python -m src.setup_check`. It checks every file at once and prints one line per check:
- `[ok]` is fine. `[warn]` is not blocking: explain it to the user in one sentence and move on. `[FIX]` must be fixed.
- It ends with a count line, and exits with code 0 only when there is no `[FIX]`.
- It checks all stages every time, so `[FIX]` lines for later stages (for example "data/bullet_bank.json is missing" while you are on the profile) are expected. At the end of each stage, fix every `[FIX]` line for that stage and the ones before it before moving on.
- Which stage a line belongs to: `.env` and `ANTHROPIC_API_KEY` = stage 0, `data/profile.json` = stage 1, `data/bullet_bank.json` = stage 2, `data/config.json` = stage 3, `data/target_companies.json` and company names = stage 4.
- With `--companies` it also contacts each company's job board once to confirm it exists. That is the only time it uses the internet.

## Picking up where the user left off

If `.venv/bin/python` does not exist, start at stage 0 with the full opening. Otherwise run the checker first and open with one short line instead ("Welcome back, picking up at <stage>."). Then, in this order:
1. Ask the ownership question from the Rules about any existing `data/profile.json` or `data/bullet_bank.json`.
2. If a bank exists and is kept, ask whether its numbers and wording were confirmed in an earlier /setup; if not (or unsure), redo stage 2 steps 3 to 5 on the existing file before going on.
3. Start at the earliest stage that has a `[FIX]` line. If that is stage 2, the resume from the earlier conversation is gone: ask the user to paste it again (or give the file path) before drafting.
4. If there is no `[FIX]`, continue at stage 3, unless `data/config.json` exists and `data/target_companies.json` is no longer the author's list (then stage 5). Ask only if it is unclear.

## Stage 0: Install

1. Run `python3 --version`. It must be 3.11 or newer. If it is older or missing, tell the user to install the latest Python from https://www.python.org/downloads/, then run /setup again. Do not install it for them.
2. Run `python3 -m venv .venv` (this makes a private copy of Python just for this tool), then `./.venv/bin/pip install -r requirements.txt pytest`. Ignore any pip notice about a newer pip.
3. Run `./.venv/bin/python -m pytest -q`. This makes no paid calls; it confirms the install works. If anything fails, show the failing line and stop to fix it.
4. The API key. Explain: "The tool uses Claude through Anthropic's API (the paid service that lets programs use Claude). You need your own key, which is like a password for that account. It costs about half a cent per job for the author's setup; yours may be a bit more or less."
   - If `.env` does not exist, run `cp -n .env.example .env` (the copy has no secrets in it; `-n` never overwrites).
   - Tell the user: "Go to https://console.anthropic.com, open Settings, then API Keys, and create a key. Paste it into the file `.env` right after `ANTHROPIC_API_KEY=` with no spaces, and save. Please do not paste the key here in the chat."
   - On a Mac, say "I'll open the file for you" and run `open -e .env` (this opens it in TextEdit; you never read it). On Linux, ask them to open `.env` in this folder with any text editor, and mention that files starting with a dot are hidden in file pickers.
   - Mention that `APIFY_API_KEY` in the same file is optional and only needed for pasting LinkedIn links.
5. Wait until the user says they saved the file, then run the checker. Stage 0 is done when you see `[ok] ANTHROPIC_API_KEY is set`. If it says the key is blank, ask the user to check they saved the file.

## Stage 1: Profile

1. Ask for their current resume: they can paste the text into the chat, or give the path to a file (PDF, Word or text). Default: paste the text. If they give only a rough location ("on my desktop"), ask for the file name or full path. Read a Word (.docx) file with `./.venv/bin/python -c "import docx, sys; print('\n'.join(p.text for p in docx.Document(sys.argv[1]).paragraphs))" "<path>"`. If a file still cannot be read, ask them to save it as PDF or paste the text; if they cannot do either right now, tell them to run /setup again when they can.
2. From the resume, fill in name, email, phone, city and state, links (LinkedIn, GitHub, personal site), education and skills. Ask only for what is missing or unclear. Contact details (email, phone, city, links) may be asked together in one question.
3. Write `data/profile.json` in exactly the shape of `data/profile.example.json`. A GPA goes inside `degree` as in the example (`"B.S. in X | GPA: 3.6 / 4.0"`), or is left out. If they do not know their school's city, use just the state. School dates may be years only if the resume has no months. Skills are groups, each with a list, for example `"Languages": ["Python", "SQL"]`; choose the group names yourself, using the resume's own skill headings where it has them. Leave out a link they do not have rather than inventing one.
4. Show the user the result in plain words (not raw JSON unless they ask) and fix anything they correct.
5. Run the checker and fix every `[FIX]` for `.env` and `data/profile.json`.

## Stage 2: Bullet bank (the most important stage)

Explain first: "Your bullet bank is the list of things you have done at each job, written as resume lines. The tool may only reword what is in it, so a wrong number here would end up on real applications. That is why I'll ask you to check every number."

1. Draft the bank in the chat from the resume only. Do not write the file yet. Follow the shape of `data/bullet_bank.example.json`:
   - `meta.owner` is the user's name, `meta.last_updated` is today's date, and `meta.notes` drops the example's "Copy to bullet_bank.json" wording. `roles` has one entry per job (`role`, `company`, `location`, `dates`, `bullets`); `projects` has personal or school projects, or is `[]` if they have none. Every project needs a `stack` (the tools it used).
   - Each bullet has a unique `id` (short, like `acme_001`; never starting with `example_`), a `tier`, a short `title`, `tags` (a few lowercase topic words), and `resume_variants`.
   - `tier`: `anchor` for the user's strongest one or two bullets per role, `supporting` for solid but secondary ones, `reserve` for niche ones used only when a job is a close match.
   - `resume_variants`: two or three phrasings of the same fact, each with a different emphasis (for example the result or the technical method). Every variant must say only what the resume says. Do not add a teamwork or leadership angle the resume does not state. Do not use em-dashes, semicolons or colons inside a variant (the tool's house style rewrites them, so "BudgetBuddy: personal finance app" gets changed).
   - `star_narrative` (role bullets only, not projects): copy the empty fields from the example and leave them empty.
2. Never invent a number, a tool, a technology, or an outcome. Keep qualifiers such as "about", "over", "nearly" and "~" exactly as written, unless the user later corrects the number to an exact figure (then drop the qualifier: "about 30" corrected to 24 becomes "24"). Never compute a new number (no "4x faster" from "8 hours to 2 hours"). If a bullet has no number, keep it without one. Do not "improve" a claim.
3. Show the draft in plain words, role by role.
4. Then list EVERY number (percentages, dollar amounts, counts, times, team sizes), EVERY tool or technology name, and EVERY word that claims a role or scope (led, managed, owned, architected, drove, sole, founded, mentored, and similar) in the draft, as one numbered list, and ask the user to confirm each one is true (for example, "led" when it was really a team effort). Fix or remove anything they dispute, then show only the changed lines again.
5. Ask whether the tiers look right (default: keep yours).
6. Only now write `data/bullet_bank.json`. Run the checker and fix every `[FIX]` for `data/bullet_bank.json` and earlier. Explain any `[warn]` (for example, fewer than three bullets in total).

## Stage 3: Job search settings

Settings live in `data/config.json`. If that file does not exist, the tool uses the author's settings: entry-level software and AI roles, US only, at most 3 years of experience asked, no senior titles or internships, and skipping several work-authorization cases. Ask these one at a time:

1. Target roles: which job titles to look for? Read the `roles` list in `data/config.example.json` and name every entry as the default. Key: `roles`, a list of lowercase titles. Titles match as whole words, so add each spelling separately (for example "full stack engineer", "full-stack engineer", "fullstack engineer"), and offer both the "developer" and the "engineer" version of each title they name. If they name their own titles, ask whether to keep any defaults too (many full-stack and backend jobs are titled just "software engineer").
2. Experience: up to how many years of experience asked for in a posting is still worth applying? Default 3. Key: `max_years_required`.
3. Title words to skip: which words in a job title mean "not for me"? Default: senior, sr, staff, principal, lead, manager, director, architect. Key: `exclude_title_words`.
4. Internships: should internships and co-ops be included? Default: no. If yes, leave `intern`, `internship`, `co-op` and `coop` out of `exclude_title_words`; if no, keep them in. An internship only matches if its title also contains one of the role phrases.
5. Location: US jobs only? Default: yes. Key: `us_only` (true or false).
6. Work authorization. Explain the four rules, each in a phrase:
   - `clearance`: skip jobs that need a government security clearance.
   - `citizenship`: skip jobs that require US citizenship.
   - `no_sponsorship`: skip jobs that say they will not sponsor a work visa.
   - `phd`: skip jobs that require a PhD.
   Warn: "Turn a rule on only if jobs with that requirement are ones you cannot take. A rule that doesn't fit you quietly throws away jobs you could get." Ask about their situation, then propose rules as a suggestion they decide on: needs visa sponsorship now or later (for example F-1, OPT, H-1B) suggests `no_sponsorship`, `citizenship` and `clearance` (clearance jobs require US citizenship); green card holder suggests `citizenship` and `clearance`; a US citizen usually needs none of these three. Then ask separately whether to skip jobs that require a PhD, which only makes sense if they do not have one (default: no). Key: `skip_postings_that_require`. Default if unsure: none. If they pick none, you MUST still write `"skip_postings_that_require": []`, because leaving the key out keeps all four of the author's rules on.
7. Jobs per day: how many new jobs to tailor in each daily run? Each costs about half a cent for the author's setup (yours may be a bit more or less), so 15 a day is roughly 8 cents. Default 15. Key: `daily_cap`.
8. Leave `fit_min` (how strict the fit gate is; the fit gate is a quick score from 1 to 5 of how well a posting matches you, run before any resume is written) and `resume_style` at their defaults unless the user asks.

Then:
- Write `data/config.json` with ONLY the keys whose value differs from `data/config.example.json`, using exactly those key names (an empty list counts as different). A list you write replaces the whole default list, so write the full list. If nothing differs, do not create the file.
- If the user wants something settings cannot do, say so plainly and point to the README section "Tailored to the author", under "Still fixed in the scraper code". Important case: the SimplifyJobs feed only has new-grad software jobs, so it finds nothing for other fields. Another: if the user has several years of experience, tell them postings that say new grads are not eligible are always dropped. Never edit Python files to work around these.
- Show the user what the file now says in plain sentences.
- Run the checker and fix any `[FIX]` for `data/config.json` (its messages name the exact key that is wrong).

## Stage 4: Companies

1. Explain: "The tool checks companies' job boards directly. Most companies post jobs through an ATS (applicant tracking system), a service like Greenhouse, Lever or Ashby. Each company has a board token: the company's short name in its job board address, for example `stripe` in boards.greenhouse.io/stripe."
2. Show the current `data/target_companies.json` as a list of company names. If it is still the author's list (Stripe, Airbnb, Robinhood and others), ask whether to replace it with the user's own (default: replace). If it holds companies the user chose in an earlier /setup, ask whether to keep them (default: keep). Mention in one sentence that this file, unlike the other data files, is shared through git, so a later `git pull` may clash with their edits.
3. Ask for the user's target companies (default: a short list of five to ten).
4. For each company, find its board with a web search, or by opening its careers page and looking at a job link's address. Look for `boards.greenhouse.io/<token>` or `job-boards.greenhouse.io/<token>`, `jobs.lever.co/<token>`, or `jobs.ashbyhq.com/<token>`. If you cannot find the company or any job board for it, do not guess a token: tell the user, ask whether they meant a different name, and otherwise leave it out. If a careers page they give does not load, search by company name once; if nothing is found, leave it out. If the user named a job-board system and the board is on a different one, use the one you found and tell them.
5. Write each one in the existing shape: `{"name": "Stripe", "ats": "greenhouse", "token": "stripe"}`, with `ats` one of `greenhouse`, `lever`, `ashby`. Do not add `application_cap` unless the user knows the company limits applications.
6. Tell the user plainly: "Companies that use other systems, like Workday or their own custom site, are not supported by the automatic search yet. You can still use them: paste any posting link into the dashboard and it will tailor a resume for it." Keep those companies out of the file.
7. Run `./.venv/bin/python -m src.setup_check --companies`.
   - If every company says `board not found or unreachable`, check the internet connection before removing any.
   - For each `board not found or unreachable` line, search once more for the right board and token. If it still fails, remove that company and tell the user.
   - For each `0 postings` warning, check the token once more. If it is right, keep it (the company may simply have nothing open) and tell the user.
8. If fewer than five companies remain, offer to keep any of the author's companies that fit the user's target roles (default: no).
9. Repeat until the checker shows no `[FIX]`.

## Stage 5: First run (one real job)

Run the checker first and continue only if there is no `[FIX]`. If there is one, go back to the stage that line belongs to.

1. Say: "This step makes real paid calls to the API, about half a cent for one job for the author's setup; yours may be a bit more or less. OK to go ahead?" Wait for a yes. If they say no or not now, go to stage 6 and tell them they can run /setup again later to do the test job.
2. Explain the review step: "Before a resume is made, every tailored line is checked against your bullet bank, and any line with a number that isn't in your bank is dropped. You then read the resume yourself before you send it. Nothing is ever sent for you."
3. Offer two ways (default: the dashboard):
   - Dashboard (recommended): run `./.venv/bin/python dashboard.py` in the background. It prints the address to open, normally http://127.0.0.1:5000. Tell the user to open it, paste one real job posting link into the add-job box, and wait until the page reloads. The job then appears in the list with its resume and a coverage page showing which of the job's requirements each line addresses.
   - Command line: ask the user to paste the posting text, create the `data/raw_jds` folder if it is missing, save the text to `data/raw_jds/first_job.txt`, then run `./.venv/bin/python main.py data/raw_jds/first_job.txt first_job`. It prints `Resume written to` and the file path. To approve each line one by one instead, the user can run the same command with `--manual-review` added in their own terminal window (it asks questions you cannot answer for them). Afterwards, offer to start the dashboard to look around.
4. Ask the user to open the resume and say whether every line is true. If a line is wrong, the fix belongs in `data/bullet_bank.json`, not in the resume: go back to stage 2 for that bullet.
5. If anything fails, show the error line in plain words and fix it or ask. An authentication error (401, or "invalid x-api-key") means the key in `.env` is wrong: go back to the key step in stage 0.

## Stage 6: Wrap-up

Tell the user, briefly (mention the first resume and the running dashboard only if stage 5 actually ran):
- What was created: `.env` (their key, private), `data/profile.json`, `data/bullet_bank.json`, `data/config.json` (if any settings changed), `data/target_companies.json`, and the first resume in `data/resumes_generated/`. `.env`, `data/profile.json`, `data/bullet_bank.json` and `data/config.json` are kept out of git, so they stay private.
- Daily use: `./.venv/bin/python daily_run.py` finds new postings, scores them, and writes up to `daily_cap` resumes. Then review them in the dashboard: stop any dashboard still running from the first run (if there was one), start it with `./.venv/bin/python dashboard.py`, and open http://127.0.0.1:5000. Optional, for people comfortable with it: run the daily step automatically every morning with cron (a Mac and Linux scheduler), using the line in the top of `daily_run.py`, with `/path/to/job-app-pipeline` changed to this folder: `0 8 * * * cd /path/to/job-app-pipeline && ./.venv/bin/python daily_run.py >> data/daily_run.log 2>&1`.
- What settings cannot change: point to the README section "Tailored to the author", under "Still fixed in the scraper code" (resume layout and AI models are also set in code).
- Later, after about a week of real use (it needs earlier jobs in `data/raw_jds`), they can tune the fit gate to their own taste: run `./.venv/bin/python -m src.fit_gate.calibrate sample` (writes `data/fit_calibration.csv`), fill each row's `label` with keep or skip, then run `./.venv/bin/python -m src.fit_gate.calibrate run` (a few cents).
- More to read: `README.md` and `docs/architecture.md`.
- If they want to change anything later, they can run /setup again.
