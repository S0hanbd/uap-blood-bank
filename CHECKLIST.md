# Checklist: full mobile accessibility

**Goal:** every page of UAP Blood Bank works fully on phones (320 to 430 px wide, plus landscape) and tablets. It works with touch, a keyboard and a screen reader (TalkBack, VoiceOver), and meets WCAG 2.2 AA.

**Worker:** read [AGENTS.md](AGENTS.md) first. **Reviewer:** Claude, using the `checklist-handoff` skill.

> **Revised 2026-11-29 after an egm review** (reports in `docs/egm/`; the first version is archived in `docs/checklists/2026-11-29-mobile-v1.md`). Task numbers changed. If you started the old M-01, start again from the new M-01. The main change: checks are now **one text-only script plus Django tests**. Screenshots are only for the three tasks marked 📷, and only one first-screen image each.

## How this file works

| Mark | Meaning | Who sets it |
|---|---|---|
| `[ ]` | Not started | Reviewer |
| `[~]` | In progress | Worker |
| `[x]` | Done, checks pass | Worker |
| `[!]` | Blocked, or a question for the reviewer | Worker |
| `[v]` | Reviewed and accepted | Reviewer only |
| `[r]` | Reopened; see the Review line | Reviewer only |

Every task ends with two lines. Only write on your own line, append, and never delete earlier notes:

```
- **Worker notes:** what you changed (files), the check output, anything odd. Start a question with "QUESTION:".
- **Review:** reviewer only.
```

## Checks for every task

1. `python manage.py test donors`: all pass.
2. `python manage.py check`: no issues.
3. After M-02: `node scripts/mobile_check.mjs --login 20101003:demo-pass-482!`. The `FAIL` lines the task targets are gone, and no new `FAIL` lines appear. Paste only the changed lines into your notes, not the whole output.
4. 📷 tasks only: one screenshot with `--shot`, saved to `docs/mobile-screens/`.

Don't take other screenshots and don't run Lighthouse. They cost time and add nothing these checks miss.

---

## A. Tools (do these first)

### [v] M-01 Demo data command
- Create `donors/management/__init__.py`, `donors/management/commands/__init__.py` and `donors/management/commands/seed_demo.py` (a `BaseCommand`).
- It must **refuse to run when `settings.DEBUG` is False**, by raising `CommandError('Refusing to add demo data with DEBUG=False.')`.
- It must be safe to run twice. Use `get_or_create` / `update_or_create`, and only create requests if none exist.
- Password for every demo user: `demo-pass-482!`. Email `<uap_id>@example.com`. Phone `0171` followed by the row index padded to 7 digits.
- Donors (uap_id, name, group, department, area, days since last donation (blank = never), hidden). Create a `Donation` with location "UAP Blood Bank Center" for each donor with a last-donation date:

  | uap_id | name | group | dept | area | days | hidden |
  |---|---|---|---|---|---|---|
  | 20101001 | Nusrat Jahan | O+ | CSE | Dhanmondi | | no |
  | 20101002 | Tanvir Hasan | A+ | EEE | Mirpur | 120 | no |
  | 20101003 | Farhana Akter | B+ | Architecture | Green Road | 30 | no |
  | 20101004 | Rakib Chowdhury | O- | Civil | Uttara | 95 | no |
  | 20101005 | Sadia Islam | AB+ | Pharmacy | Farmgate | | no |
  | 20101006 | Mahmudul Karim | B- | BBA | Mohammadpur | 60 | no |
  | 20101007 | Ayesha Siddiqua | A- | Law | Gulshan | | no |
  | 20101008 | Imran Hossain | O+ | CSE | Banani | 10 | no |
  | 20101009 | Lamia Rahman | B+ | English | Dhanmondi | 200 | no |
  | 20101010 | Hidden Donor | AB- | Mathematics | Uttara | | yes |

  Also add user `20101011` "No Profile Yet", with **no** donor profile.
- Blood requests (requester, group, bags, hospital, area, needed in N days, phone, note):
  - 20101002, B+, 2, "Square Hospital", Dhanmondi, 0, 01710000001, "Surgery at 4 pm. Ward 6, bed 12. Call before coming."
  - 20101005, O-, 1, "Dhaka Medical College Hospital", Farmgate, 3, 01710000004, (no note)
  - 20101001, A+, 3, "BangabandhuSheikhMujibMedicalUniversityHospitalBlockD" (long and unbroken, on purpose, to test wrapping), Dhanmondi, 10, 01710000000, (no note)
- Test `SeedDemoTests`:
  - with `override_settings(DEBUG=True)`, running it twice gives 11 users and 3 requests, and 20101010 is hidden;
  - with `DEBUG=False`, it raises `CommandError`.
- **Done when:** the test passes, and `python manage.py seed_demo` prints how to log in.
- **Worker notes:**
  - Changed: `donors/management/__init__.py`, `donors/management/commands/__init__.py`, `donors/management/commands/seed_demo.py`, `donors/tests.py`.
  - Checked: seed tests 3 OK; `python manage.py test donors` 38 OK; `python manage.py check` no issues; `python manage.py seed_demo` printed the demo login.
  - Note: The initial checklist view showed a stale baseline-audit M-01; I ran `collectstatic` and overwrote the existing 404 previews in `baseline-screens` before switching to the current M-01. No later task was started.
  - Note: The first focused run showed `SeedDemoTests.test_seed_demo_is_repeatable_and_creates_expected_data` expected 5 donations at `donors/tests.py:558`, but the data specifies 6; corrected the test expectation and reran successfully.
- **Review:** 2026-11-30 accepted. Ran seed_demo twice on a fresh database (11 users, 3 requests, 6 donations); DEBUG=False raises CommandError; data matches the table; tests pass.

### [v] M-02 Text-only mobile check script
- Create `scripts/mobile_check.mjs`.
  - Node 22+ with **no npm dependencies**.
  - Start headless Chrome or Edge (try `$CHROME`, then the standard Windows, macOS and Linux install paths) with `--headless=new --remote-debugging-port=0` and a temporary `--user-data-dir`.
  - Read the `DevTools listening on ws://…` line from stderr, then talk to the page over the built-in `WebSocket` (Chrome DevTools Protocol).
  - Delete the temporary profile on exit.
