# SynapVex provisioning service

The server that sits between the website and the suppliers. It holds the
keys the website cannot hold, charges the customer, and builds what they
bought at Synergy Wholesale and Backblaze.

Nothing here is reachable from a browser except `POST /orders` and
`GET /orders/<id>`, and neither of those can see a credential.

```
 website  ──POST /orders──►  this service  ──►  Stripe Checkout
                                   ▲                   │
                                   │             customer pays
                                   │                   │
                            POST /webhooks/stripe ◄─────┘
                                   │
                                   ├──► Synergy   cPanel account, domain
                                   └──► Backblaze bucket + scoped key
```

## The rule everything else follows

**Payment first, provisioning second.** `fulfil()` cannot be reached except
through a Stripe webhook whose HMAC signature verifies, and an order whose
state is still `awaiting_payment` refuses to be built. A forged webhook, a
replayed old one, or a tampered body all provision nothing.

The second rule: **prices come from `catalogue.py`, never from the browser.**
Whatever price a page posts is discarded and the order is re-priced from the
server's own table. That field is the first one an attacker edits.

## Files

| File | What it does |
| --- | --- |
| `synergy.py` | Synergy Wholesale SOAP client: hosting, domains, .au eligibility |
| `payments.py` | Stripe Checkout sessions and webhook signature verification |
| `orders.py` | The pipeline: price, charge, build, record |
| `catalogue.py` | Plans, TLDs, products, wholesale costs, the storage ladder |
| `b2.py` | Backblaze B2 buckets, scoped keys and quota enforcement |
| `app.py` | The HTTP routes |
| `meter_all.py` | Nightly storage meter, run from cron |
| `test_orders.py` | 55 offline checks of the order pipeline |
| `test_provision.py` | 19 offline checks of the storage side |

## Install

```bash
sudo apt install python3-venv
python3 -m venv /opt/synapvex/venv
/opt/synapvex/venv/bin/pip install flask requests gunicorn
sudo mkdir -p /var/lib/synapvex && sudo chown synapvex /var/lib/synapvex
```

`/etc/synapvex.env`, mode 600, owned by root:

```
SYNERGY_RESELLER_ID=...        # Account Functions -> API Information
SYNERGY_API_KEY=...            # same page; capital K matters
STRIPE_SECRET_KEY=sk_live_...  # never the pk_ key
STRIPE_WEBHOOK_SECRET=whsec_...# shown when you add the endpoint in Stripe
B2_KEY_ID=...
B2_APPLICATION_KEY=...
PROVISION_SECRET=...           # openssl rand -hex 32
PROVISION_DB=/var/lib/synapvex/provision.db
SYNAPVEX_SITE_URL=https://synapvex.com.au
SYNAPVEX_NAMESERVERS=ns1.synergywholesale.com,ns2.synergywholesale.com
```

```ini
[Unit]
Description=SynapVex provisioning
After=network-online.target

[Service]
User=synapvex
EnvironmentFile=/etc/synapvex.env
WorkingDirectory=/opt/synapvex
ExecStart=/opt/synapvex/venv/bin/gunicorn -w 2 -b 127.0.0.1:8080 app:app
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Put nginx in front with TLS. `/webhooks/stripe` must be reachable from the
internet; everything except `/orders` and `/orders/<id>` should be
restricted to your own addresses.

## Before the first real order

1. **Whitelist your server's IP** in Synergy under Account Functions ->
   API Information. Until you do, every call fails with a login error no
   matter how correct the request is.
2. **Create your hosting plans in Synergy** and put their exact names in
   `catalogue.py` as `synergy_plan`. `hostingPurchaseService` matches on the
   plan name and Synergy's field matching is case sensitive.
3. **Add the webhook in Stripe** pointing at
   `https://your-server/webhooks/stripe`, subscribed to
   `checkout.session.completed`, and copy the signing secret into the env file.
4. **Keep a float in your Synergy account.** Registration is drawn against
   your prepaid balance; if it runs dry, domain lines start failing while
   hosting keeps working, which is a confusing afternoon.
5. **Confirm the GST position.** `catalogue.py` treats Synergy's wholesale
   rates as GST inclusive. If they are not, every cost figure rises 10%.

## Running it without accounts

```bash
SYNERGY_DRY_RUN=1 STRIPE_DRY_RUN=1 python3 test_orders.py
```

Both flags make the clients answer with replies shaped like the real ones
and log what they would have sent. The whole pipeline runs end to end with
no account and no money. They are ignored the moment real credentials are
set, and the service refuses to start with a half-configured mixture.

## Endpoints

| Route | Auth | Does |
| --- | --- | --- |
| `POST /orders` | none, rate limited | Price an order, return a Stripe payment URL |
| `GET /orders/<id>` | none | Order state and per-line progress, no secrets |
| `POST /webhooks/stripe` | Stripe signature | Mark paid, then build |
| `POST /orders/<id>/fulfil` | HMAC | Retry the lines that failed |
| `POST /provision` `/usage` `/resize` `/suspend` `/unsuspend` `/terminate` | HMAC | Storage lifecycle |
| `GET /health` | none | Liveness |

## Decisions worth knowing about

**Nothing is rolled back automatically.** If the domain registers and the
mailbox fails, the order goes to `partial` and the domain stays. Deleting a
customer's domain because a later line failed would be worse than the
failure. `POST /orders/<id>/fulfil` finishes it once the cause is fixed, and
skips what already succeeded.

**Mailboxes, Microsoft 365, SSL and VPS are not automated yet.** Those lines
are recorded, charged, and marked failed with a note saying they need the
Synergy panel. They are deliberately visible rather than silently skipped.

**The cPanel password is never stored.** Synergy emails it to the customer.
Keeping a copy would mean holding every customer's hosting password in one
SQLite file.

**Only reads are retried.** A failed `domainRegister` is never retried
automatically, because a successful registration that merely timed out would
be registered twice and charged twice.

**Webhooks are answered 200 even when fulfilment fails.** Stripe retries for
days otherwise, and the payment genuinely did succeed. The order sits in
`partial` for a human instead.

**.au eligibility is validated before the card is charged.** ABN and ACN
checksums, the eligibility type against auDA's list, and the phone format
are all checked locally. A rejection after payment is far more expensive
than one before it.
