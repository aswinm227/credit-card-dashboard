# Security policy

Card Ledger handles sensitive financial data and is designed for a single user on a trusted machine.

## Reporting a vulnerability
Open a private security advisory on GitHub (Security tab, "Report a vulnerability"). Never post statements,
tokens or passwords in public issues.

## Design notes
- Binds to `127.0.0.1` by default. Do not expose it to the internet. For remote access use a VPN (WireGuard/Tailscale)
  or a reverse proxy with HTTPS, and set `CCD_SECURE_COOKIES=1`.
- Admin password: Argon2id. CSRF tokens on every POST. Login rate limiting. Strict CSP (no inline scripts).
- Bank PDF passwords, the OAuth client secret and the Gmail token are encrypted with a Fernet key in
  `instance/secret.key` (mode 0600). Anyone holding both the key and the database can read them.
- Statement PDFs are stored **decrypted** in the statements folder so they can be viewed. Use full-disk encryption.
- Standard backups contain no secrets; full backups are passphrase-encrypted.
- Logs never contain passwords, tokens or statement text.
- Limits: login rate limiting is in-memory and per process; the app is single-user.
