# Contributing

1. `make dev`, then `make test` and `make lint`.
2. Use only synthetic data in tests. Never commit real statements, tokens or passwords.
3. New bank parser: subclass `BaseParser` in `app/parsers/`, set `identifiers` and `extra_labels`, register it in
   `app/parsers/__init__.py`, and add a synthetic-text test. Keep patterns label-based; real layouts change.
4. Schema changes need an Alembic migration: `CCD_SKIP_MIGRATE=1 flask --app app:create_app db migrate -d migrations`.
