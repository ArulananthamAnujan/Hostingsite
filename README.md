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
| `index.html` | The shopfront, sign-in, checkout and website builder. |
| `server/build_public.py` | Makes the public copy: takes supplier names and costs out, and writes one file for each page (`hosting.html`, `domains.html` and so on), `404.html`, `robots.txt` and `sitemap.xml`. |
| `server/nginx-pages.conf` | The web server's rules for the page addresses. `release.sh` puts them in place. |
| `vendor/dash.js`, `vendor/dash.css` | The customer's dashboard. Fetched the first time someone opens their account. |
| `server/` | The service behind it. Prices the order, charges it, builds it, and answers the dashboard. |
| `server/hosttools.py` | Every page of a website's own dashboard: files, WordPress, databases, backups, domains, email, visitors, security, PHP. |
| `server/names.py` | Domain names after the sale: joining up, transfers in, name servers, contacts, leaving. |
| `server/webmail/` | The add-on that lets Hostral Mail open mailboxes that come with a website. |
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

The public pages are built from `index.html` and never edited by hand. Each has
a plain address: `/hosting`, `/domains`, `/email`, `/storage`, `/servers`,
`/support`, `/terms`, `/refunds`, `/privacy`. Their titles and descriptions are
in one list, `HEADS`, in `index.html`; the build copies them into each page's own
file, so Google and shared links show the right words. The account, the sign-in
and the checkout live behind a hash on the home address (`/#/account`). Older
addresses such as `/#/hosting` still work and turn into the new ones.

To look at the site on your own computer, build it and serve the folder:

```bash
mkdir -p /tmp/site && cp -r vendor brand /tmp/site/
python3 server/build_public.py index.html /tmp/site/index.html https://api.hostral.com.au
cd /tmp/site && python3 -m http.server 8000
```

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
SYNERGY_DRY_RUN=1 STRIPE_DRY_RUN=1 DRIVE_DRY_RUN=1 python3 test_orders.py  # 155 checks
SYNERGY_DRY_RUN=1 python3 test_provision.py
HOSTRAL_NO_WATCHERS=1 python3 test_tools.py      # 207: a website's own dashboard
HOSTRAL_NO_WATCHERS=1 python3 test_names.py      # 53: domains after the sale
python3 test_accounts.py                         # 46
python3 test_mailpw.py                           # 26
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

## Handover: state on 26 December 2026

Live at hostral.com.au (site and dashboard), api.hostral.com.au (order server), webmail.hostral.com.au (Hostral
Mail) and drive.hostral.com.au (Drive), all on one Hostinger VPS (`srv2295667.hstgr.cloud`, Ubuntu 24.04, 2 CPU,
8 GB). Code on the server is `/opt/src` (this repository), copied to `/opt/hostral` (service) and built to
`/var/www/hostral` (site).

### Putting a new version live

    cd /opt/src && git pull && bash server/release.sh

It keeps a copy of what is live, checks the new code, puts it in, and brings the old version back if the new one
does not answer. `bash server/release.sh back` does that by hand; `quick` leaves the webmail alone.

Before a release, run these from `server/` with `HOSTRAL_NO_WATCHERS=1`. All must pass:
`test_orders.py`, `test_accounts.py`, `test_provision.py`, `test_mailpw.py`, `test_tools.py`, `test_names.py`.

### What runs where

| Thing | Where | Notes |
|---|---|---|
| Service | systemd unit `hostral`, gunicorn, 1 worker with 24 threads | One worker on purpose: sessions with the hosting servers and request limits are kept in memory. Logs: `journalctl -u hostral` |
| Database | `/var/lib/hostral/provision.db` (SQLite) | Copied daily to `/var/backups/hostral`, kept 30 days |
| Settings and keys | `/etc/hostral.env`, root only | Never in this repository |
| Hostral Mail | Docker `hostral-webmail` (Roundcube), look in `vendor/webmail.css` and `webmail.js` | `server/install-webmail.sh` |
| Mail relay | Docker `hostral-mailrelay`, private network `hostral-mail` | Keeps signed-in connections open so clicks are quick. `server/install-mailproxy.sh` |
| Which mailbox is where | `/var/lib/hostral/webmail/` | Written by the service, read by the webmail and the relay. No passwords |
| Drive | Docker, `/opt/hostral-drive` | Document editor built in (two extra apps) |
| Antivirus engine | ClamAV from Ubuntu, signatures by `clamav-freshclam` | Used by the Security page |
| Photographs | `/var/www/hostral/vendor/photos`, copy in `/opt/hostral-photos` | Not in this repository |

