#!/usr/bin/env python3
"""
Make the copy of the site that the public sees.

The working index.html carries things a customer or a competitor should not
be able to read with View Source: who the suppliers are, and what each
product costs wholesale. The admin screens that use those figures cannot be
reached on the public site anyway, so this removes the names, zeroes the
costs and points the page at the order server.

    python3 build_public.py index.html /var/www/hostral/index.html https://api.hostral.com.au [https://hostral.com.au]

Beside that file it writes one file for each public page (hosting.html,
domains.html and so on), each with its own title and description, so search
engines and shared links show the right page. It also writes 404.html,
robots.txt and sitemap.xml.

The dashboard lives in vendor/dash.js and vendor/dash.css. They are checked for
the same names, and the page asks for them by a version made from their
contents, so a customer never runs yesterday's dashboard from their browser's
memory. Pictures and libraries get a version the same way.
"""
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import sys

SUPPLIERS = r"Synergy Wholesale|Synergy|Backblaze B2|Backblaze|Wasabi|Nextcloud"


def build(src: str, api: str) -> str:
    out = src
    # The internal demo screens are not reachable on the public site, so the
    # public page does not carry them at all.
    out, n = re.subn(r"/\*CUT-FOR-PUBLIC\*/.*?/\*END-CUT-FOR-PUBLIC\*/", "", out, flags=re.S)
    if n != 1:
        raise SystemExit("the internal screens were not found to cut out")
    # Comments that explain supply and margin are for us, not for the page.
    out = re.sub(r"/\*.*?\*/", lambda m: "" if re.search(
        SUPPLIERS + r"|[Ww]holesale|margin|cost", m.group(0)) else m.group(0), out, flags=re.S)
    out = re.sub(r"<!--.*?-->", "", out, flags=re.S)
    # Wholesale figures: every cost becomes zero.
    out = re.sub(r"\bcost:\s*[0-9.]+", "cost:0", out)
    out = re.sub(r"var WS = \{[^}]*\};", "var WS = {diskBase:0, diskGB:0, ram:0, cpu:0};", out)
    out = re.sub(r"var B2_COST_PER_GB = [0-9.]+;", "var B2_COST_PER_GB = 0;", out)
    out = re.sub(r"costPerGB:\s*[0-9.]+", "costPerGB:0", out)
    # Any supplier name left in a string becomes a neutral phrase.
    out = re.sub(SUPPLIERS, "our supplier", out)
    out = re.sub(r'<meta name="hostral-api" content="[^"]*">',
                 f'<meta name="hostral-api" content="{api}">', out)
    if f'content="{api}"' not in out:
        raise SystemExit("the page has no hostral-api meta tag to fill in")
    left = re.findall(SUPPLIERS, out)
    if left:
        raise SystemExit(f"supplier names survived: {sorted(set(left))}")
    return out


def stamp(page: str, home: str) -> str:
    """Adds a version to each of the dashboard's own files."""
    for name in ("vendor/dash.js", "vendor/dash.css"):
        path = os.path.join(home, name)
        if name not in page or not os.path.exists(path):
            raise SystemExit(f"{name} is missing, or the page does not ask for it")
        with open(path, encoding="utf-8") as f:
            body = f.read()
        found = re.findall(SUPPLIERS + r"|[Cc][Pp]anel|[Ss]oftaculous|[Cc]loud[Ll]inux", body)
        if found:
            raise SystemExit(f"{name} names a supplier or its software: {sorted(set(found))}")
        page = page.replace(f'"{name}"', f'"{name}?v={hashlib.sha256(body.encode()).hexdigest()[:10]}"')
    # Pictures and libraries too, so nobody sees last month's picture. The fonts
    # keep their plain names, because fonts.css asks for them by those.
    for name in sorted(set(re.findall(r'"/?(vendor/(?!fonts/|photos/)[A-Za-z0-9_./-]+\.[a-z0-9]+)"', page))):
        path = os.path.join(home, name)
        if not os.path.exists(path):
            raise SystemExit(f"the page asks for {name}, which is not here")
        with open(path, "rb") as f:
            page = page.replace(f'{name}"', f'{name}?v={hashlib.sha256(f.read()).hexdigest()[:10]}"')
    return page


def heads(page: str) -> dict[str, list[str]]:
    """The list of page titles and descriptions the page itself uses."""
    at = page.index("var HEADS=") + len("var HEADS=")
    return json.JSONDecoder().raw_decode(page[at:])[0]


