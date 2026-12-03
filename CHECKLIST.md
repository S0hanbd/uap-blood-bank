# Checklist: simpler login, admin approval and show password

**Goal:** members log in with their UAP ID **or** email and a password of at least 4 characters. An admin approves each new member before they see phone numbers (this replaces email confirmation). Every password box has a show button. The department list shows department names without school names.

**Worker:** read [AGENTS.md](AGENTS.md) first. **Reviewer:** Claude, using the `checklist-handoff` skill.

**Decided by the owner**
- Email stays: it is asked for on sign-up (still `@uap-bd.edu`), can be used to log in and to reset a forgotten password. Saved emails are **not** erased.
- No email confirmation. Admin approval is the only gate.
- Reuse the `User.email_verified` column as "approved". Do not rename it. Members who already have it set stay approved.

The earlier mobile checklist is in `docs/checklists/2026-12-03-mobile.md`; some of its tasks were never reviewed.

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

## Pages to test

`/register/`, `/login/`, `/dashboard/`, `/account/`, `/password_change/`, `/password-reset/`, the password reset confirm page, `/help/`, `/privacy/`, `/terms/`, `/requests/`, `/search/`.

## Checks that must pass

1. `python manage.py test donors`: all pass.
2. `python manage.py check`: no issues.
3. `python manage.py makemigrations --check --dry-run`: no changes.
4. `node scripts/mobile_check.mjs --login 20101003:demo-pass-482!`: no new `FAIL` lines.

**Tests for removed features:** tasks here remove email confirmation. You may delete or rewrite only tests of the behaviour a task removes or changes. List each one by name in your notes. Move any other assertion those tests made into a new test.

---

## A. Baseline

### [x] L-01 Baseline, no code changes
- Run the four checks and record the results, including any `FAIL` lines that already exist.
- **Done when:** results are in the notes.
- **Worker notes:**
  - Changed: none.
  - Checked: `python manage.py test donors` — 197 tests OK; `python manage.py check` — no issues; `python manage.py makemigrations --check --dry-run` — no changes; `node scripts/mobile_check.mjs --login 20101003:demo-pass-482!` — `OK: no problems found` (0 `FAIL` lines).
- **Review:**

## B. Small changes

### [x] L-02 Department names without school names
- **Wrong:** `DEPARTMENT_CHOICES` in `donors/models.py` groups departments under "School of ..." headings.
- **Fix:** make it a flat list of the same 8 `(value, label)` pairs in the same order. Values must not change. Add the choices-only migration (no data change). Search the repo for `DEPARTMENT_CHOICES` and fix any code that expects groups. No department field on sign-up or login: it stays in the donor profile form.
- **Done when:** a test shows the profile form's department field has no `<optgroup>` and no "School of", and an existing saved value still validates.
- **Worker notes:**
  - Changed: `donors/models.py` (`DEPARTMENT_CHOICES` flattened); `donors/migrations/0017_alter_donorprofile_department.py` (choices only); `donors/tests.py` (rewrote `test_departments_are_the_eight_uap_ones_grouped_by_school` as `test_departments_are_flat_and_existing_saved_values_remain_valid`).
  - Checked: focused department tests 2 OK; `python manage.py test donors` — 197 tests OK; `python manage.py check` — no issues; `python manage.py makemigrations --check --dry-run` — no changes; mobile check — `OK: no problems found`.
- **Review:**

### [ ] L-03 Show password button
- **Fix:** new `static/js/show-password.js`, loaded with `defer` from `templates/base.html`. For every `input[type="password"]` it adds a `<button type="button">` right after the input with the text "Show password". Pressing it switches the input between `password` and `text` and the text between "Show password" and "Hide password". Style it in `static/css/site.css` with existing tokens, at least 44 px tall, with a visible focus ring. No inline script, no library. Without JavaScript the forms work as before. The Django admin is out of scope.
- **Done when:** the button works on login, register (both boxes), password change and reset confirm, by keyboard too; a test shows the script tag is on `/login/`. Say in the notes how you checked the toggle in a real browser.
- **Worker notes:**
- **Review:**

## C. Approval and login

### [ ] L-04 Admin approval replaces email confirmation
- **Fix:**
  - `donors/models.py`: give `email_verified` the `verbose_name` "approved" (migration, no data change).
  - `donors/admin.py`: add actions "Approve selected accounts" and "Remove approval" (permission `change`; skip staff, like `_set_active`). Rename the `DonorProfileAdmin` column "Email confirmed" to "Approved". The user list already filters on this field.
  - `donors/views.py`: `register` sends no email and says "Your account has been created. An admin needs to approve it." `account` no longer resets `email_verified` or sends mail when the email changes. Replace each "Confirm your email first." with "An admin needs to approve your account first."
  - `templates/donors/dashboard.html`: in this task, remove the resend form (it reverses `confirm_email_resend`, so leaving it gives a 500) and change the notice to "An admin needs to approve your account before you appear in search and see phone numbers."
  - Remove `confirm_email`, `confirm_email_resend`, their URLs, `send_confirmation`, and the three `templates/registration/confirm_email*` files. Keep `send_report_notice` and password reset.
