# EGM Stage 5: zoom-out review of CHECKLIST.md

Reviewer: egm-zoom-out (single pass). The reviewer is read-only, so the orchestrator saved this from its hand-back.

Counts: 3 Major, 6 Nit, 0 Blocker.

| ID | Severity | Tasks | Problem | Fix |
|---|---|---|---|---|
| Z-01 | Major | AGENTS.md section 5, Checks item 3, M-01, M-24 | Mandatory screenshots of every page at 3 widths, logged in and out, cost too much time and too many tokens. | One Django test-client script that prints only failures: viewport meta, heading outline, aria attributes, form attributes, CSS-token contrast table. Screenshots optional: one page at 320 px, only for the layout tasks M-04, M-08 and M-14. Missing screenshots don't block non-layout tasks. |
| Z-02 | Major | M-21, M-22 | Lighthouse, self-hosted fonts and the PWA manifest are not accessibility work. | Drop them, or move them to an optional appendix. |
| Z-03 | Major | M-12, M-13 | The error summary, the shared include and the "(optional)" labels go beyond the AA minimum. | Keep the error id and `aria-describedby`. Merge M-13 into M-12. |
| Z-04 | Nit | M-05, M-17 | M-05 is covered by M-01 and M-02. | Merge M-17 into M-01. |
| Z-05 | Nit | M-10 | A JS Escape handler is not required by AA, and the site has no JS by design. | Cut it. |
| Z-06 | Nit | M-07 | Hover and tap-highlight changes are polish. | Cut it. |
| Z-07 | Nit | M-18, M-19 | Two separate passes for text size and contrast. | Merge them into one token-check script. |
| Z-08 | Nit | M-23 | It duplicates the per-task "Done when" tests. | Fold the tests into each task. |
| Z-09 | Nit | M-20 | The `tel_number` work isn't needed. | Add "opens WhatsApp" to the link text and skip `tel_number`. |

Nothing is missing for the goal.
