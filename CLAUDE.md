# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is "teensy", a Django-based URL shortener service (similar to tinyurl.com). It generates short URLs by hashing the original URL with SHA256 and truncating to base64. The service uses SQLite as its database and includes reCAPTCHA protection for public submissions.

## Development Commands

This project uses [`just`](https://just.systems/) for task automation. All commands should be run via `just`:

- `just runme` - Complete dev setup: runs migrations, tests, collects static files, and starts dev server on 127.0.0.1:8000
- `just test [options]` - Run pytest tests with `--exitfirst --failed-first --create-db`
- `just test -k test_name` - Run a specific test
- `just migrate` - Run makemigrations and migrate
- `just manage <command>` - Run any Django management command (e.g., `just manage shell`)
- `just sync` - Sync local SQLite database with legacy DynamoDB data
- `just prod` - Deploy to production (requires Docker context setup)

For production mode: `just flavor=prod runme`

## Package Management

Uses `uv` for Python package management:
- Dependencies defined in `pyproject.toml`
- Lock file: `uv.lock`
- Virtual environment: `.venv/`
- Install/sync: `uv sync` (called automatically by `just` recipes)

## Project Structure

### Django Configuration
- `project/` - Django project settings
  - `base_settings.py` - Shared settings for all environments
  - `dev_settings.py` - Development settings (DEBUG=True)
  - `prod_settings.py` - Production settings (DEBUG=False)
  - Settings controlled via `DJANGO_SETTINGS_MODULE` environment variable

### Main Application
- `app/` - Main Django app containing all URL shortening logic
  - `models.py` - `ShortenedURL` model (fields: short, original, created_at)
  - `views.py` - Core logic for shortening/lengthening URLs
  - `forms.py` - Form validation for URL input
  - `converters.py` - Custom URL converter for hash patterns
  - `middleware.py` - Custom middleware (including NoIndex for search engines)
  - `management/commands/` - Management commands:
    - `sync-ddb-data.py` - Sync with legacy DynamoDB (backup mechanism)
    - `backup-db-to-s3.py` - S3 backup functionality

### Key Files
- `justfile` - Task automation recipes
- `manage.py` - Django management script
- `db.sqlite3` - SQLite database (gitignored)
- `docker-compose.yml`, `Dockerfile` - Docker deployment configuration

## Architecture Notes

### URL Shortening Algorithm
- Short codes are generated via SHA256 hash of the original URL
- Hash is base64-encoded, with `+` and `/` removed for URL safety
- Truncated to `settings.HASH_LENGTH` (10 characters)
- Implementation in `views._enhashify()` must stay in sync with `converters.HashConverter`
- Same input URL always generates the same short code (idempotent)

### Authentication & Security
- Public submissions protected by Google reCAPTCHA
- Whitelisted IP access for "rudybot" (a specific IRC bot) via `settings.RUDYBOT_IP_ADDRESSES`
- Backwards-compatible GET endpoint at `/shorten-/` for rudybot (bypasses reCAPTCHA for whitelisted IPs)
- Standard POST endpoint requires reCAPTCHA validation
- Set `settings.RECAPTCHA_BACKDOOR = True` in tests to bypass reCAPTCHA

### Secrets Management
- Secrets loaded from files defined via environment variables:
  - `DJANGO_SECRET_KEY_FILE` - Django secret key
  - `RECAPTCHA_SECRET_FILE` - Google reCAPTCHA secret
- Helper function: `base_settings.get_secret(secret_name)` checks both `{SECRET}_FILE` and `{SECRET}` env vars
- Default secret location: `~/.config/info.teensy.teensy-django/`
- Docker secrets in `/run/secrets/` for AWS credentials

### URL Pattern
- Homepage: `/`
- Shorten: `/shorten-/` (POST with form data, or GET for whitelisted IPs)
- Lengthen/redirect: `/<short>/` (custom `hh` converter validates hash format)
- Admin: `/admin/`

### Testing
- Uses `pytest-django`
- Tests in `app/tests.py`
- Database automatically created/destroyed for tests
- `settings.RECAPTCHA_BACKDOOR = True` fixture to bypass reCAPTCHA in tests

### Database
- SQLite primary database (`db.sqlite3`)
- Legacy feature: syncs with DynamoDB for backup purposes (command: `sync-ddb-data`)
- Model: `ShortenedURL` with `short` as primary key (not auto-increment)

### Deployment
- Production runs via Docker Compose with gunicorn
- Uses whitenoise for static file serving
- nginx reverse proxy configuration expected in production
- Git commit info displayed in UI via `.git-post-checkout-info` file