### What happens by itself

| When | What |
|---|---|
| Straight after payment | The order is built on a background thread. A name registered with us is joined to the customer's website and mailbox, filling in only records that are missing, and tried again for two days if something is slow |
| Every minute | Names waiting to be joined up |
| Every ten minutes | Names on their way here from another company. The customer is emailed when one arrives or is refused; the owner too when refused |
| Every fifteen minutes | Paid SSL certificates that are waiting to be issued |
| 2 to 5 am, Sydney time | Weekly backup of each website whose turn it is. The two latest weekly copies are kept. Copies a customer made are never removed |
| Never | Deleting anything of a customer's. Unpaid services are switched off, not deleted |

### How an order is built

Stripe confirms payment to `/webhooks/stripe`. The server answers Stripe at once and builds the order on a
background thread, because the supplier can take longer than a request may wait. A hosting account that an
earlier, interrupted attempt already created is picked up rather than failing the order. To finish an order by
hand: `orders.fulfil("<order id>", Synergy.from_env())` from `/opt/hostral` with the settings file loaded.
Finished services in a part-finished order can be managed by the customer already.

### The dashboard and the hosting servers

Every tool goes through the hosting account's own control panel, opened with the supplier's one-time sign-in
link. The session is kept for 25 minutes and renewed by itself. Files are kept to `public_html`; removing moves
to the bin. The first look at a website is answered from the last copy written down, and refreshed behind it.
`server/pretend.py` stands in for a hosting account in the tests and in practice mode.
`server/checks/tools_live.py <order> <line> look` times every tool on a real account and changes nothing. With
`change <what>` it makes something small named `hstest`, checks it and takes it away again; `server/checks/mail_live.py`
does the same for an email address, from making it to reading it in Hostral Mail.

### Mailboxes

Two kinds. Mailboxes bought on their own live on the mail platform (`ax.email`). Addresses that come with a
website live on that website's server. A domain can deliver to one of them only, and the dashboard says which.
Hostral Mail opens both; people only type their address and password. For the supplier's mail product the
mailbox address goes in `email`, not `username`: sending the buyer's own address there creates a mailbox named
after the buyer.

### Domain names

Registering a name does not switch on record hosting at the supplier. `synergy.use_our_dns()` does, straight
after registration; without it no record can be added. A name moved in keeps the name servers it came with until
its owner presses "Bring its records here", which copies what can be seen from outside and then switches.
The transfer code is shown only after the account password is typed again, and the owner is emailed each time.

### Temporary addresses

A customer with no domain gets `site-xxxxxx.sites.hostral.com.au`: an A record in our own zone pointing at
the server their hosting landed on. Their certificate is asked for at once and again over eight hours. The
issuer allows about 50 new certificates a week for hostral.com.au; the owner is emailed at 35. Worth doing before
there are many: a second, cheap domain for these, so that one customer's bad page can never hurt the reputation
of hostral.com.au itself. Change `TEMP_ZONE` in `server/orders.py` and `TEMP` in `server/hosttools.py`.

### "Write it for me"

`sites.draft()` writes a first page from four answers. With `HOSTRAL_AI_KEY` (and optionally
`HOSTRAL_AI_MODEL`) in the settings file it uses Google's Gemini service; without one it uses the built-in
writer. The Gemini path has never been run.

### Never run for real yet

Orders for a domain, a transfer, a bought mailbox or a paid certificate through the shop; changing plan;
cancelling; saving name servers and contact details, and handing out a transfer code, on a real name (reading them is
proven on hostral.com.au: `server/checks/names_live.py`). All of these are covered by the
tests against a stand-in, and the first real one of each should be watched.
