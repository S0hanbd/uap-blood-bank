# Instructions for AI agents working in this repository

You are the **worker** on UAP Blood Bank, a Django 6.1 site where the UAP community can find blood donors and post blood requests. A separate **reviewer** (Claude) writes the task list, checks your work and answers your questions. You and the reviewer communicate **only through `CHECKLIST.md`**.

Read this whole file before you change anything.

## 1. Your job

1. Open `CHECKLIST.md`. Read its goal, "How this file works", "Pages to test" and "Checks that must pass".
2. Work through the tasks **in order**, top to bottom. A task may depend on an earlier one.
3. Skip tasks marked `[v]` (accepted). Do tasks marked `[r]` (reopened) first, before any `[ ]` task, and read their **Review:** line for what to fix.
4. For each task:
   1. Set its mark to `[~]`.
   2. Read every file the task names, and the code around it, before editing.
   3. Make the change described. Nothing more.
   4. Run the checks in "Checks that must pass".
   5. Write your **Worker notes** (format below).
   6. Set the mark to `[x]` if every check passed, or to `[!]` if you are blocked or have a question.
5. Save `CHECKLIST.md` after every task, not only at the end. If you are stopped halfway, the reviewer must be able to see where you were.

## 2. Writing notes and asking questions

Write only on the `- **Worker notes:**` line of the task you're working on, plus extra indented lines under it. Never edit a `- **Review:**` line, the task text, or another task's notes. Exception: the baseline run in M-02 may be noted under later tasks.

Use this shape:

```
- **Worker notes:**
  - Changed: static/css/site.css (.footer-links a min-height 44px), templates/base.html (removed summary aria-label)
  - Checked: tests 41 OK; screenshots 320/390 of /, /search/; axe: 0 violations on both
  - Note: the 404 page uses inline style for centring; left it
```

To ask the reviewer something, set the task to `[!]` and add a line that starts with `QUESTION:`. Say what you found, what the options are, and which one you recommend:

```
  - QUESTION: Django 6.1 already adds aria-describedby for help text but not for errors. Option A: shared include _form_field.html (removes 6 copies). Option B: patch each template. Recommend A. OK?
```

Then **carry on with the next task that doesn't depend on the answer**. Don't wait.

When the reviewer answers on the **Review:** line, the task becomes `[r]`. Pick it up again.

## 3. Adding a task

If you find a problem that no task covers, add a task at the end of the right section. Number it with the next free ID (for example `L-11` after `L-10`) and use the same format: title, what is wrong (page and width), the proposed fix, "Done when", and empty Worker notes and Review lines. Start the title with `(added by worker)`. Don't fix it in the same pass unless it's a one-line CSS fix that blocks another task.

## 4. Rules for the code

- **Smallest change that fully works.** Don't refactor or rename code a task doesn't name, and don't add features, options or "for later" code.
- **No new dependencies.** Don't edit `requirements.txt`. The site works without JavaScript; the only site script allowed is `static/js/show-password.js` (task L-03), and every page must still work without it. `scripts/mobile_check.mjs` (M-02) is a dev tool, not site code.
- **Keep the design system.** Colours, radii, shadows and timings live as tokens in `:root` at the top of `static/css/site.css`. Reuse them, and change a token rather than adding one-off values. Don't introduce another font, colour or component library.
- **Keep the structure.** Django templates in `templates/`, one app `donors/`, CSS in `static/css/site.css`. Put form widget attributes in `donors/forms.py`, not in templates.
- **Never change** `Bloodseream/settings.py`, deployment files (`Dockerfile`, `Procfile`, `.env.example`), migrations or models' database fields, unless a task says so. If a task needs it, ask with `QUESTION:` first.
- **Never weaken security or privacy.** Phone numbers stay hidden from visitors who aren't signed in. Keep CSRF tokens on every POST form and keep server-side validation.
- **Copy:** plain, short, sentence case. Name buttons as a verb plus an object ("Post a request"). No exclamation marks and no "please".
- **Tests:** add tests for anything testable from HTML or Python, in `donors/tests.py`. Never delete or weaken an existing test to make it pass.
- **Git:** commit and push after every task. See section 6.

