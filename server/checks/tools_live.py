"""Tries the website tools on one real hosting account and times them.

  tools_live.py <order> <line> look            only reads
  tools_live.py <order> <line> change <what>   makes something small, checks it, takes it away again

<what>: db  ftp  redirect  forward  sub  php  files  backup  restore  bin  upload  wordpress  https  weekly  tidy
Nothing the owner made is touched: every name made here starts with "hstest".
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hostpanel                                  # noqa: E402
import hosttools as T                             # noqa: E402
import manage                                     # noqa: E402
import orders as pipeline                         # noqa: E402
from synergy import Synergy                       # noqa: E402

order_id, line, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
what = sys.argv[4] if len(sys.argv) > 4 else ""
email = pipeline.get_order(order_id)["email"].lower()
at, syn = (email, order_id, line), Synergy.from_env()


def show(name, fn, cut=900):
    began = time.time()
    try:
        out = fn()
    except manage.ManageError as exc:
        print(f"-- {name}: refused in {time.time() - began:.2f}s: {exc}", flush=True)
        return None
    print(f"-- {name}: {time.time() - began:.2f}s  {json.dumps(out, default=str)[:cut]}", flush=True)
    return out


def wait():
    began = time.time()
    while True:
        job = T._job(order_id, line)
        if not job or job["state"] != "working":
            print(f"   finished after {time.time() - began:.0f}s: {job}", flush=True)
            return job
        time.sleep(3)


PW = "Hs-" + os.urandom(9).hex()
if mode == "look":
    show("open", lambda: bool(hostpanel._open(*at, syn)))
    for name in ("overview", "databases", "php", "wordpress", "backups", "ftp", "names", "redirects", "mail", "bin", "visitors", "errors"):
        if not what or what == name:
            show(name, lambda name=name: T.CALLS[(name, "GET")](*at, {"fresh": "1"}, syn))
    v = T.visitors(*at, {}, syn)
    print("   busy days:", [d for d in v["days"] if d["pages"]], v["top"], v["missing"], v["sources"])
elif what == "db":
    got = show("add", lambda: T.db_add(*at, {"name": "hstest1", "password": PW}, syn))
    if got:
        show("list", lambda: T.db_list(*at, {}, syn))
        show("password", lambda: T.db_password(*at, {"user": got["user"], "password": PW + "x"}, syn))
        show("remove", lambda: T.db_remove(*at, {"name": got["name"], "confirm": got["name"]}, syn))
        show("list", lambda: T.db_list(*at, {}, syn))
elif what == "ftp":
    if show("add", lambda: T.ftp_add(*at, {"user": "hstest1", "password": PW, "folder": "public_html/test-copy"}, syn)):
        show("password", lambda: T.ftp_password(*at, {"user": "hstest1", "password": PW + "x"}, syn))
        show("remove", lambda: T.ftp_remove(*at, {"user": "hstest1"}, syn))
elif what == "redirect":
    if show("add", lambda: T.redirect_add(*at, {"from": "/hstest-old", "to": "https://hostral.com.au/"}, syn)):
        show("remove", lambda: T.redirect_remove(*at, {"from": "/hstest-old"}, syn))
elif what == "weekly":
    # Three weekly copies in a row: the third must push out the first, and only
    # a weekly one. Copies the owner made are counted before and after.
    def kinds():
        return [(b["why"], b["id"]) for b in T.backup_list(*at, {}, syn)["backups"]]
    began = kinds(); print("   before:", began)
    was = T._weekly(order_id, line)
    for turn in range(3):
        T._note(order_id, line, "weekly", {"on": True, "tried": 0, "said": ""})
        print("   copy", turn + 1, show("weekly_one", lambda: T.weekly_one(*at, syn))); wait()
    after = kinds(); print("   after:", after)
    mine = [x for x in after if x not in began]
    T._note(order_id, line, "weekly", {"on": was["on"], "tried": was["tried"], "said": was.get("said", "")})
    for why, ident in mine:
        show("remove " + why, lambda ident=ident: T.backup_remove(*at, {"id": ident}, syn), 80)
elif what == "forward":
    if show("add", lambda: T.forward_add(*at, {"from": "hstest1", "to": "support@hostral.com.au"}, syn)):
        show("remove", lambda: T.forward_remove(*at, {"from": "hstest1@" + T.mail_view(*at, {}, syn)["domain"], "to": "support@hostral.com.au"}, syn))
elif what == "sub":
    d = show("add", lambda: T.domain_add(*at, {"name": "hstest1", "kind": "sub"}, syn))
    if d:
        full = next(x["name"] for x in d["domains"] if x["name"].startswith("hstest1."))
        show("remove", lambda: T.domain_remove(*at, {"name": full}, syn))
elif what == "php":
    was = show("now", lambda: T.php_view(*at, {"fresh": "1"}, syn))
    value = next(o for o in was["options"] if o["name"] == "upload_max_filesize")["value"]
    show("raise uploads", lambda: T.php_save(*at, {"option": "upload_max_filesize", "value": "64M"}, syn))
    show("put back", lambda: T.php_save(*at, {"option": "upload_max_filesize", "value": value}, syn))
    show("version 8.4", lambda: T.php_save(*at, {"version": "8.4"}, syn), 60)
    show("put back", lambda: T.php_save(*at, {"version": was["current"]}, syn), 60)
    names = lambda: sorted(n for n, x in T._php_known(T._php_raw(*at, syn, True), was["current"]).items() if x == "enabled")      # noqa: E731
    show("standard add-ons", lambda: T.php_save(*at, {"standard": True}, syn), 60)
    before = names()
    print("   on now:", len(before), ",".join(before))
    show("exif on", lambda: T.php_save(*at, {"extra": "exif", "on": True}, syn), 60)
    print("   on now:", len(names()), "added:", set(names()) - set(before), "lost:", set(before) - set(names()))
    show("exif off", lambda: T.php_save(*at, {"extra": "exif", "on": False}, syn), 60)
    print("   back to how it was:", names() == before)
elif what == "files":
    hostpanel.file_write(*at, {"folder": "public_html/test-copy", "name": "hstest1.txt", "content": "one"}, syn)
    show("rename", lambda: T.file_do(*at, {"do": "rename", "path": "public_html/test-copy/hstest1.txt", "to": "hstest2.txt"}, syn))
    show("copy", lambda: T.file_do(*at, {"do": "copy", "path": "public_html/test-copy/hstest2.txt"}, syn))
    z = show("zip", lambda: T.file_do(*at, {"do": "zip", "path": "public_html/test-copy/hstest2.txt"}, syn))
    show("folder", lambda: hostpanel.folder_new(*at, {"folder": "public_html/test-copy", "name": "hstest-in"}, syn))
    show("move", lambda: T.file_do(*at, {"do": "move", "path": "public_html/test-copy/hstest2-copy.txt", "to": "public_html/test-copy/hstest-in"}, syn))
    if z:
        show("unzip", lambda: T.file_do(*at, {"do": "unzip", "path": z["to"]}, syn))
    print("   now:", [f["name"] for f in hostpanel.files_list(*at, "public_html/test-copy", syn)["files"]], [f["name"] for f in hostpanel.files_list(*at, "public_html/test-copy/hstest-in", syn)["files"]])
    for f in hostpanel.files_list(*at, "public_html/test-copy", syn)["files"]:
        if f["name"].startswith("hstest"):
            hostpanel.file_bin(*at, "public_html/test-copy/" + f["name"], syn)
    print("   left:", [f["name"] for f in hostpanel.files_list(*at, "public_html/test-copy", syn)["files"]])
elif what == "backup":
    show("make", lambda: T.backup_make(*at, {}, syn))
    if (wait() or {}).get("state") == "done":
        one = show("list", lambda: T.backup_list(*at, {}, syn))["backups"][0]
        code = T.ticket(*at, {"id": one["id"], "file": "website.tar.gz"}, syn)["ticket"]
        name, size, pieces = T.redeem(code, syn)
        print("   download:", name, size, sum(len(p) for p in pieces))
        hostpanel.file_write(*at, {"folder": "public_html/test-copy", "name": "hstest-after.txt", "content": "made after the backup"}, syn)
        show("restore", lambda: T.backup_restore(*at, {"id": one["id"], "file": "website.tar.gz"}, syn), 200)
        wait()
        show("list", lambda: T.backup_list(*at, {}, syn))
        hostpanel.file_bin(*at, "public_html/test-copy/hstest-after.txt", syn)
elif what == "restore":
    note = lambda text: hostpanel.file_write(*at, {"folder": "public_html/test-copy", "name": "hstest-r.txt", "content": text}, syn)      # noqa: E731
    note("one")
    T.backup_make(*at, {}, syn)
    wait()
    note("two")
    one = T.backup_list(*at, {}, syn)["backups"][0]
    T.backup_restore(*at, {"id": one["id"], "file": "website.tar.gz"}, syn)
    wait()
    print("   after restoring the file says:", hostpanel.file_read(*at, "public_html/test-copy/hstest-r.txt", syn)["content"])
    panel, _ = hostpanel._open(*at, syn)
    print("   home folder:", sorted(str(f.get("file")) for f in panel.uapi("Fileman", "list_files", dir="", show_hidden="0").get("data") or []))
    hostpanel.file_bin(*at, "public_html/test-copy/hstest-r.txt", syn)
elif what == "tidy":
    panel, _ = hostpanel._open(*at, syn)
    user = hostpanel._user(*at, syn)
    for f in panel.uapi("Fileman", "list_files", dir="public_html", show_hidden="0").get("data") or []:
        if str(f.get("file")).startswith("hstest"):
            hostpanel.file_bin(*at, "public_html/" + f["file"], syn)
            print("   binned", f["file"])
    for row in T.backup_list(*at, {}, syn)["backups"]:
        T.backup_remove(*at, {"id": row["id"]}, syn)
        print("   binned backup", row["id"])
    dom = pipeline.get_order(order_id)["lines"][line]["domain"]
    look = lambda: [r["name"] for r in manage._records(syn.call("listDNSZone", domainName="hostral.com.au")) if "hstest" in str(r["name"])]      # noqa: E731
    print("   test records before:", look())
    T._unpoint_temp_name("hstest1." + dom, syn)
    print("   test records after:", look())
    T.php_save(*at, {"standard": True}, syn)
    print("   add-ons on:", sum(1 for x in T._php_known(T._php_raw(*at, syn, True), "8.3").values() if x == "enabled"))
    print("   website folder:", [f["name"] for f in hostpanel.files_list(*at, "public_html", syn)["files"]])
elif what == "upload":
    # Sizes a customer would send: a photo, a plugin, and one near the limit.
    import hashlib
    for mb in [int(x) for x in sys.argv[5:]] or (3, 20, 55):
        data = os.urandom(1024) * (1024 * mb)
        name = f"hstest-{mb}mb.dat"
        if show(f"upload {mb} MB", lambda: hostpanel.file_upload(*at, "public_html/test-copy", name, data, syn)):
            began = time.time()
            try:
                code = T.ticket(*at, {"path": "public_html/test-copy/" + name}, syn)["ticket"]      # the way the Download button does it
                back = b"".join(T.redeem(code, syn)[2])
                print(f"   downloaded in {time.time() - began:.1f}s, the same: {hashlib.sha256(back).digest() == hashlib.sha256(data).digest()}")
            except manage.ManageError as exc:
                print("   download refused:", exc)
            hostpanel.file_bin(*at, "public_html/test-copy/" + name, syn)
    print("   left:", [f["name"] for f in hostpanel.files_list(*at, "public_html/test-copy", syn)["files"] if f["name"].startswith("hstest")])
elif what == "bin":
    # Put something in the bin and take it out again. Then ask the hosting to
    # clear only things binned more than a year ago, which is nothing: it shows
    # that the call is allowed here without removing anything.
    names = lambda: sorted(f["name"] for f in T.bin_list(*at, {}, syn)["files"])      # noqa: E731
    before = names()
    print("   in the bin:", before)
    hostpanel.file_write(*at, {"folder": "public_html/test-copy", "name": "hstest-back.txt", "content": "keep me"}, syn)
    hostpanel.file_bin(*at, "public_html/test-copy/hstest-back.txt", syn)
    print("   binned:", sorted(set(names()) - set(before)))
    show("put back", lambda: T.bin_restore(*at, {"name": "hstest-back.txt"}, syn), 80)
    print("   it says:", hostpanel.file_read(*at, "public_html/test-copy/hstest-back.txt", syn)["content"])
    hostpanel.file_bin(*at, "public_html/test-copy/hstest-back.txt", syn)
    now, panel = names(), hostpanel._open(*at, syn)[0]
    show("clear what is over a year old", lambda: {k: v for k, v in panel.uapi("Fileman", "empty_trash", older_than=365).items() if k in ("status", "errors", "messages")})
    print("   nothing else went:", names() == now)
elif what == "wordpress":
    show("install", lambda: T.wp_install(*at, {"title": "Hostral test", "user": "hstester", "password": PW, "folder": "hstest-wp"}, syn))
    if (wait() or {}).get("state") == "done":
        v = show("list", lambda: T.wp_view(*at, {}, syn))
        which = v["sites"][0]["id"]
        url = show("sign in", lambda: {"ok": T.wp_open(*at, {"id": which}, syn)["url"].startswith("https://")})
        print("   page:", T._look(v["sites"][0]["url"].split("://", 1)[1].split("/")[0]))
        show("remove", lambda: T.wp_remove(*at, {"id": which, "confirm": "remove"}, syn))
        wait()
        show("list", lambda: T.wp_view(*at, {}, syn))
elif what == "https":
    was = T.overview(*at, {"fresh": "1"}, syn)["force"]
    show("switch", lambda: T.https_only(*at, {"on": not was}, syn))
    show("put back", lambda: T.https_only(*at, {"on": was}, syn))