- **Keep:** every existing `email_verified` / `can_see_contacts` check. Unapproved members see no phone numbers, are not listed in search, and cannot post requests.
- **Done when:** tests show a new account is unapproved and sees no phone numbers; after the admin action it does; changing email keeps approval; staff are skipped by the actions; an unapproved user gets 200 on `/dashboard/`.
- **Worker notes:**
- **Review:**

### [ ] L-05 Wording for approval
- **Fix:** replace "confirm your email" wording in `templates/donors/dashboard.html` (what L-04 left), `templates/donors/_request_card.html`, `register.html`, `account.html`, `templates/registration/login.html`, `templates/pages/help.html`, `privacy.html`, `terms.html`. Say that an admin approves new accounts. Help and login must say members can use UAP ID or email. Do not claim emails are verified anywhere (privacy.html line 49 does).
  - Also: the note help text "Only confirmed members see this." in `donors/forms.py` becomes "Only approved members see this."; "Confirmed members see phone numbers" in `templates/donors/home.html` becomes "Approved members see phone numbers"; `templates/registration/password_reset_complete.html` says "UAP ID or email"; `README.md` says "approved members".
  - Use these phrases, and update the tests that assert the old ones: "Approved members" in place of "Members with a confirmed email", and "an admin approves your account" in place of "confirm your address".
- **Done when:** searching `templates/`, `donors/forms.py` and `README.md` for "confirm" finds nothing about email or confirmed members, and `PolicyWordingTests` and a new test of the dashboard notice pass.
- **Worker notes:**
- **Review:**

### [ ] L-06 Log in with UAP ID or email
- **Fix** (`donors/forms.py`, `LoginForm` only; the admin login is unchanged):
  - Add `LoginForm.__init__`. Call `super().__init__` **first**: `AuthenticationForm.__init__` resets the length to 17 (from `uap_id`), so a field override alone does nothing. Then set on `self.fields['username']`: label "UAP ID or email", `max_length = 254`, widget `maxlength` "254", `autocomplete="username"`, `autocapitalize="none"`.
  - Set `error_messages['invalid_login']` to "Enter a correct UAP ID or email and password. Passwords are case-sensitive." (keep the other inherited messages).
  - If the value contains `@`, look up `User` by `email__iexact` and replace the value with that user's `uap_id` **before** `RateLimitMixin.clean` builds its keys, so ID and email share one limit. An unknown email goes through unchanged and gets the normal "wrong details" error.
  - `RegisterForm.clean_uap_id` rejects a UAP ID containing `@`.
- **Done when:** tests cover login by ID, by email in another letter case, an email longer than 17 characters, `maxlength="254"` in the rendered input, unknown email (asserting the new message), wrong password, and 5 failures split between ID and email causing the lock.
- **Worker notes:**
- **Review:**

### [ ] L-07 Limit guesses per account
- **Why:** passwords can now be 4 characters, and the current limits are per IP address only.
- **Fix:** in `RateLimitMixin.clean` add a third key per account name (lowercased UAP ID, after L-06 mapping), 20 failed attempts per hour from all addresses together. When this key refuses, the message is "Too many attempts. Try again in an hour."; the other two keys keep their 15-minute message. A successful login gives its attempt back, as now. Use each key's own window with `reserve` and `release`.
- **Done when:** a test shows 20 failures from different IPs lock the account with the one-hour message, and the existing rate-limit tests pass unchanged.
- **Worker notes:**
- **Review:**

### [ ] L-08 Passwords of at least 4 characters (after L-07)
- **Fix:** set `min_length` to 4 in `AUTH_PASSWORD_VALIDATORS` (this task allows editing `Bloodseream/settings.py` for that block only). Any characters are allowed. Add a small validator in `donors/` that requires 8 characters when the user has `is_staff` or `is_superuser`, and add it to the same list. It needs `validate(password, user=None)`, which does nothing when `user` is `None`, and `get_help_text()` returning "Staff accounts need at least 8 characters." (Django calls it on the password pages; without it they crash). Update any text that says 8 characters.
- **Note:** `createsuperuser` does not pass `is_staff` to validators, so it will not enforce 8. Do not work around it; say so in the notes.
- **Making a member staff** does not re-check their password. Add no code for this. Add to `README.md`: "Set a new password (8 characters or more) for anyone before making them an admin."
- **Done when:** tests show a member can register with `ab1!`, 3 characters fails, and a staff user cannot change to a 4-character password.
- **Worker notes:**
- **Review:**

## D. Finish

### [ ] L-09 Tests for everything above
- Check each "Done when" has a test in `donors/tests.py`; add what is missing. List every removed or rewritten test.
- **Done when:** `python manage.py test donors` passes.
- **Worker notes:**
- **Review:**

### [ ] L-10 Final sweep and handoff
- Run the four checks. With the server running, go through: register, try to see a phone number (blocked), approve in admin, see it, log in by email, reset a password, press every show button.
- **Done when:** the results of each step are in the notes.
- **Worker notes:**
- **Review:**