COMPANY = {"@context": "https://schema.org", "@type": "Organization", "name": "Hostral", "email": "support@hostral.com.au",
           "description": "Web hosting, domain names, business email and team file storage for Australian small business.",
           "address": {"@type": "PostalAddress", "addressLocality": "Noble Park", "addressRegion": "VIC", "addressCountry": "AU"}}


def dress(page: str, name: str, title: str, about: str, site: str) -> str:
    """One page's own title, description and address, in its own file."""
    t, d, url = html.escape(title), html.escape(about), f"{site}/{name}"
    tags = [f'<meta name="description" content="{d}">', f'<link rel="canonical" href="{url}">',
            '<meta property="og:type" content="website">', '<meta property="og:site_name" content="Hostral">', '<meta property="og:locale" content="en_AU">',
            f'<meta property="og:title" content="{t}">', f'<meta property="og:description" content="{d}">', f'<meta property="og:url" content="{url}">',
            f'<meta property="og:image" content="{site}/brand/share.jpg">', '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
            '<meta name="twitter:card" content="summary_large_image">']
    if not name:
        tags.append('<script type="application/ld+json">' + json.dumps({**COMPANY, "url": site + "/", "logo": f"{site}/brand/icon-192.png"}) + "</script>")
    out, a = re.subn(r"<title>.*?</title>", lambda _: f"<title>{t}</title>", page, count=1, flags=re.S)
    out, b = re.subn(r'<meta name="description" content="[^"]*">', lambda _: "\n".join(tags), out, count=1)
    if (a, b) != (1, 1):
        raise SystemExit("the page has no title or description to fill in")
    return out


LOST = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Page not found | Hostral</title><link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/brand/favicon.svg" type="image/svg+xml" sizes="any"><link rel="stylesheet" href="/vendor/fonts.css">
<style>body{margin:0;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:24px;box-sizing:border-box;background:#0B0D12;color:#A9AFBC;font:17px/1.6 Figtree,"Segoe UI",Arial,sans-serif}
h1{margin:26px 0 10px;font:500 clamp(34px,6vw,54px)/1.05 "Bricolage Grotesque","Segoe UI",Arial,sans-serif;letter-spacing:-.045em;color:#F3F1EC}p{margin:0 0 28px;max-width:44ch}
a{color:#0B0D12;background:#F3F1EC;text-decoration:none;font-weight:600;border-radius:999px;padding:13px 24px;font-size:15.5px}a.o{background:none;color:#fff;border:1px solid rgba(255,255,255,.24);margin-left:10px}i{width:46px;height:46px;border-radius:13px;background:linear-gradient(140deg,#2F6BFF,#12D9A0);display:flex;align-items:center;justify-content:center}</style></head>
<body><i role="img" aria-label="Hostral"><svg viewBox="0 0 64 64" width="26" height="26" fill="#fff"><rect x="16" y="15" width="7" height="34" rx="3.5"/><rect x="41" y="15" width="7" height="34" rx="3.5"/><rect x="16" y="38" width="32" height="7" rx="3.5"/></svg></i><h1>That page is not here.</h1><p>The address may have a typing mistake, or the page has moved. Everything we offer starts from the home page.</p><div><a href="/">Go to the home page</a><a class="o" href="/support">Get help</a></div></body></html>
"""


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5) or not sys.argv[3].startswith("http"):
        raise SystemExit(__doc__)
    site = (sys.argv[4] if len(sys.argv) == 5 else "https://hostral.com.au").rstrip("/")
    with open(sys.argv[1], encoding="utf-8") as f:
        page = stamp(build(f.read(), sys.argv[3].rstrip("/")), os.path.dirname(os.path.abspath(sys.argv[1])))
    folder, today = os.path.dirname(os.path.abspath(sys.argv[2])), datetime.date.today().isoformat()
    names = heads(page)
    files = {name + ".html": dress(page, name, title, about, site) for name, (title, about) in names.items() if name}
    files["404.html"] = LOST
    files["robots.txt"] = f"User-agent: *\nAllow: /\n\nSitemap: {site}/sitemap.xml\n"
    files["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                            + "".join(f"  <url><loc>{site}/{name}</loc><lastmod>{today}</lastmod></url>\n" for name in names) + "</urlset>\n")
    for name, body in files.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            f.write(body)
    icon = os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "brand", "favicon.ico")
    if os.path.exists(icon):                                 # asked for at the top of the site by browsers and by Google
        shutil.copy(icon, os.path.join(folder, "favicon.ico"))
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write(dress(page, "", *names[""], site))
    print(f"public site written to {sys.argv[2]}, with {len(files)} files beside it")