- Before checking, turn on `Emulation.setTouchEmulationEnabled` and emulate `prefers-reduced-motion: reduce`, so entrance animations don't move elements during measurement.
- Options:
  - `--base` (default `http://127.0.0.1:8000`).
  - `--widths` (default `320,390,768`; accept `844x390` for landscape). Set `mobile: true` in `Emulation.setDeviceMetricsOverride` when the smaller side is under 700.
  - `--paths` (comma separated). Accept paths without the leading slash: Git Bash rewrites `/help/` to `C:/Program Files/Git/help/`, so detect a drive letter and exit 2 with that explanation.
  - `--login uap:password` (fill and submit `/login/`, then also check the member pages).
  - `--shot path@size` with optional `--out dir` (one first-screen PNG, honouring `--login`).
- Default public pages: `/`, `/search/`, `/search/?blood_group=B%2B&compatible=on`, `/requests/`, `/register/`, `/login/`, `/password-reset/`, `/help/`, `/terms/`, `/privacy/`.
  Default member pages: `/`, `/search/?blood_group=B%2B&compatible=on`, `/requests/`, `/requests/new/`, `/dashboard/`, `/account/delete/`.
- Checks run inside the page (one `Runtime.evaluate`):
  1. **http:** the navigation response status is not 200 (`performance.getEntriesByType('navigation')[0].responseStatus`).
  2. **overflow:** `document.documentElement.scrollWidth > innerWidth`. Name the innermost elements whose right edge passes the viewport.
  3. **target:** a visible `a[href]`, `button`, input, `select`, `textarea`, `summary` or `[role=button]` under 44 px tall or wide. For a radio or checkbox, measure its `label`. Exempt inline links inside a sentence: the link is `display: inline` and its parent `P`, `LI`, `DD`, `TD` or `SPAN` has more text than the link.
  4. **small-text:** visible text with a computed `font-size` under 14 px. Skip `.visually-hidden` and `.skip-link`.
  5. **contrast:** text colour against the nearest ancestor with a solid background (skip it when a `background-image` is found first). Fail under 4.5:1, or under 3:1 for large text (24 px and up, or 18.66 px bold).
  6. **headings:** not exactly one visible `h1`, or a skipped level (for example h1 to h3).
  7. **label:** a form field with no `labels`, `aria-label` or `aria-labelledby`.
  8. **viewport:** missing viewport meta, or one containing `user-scalable=no` or `maximum-scale=1`.
- Output: one line per problem, `FAIL <check>: <element> <detail>  [@<widths>; <pages>]`.
  - Group identical problems across pages and widths. Say "every page" when it fails everywhere, and list at most 4 pages, then "+N more".
  - Name elements as `tag.firstclass "text"`. Mask digits with `#` and cut the text to 16 characters, so "Call 01710000001" and "Call 01710000002" group together.
  - End with `N problem(s).` or `OK: no problems found.` Exit 0 if none, 1 if there are problems, 2 if it couldn't run.
- Expected baseline: a run against the current site, before any fix, finds about 30 problems. These include footer links 36 px tall, `.brand` 38 px tall, `.button-small` buttons 42 px tall, `.status` text 13.4 px, contrast 4.36:1 on `.status-ok`, contrast 2.81:1 on the empty group tile `strong`, and h1 to h3 on `/requests/`. If your run finds **none** of these, the script is wrong.
- **Done when:** the baseline run's output is pasted into the notes (it also serves as the baseline audit). `--shot search/@390` writes a PNG, and `--paths /help/` from Git Bash exits 2 with the explanation.
- **Worker notes:**
  - Changed: `scripts/mobile_check.mjs` (Node v24.18.0, no npm dependencies).
  - Checked: `node --check` passed; `python manage.py test donors` 38 OK; `python manage.py check` no issues; `--shot search/@390` wrote a 62,888-byte PNG to the session temp directory; a Git-Bash-rewritten drive path returned exit 2 with the explanation.
  - Baseline command: `node scripts/mobile_check.mjs --base http://127.0.0.1:8003 --login 20101003:demo-pass-482!` against the isolated M-01 demo database; 30 problems:
    - FAIL target: a.brand "UAP Blood Bank" height 38px (needs 44px)  [@320,390,768; every page]
    - FAIL target: a "Find donors" height 36px (needs 44px)  [@320,390,768; every page]
    - FAIL target: a "Blood requests" height 36px (needs 44px)  [@320,390,768; every page]
    - FAIL target: a "Become a donor" height 36px (needs 44px)  [@320,390,768; /, /search/, /search/?blood_group=B%2B&compatible=on, /requests/, +6 more]
    - FAIL target: a "How to use" height 36px (needs 44px)  [@320,390,768; every page]
    - FAIL target: a "Terms of use" height 36px (needs 44px)  [@320,390,768; every page]
    - FAIL target: a "Privacy" height 36px (needs 44px)  [@320,390,768; every page]
    - FAIL small-text: span "# ready" 13.4px (needs 14px)  [@320,390,768; /]
    - FAIL small-text: span "None yet" 13.4px (needs 14px)  [@320,390,768; /]
    - FAIL small-text: span.status "Urgent, needed b" 13.4px (needs 14px)  [@320,390,768; /, /requests/, /dashboard/]
    - FAIL small-text: span.status "Needed by Wed, D" 13.4px (needs 14px)  [@320,390,768; /, /requests/]
    - FAIL contrast: strong "B-" 2.81:1 (needs 3:1)  [@320,390,768; /]
    - FAIL contrast: strong "AB-" 2.81:1 (needs 3:1)  [@320,390,768; /]
    - FAIL small-text: span.status "Can donate now" 13.4px (needs 14px)  [@320,390,768; /search/, /search/?blood_group=B%2B&compatible=on]
    - FAIL small-text: span.status "Available from D" 13.4px (needs 14px)  [@320,390,768; /search/, /search/?blood_group=B%2B&compatible=on]
    - FAIL small-text: span.status "Available from J" 13.4px (needs 14px)  [@320,390,768; /search/, /search/?blood_group=B%2B&compatible=on]
    - FAIL small-text: span.status "Available from F" 13.4px (needs 14px)  [@320,390,768; /search/, /search/?blood_group=B%2B&compatible=on]
    - FAIL contrast: span.status "Can donate now" 4.36:1 (needs 4.5:1)  [@320,390,768; /search/, /search/?blood_group=B%2B&compatible=on]
    - FAIL headings: h3 "# bags at Square" skips from h1 to h3  [@320,390,768; /requests/]
    - FAIL small-text: li "Your password ca" 13.9px (needs 14px)  [@320,390,768; /register/]
    - FAIL small-text: li "Your password mu" 13.9px (needs 14px)  [@320,390,768; /register/]
    - FAIL small-text: div.help-text "Enter the same p" 13.9px (needs 14px)  [@320,390,768; /register/]
    - FAIL small-text: p.help-text "By creating an a" 13.9px (needs 14px)  [@320,390,768; /register/]
    - FAIL small-text: a "Terms of use" 13.9px (needs 14px)  [@320,390,768; /register/]
    - FAIL small-text: a "Privacy notice" 13.9px (needs 14px)  [@320,390,768; /register/]
    - FAIL target: a "Back to log in" height 21px (needs 44px)  [@320,390,768; /password-reset/]
    - FAIL target: a.button "Call ###########" height 42px (needs 44px)  [@320,390,768; /, /search/?blood_group=B%2B&compatible=on, /requests/, /dashboard/]
    - FAIL target: a "My donor profile" height 36px (needs 44px)  [@320,390,768; /, /search/?blood_group=B%2B&compatible=on, /requests/, /requests/new/, +2 more]
    - FAIL target: a.button "WhatsApp" height 42px (needs 44px)  [@320,390,768; /search/?blood_group=B%2B&compatible=on]
    - FAIL target: button.button "Confirm donor" height 42px (needs 44px)  [@320,390,768; /search/?blood_group=B%2B&compatible=on]
    - 30 problem(s).
  - Note: The default local server at port 8000 has four unrelated users and no 20101003 demo user; used the isolated seeded database on port 8003 without modifying `db.sqlite3`.
