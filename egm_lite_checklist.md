# EGM-Lite Checklist — UAP Blood Bank in Django

> **BLUF:** Rebuild the blood donor finder as a single server-rendered Django app named `donors`, using Django's own login system, forms and database layer. Every rule is enforced on the server. This file stands alone: the spec below replaces the `inspiration/` code, and nothing gets copied from it.

---

## Decisions (defaults taken; the critique questions were not answered)

- **Phone visibility:** donor phone numbers are shown **only to logged-in users**.
- **Email:** a real email address is **required and unique** at registration, so password reset works. No made-up `@uap-bd.edu` addresses.
- **Area:** a **fixed list**: Dhanmondi, Green Road, Uttara, Mirpur, Mohammadpur, Farmgate, Gulshan, Banani.
- **Database:** SQLite for now. Hosting and PostgreSQL are out of scope `[⏳ ACK]`.
- **Time zone:** `Asia/Dhaka`. "Today" means `timezone.localdate()`. The original used UTC days, which roll over at 6 AM in Dhaka.
- **Front end:** Django templates plus one plain CSS file. No JavaScript framework, HTMX or Node. See [egm_lite_alternatives.md](egm_lite_alternatives.md).

## Spec (the original app's rules, ported)

**Models** (`donors/models.py`):
- `User(AbstractUser)`: `uap_id` is unique, digits only, 5–17 characters, and is the `USERNAME_FIELD`. Also `full_name`, unique `email`, and `phone` (validated as Bangladeshi `^(?:\+?880|0)?1[3-9]\d{8}$` or E.164 `^\+?[1-9]\d{1,14}$`).
- `DonorProfile`: one-to-one with `User`. Fields: `blood_group` (A+ A- B+ B- AB+ AB- O+ O-), `department`, `batch_name`, `area` (from the list above), `last_donation_date` (a date, may be empty), `is_hidden` (true/false).
  - `next_eligible_date = last_donation_date + 90 days`.
  - `is_eligible` is true when there is no date, or when today is on or after `next_eligible_date`.
- `Donation`: links to `DonorProfile`. Fields: `date` (a date), `location` (defaults to "UAP Blood Bank Center"). Total donations is a count of these rows and is never stored.
- `Confirmation`: links to the confirming `User` and to `DonorProfile`, with `date` defaulting to today. A database `UniqueConstraint(confirmer, donor, date)` blocks a second confirmation of the same donor on the same day.

**Rules (all on the server):**
- **Cooldown:** a donor can only record a donation when `is_eligible` is true. The date can't be in the future. Creating the `Donation` and updating `last_donation_date` happen together in one transaction (`transaction.atomic`).
- **Confirmation:** the user must be logged in and can't confirm themselves. Each user can make at most 2 confirmations per day, and the same donor can't be confirmed twice on the same day. The count check and the insert run in one transaction, and the unique constraint is the final guard against double clicks.
- **Search:** hidden donors are excluded. Blood group must match exactly ("ALL" means no filter). The search text `q` matches part of the name, UAP ID, department or area, ignoring case. Results show eligible donors first, then the oldest `last_donation_date`. 20 results per page.
- **Stats (home page):** total donations (count of all `Donation` rows), active users (count of active `User` rows), donors (count of visible `DonorProfile` rows).
- **Delete account:** a POST after a confirmation page deletes the `User`, and the profile, donations and confirmations go with it.

**Pages** (`donors/urls.py`):

| URL | Access | Purpose |
|---|---|---|
| `/` | anyone | Hero section, quick search (blood group + area → `/search/`), stats, how it works |
| `/search/` | anyone (phone numbers only when logged in) | Filter form and donor list with availability badge and "N confirmed today" |
| `/donors/<id>/confirm/` | logged in, POST only | Create a confirmation, then redirect back with a message |
| `/register/` | anyone | Create a `User`, log them in, redirect to the dashboard |
| `/login/`, `/logout/` (POST) | built-in `LoginView`/`LogoutView` | Log in with UAP ID and password |
| `/password-reset/…` | built-in `PasswordResetView` family | Reset by email (console email backend in development) |
| `/dashboard/` | `login_required` | Become a donor or edit the donor profile, record a donation, hide or show, delete the account |

## Tasks

Tier = who builds it, using tiered delegation. Check = `.venv\Scripts\python manage.py check` and `.venv\Scripts\python manage.py test donors`.

