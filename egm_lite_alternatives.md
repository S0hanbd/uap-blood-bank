# Alternatives Considered — UAP Blood Bank rebuild in Django

> **BLUF:** Build it with Django's own pages (templates, forms, auth, ORM) and a little plain CSS that reuses the original HSL colors. A separate API plus a React front end would double the code and keep the main problem of the original: rules were enforced in the browser, so anyone could get around them.

---

## Alternatives Considered

### A. Server-rendered Django (recommended)
- Django templates, `ModelForm`s, `django.contrib.auth` and its built-in password-reset views, and the ORM.
- One plain `static/css/site.css` that copies the original's colors (blue 210 100% 35%, red accent 0 100% 64%, gold 45 100% 50%). No Node build step.
- Every rule (90-day cooldown, confirmation limits, hide/show) lives in models and views, so the browser can't skip them.
- Cost: no instant search as you type. A GET form that reloads the page covers the same need.

### B. Django REST Framework API + React SPA (a copy of the original's shape)
- Reuses the original's look almost one-for-one.
- Cost: two codebases, CORS, JWT or session token handling, a Node toolchain, and adding `djangorestframework`. That is roughly double the work for the same features.

### C. Option A plus HTMX for live search and inline confirm
- Smaller than B, but adds a dependency for convenience only. Leave it until users ask for live search.