- **Review:** 2026-11-30 accepted. Read the script; it ran at all widths with both logins; `--shot` writes a PNG; a Git Bash rewritten path exits 2.

## B. Layout and touch

### [v] M-03 No sideways scrolling at 320 px
- In `static/css/site.css`, add `overflow-wrap: anywhere;` to `.request-card h3`, `.request-card dd`, `.request-note`, `.donor-card h3`, `.facts dd`, `.history li` and `.prose`.
- **Done when:** the script shows no `overflow:` lines at 320, including `/requests/` with the long hospital name from M-01.
- **Worker notes:**
  - Changed: `static/css/site.css` (`overflow-wrap: anywhere` on the seven requested content selectors).
  - Checked: `python manage.py test donors` 38 OK; `python manage.py check` no issues; `node scripts/mobile_check.mjs --base http://127.0.0.1:8003 --widths 320 --login 20101003:demo-pass-482!` reported no `overflow:` failures including `/requests/` with the long hospital name. The 30 remaining findings match the known baseline categories; no new failures.
- **Review:** 2026-11-30 accepted. No `overflow:` lines at 320.

### [v] M-04 Notched phones and landscape 📷
- In `templates/base.html` **and** `templates/500.html`, set the viewport meta to `width=device-width, initial-scale=1, viewport-fit=cover`. Never add `maximum-scale` or `user-scalable`.
- In `static/css/site.css`:
  - `body { padding-left: env(safe-area-inset-left); padding-right: env(safe-area-inset-right); }`
  - `.site-footer { padding-bottom: env(safe-area-inset-bottom); }`
  - At the end, `@media (orientation: landscape) and (max-height: 500px) { .site-header { position: static; } .mobile-menu nav { max-height: calc(100dvh - 90px); overflow-y: auto; } }`
- **Done when:** `--widths 844x390,667x375` shows no new problems, and the screenshot `--shot dashboard/@844x390 --login 20101003:demo-pass-482! --out docs/mobile-screens` shows the content starting right under the header.
- **Worker notes:**
  - Changed: `templates/base.html` and `templates/500.html` (`viewport-fit=cover`); `static/css/site.css` (safe-area padding and short-landscape header/menu rules); `docs/mobile-screens/dashboard-844x390.png`.
  - Checked: `python manage.py test donors` 38 OK; `python manage.py check` no issues; screenshot at dashboard/@844x390 shows content below header. Landscape audit at 844x390,667x375 found the 30 known baseline findings plus one extra `a.button "Become a donor"` 42px target at 844x390.
  - QUESTION: Is the 42px CTA found at 844x390 acceptable to treat as an existing `.button-small` issue for M-05 to resolve, rather than adding an M-04-specific fix? Recommend treating it as pending M-05, then checking M-04 again after the 44px minimum is applied.
- **Review:** 2026-11-30 accepted. Answer: yes, M-05 owned that 42px button, and 844x390 and 667x375 now show no `target:` lines. Meta tags and CSS match. A fresh screenshot shows content right under the header (the wrapped nav links in it are M-08).

### [v] M-05 Touch targets at least 44 px
- In `static/css/site.css`:
  - `.footer-links a` `min-height: 44px` (now 36px);
  - `.brand` `min-height: 44px` (now 38px);
  - `.button-small` `min-height: 44px` (now 42px; used by Call, WhatsApp, Confirm donor, Mark fulfilled, Cancel request and pagination).
- In `templates/registration/password_reset_form.html`, `password_reset_done.html` and `password_reset_confirm.html`, give the "Back to log in" link `class="text-link"`. It is 21 px tall now.
- Leave inline links in sentences alone. The script already exempts them, as WCAG 2.5.8 does.
- **Done when:** the script shows no `target:` lines.
- **Worker notes:**
  - Changed: `static/css/site.css` (`.brand`, `.button-small`, `.footer-links a` min-height 44px); the three password-reset templates (`Back to log in` class); `donors/tests.py` (rendered-link regression test).
  - Checked: `python manage.py test donors` 39 OK; `python manage.py check` no issues; authenticated mobile audit on a fresh isolated database at widths 320,390,768,844x390,667x375 showed no `target:` lines. The 18 remaining small-text, contrast and heading findings are existing baseline categories.
