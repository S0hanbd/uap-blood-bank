# EGM Stage 9: implementation readiness review of CHECKLIST.md

Reviewer: egm-implementation-readiness (single pass). The reviewer is read-only, so the orchestrator saved this from its hand-back.

Counts: 3 Blocker, 12 Major, 6 Nit.

## Blockers
- **IR-01, Checks section.** Screenshots at 320/390 and an axe run are required for every task, including pure Python and template tasks (M-09, M-11, M-15, M-16, M-20, M-23). Fix: scope the checks per task. Use text checks (a DOM script for scrollWidth and target sizes, plus tests); screenshots only for visual tasks.
- **IR-02, M-24.** It asks for about 90 full-page PNGs, repeating M-01. Fix: a fixed list of about 8 key pages at 2 widths. Report scrollWidth and heading outlines as text.
- **IR-03, M-12.** The design is left open ("write down what Django does", "a shared include is fine", "for example"), and AGENTS.md says to ask, which stalls the task. Fix: require `_form_field.html` and `_form_errors.html`, name which templates include them, and fix the summary text.

## Major
- **IR-04, M-15, M-16, M-20, M-23.** The tests are duplicated across tasks, and M-23 comes after them. Each task should own its test.
- **IR-05, M-14.** `is_bound` is ambiguous with only `?blood_group=` set, and the "active filters" summary is undefined.
- **M-01.** It has no screenshot cap. Make it one script that reports scrollWidth per page and width.
- **M-02.** The 60-character hospital fixture is never created.
- **M-03.** The safe-area padding selectors and values aren't given.
- **M-04.** The choice between `position: static` and a 56px header is left open.
- **M-05.** It's an audit with no concrete fix.
- **M-06.** The exemption rule is vague. List the selectors and the target size.
- **M-07.** The hover rules aren't all listed.
- **M-10.** "~15 lines" is vague, and the JS-off check is untestable.
- **M-13.** It doesn't say which fields are optional.
- **M-15.** The helper's location is left open.
- **M-18.** There is no tool for the 1.4.12 text-spacing check.
- **M-19.** The contrast check is manual. Provide a script.
- **M-21.** The Lighthouse setup is unspecified, and the font self-hosting has no source.
- **M-22.** There is no tool for the icons, and the link snippet is missing.

## Nits
- M-03: check that `500.html` exists.
- M-08: the markup is missing.
- M-09: the link text isn't fixed.
- M-16: the `role="alert"` rule has no test.
- M-17: the heading outline needs a script.
- Ordering: M-17 and M-18 should come before the visual tasks.

## Dependencies
- M-12's include must come before M-13.
- M-02 and M-08 both edit `.request-card`.
- M-21's font change touches the privacy page.

The reviewer did not check the CSS selectors against the code.
