---
name: django-app-workflow
description: Use whenever creating a Django app or implementing a feature within one. Scaffold with Django's own management commands instead of assembling the standard folders and files by hand, and keep implementation changes inside the app unless the user explicitly authorizes project-wide configuration or environment changes.
---

# Django app workflow

## Purpose

Build Django apps the way Django expects: let Django generate the standard structure, then implement the requested feature in that app. Keep the project's environment and project-level configuration stable; an app should not silently expand the scope of a request into unrelated setup changes.

## Workflow

1. Locate the Django project root by finding `manage.py`. Read the relevant app files and project conventions before editing. Check whether a suitable app already exists so you do not create a duplicate.
2. For a new app in an existing project, run `python manage.py startapp <app_name>` from the directory containing `manage.py`. Let the command create the standard app files and folders; do not hand-build or replace that scaffold. Use the existing app if it already fits the request.
3. Use `django-admin startproject <project_name>` only when the user asks for a new Django project and the destination is not already a project. Never overwrite or re-scaffold an existing project.
4. Implement the requested behavior in the generated or existing app. Follow local conventions and keep changes within that app, including its models, views, forms, app-level URLs, templates, static assets, tests, and migrations when needed.
5. Run focused checks that fit the change and the available project setup. Do not install dependencies, activate or alter environments, run migrations against a database, or change configuration as an incidental part of app implementation.
6. Report any project-level step that is needed to make the app discoverable or reachable, such as adding it to `INSTALLED_APPS` or including its URLs in the root URL configuration. Ask before making that change unless the user has explicitly authorized it.

## Boundaries

- Do not edit environment files or variables, dependency manifests, project `settings.py`, the root URL configuration, middleware, deployment files, or other project-wide configuration unless explicitly requested or approved.
- Leave `admin.py` unchanged unless the user asks for Django admin integration.
- Keep URL patterns in an app-level `urls.py`; do not wire them into the project's root URL configuration without authorization.
- Avoid changing files outside the app merely to make a task appear fully wired. If the requested behavior depends on an excluded project-level change, finish the app-local work where practical and clearly name the remaining integration step.
- Preserve existing user changes and generated structure. Do not recreate an app or overwrite files to get a clean scaffold.