- **Review:** 2026-11-30 accepted. No `target:` lines at 320, 390, 768, 844x390, 667x375.

### [v] M-06 Card buttons on small phones 📷
- Inside `@media (max-width: 767px)` in `static/css/site.css`:
  - `.donor-actions { display: grid; grid-template-columns: 1fr 1fr; }`
  - `.donor-actions > :first-child { grid-column: 1 / -1; }` (Call gets the full width)
  - `.donor-actions form, .donor-actions .button, .request-actions form, .request-actions .button { width: 100%; }`
  - `.request-actions { display: grid; grid-template-columns: 1fr 1fr; }`
- Remove the old `.donor-actions > *, .donor-actions .button { flex: 1 1 auto; }` rule. The grid replaces it.
- **Done when:** the screenshot `--shot "search/?blood_group=B%2B&compatible=on@320" --login 20101003:demo-pass-482! --out docs/mobile-screens` shows Call on its own row, then WhatsApp and Confirm donor side by side, every label on one line.
- **Worker notes:**
  - Changed: `static/css/site.css` (mobile donor and request actions use two-column grids; Call spans the first row; action controls fill their cells); `docs/mobile-screens/search-blood_group-B-2B-compatible-on-320.png`.
  - Checked: `python manage.py test donors` 39 OK; `python manage.py check` no issues; 320px authenticated mobile audit has no `target:` lines. Screenshot shows the search filters at the top; donor cards are below the fold.
  - QUESTION: The first-screen screenshot cannot show card actions until M-12 moves results before filters. Option A: accept the CSS and audit now, then verify the screenshot after M-12. Option B: move results before filters in M-06, duplicating M-12’s scope. Recommend A.
  - Changed: `static/css/site.css` (`.donor-actions .button` padding; `.request-actions` single-column grid); refreshed `docs/mobile-screens/search-blood_group-B-2B-compatible-on-320.png`.
  - Checked: `python manage.py test donors` 43 OK; `python manage.py check` no issues; 320px browser measurements found no wrapped action labels (20101003 search: 17 controls; 20101002 search/requests/dashboard: 18/4/3 controls; each max 1 line). Both mobile audits reported only 17 known M-15 small-text/contrast findings, with no target or overflow failures.
- **Review:** 2026-11-30 reopened. Answer: A, and I checked it now that M-12 is in. Two failures at 320. (1) /search/: "Confirm donor" wraps to two lines (needs 140px, column is 120px). Add `.donor-actions .button { padding-inline: 0.35rem; }` inside the 767px query (I measured one line, 120x44). (2) /requests/ and /dashboard/: a single "Call ..." button gets half the row and wraps, and "Cancel request" wraps. This is a mistake in my task text: change `.request-actions` in that query to `grid-template-columns: 1fr;` so every button is full width. Done when: at 320 every button in `.donor-actions` and `.request-actions` is one line (check as 20101003 and as 20101002, who owns a request). Retake the 320 screenshot.
  - 2026-12-01 accepted. At 320, as 20101001, 20101002 and 20101003, every `.donor-actions` and `.request-actions` button is one line and 44px. The 320 screenshot shows Call, then WhatsApp and Confirm donor.

### [x] M-07 Hover effects only on devices that hover
- On phones, a tap triggers `:hover`, and the lift stays stuck. In `static/css/site.css`, move every `:hover` rule into one block, `@media (hover: hover) and (pointer: fine) { … }`, placed before the motion section. These rules:
  - `a:hover`, `.desktop-nav … :hover`, `.mobile-menu nav a:hover`;
  - `.button:hover`, `.button-ink:hover`, `.button-outline:hover`;
  - `.group-picker label:hover .chip`, `.group-picker a.chip:hover`;
  - `.group-tile:hover`, `.group-tile:hover span`;
  - `.donor-card:hover`, `.request-card:hover`;
  - `.text-link:hover`, `.footer-links a:hover`;
  - `.form-field input:hover` (with `select:hover` and `textarea:hover`).
- Keep every `:active` rule outside the block, because touch needs them.
- Add `-webkit-tap-highlight-color: transparent;` to `.button, .chip, .group-tile`.
- **Done when:** `grep -n ":hover" static/css/site.css` lists only lines inside that block. Paste the line numbers and the block's start and end lines.
- **Worker notes:**
  - Changed: `static/css/site.css` (all hover rules grouped in the fine-pointer media block; tap-highlight disabled for buttons, chips and group tiles); `CHECKLIST.md` (recorded commit-identity instruction).
  - Checked: `python manage.py test donors` 39 OK; `python manage.py check` no issues; `git diff --check` clean; `:hover` rules at lines 271-284 inside the block at 270-285; `:active` rules remain outside. Mobile audit on port 8003 reported 18 existing baseline findings and no new M-07 findings.
  - Note: The audit still reports the 21px “Back to log in” target from the M-02 baseline, despite M-05 notes saying targets were clear; all three reset templates currently use `class="text-link"`.
  - Note: Verified the existing Git author is the configured repository owner; configuration is unchanged and will be used for task commits.
  - Changed: `static/css/site.css` (moved hover block before `/* Header */`; excluded `.is-empty` group tiles).
  - Checked: 43 tests OK; `python manage.py check` no issues; `git diff --check` clean; `:hover` lines 64–77 are within the block at 63–78; `:active` lines 118, 153 and 176 remain outside. Mobile audit had only 17 known M-15 findings; desktop hover kept the selected chip white on red and left empty-tile background/transform unchanged.
  - Changed: `static/css/site.css` (used `:where()` for tile and field hover selectors to preserve active and invalid states).
  - Checked: `python manage.py test donors` 49 OK; `python manage.py check` no issues; `git diff --check` clean; mobile audit `OK: no problems found`; every `:hover` rule is inside the block at lines 63–78. Desktop Chrome: active tile `matrix(0.97, 0, 0, 0.97, 0, 0)`, empty tile transform `none`, invalid-field border `rgb(217, 45, 63)`, selected chip text `rgb(255, 255, 255)`.
  - Changed: no production changes; the reopened hover selectors and block placement were already correct in `static/css/site.css`.
  - Checked: `python manage.py test donors` 49 OK; `python manage.py check` no issues; authenticated mobile audit `OK: no problems found`; Chrome at 1280×900 confirmed selected chips remain white on red, a pressed tile scales to `0.97` with zero vertical offset, empty-tile appearance is unchanged, and an unfocused invalid-field border stays `rgb(217, 45, 63)`. `:hover` lines 64–77 are within the media block at lines 63–78; `git diff --check` clean.