### Phase 1: Foundation (custom user before the first `migrate`)
- [ ] Create the `donors` app (`manage.py startapp donors`). It holds the whole feature set. *Tier: Opus.*
- [ ] [Bloodseream/settings.py](Bloodseream/settings.py): add `donors` to `INSTALLED_APPS`, set `AUTH_USER_MODEL = "donors.User"`, `TIME_ZONE = "Asia/Dhaka"`, `STATICFILES_DIRS = [BASE_DIR / "static"]`, `LOGIN_URL`, `LOGIN_REDIRECT_URL = "dashboard"`, `LOGOUT_REDIRECT_URL = "home"`. Read `SECRET_KEY`, `DEBUG` and `ALLOWED_HOSTS` from environment variables, with the current values as development fallbacks. *Tier: Opus.* This must land before any `migrate`, because the custom user can't be added later without resetting the database.
- [ ] `donors/models.py`: `User`, `DonorProfile`, `Donation`, `Confirmation` as specified, plus the first migration. *Tier: Sonnet. Opus reviews (auth and deletion).*
- [ ] `donors/admin.py`: register all four models. `User` uses `UserAdmin` with `uap_id` added. *Tier: Haiku.*
- [ ] `requirements.txt`: just `Django==6.1.3`, the version in the settings header. *Tier: Opus.*

### Phase 2: Rules and forms
- [ ] `donors/forms.py`:
  - `RegisterForm` (a `UserCreationForm` subclass: UAP ID, full name, email, phone, password + confirm).
  - `DonorProfileForm`.
  - `DonationForm` (rejects future dates and cooldown violations).
  - `SearchForm` (GET: `blood_group`, `area`, `q`).
  *Tier: Sonnet.*
- [ ] Confirmation logic as one function, `create_confirmation(confirmer, donor)` in `donors/models.py`. It raises `ValidationError` for self-confirmation, the daily limit and duplicates. *Tier: Sonnet. Opus reviews.*

### Phase 3: Views, URLs, templates
- [ ] `donors/views.py`: `home`, `search`, `confirm` (POST), `register`, `dashboard` (handles the donor profile, recording a donation, and hide/show), `delete_account` (GET shows the confirmation page, POST deletes). *Tier: Sonnet.*
- [ ] `donors/urls.py` + [Bloodseream/urls.py](Bloodseream/urls.py): include the app URLs and `django.contrib.auth.urls` for login, logout and password reset. *Tier: Haiku.*
- [ ] `templates/base.html`:
  - Sticky navbar and footer.
  - Messages block.
  - Navigation that works on mobile without JavaScript, using a `<details>` element below 768px.
  - Logout as a POST form.
  *Tier: Sonnet.*
- [ ] `templates/donors/home.html`, `search.html`, `dashboard.html`, `register.html`, `delete_confirm.html`, `templates/registration/login.html`, `templates/404.html`. Password-reset pages fall back to the admin's built-in `registration/` templates. *Tier: Sonnet.*
- [ ] `static/css/site.css`:
  - The original's color tokens: primary `hsl(210 100% 35%)`, accent `hsl(0 100% 64%)`, secondary `hsl(45 100% 50%)`, border `hsl(214.3 31.8% 91.4%)`.
  - Corner radius 0.5rem, 44px minimum tap targets, and a `prefers-color-scheme: dark` variant.
  *Tier: Sonnet.*
- [ ] Accessibility: every input has a `<label>`, form errors are shown next to their field, and focus outlines stay visible. *Tier: Sonnet, alongside the templates.*

### Phase 4: Tests (the check command)
- [ ] `donors/tests.py`, at least:
  - Cooldown boundary at day 89 and day 90.
  - Future donation date rejected.
  - Confirmation: self rejected, third confirmation of the day rejected, second same-donor same-day rejected, allowed again the next day.
  - Search: hidden donors excluded, blood group filter, `q` matching, eligible donors listed first.
  - Phone hidden from logged-out visitors.
  - `/dashboard/` redirects logged-out visitors.
  - Delete account cascades.
  - Registration rejects a non-digit UAP ID and a bad phone.
  *Tier: Sonnet.*
- [ ] Run `manage.py makemigrations --check`, `check` and `test donors`. All must pass. *Tier: Haiku.*

## Deferred empirical tests
- Send a real password-reset email once an SMTP account exists `[⚠️ UNVERIFIED]`.
- Test simultaneous confirmations on PostgreSQL if the database changes. SQLite handles one write at a time, so this can't happen there `[⏳ ACK]`.
- Manual mobile check of the navbar and search form at 375px width.

## Unverified risks
- `[⚠️ UNVERIFIED]` No email account or settings exist for production. Password reset only works through the console backend.
- `[⏳ ACK]` Hosting, PostgreSQL, `collectstatic` and HTTPS settings aren't planned yet.

## Out of scope (removed during critique)
- `appointments` table: no page used it.
- Separate API and the localStorage sessions: replaced by Django sessions.
- Blood-group compatibility matching: the original didn't have it.
- Admin roles beyond Django's `is_staff` and `/admin/`.
- Live search as you type: possible later with HTMX (option C).

---

### 🔍 Assumption Lifecycle Legend:
- `[⚠️ UNVERIFIED]`: Siloed external contract. Requires indisputable evidence to verify.
- `[⏳ ACK]`: Acknowledged assumption. Factual evidence unavailable; risk accepted and opaque-box empirical test strictly scheduled.
