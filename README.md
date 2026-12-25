# Hostral

Australian web hosting for small business, built on a Synergy Wholesale reseller
account. Customers buy hosting, domains, mailboxes, SSL and cloud storage;
the server behind the site charges the card and builds what they bought.

```
 browser ──POST /orders──►  server/  ──►  Stripe Checkout
                               ▲                │
                               │          customer pays
                               │                │
                      POST /webhooks/stripe ◄───┘
                               │
                               ├──► Synergy Wholesale   cPanel account, domain
                               └──► Backblaze B2        bucket + scoped key
```

## What's here

| Path | What it is |
| --- | --- |
| `index.html` | The whole site: shopfront, customer area and admin. One file, no build step. |
| `server/` | The provisioning service. Prices the order, charges it, builds it. |
| `server/drive.py` | Hostral Drive: a Nextcloud sign-in per storage customer, files in B2. |
| `brand/` | Logo, dark variant and favicon as SVG. |

## The rule everything follows

**Payment first, provisioning second.** Nothing is created at a supplier until
Stripe confirms the money arrived, and the confirmation is only believed if its
HMAC signature verifies. A forged webhook, a replayed old one or a tampered
body all build nothing.

**Prices come from the server, never the browser.** Whatever price the page
posts is discarded and the order is re-priced from `server/catalogue.py`. That
field is the first one an attacker edits.

## Running the site

`index.html` is self-contained — open it, or upload it to any cPanel account.
Out of the box it records orders for provisioning by hand, which is a fine way
to run the first few weeks. To connect the server, paste its address into
**Admin → Infrastructure → Order server**.

## Running the server

On a fresh Ubuntu 22.04 or 24.04 box:

```bash
sudo bash server/install.sh api.hostral.com.au hostral.com.au
```

The first name is the order server. The second is optional: give it and the
public website is served from the same box, so one command leaves you with a
site that sells and a server that provisions. Point A records for both at the
server first.

It installs the service, asks for the Synergy, Stripe and Backblaze keys on the
server itself, writes them to a root-only file, configures nginx, gets a TLS
certificate and starts everything. Point the A record at the box first.

To try the whole pipeline with no accounts and no money:

```bash
cd server
SYNERGY_DRY_RUN=1 STRIPE_DRY_RUN=1 DRIVE_DRY_RUN=1 python3 test_orders.py  # 72 checks
SYNERGY_DRY_RUN=1 python3 test_provision.py                                # 19 checks
```

## Drive

Storage customers get a sign-in, not an API key. One Nextcloud instance with
its primary storage in a Backblaze bucket; one user per customer, with the
quota they bought. Nextcloud keeps them apart and enforces the quota, so
there is no per-customer bucket to create or meter.

```bash
sudo bash server/install-drive.sh drive.hostral.com.au
```

Run it after `install.sh`, on the same box. Object Lock must be OFF on that
bucket — Nextcloud rewrites objects. `b2.py` still serves raw object storage
for backup customers, which is where Object Lock belongs.

## Plans

Resources are bought from Synergy at a $3.00 disk base plus $0.50/GB, $1.00/GB
of memory and $1.00 per 100% CPU. Plan names in `server/catalogue.py` must match
the plan names in the Synergy account exactly — the API matches on the name and
is case sensitive.

| Plan | Disk | RAM | CPU | Cost | Price | Margin |
| --- | --- | --- | --- | --- | --- | --- |
| Starter | 5 GB | 1 GB | 100% | $7.50 | $14.95 | 50% |
| Essential | 20 GB | 2 GB | 200% | $17.00 | $39 | 56% |
| Business | 50 GB | 4 GB | 400% | $36.00 | $89 | 60% |
| Pro | 100 GB | 8 GB | 1000% | $71.00 | $199 | 64% |

Microsoft 365 is deliberately absent: Synergy's wholesale for Business Basic is
$12.47 against Microsoft's own $11.55 inc GST sold direct to the customer, so
the line cannot be sold at a profit.

## Secrets