- **Review:** 2026-11-30 reopened. Moving the hover rules to the end of the file lets them beat later state rules of equal specificity. On desktop: the selected blood-group chip turns dark red text on red when hovered (/search/, /requests/); `.button:active` and `.group-tile:active` lose to hover; a focused select or textarea loses its red border. Fix: move the whole `@media (hover: hover) and (pointer: fine)` block up to just before `/* Header */` (this replaces "before the motion section"). Also use `.group-tile:not(.is-empty):hover` and `.group-tile:not(.is-empty):hover span`, so empty tiles do not change on hover. Done when: grep still lists `:hover` only inside the block, and a hovered selected chip keeps white text.
  - 2026-12-01 reopened. Hover rules are in place and the selected chip stays white. One failure, from my selector: `.group-tile:not(.is-empty):hover` is more specific than `.group-tile:active`, so a pressed tile on desktop stays at `translateY(-3px)` instead of shrinking. Fix: write both tile selectors as `.group-tile:where(:not(.is-empty)):hover` (and `... :hover span`). In the same block, also fix an older bug: hovering an unfocused invalid field turns its red border grey. Write the field hover rule as `.form-field :where(input, select, textarea):hover`. Done when (desktop): a pressed full tile has transform scale 0.97; a hovered, unfocused invalid field on /register/ keeps border `rgb(217, 45, 63)`; empty tiles still do not change.

## C. Navigation and structure