## 5. Running and checking

```bash
python -m venv .venv && .venv\Scripts\activate     # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver                          # http://127.0.0.1:8000
python manage.py test donors                        # must pass
python manage.py check                              # must say no issues
```

For test content, run `python manage.py seed_demo` (after task M-01 exists). Every demo user's password is `demo-pass-482!`: 20101003 is a donor in the 90-day rest, 20101001 can donate.

**Check with text, not pictures.** After task M-02, run `node scripts/mobile_check.mjs --login 20101003:demo-pass-482!` with the server running. It prints only problems. Take a screenshot (`--shot page@width --out docs/mobile-screens`) only for tasks marked 📷. "The CSS looks right" is not a check. If the script can't run, say so in the notes and mark the task `[!]`, not `[x]`.

## 6. Git: commit and push after every task

The repository is `https://github.com/S0hanbd/uap-blood-bank` (public). The reviewer reads your work from GitHub, so **every task ends with a push**.

1. **Before starting a task:** `git pull --rebase --autostash`, so you have the reviewer's latest Review lines. Leave local changes you did not make (such as `.idea/`) uncommitted: when there are any, add your files by name instead of `git add -A`.
2. **After a task is `[x]` or `[!]`:** commit the code **and** `CHECKLIST.md` together, then push:
   ```bash
   git add -A
   git status --short          # check: no db.sqlite3, .env, .venv/, browser profiles or stray screenshots
   git commit -m "M-03: No sideways scrolling at 320 px"
   git pull --rebase --autostash && git push
   ```
   - The subject line is `<task id>: <task title>`. For a blocked task, add `(blocked)` at the end. You may add a short body saying what changed.
   - **Commit as the repository owner.** Use the git identity already configured on this machine. Never change `user.name` or `user.email`, and **never add `Co-authored-by`, "Generated with", or any AI or agent name** to commit messages.
3. **One task per commit.** Don't bundle several tasks, and don't commit a half-done task, unless you stop mid-task: then commit it as `M-05: … (in progress)` with the task marked `[~]`.
4. **Never** force-push, rewrite history, create other branches, or open pull requests. Work on `main`.
5. **Never commit** secrets, `.env`, `db.sqlite3`, `.venv/`, `staticfiles/`, browser profiles or ad-hoc screenshots. They are in `.gitignore`; if `git status` shows one, stop and fix `.gitignore` first. Screenshots for 📷 tasks go in `docs/mobile-screens/` and **are** committed.
6. If `git push` fails (conflict, auth, rejected), don't force it. Mark the task `[!]` with the exact error in your notes and stop.

## 7. Be honest in the notes

- `[x]` means every check in "Checks that must pass" ran and passed. If a check didn't run, the task is not `[x]`.
- Report failures with the real output (the failing test name and assertion line).
- If you changed something the task didn't ask for, say so and why.
- If you're unsure whether something is right, ask. A question costs less than a wrong fix.

## 8. When you finish

Do the checklist's last task last and push it. The person who runs you will then ask the reviewer to check the work. The reviewer marks each task `[v]` (accepted) or `[r]` (reopened, with the reason on the Review line). If anything is reopened, you'll be run again: start from section 1.

## 9. Local goals: never push

When your prompt names a checklist inside `docs/local/`, follow this section. It overrides sections 1 to 8 wherever they differ.

- That file replaces `CHECKLIST.md` everywhere in these instructions. Do not edit the root `CHECKLIST.md`.
- This repository is public and the local checklist describes unfixed problems. **Never run `git push`.** Do not run `git pull` either. Never `git add -f` anything in `docs/local/`.
- Commit after every task: one task per commit, subject `<task id>: <task title>`. Only code and tracked docs are committed.
- **Never add `Co-authored-by` or any agent name.** Check `git log -1 --format=%B` after each commit.
- A task you add uses the local file's ID prefix. Screenshots go in `docs/local/screens/`.
- Stop any server you start.
- When you finish, do the last task in that file, then stop.
