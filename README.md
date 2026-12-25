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