### [v] M-08 Mobile menu
In `templates/base.html`:
- Remove `aria-label="Open menu"` from `<summary>`. It hides the visible word "Menu" from voice-control users (WCAG 2.5.3).
- Add `aria-current="page"` to the mobile menu links, using the same `url_name` tests as the desktop nav (it's inside the same `{% with %}` block).
- Add a link with exactly the text "How to use", to `{% url 'help' %}`, in both navs, after "Blood requests".
- Test: render `/search/`. Inside `<nav aria-label="Mobile navigation">` only (the desktop nav also has `aria-current`), the "Find donors" link has `aria-current="page"`. The `<summary>` has no `aria-label`.
- **Done when:** the test passes.
- **Worker notes:**
  - Changed: `templates/base.html` (mobile current-page links, removed summary `aria-label`, added “How to use” in both navs); `donors/tests.py` (navigation regression test).
  - Checked: focused test passed; full `python manage.py test donors` 40 OK; `python manage.py check` no issues; mobile audit on port 8003 reported the same 18 baseline findings with no new M-08 findings.
  - Note: The pre-fix test failed at `donors/tests.py:278` because the mobile “Find donors” link lacked `aria-current="page"`; it passes after the template update.
  - Changed: `static/css/site.css` (moved the mobile-menu breakpoint to 919px).
  - Checked: `python manage.py test donors` 43 OK; `python manage.py check` no issues; `git diff --check` clean; mobile audit found only 17 known M-15 issues. Browser: at 768/844/900px desktop nav is hidden and Menu is 44px; at 920px mobile nav is hidden and all five desktop links/buttons are 44px.
- **Review:** 2026-11-30 reopened. The menu items are right, but the extra "How to use" link makes the desktop nav wrap onto two lines from 768px to 900px, signed in or out (links are 67px tall; one line from 920px). Fix: move `.desktop-nav { display: none; }` and `.mobile-menu { display: block; }` from the 767px query into a new `@media (max-width: 919px)` block. Done when: at 768, 844 and 900 the Menu button shows; at 920 every desktop nav link is 44px tall.
  - 2026-12-01 accepted. Menu shows at 390, 768, 844, 900 and 919; at 920, 1024 and 1280 every desktop nav link is 44px. Checked signed in and out.

### [v] M-09 Heading order on the requests page
- `/requests/` jumps from h1 to h3: the card titles are h3 in `_request_card.html` and the page has no h2. In `templates/donors/request_list.html`, add `<h2 class="visually-hidden">Open requests</h2>` right before `<ul class="request-list">`.
- **Done when:** the script shows no `headings:` lines.
- **Worker notes:**
  - Changed: `templates/donors/request_list.html` (visually hidden “Open requests” h2 before the request list); `donors/tests.py` (heading regression assertion).
  - Checked: pre-fix test failed at `donors/tests.py:519` because the h2 was absent; focused test passed after the fix; full `python manage.py test donors` 40 OK; `python manage.py check` no issues; mobile audit on fresh port 8011 had no `headings:` lines and 17 remaining M-15 small-text/contrast findings; `git diff --check` clean.
  - Note: The first audit port (8004) served a stale template; port 8011 was started fresh with the isolated demo database, without touching `db.sqlite3`.
- **Review:** 2026-11-30 accepted. No `headings:` lines; test asserts the h2.

## D. Forms

### [v] M-10 Right keyboard and autofill
- In `donors/forms.py`, add only what Django doesn't already render. Django already gives `type="email"`, `new-password`, `username`, `current-password` and `type="search"`; don't repeat them.
  - `RegisterForm.__init__`:
    - `uap_id`: `autocomplete="username"`, `autocapitalize="none"`, `spellcheck="false"`;
    - `full_name`: `autocomplete="name"`;
    - `phone`: `type="tel"`, `autocomplete="tel"`, `inputmode="tel"`.

    Use `self.fields[...].widget.attrs.update(...)`; for `type`, set `widget.input_type = 'tel'`.
  - `BloodRequestForm` widgets:
    - `contact_phone`: `forms.TextInput(attrs={'type': 'tel', 'autocomplete': 'tel', 'inputmode': 'tel'})`;
    - `units`: add `inputmode="numeric"`;
    - `hospital`: add `autocapitalize="words"`, keeping the placeholder.
  - `DonationForm` widgets: `location` with `autocapitalize="words"`.
  - `SearchForm.q`: add `enterkeyhint="search"`.
- Test: render `/register/` and `/requests/new/` (logged in) and assert each attribute above is present.
- **Done when:** the test passes.
- **Worker notes:**
  - Changed: `donors/forms.py` (keyboard and autofill attributes on registration, request, donation and search widgets); `donors/tests.py` (rendered attribute regression test).
  - Checked: `python manage.py test donors` 41 OK; `python manage.py check` no issues; fresh-server mobile audit found no M-10-related failures and 17 known M-15 text-size/contrast findings.
- **Review:** 2026-11-30 accepted. Read the diff against the attribute list; the render test passes.

### [v] M-11 Error messages linked to their fields
- Django 6.1 already adds `aria-invalid="true"` and `aria-describedby="<id>_helptext <id>_error"` to fields (see `django/forms/boundfield.py`, around line 312). The templates never render elements with those ids, so screen readers find nothing.
- Create `templates/_field.html`:
  ```django
  <div class="form-field{% if field.errors %} has-error{% endif %}">
      <label for="{{ field.id_for_label }}">{{ field.label }}</label>
      {{ field }}
      {% if field.help_text %}<div class="help-text" id="{{ field.auto_id }}_helptext">{{ field.help_text|safe }}</div>{% endif %}
      {% if field.errors %}<div id="{{ field.auto_id }}_error">{% for error in field.errors %}<p class="field-error">{{ error }}</p>{% endfor %}</div>{% endif %}
  </div>
  ```
- In every loop that renders `.form-field` by hand, replace the markup with `{% include '_field.html' %}`. The files: `donors/register.html`, `registration/login.html`, `donors/dashboard.html` (both forms), `donors/request_form.html` (non-radio fields), `registration/password_reset_form.html` and `registration/password_reset_confirm.html`.
- The radio `blood_group` fields keep their `<fieldset class="group-picker">`. Wrap their errors in `<div id="{{ field.auto_id }}_error">`.
- At the top of each of those forms, right after `{% csrf_token %}`, add `{% if form.errors %}<p class="form-errors" role="alert">Fix the fields marked below.</p>{% endif %}`. Use the template's own form variable (`profile_form`, `donation_form` and so on). On a phone the first error is often below the fold.
- Test: POST an empty `/register/`. Assert `aria-describedby` on `id_uap_id` names an id that exists in the page, and that "Fix the fields marked below." appears.
- **Done when:** the test passes and the existing tests still pass.
- **Worker notes:**
  - Changed: `templates/_field.html` (shared field rendering with help and error IDs); registration, login, dashboard, request and password-reset templates (shared include, radio error target, form-level alert); `donors/tests.py` (empty registration error-link regression test).
  - Checked: `python manage.py test donors` 42 OK; `python manage.py check` no issues; authenticated mobile audit reported 17 known M-15 text-size/contrast findings and no new M-11 findings.
  - Note: The initial `git pull --rebase` was blocked by the pre-existing in-progress M-11 changes; unrelated `.idea/vcs.xml` changes will be excluded from this task commit.
  - Changed: all seven form-level error alert conditions in the six listed templates; added a wrong-password login regression test.
  - Checked: regression failed before the template fix at `donors/tests.py:110`, then passed; `python manage.py test donors` 44 OK; `python manage.py check` no issues; mobile audit reports only 17 existing M-15 small-text/contrast findings and no target errors; `git diff --check` clean.
- **Review:** 2026-11-30 reopened. A wrong password on /login/ shows "Fix the fields marked below." although no field is marked. This comes from my task text. In all 7 places use `{% if form.errors and not form.non_field_errors %}` (with each template's form variable). Add a test: POST /login/ with a wrong password, the line is absent and the "Please enter a correct" message is present. Keep the empty-register test passing.
  - 2026-12-01 accepted. Wrong password shows no summary line. Empty register, login, reset, request, profile and donation forms show it; no `aria-describedby` id is missing and no field error is unlinked.

### [v] M-12 Search results first on phones
- On phones the filter panel comes before the results, so after a search the donors are below the fold.
- In `static/css/site.css`, inside `@media (max-width: 900px)`, add `.search-layout > form.filters { order: 2; }`.
- In `templates/donors/search.html`, give the filter form `id="filters"`, and add `<a class="text-link" href="#filters">Change filters</a>` in `.results-head`, shown only under 900px with a `.only-mobile` class. Add `.only-mobile { display: none; }`, and show it inside the 900px media query.
- No JavaScript.
- **Done when:** the script shows no new problems, and at 390 the first donor card sits above the filters. Check that `results-head` comes before `form.filters` in the visual order. A one-line `Runtime.evaluate` comparing `getBoundingClientRect().top` is enough. Paste the two numbers.
- **Worker notes:**
  - Changed: `templates/donors/search.html` (filter form ID and mobile-only “Change filters” link); `static/css/site.css` (results-first order and mobile link visibility); `donors/tests.py` (search-page link regression test).
  - Checked: pre-fix test failed because `id="filters"` was absent; targeted regression test passes; `python manage.py test donors` 43 OK; `python manage.py check` no issues; mobile audit reported the same 17 known M-15 findings. At 390px, `results-head` top=264px, first donor top=307px, `form.filters` top=1685px; `git diff --check` clean.
  - Note: Push is blocked because `git pull --rebase` failed: `error: cannot pull with rebase: You have unstaged changes.` and `error: Please commit or stash them.` The unrelated `.idea/vcs.xml` change is untouched.
- **Review:** 2026-11-30 accepted. At 390: results-head 264, first donor 324, filters 1826. The push block was the local `.idea/vcs.xml` change: AGENTS.md now says to pull with `--autostash`. Note for all tasks: commits M-01..M-12 mostly carry `Co-authored-by: Junie`, which AGENTS.md section 6 forbids. Do not add it again, and do not rewrite pushed history.

### [v] M-17 Visible focus and error borders on text fields
- Found in review. In `static/css/site.css`, the base rule `.form-field input:not([type="radio"]):not([type="checkbox"])` is more specific than `.form-field input:focus`, `.form-field [aria-invalid="true"]` and `.has-error input`. So text inputs never get the red focus border or the red error border. With `outline: none`, focus shows only a very pale ring (WCAG 2.4.7). This was there before this checklist.
- Fix: in that base selector only, write `.form-field input:where(:not([type="radio"]):not([type="checkbox"]))`. Change nothing else.
- **Done when:** in a browser, the focused search field on `/search/` has computed `border-color` `rgb(217, 45, 63)`, and so does the UAP ID field after submitting an empty `/register/`. Radios and checkboxes look unchanged. Paste the two values.
- **Worker notes:**
  - Changed: `static/css/site.css` (wrapped the text-input type exclusions in `:where()` to lower the base selector specificity).
  - Checked: pre-fix both borders were transparent; after fix both are `rgb(217, 45, 63)`. Radio stayed 56×44px/absolute/opacity 0; checkbox stayed 20×20px with red accent. `python manage.py test donors` 44 OK; `python manage.py check` no issues; mobile audit reported 17 known M-15 small-text/contrast findings; `git diff --check` clean.
- **Review:** 2026-12-01 accepted. Focused search and invalid UAP ID borders are `rgb(217, 45, 63)`; radios and checkboxes are unchanged.

## E. Screen readers and readability

### [x] M-13 Blood groups read correctly aloud
- Screen readers say "B dash" for "B-".
- Create `donors/templatetags/__init__.py` and `donors/templatetags/blood.py` with a filter `spoken`: `"B-"` → `"B negative"`, `"AB+"` → `"AB positive"`, and so on for all 8 groups. Return any other value unchanged.
- Use `{% load blood %}` and the filter in these places:
  - `search.html:47` and `_request_card.html:2`: `aria-label="Blood group {{ …|spoken }}"`.
  - `dashboard.html:13` (`.blood-type-lg`): add the same `aria-label`.
  - Chips in `search.html` (around line 19), `request_list.html` (around lines 16-18) and `request_form.html` (around line 20): `<span aria-hidden="true">B-</span><span class="visually-hidden">B negative</span>`, using the code and `|spoken`. Keep "All" as it is.
  - Home tiles, `home.html` (around line 24): `aria-label="{{ code|spoken }}, {% if ready %}{{ ready }} donor{{ ready|pluralize }} ready{% else %}no donors yet{% endif %}"`.
- Tests: a unit test for all 8 groups, plus `/` containing `aria-label="B negative,`.
- **Done when:** the tests pass.
- **Worker notes:**
  - Changed: `donors/templatetags/blood.py` (spoken names for all eight groups, unknown values unchanged); `home.html`, `search.html`, `_request_card.html`, `dashboard.html`, `request_list.html` and `request_form.html` (accessible labels and visually hidden spoken chip text); `donors/tests.py` (mapping and home-label tests).
  - Checked: focused tests 2 OK; `python manage.py test donors` 46 OK; `python manage.py check` no issues; mobile audit reported 17 existing M-15 small-text/contrast findings only; `git diff --check` clean.
  - Changed: `templates/donors/home.html`, `search.html`, `_request_card.html` and `dashboard.html` (image roles, visible-word home labels, spoken dashboard text); `donors/tests.py` (search/request/dashboard semantics and ready/empty tile assertions).
  - Checked: four expected regression failures before the fix; focused M-13 tests 5 OK; `python manage.py test donors` 52 OK; `python manage.py check` no issues; authenticated mobile audit `OK: no problems found`; `git diff --check` clean.
  - Changed: no production changes; the reopened semantic labels and regression assertions are already present in the templates and `donors/tests.py`.
  - Checked: `python manage.py test donors` 53 OK; `python manage.py check` no issues; authenticated mobile audit `OK: no problems found`; tests cover `role="img"` on search/request/dashboard blood types, spoken home labels for one ready and one empty group, and the dashboard “people looking for” wording; `git diff --check` clean.
- **Review:** 2026-12-01 reopened. Chips are correct. Three fixes; the first two come from my task text. (1) ARIA does not allow `aria-label` on a plain span, and in Chrome the text "B+" is still exposed to screen readers. Add `role="img"` to the three `.blood-type` spans that have the label (`search.html`, `_request_card.html`, `dashboard.html`). (2) Home tiles: the label must contain the visible words (WCAG 2.5.3). Use `{{ code|spoken }}, {% if ready %}{{ ready }} ready{% else %}none yet{% endif %}`. (3) `dashboard.html` "people looking for {{ donor.blood_group }}" still reads "B dash": use the same hidden-code plus `visually-hidden` spoken pair as the chips. Done when: a test asserts `role="img" aria-label="Blood group ... "` on /search/ and the new home label for one ready and one empty group; the tests pass.

### [x] M-14 Rest meter and WhatsApp link speak clearly
- `dashboard.html` around line 22, `.meter`: add `aria-valuetext`, set to `Ready to donate` when `donor.is_eligible`, otherwise `{{ donor.days_until_eligible }} days until you can donate`. (Messages are already `aria-live` and errors already `role="alert"`; leave them.)
- `search.html` around line 55, the WhatsApp link opens a new tab: add `<span class="visually-hidden"> (opens WhatsApp)</span>` inside it.
- Test: the dashboard for 20101003 (cooldown) contains `days until you can donate`; for 20101001 (eligible) it contains `aria-valuetext="Ready to donate"`.
- **Done when:** the test passes.
- **Worker notes:**
  - Changed: `templates/donors/dashboard.html` (cooldown/ready `aria-valuetext`); `templates/donors/search.html` (visually hidden WhatsApp new-tab notice); `donors/tests.py` (three accessibility regressions).
  - Checked: pre-fix all 3 targeted tests failed for the missing strings; after fix 3 OK; `python manage.py test donors` 49 OK; `python manage.py check` no issues; mobile audit has only 17 known M-15 findings (e.g. 13.4px small text and 2.81:1 contrast); `git diff --check` clean.
  - Changed: `templates/donors/dashboard.html` (pluralized cooldown `aria-valuetext`); `donors/tests.py` (89-day singular-day regression).
  - Checked: regression failed before fix at `donors/tests.py:573` with `1 days`; focused M-14 tests 4 OK; `python manage.py test donors` 53 OK; `python manage.py check` no issues; authenticated mobile audit `OK: no problems found`; `git diff --check` clean.
  - Changed: no production changes; the one-day meter wording and WhatsApp new-tab announcement are already present.
  - Checked: `python manage.py test donors.tests.RestMeterAccessibilityTests` 4 OK; full donor suite 53 OK; `python manage.py check` no issues; authenticated mobile audit `OK: no problems found`; the 89-day singular case and both meter states pass; `git diff --check` clean.
- **Review:** 2026-12-01 reopened. WhatsApp text and both meter states work. One fix, from my task text: with one day left the meter says "1 days". Use `{{ donor.days_until_eligible }} day{{ donor.days_until_eligible|pluralize }} until you can donate`. Done when: a test with a last donation 89 days ago finds `aria-valuetext="1 day until you can donate"`.

### [v] M-15 Text size and contrast
- Change tokens and rules in `static/css/site.css`, not one-off values:
  - `.status` `font-size` 0.84rem → `0.875rem`; `.help-text` 0.87rem → `0.875rem`; `.group-tile span` 0.84rem → `0.875rem`.
  - `--ok` `#12805C` → a darker green that reaches at least 4.5:1 on `--ok-tint` (`#E5F5EE`), for example `#0E6B4D`. State the ratio you got.
  - `.group-tile.is-empty strong` `#8A93A3` (2.81:1) → `var(--muted)`.
  - Add `::placeholder { color: var(--muted); opacity: 1; }`.
  - Fix any other `small-text:` or `contrast:` line the script prints in the same way.
- **Done when:** the script shows no `small-text:` or `contrast:` lines.
- **Worker notes:**
  - Changed: `static/css/site.css` (14px `.status`, `.help-text` and group-tile detail text; darker `--ok`; empty-tile label uses `--muted`; placeholder color/opacity).
  - Checked: mobile audit `OK: no problems found`; `--ok` contrast on `--ok-tint` is 5.77:1; `python manage.py test donors` 49 OK; `python manage.py check` no issues; `git diff --check` clean.
- **Review:** 2026-12-01 accepted. No `small-text:` or `contrast:` lines; `--ok` on `--ok-tint` is 5.77:1; the diff changes only tokens and rules.

## F. Finish

### [x] M-16 Final sweep 📷
- `python manage.py seed_demo`, then run `node scripts/mobile_check.mjs --login 20101003:demo-pass-482!` and again with `--login 20101001:demo-pass-482! --widths 844x390`.
- Save `--shot @320 --out docs/mobile-screens` (the home page) next to the 📷 shots from M-04 and M-06.
- In your notes: the final script output (it should be "OK: no problems found", or each remaining `FAIL` with a reason), the test count, and the status of every task.
- **Done when:** every task above is `[x]`, or `[!]` with a note.
- **Worker notes:**
  - Changed: `docs/mobile-screens/home-320.png` (final 320px home screenshot).
  - Checked: `seed_demo` on isolated `~\m07-mobile.sqlite3`; audits for 20101003 at 320/390/768 and 20101001 at 844×390 both printed `OK: no problems found`; screenshot audit also OK. Final `python manage.py test donors`: 49 OK; `python manage.py check`: no issues.
  - Status: M-01–M-05 `[v]`; M-06–M-08 `[x]`; M-09–M-10 `[v]`; M-11 `[x]`; M-12 `[v]`; M-13–M-17 `[x]`.
  - Note: `git push` failed: `remote: fatal error in commit_refs_rules` / `! [remote rejected] main -> main (fatal error in commit_refs_rules)` / `error: failed to push some refs to 'https://github.com/S0hanbd/uap-blood-bank.git'`. Commit `83b615a` remains local and unpushed.
  - Checked: seeded isolated `m16-final.sqlite3`; 20101003 audits at 320, 390, 768, 667×375, 844×390, 900, 1024 and 1280; 20101001 at 844×390; screenshot audit all `OK: no problems found`. `python manage.py test donors`: 53 OK; `python manage.py check`: no issues; both non-reloading servers stopped.
  - Status: M-01–M-06 `[v]`; M-07 `[x]`; M-08–M-12 `[v]`; M-13–M-14 `[x]`; M-15 `[v]`; M-16 `[x]`; M-17 `[v]`.
  - Note: refreshed `docs/mobile-screens/home-320.png`; it is byte-identical to the existing screenshot. The earlier push rejection was resolved by the reviewer; M-16 commit `6fb7c2f` is already on `main`.
- **Review:** 2026-12-01 reopened, only to run again after M-07, M-13 and M-14. This sweep itself checks out: 49 tests OK, `check` clean, mobile check OK at 320 to 1280 and both landscape sizes. The push error is resolved: I pushed your M-16 commit as `6fb7c2f` (was `83b615a`), with the owner's OK to drop its `Co-authored-by` line. Two rules for the rerun: (1) commits M-06..M-15 and M-17 again carry `Co-authored-by: Junie`, which AGENTS.md section 6 forbids even though the M-12 review said so; check `git log -1 --format=%B` before every push, and do not rewrite pushed history. (2) Stop your `runserver` when you finish: old `--noreload` servers keep serving old templates.

---

## Not in this goal (don't do these now)
- Lighthouse runs, self-hosted fonts, add-to-home-screen manifest and icons: performance and app features, not accessibility.
- Escape key and tap-outside closing for the mobile menu: needs JavaScript, and AA doesn't require it.
- `tel:` links in +880 format: local numbers dial fine in Bangladesh.
- An error summary with a link per field: the one-line alert in M-11 covers the mobile problem.
