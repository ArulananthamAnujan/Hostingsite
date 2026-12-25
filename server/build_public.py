#!/usr/bin/env python3
"""
Make the copy of the site that the public sees.

The working index.html carries things a customer or a competitor should not
be able to read with View Source: who the suppliers are, and what each
product costs wholesale. The admin screens that use those figures cannot be
reached on the public site anyway, so this removes the names, zeroes the
costs and points the page at the order server.

    python3 build_public.py index.html /var/www/hostral/index.html https://api.hostral.com.au

The dashboard lives in vendor/dash.js and vendor/dash.css. They are checked for
the same names, and the page asks for them by a version made from their
contents, so a customer never runs yesterday's dashboard from their browser's
memory.
"""
import hashlib
import os
import re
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
    return page


if __name__ == "__main__":
    if len(sys.argv) != 4 or not sys.argv[3].startswith("http"):
        raise SystemExit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        page = stamp(build(f.read(), sys.argv[3].rstrip("/")), os.path.dirname(os.path.abspath(sys.argv[1])))
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        f.write(page)
    print(f"public site written to {sys.argv[2]}")
