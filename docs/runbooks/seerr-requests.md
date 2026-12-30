# Seerr requests

Friends can sign in with Jellyfin at https://requests.tomythical.com. Administrators
can continue to use the private Tailscale URL https://seerr.ratfish-company.ts.net.

## Supported UI settings

- Set the application URL to `https://requests.tomythical.com` and enable
  Jellyfin sign-in for new users.
- Grant only `REQUEST` and `AUTO_APPROVE` (combined permission value `160`).
  Verify these permissions for existing users too.
- Set quotas to 10 movies and 5 TV seasons per rolling seven days; verify
  existing users have the intended quotas.
- Disable 4K requests and use the default Radarr and Sonarr servers.

## Traffic and verification

Public traffic flows through Caddy to the dedicated Tailscale ingress
`seerr-requests.ratfish-company.ts.net` on HTTPS port 443, using a narrow VPS
grant, then through HAProxy to `seerr:80`. Private access is unaffected.

After changes, manually verify Jellyfin sign-in, the intended permissions and
quotas, and the request interface. Do not submit a request that triggers a
download unless the download is intentional.

## Rollback

Remove the narrow VPS grant and revert the Caddy edge configuration before
changing DNS. Preserve protected DNS records; do not destroy them as part of
rollback. Verify private Tailscale access remains available.
