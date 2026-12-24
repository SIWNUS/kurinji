# Deployment guide

## What you need

- A Linux server with Docker and Compose. For 2,000 employees: 4 processors, 8 GB memory, 60 GB disk. For 10,000: 8 processors, 32 GB, and raise `WEB_WORKERS`, `WORKER_PROCESSES` and `PG_SHARED_BUFFERS`. These sizes are estimates; only 2,000 people were measured.
- A domain name that points to the server, with ports 80 and 443 open.
- A mail account for sending.

## First installation

1. Copy the code to the server and run `cp .env.example .env`.
2. Fill in `.env`. Make each secret with `openssl rand -base64 32`. **`FIELD_ENCRYPTION_KEYS` must also be kept somewhere else**: without it nobody can read bank, PAN or UAN values, not even from a backup.
3. Start: `docker compose -f compose.prod.yml up -d --build`
4. Read the setup code: `docker compose -f compose.prod.yml logs setup`
5. Open `https://your-domain`, choose **Set up my company** and create the first account. Turn on two-step sign-in for it under **Account**.

Leave `DEMO_DATA=0` on a live installation, and never set `DEMO_MODE`: with it anyone can sign in as the demo accounts.

Phone notifications: `docker compose -f compose.prod.yml run --rm --no-deps api python manage.py push_keys`, copy both lines into `.env`, and start again.

## Health

`docker compose -f compose.prod.yml ps` shows a state for each part. `https://your-domain/api/health/` answers 200 when the database and Redis respond; point your monitoring at it.

## Backup

```
FILE=compose.prod.yml KEEP_DAYS=30 scripts/backup.sh /mnt/backup
```

Both databases and all files, checked after writing. Run it every night from cron, copy the folder to another place, and encrypt that copy. For example: `30 2 * * * cd /srv/hrms && FILE=compose.prod.yml KEEP_DAYS=30 scripts/backup.sh /mnt/backup`

## Restore

```
FILE=compose.prod.yml scripts/restore.sh /mnt/backup/20260401-023000
```

It checks the files, asks you to type RESTORE, loads into a new database first, and only then replaces the current one. Practise this on a test server before you go live, and twice a year.

## Update

1. Make a backup.
2. `git pull`
3. `docker compose -f compose.prod.yml up -d --build`. The setup step changes the tables first; the rest starts after it.
4. To go back: check out the earlier version and restore the backup. Table changes are not undone by themselves.

## Gate cameras

The `cameras` service reads the RTSP streams; it uses almost nothing while there are no cameras. The server must reach each camera, usually on TCP port 554. If the server is outside the site, connect the site with a VPN. **Never open a camera to the internet.** RTSP sends the video unencrypted unless the camera offers `rtsps://`.

One program looks at about four pictures a second when one person is in view, and fewer in a crowd, measured on a 4-processor test server. That is about two busy cameras. For more, set `CAMERA_PROCESSES`; each needs a processor core. Use a stream of about 1280 by 720.

## Changing the encryption key

Put the new key first and keep the old one after a comma: `FIELD_ENCRYPTION_KEYS=new,old`. New values use the new key. Keep the old key as long as old values or backups exist.

## Security settings already in place

HTTPS only with secure cookies, protection against forged requests, content security policy, limits on sign-in attempts, files behind permission checks, programs that run without root rights. The database and Redis are not reachable from outside. `TRUSTED_PROXY_COUNT=2` fits the supplied setup (Caddy and nginx); change it if you put another proxy in front, or attempts will be counted against the wrong address.

## Company sign-in

Register the product with your identity provider: return address `https://your-domain/api/auth/oidc/callback/`, scopes `openid email profile`. Put issuer, client ID and secret in `.env`. It matches people who already have an account by verified email; it never creates accounts.

## Job boards

Submit `https://your-domain/careers/sitemap.xml` once in Google Search Console. See [Integrations](INTEGRATIONS.md).
