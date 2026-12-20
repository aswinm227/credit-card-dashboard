# Serving at https://example.com/card with Apache (full guide: [DEPLOY.md](DEPLOY.md))

Enable modules once: `a2enmod proxy proxy_http headers rewrite ssl && systemctl reload apache2`

Inside the HTTPS `<VirtualHost>` for example.com:

```apache
RedirectMatch ^/card$ /card/

<Location "/card/">
    ProxyPass        http://127.0.0.1:8080/
    ProxyPassReverse http://127.0.0.1:8080/
    RequestHeader set X-Forwarded-Proto "https"
    RequestHeader set X-Forwarded-Host  "example.com"
    # Optional extra protection: restrict by IP or add HTTP basic auth here.
    # Require ip 203.0.113.0/24
</Location>
```
`mod_proxy` adds `X-Forwarded-For` automatically; the app needs it to tell real clients apart (setup token gate,
login rate limiting).

App settings (already the defaults in `deploy/card-ledger.service` and `compose.yaml`):
`CCD_URL_PREFIX=/card`, `CCD_BEHIND_PROXY=1`, `CCD_SECURE_COOKIES=1`.

**Google OAuth redirect URI** to register: `https://example.com/card/settings/gmail/callback`
(also shown on the wizard's Gmail step). Add `example.com` as authorised domain on the consent screen if Google asks.

**Security notes**
- Keep port 8080 bound to 127.0.0.1 (firewall it). `CCD_BEHIND_PROXY=1` trusts forwarded headers, so a directly
  reachable port would let anyone spoof their address.
- This holds financial data on a public website. Strongly consider also protecting `/card/` with Apache basic auth,
  an IP allow-list, or a VPN, in addition to the app's own login.
- First-time setup from the internet needs the token: `journalctl -u card-ledger | grep "Setup access token"`
  (Docker: `docker compose logs card-ledger | grep "Setup access token"`).
