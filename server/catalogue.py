"""
What Hostral sells, and what it costs us.

This is the only pricing the server trusts. The website shows prices too,
but a browser can be edited, so an order naming a plan is priced from here
and the figure the page sent is ignored. Keep this in step with the site.

Wholesale rates: Synergy Wholesale partner guide, December 2026. Hosting is
resource-priced, so a plan's cost is its disk, memory and CPU added up.
All prices are in AUD and treated as GST inclusive. If Synergy confirm that
their wholesale rates exclude GST, the cost figures here rise by 10% and
every margin below falls with them.
"""

from __future__ import annotations

from dataclasses import dataclass

# Read off Synergy's own plan builder on 18 December 2026, which is the
# authority: disk is a flat base plus a per-GB rate. The partner guide's
# "$3.50 per GB" is simply the total at exactly 1 GB, and taking it as a
# per-GB rate overstates a 100 GB plan by $297 a month.
WHOLESALE_DISK_BASE = 3.00
WHOLESALE_DISK_GB = 0.50
WHOLESALE_RAM_GB = 1.00
WHOLESALE_CPU_100 = 1.00

# Backblaze B2, roughly A$11 per TB a month actually written.
B2_COST_PER_GB = 0.011


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    price: float
    disk_gb: int
    ram_gb: int
    cpu: int            # in hundreds of percent: 4 means a 400% CPU limit
    sites: int
    mailboxes: int
    synergy_plan: str   # the planName configured in your Synergy account
                        # Verified against the live Synergy account on
                        # 18 December 2026. The API matches on this name and is
                        # case sensitive, and a mismatch fails AFTER the card has
                        # been charged, so rename in both places together.

    @property
    def cost(self) -> float:
        return (WHOLESALE_DISK_BASE
                + self.disk_gb * WHOLESALE_DISK_GB
                + self.ram_gb * WHOLESALE_RAM_GB
                + self.cpu * WHOLESALE_CPU_100)

    @property
    def margin(self) -> float:
        return self.price - self.cost


PLANS: dict[str, Plan] = {p.id: p for p in [
    Plan("starter",   "Starter",   14.95,   5, 1,  1,  1,   5, "Hostral Starter"),
    Plan("essential", "Essential",  39.00,  20, 2,  2,  3,  25, "Hostral Essential"),
    Plan("business",  "Business",   89.00,  50, 4,  4, 10,  50, "Hostral Business"),
    Plan("pro",       "Pro",       199.00, 100, 8, 10, 25, 100, "Hostral Pro"),
]}


@dataclass(frozen=True)
class Tld:
    tld: str
    price: float
    cost: float
    au: bool


TLDS: dict[str, Tld] = {t.tld: t for t in [
    Tld(".com.au", 24.95, 12.75, True),
    Tld(".au",     24.95, 12.75, True),
    Tld(".net.au", 24.95, 12.75, True),
    Tld(".org.au", 24.95, 12.75, True),
    Tld(".com",    34.95, 22.00, False),
    Tld(".net",    34.95, 22.00, False),
]}


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    price: float
    cost: float
    cycle: str          # monthly or annual


# Microsoft seats are deliberately absent. Synergy's wholesale for Business
# Basic is $12.47 against Microsoft's own $11.55 inc GST sold direct to the
# customer, so the line cannot be sold at a profit. Exchange Online fails the
# same test. Mailboxes below are Synergy's own and carry 58%.
ITEMS: dict[str, Item] = {i.id: i for i in [
    Item("mail-s",   "Mailbox 500 MB",            4.00,  0.95, "monthly"),
    Item("mail-m",   "Mailbox 10 GB",             9.00,  3.75, "monthly"),
    Item("mail-l",   "Mailbox 50 GB",            16.00,  7.50, "monthly"),
    Item("ssl-dv",   "Single domain SSL",        49.00, 18.00, "annual"),
    Item("ssl-md",   "Multi domain SSL",        179.00, 94.00, "annual"),
    Item("ssl-ev",   "Extended validation SSL", 299.00, 157.50, "annual"),
    Item("vps-self", "Self-managed VPS",        119.00, 65.00, "monthly"),
    Item("vps-full", "Fully managed VPS",       349.00, 240.00, "monthly"),
]}


# The Email Hosting plan in the Synergy account that each mailbox product is
# built on. The names must match the account exactly.
MAIL_PLANS = {"mail-s": "Hostral Mail Small", "mail-m": "Hostral Mail Medium", "mail-l": "Hostral Mail Large"}
MAIL_SERVER = "ax.email"


# Drive storage, charged on the quota sold, not the bytes written.
RATE_CARD = [(100, 0.09), (500, 0.04), (1000, 0.029), (10 ** 9, 0.019)]
MIN_STORAGE_PRICE = 9.0


def storage_price(gb: int) -> float:
    """The same ladder the website's slider uses: the whole quota is charged
    at the rate of the band it falls in, with a floor. Not marginal — a
    customer who crosses a band gets the better rate on everything, which is
    the behaviour the price slider on the site shows them."""
    rate = next(r for upto, r in RATE_CARD if gb <= upto)
    return round(max(gb * rate, MIN_STORAGE_PRICE), 2)


def storage_cost(gb: int) -> float:
    return round(gb * B2_COST_PER_GB, 2)


def tld_of(domain: str) -> Tld | None:
    """Longest match wins, so foo.com.au is .com.au and not .com."""
    name = domain.lower()
    best: Tld | None = None
    for suffix, tld in TLDS.items():
        if name.endswith(suffix) and (best is None or len(suffix) > len(best.tld)):
            best = tld
    return best


def cents(amount: float) -> int:
    return int(round(amount * 100))
