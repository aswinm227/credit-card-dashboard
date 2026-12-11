# Architecture

```
Gmail API -> sync_service -> statement_service -> pdf_service (decrypt / text / OCR)
                                  |                     |
                                  v                     v
                             parsers/*   <----   passwords (templates, encrypted)
                                  |
                                  v
       SQLAlchemy models (SQLite) -> Flask routes + Jinja templates -> Chart.js reports
APScheduler jobs: gmail_sync, auto_backup (re-scheduled live when settings change)
```
- `app/routes/`: auth + setup wizard, dashboard/statements/reports, settings (shared by wizard and Settings pages).
- `app/services/`: settings store, pipeline, sync, backup, reports, categorizer.
- `app/parsers/`: one module per bank; shared label-driven engine in `base_parser.py`.
- `app/security/`: Fernet encryption, Argon2 hashing, rate limiting, safe redirects.
- Run a **single process**: the scheduler and the sync lock live in memory.
