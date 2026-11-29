# EGM Stage 9: codebase details review of CHECKLIST.md

Reviewer: egm-codebase-details (single pass). The reviewer is read-only, so the orchestrator saved this from its hand-back. Every cited location was read. The installed Django is 6.1.3.

Counts: 0 Blocker, 7 Major, 6 Nit.

## Major
- **C-01 (M-12, AGENTS.md).** `django/forms/boundfield.py:295-315` already adds `aria-invalid="true"` on errors. It also adds `aria-describedby="{auto_id}_helptext {auto_id}_error"` when a field has help text or errors, but skips fieldset widgets (RadioSelect). No template renders elements with those ids, so the attribute dangles today. Fix: render containers with exactly `{{ field.auto_id }}_error` and `{{ field.auto_id }}_helptext`, and never set `aria-describedby` in widget attrs.
- **C-02 (M-11).** Already the default:
  - `type=email`, from the EmailField;
  - `new-password` on `password1` and `password2`, from UserCreationForm;
  - `username` and `current-password` on login;
  - `type=search` on `q`.

  Drop those rows. `type="tel"` needs a widget change on both phone fields.
- **C-03 (M-16).** `.messages` is already `aria-live="polite"`, and `role="alert"` is already used for errors only (base.html:60-62). Only `aria-valuetext` is new (dashboard.html:22).
- **C-04 (M-15).** "Blood group" aria-labels exist only at search.html:47 and _request_card.html:2. Missing:
  - dashboard.html:13 (`.blood-type-lg`);
  - the chips in request_list.html:16-18, search.html:19 and request_form.html:20;
  - the home tiles (home.html:24-27).

  Reuse `.visually-hidden`.
- **C-05 (M-06).** `.text-link` is already 44px. `.button-small` is 42px and is missing from the list; it covers Call, WhatsApp, Confirm, Mark fulfilled, Cancel and pagination. `.footer-links a` at 36px is confirmed.
- **C-06 (M-17).** The search donor cards are fine (under h2). The real h1-to-h3 skip is `_request_card.html:4` on request_list.html, which has no h2.
- **C-07 (M-20).** `whatsapp_number` is on User only. Share the normalising helper, and cover the 10-digit `1712345678` case.

## Nit
- **N-01 (M-02).** There is no UAP ID in the footer. The other selectors exist.
- **N-02 (M-07).** Also `.button-ink:hover`, `.button-outline:hover` and `.group-tile:hover span`. `:active` states already exist.
- **N-03 (M-09).** The `with url_name` block covers both navs. The test must scope to the mobile nav.
- **N-04 (M-13).** Every SearchForm field has `required=False`. Decide whether GET filters get "(optional)".
- **N-05 (M-23).** It omits M-13 and M-14.
- **N-06 (Pages to test).** The follow-on reset URLs are `/password_reset/done/`, `/reset/<uid>/<token>/` and `/reset/done/`; `/password-reset/` is an alias. 500.html is standalone.

Not checked: the filter panel height, contrast ratios, Lighthouse.