None are in this repository and none belong here. The Synergy API key registers
domains against a prepaid balance and the Stripe secret key charges cards; both
live only in `/etc/hostral.env` on the server, mode 600, owned by root.

## Photographs

The site's photographs are not in this repository. They live on the server in
`/var/www/hostral/vendor/photos/` (backup: `/opt/hostral-photos/`) and the
deploy command never removes them. All six are free-licence photos from
Unsplash, fetched as 1600px WebP:

| File | Unsplash photo id |
|---|---|
| servers.webp | photo-1558494949-ef010cbdcc31 |
| sydney.webp | photo-1506973035872-a4ec16b8e8d9 |
| desk.webp | photo-1499750310107-5fef28a66643 |
| team.webp | photo-1522071820081-009f0129c71c |
| shop.webp | photo-1753351052363-53ce102830eb |
| hands.webp | photo-1516321318423-f06f85e504b3 |

## Handover: state on 25 December 2026

Live at hostral.com.au (site), api.hostral.com.au (order server) and drive.hostral.com.au (Drive), all on one
Hostinger VPS (`srv2295667.hstgr.cloud`, Ubuntu 24.04, 2 CPU, 8 GB). Code on the server is `/opt/src` (this
repository), copied to `/opt/hostral` (server) and built to `/var/www/hostral` (site).

### Deploy

    cd /opt/src && git pull -q && cp -f server/*.py /opt/hostral/ && cp -rf vendor/. /var/www/hostral/vendor/ \
      && python3 server/build_public.py index.html /var/www/hostral/index.html https://api.hostral.com.au >/dev/null \
      && systemctl restart hostral

Before deploying, run `HOSTRAL_NO_WATCHERS=1 python3 server/test_orders.py`, `test_accounts.py` and
`test_provision.py`. All three must pass.

### What runs where

| Thing | Where | Notes |
|---|---|---|
| Order server | systemd unit `hostral`, gunicorn, 2 workers, `--timeout 120` | Logs: `journalctl -u hostral` |
| Database | `/var/lib/hostral/provision.db` (SQLite) | Copied daily to `/var/backups/hostral`, kept 30 days |
| Settings and keys | `/etc/hostral.env`, root only | Never in this repository |
| Drive | Docker, `/opt/hostral-drive` | Document editor built in (two extra apps) |
| Antivirus engine | ClamAV from Ubuntu, signatures by `clamav-freshclam` | Used by the hosting Security tab |
| Photographs | `/var/www/hostral/vendor/photos`, copy in `/opt/hostral-photos` | Not in this repository |

### How an order is built

Stripe confirms payment to `/webhooks/stripe`. The server answers Stripe at once and builds the order on a
background thread, because the supplier can take longer than a request may wait. A hosting account that an
earlier, interrupted attempt already created is picked up rather than failing the order. To finish an order by
hand: `orders.fulfil("<order id>", Synergy.from_env())` from `/opt/hostral` with the settings file loaded.

### Hosting dashboard (`server/hostpanel.py`)

Everything on the customer's hosting page (storage, mailboxes, files, scheduled tasks, statistics, security
check, test copy, certificate) goes through the hosting account's control panel, opened with the supplier's
one-time sign-in link and reused for five minutes. Files are kept to `public_html`; removing moves to the bin.

### Temporary addresses

A customer with no domain gets `site-xxxxxx.sites.hostral.com.au`: an A record in our own zone pointing at
the server their hosting landed on. Their certificate is asked for at once and again over eight hours. The
issuer allows about 50 new certificates a week for hostral.com.au; the owner is emailed at 35.

### "Write it for me"

`sites.draft()` writes a first page from four answers. With `HOSTRAL_AI_KEY` (and optionally
`HOSTRAL_AI_MODEL`) in the settings file it uses Google's Gemini service; without one it uses the built-in
writer. The Gemini path has never been run.

### Mailboxes

For the supplier's mail product the mailbox address goes in `email`, not `username`. Sending the buyer's own
address there creates a mailbox named after the buyer.

### Known and harmless

Each restart logs `Control server error: Read-only file system '/opt/hostral/.gunicorn'`. Nothing depends on it.
