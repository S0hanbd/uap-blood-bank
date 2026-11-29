---
name: checklist-handoff
description: Plan work for another AI agent and review what it did, through CHECKLIST.md and AGENTS.md in this repo. Use when the user says "checklist", "plan the next task for the agent", "write tasks for Jules/Codex/another agent", "check the agent's work", "review the checklist", or "/checklist-handoff plan <goal>" or "/checklist-handoff review".
---

# Checklist handoff

Claude is the **planner and reviewer**. Another AI agent (Jules, Codex, Copilot, Cursor or any other) is the **worker**. The two never talk directly: they communicate through two files at the repo root.

- `CHECKLIST.md`: the current goal, its tasks, the worker's notes and Claude's reviews.
- `AGENTS.md`: standing instructions for any worker. Many agents read it automatically, and the user can also paste it as the prompt.

There are two modes. Choose from the user's words: a new goal means **plan**; "check", "review", "done" or "finished" means **review**. If unclear, read `CHECKLIST.md`: a file with `[x]` or `[!]` marks waiting for review means **review**.

## Mode 1: plan `<goal>`

1. **Read before writing.** Read `AGENTS.md`, the current `CHECKLIST.md` (if any) and every file the goal touches. Find the real gaps in this codebase, with file names, class names and line-level facts. A task the worker could have written without seeing the code is too vague: rewrite it.
2. **Archive the old checklist.** If `CHECKLIST.md` holds an earlier goal, move it to `docs/checklists/<YYYY-MM-DD>-<slug>.md` first. Warn the user if it still has tasks that aren't `[v]`.
3. **Write `CHECKLIST.md`.** Keep the structure of the existing file:
   - The title and **Goal** (one paragraph, with the measurable standard, for example WCAG 2.2 AA).
   - **How this file works**: the status table (`[ ]` `[~]` `[x]` `[!]` `[v]` `[r]`) and the Worker notes / Review line format. Copy it unchanged.
   - **Pages to test** (or the equivalent scope list), and **Checks that must pass** (the test command, `manage.py check`, screenshots or a manual check, plus tools for this goal).
   - **Tasks**, grouped into lettered sections. IDs share one prefix per goal (`M-` for mobile; choose a new letter for each goal) and are numbered in the order the worker should do them. The first task is always a baseline audit with no code changes. The last two are "Tests for everything above" and "Final sweep and handoff".
   - Each task has:
     - the title with `[ ]`;
     - what is wrong, naming the file, class or page;
     - the fix, specific enough that two workers would do the same thing;
     - the files it touches;
     - **Done when:** an observable check, preferably a test;
     - an empty `- **Worker notes:**` line and an empty `- **Review:**` line.
4. **Size the tasks.** Each task is one sitting of work (about 15 to 60 minutes) on one concern. Split anything larger.
5. **Update `AGENTS.md` only if the goal needs new standing rules,** for example a newly allowed dependency or a file that becomes off-limits. Never weaken its honesty, security or "smallest change" rules.
6. **Report to the user** in a few lines: how many tasks, the order, anything the worker must not touch, and the prompt to give the worker. The default prompt is: *"Read AGENTS.md and work through CHECKLIST.md."*

## Mode 2: review

1. Read `CHECKLIST.md` in full. List the tasks marked `[x]`, `[!]` and `[r]`, and any `(added by worker)` tasks.
2. **Verify each `[x]` task yourself.** Never accept a task on the notes alone.
   - Read the actual diff or the changed files, against the task's "Done when".
   - Run the checks: `python manage.py test donors`, `python manage.py check`, and the checklist's text check script (`node scripts/mobile_check.mjs` when the repo has it). Look at screenshots only for tasks marked 📷.
   - Check the rules in `AGENTS.md`: no new dependencies, design tokens reused, no settings or migration changes, security intact, no weakened tests, nothing done outside scope.
3. **Mark each task** on its `- **Review:**` line. Append, starting with the date:
   - `[v]` accepted: `- **Review:** 2026-12-01 accepted. <one line on what you checked>`
   - `[r]` reopened: say exactly what is wrong and what "fixed" looks like: `- **Review:** 2026-12-01 reopened. At 320px /search/ still scrolls sideways (scrollWidth 338): .donor-actions buttons. Make them wrap.`
4. **Answer every `QUESTION:`** on that task's Review line with a decision, not options. Then set the task to `[r]`, so the worker picks it up, or to `[v]` if the answer means nothing is left to do.
5. **Added tasks:** keep a worker-added task (leave its mark) or reject it with a reason on its Review line.
6. **Never fix code yourself**, not even one line. Reopen the task and describe the fix on the Review line. The worker owns all code.
7. **Report to the user:** accepted N, reopened N (each with a one-line reason), questions answered, and whether the goal is done. When every task is `[v]`, say the goal is complete and offer to archive it and plan the next goal.

## Rules

- **Git:** run `git pull --rebase` before planning or reviewing. Afterwards, commit only the files you wrote (`CHECKLIST.md`, `AGENTS.md`, `docs/`) with a message like `Review: M-01..M-05` or `Plan: <goal>`, then `git push`. Commit as the repository owner, using the machine's git identity: no `Co-Authored-By` or AI attribution lines.
- **The reviewer never edits code**: no app code, templates, CSS, tests or scripts, in either mode. The reviewer writes only `CHECKLIST.md`, `AGENTS.md`, `docs/checklists/` and review reports under `docs/`. Anything that needs code becomes a task. Reviewer-only tools (for example a check script) live outside the repo.
- The checklist is the only channel. Don't leave instructions anywhere else: no code comments, no chat messages for the worker.
- Never mark a task `[v]` without running its check. If you couldn't run a check, say so and leave the task `[x]`.
- Keep the worker's notes intact: append, never delete.
- Write in plain English, short sentences, with concrete numbers and file paths.
