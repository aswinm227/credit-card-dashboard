# Changelog

## 1.0.1
- Dedicated parsers rebuilt from real statements: ICICI Bank (Amazon Pay), IDFC FIRST Bank, SBI Card, Axis Bank (ACE).
  Fixes wrong totals/minimum due/due date, Dr/Cr and cashback-column mix-ups, and missing transactions.
- PDF text extraction removes doubled glyphs (fake-bold headers such as "SSTTAATTEEMMEENNTT").
- New date formats: "August 12, 2026" and "27/Dec/2026". Bank detection now counts mentions instead of taking the first hit.
- Cards can be matched on the last 2 digits when a bank (SBI) prints only those.
- Unlocking encrypted PDFs no longer crashes on files with damaged internal streams ("Unable to find 'endstream'"):
  falls back to a pages-only copy, then to pikepdf if installed, and otherwise reports a clear review reason.
- Statement page: new **Re-extract** button re-reads the original PDF of an already-imported statement (previously only shown for review items).
- Added start.sh, docs/DEPLOY.md (Apache, systemd, Google OAuth), and the service now runs start.sh.
- Gmail query: typing your own `after:` / `newer_than:` in the query replaces the automatic date filter.

## 1.0.0
- Initial release: Gmail sync (read-only), PDF unlock, text/OCR extraction, bank parsers, setup wizard, dashboard,
  review queue, payment tracking, reports (Chart.js, CSV, PDF), backup/restore.
