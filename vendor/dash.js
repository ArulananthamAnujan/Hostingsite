/* Hostral dashboard: everything a customer sees after signing in.
   Loaded by the site only when an account is opened. It uses the site's own
   helpers (acctApi, ACCT, esc, money, toast, the ordering functions). */
(function () {
"use strict";

/* ------------------------------------------------------------ small tools */
/* h`...` builds HTML and escapes everything put into it. */
class Html { constructor(s) { this.s = s; } }
const put = v => (v == null || v === false || v === true) ? "" : v instanceof Html ? v.s : Array.isArray(v) ? v.map(put).join("") : esc(v);
const h = (p, ...v) => new Html(p.reduce((o, s, i) => o + s + (i < v.length ? put(v[i]) : ""), ""));
const raw = s => new Html(String(s));
const el = q => typeof q === "string" ? document.getElementById(q) : q;
const all = (q, r) => Array.from((r || document).querySelectorAll(q));
/* Changes a part of the page only when it is really different, so a refresh
   behind the page never flickers and never reloads the website's picture. */
function set(where, html) {
  const e = el(where); if (!e) return;
  const s = html instanceof Html ? html.s : esc(html || "");
  if (e._was === s) return;
  e.innerHTML = s; e._was = s; fit();
}

const PATHS = {
  home: "M4 11l8-7 8 7M6 9.5V20h12V9.5M10 20v-6h4v6", window: "M3.500 5h17v14h-17zM3.500 9.500h17M6.500 7.300h.01M9 7.300h.01", globe: "M12 3a9 9 0 100 18 9 9 0 000-18zM3.300 9.500h17.400M3.300 14.500h17.400M12 3c5 5.500 5 12.500 0 18M12 3c-5 5.500-5 12.500 0 18",
  mail: "M3.500 5.500h17v13h-17zM4 6.500l8 6.500 8-6.500", drive: "M3.500 7.500a2 2 0 012-2h4l2 2.500h7a2 2 0 012 2v7a2 2 0 01-2 2h-13a2 2 0 01-2-2z", card: "M3.500 6h17v12.500h-17zM3.500 10h17M7 15h3.500",
  help: "M12 3.500a8.500 8.500 0 100 17 8.500 8.500 0 000-17zM9.700 9.500a2.400 2.400 0 114 2.100c-1 .8-1.700 1.200-1.700 2.400M12 17h.01", user: "M12 12a4 4 0 100-8 4 4 0 000 8zM4.500 20.500c.6-4 3.700-6 7.500-6s6.900 2 7.500 6", plus: "M12 5v14M5 12h14",
  find: "M11 4.500a6.500 6.500 0 100 13 6.500 6.500 0 000-13zM16 16l4 4", menu: "M4 7h16M4 12h16M4 17h16", x: "M6 6l12 12M18 6L6 18", ok: "M5 12.500l4.500 4.500L19 7.500", warn: "M12 4L2.800 19.500h18.400zM12 10v4.500M12 17.200h.01",
  lock: "M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 017 0v3", shield: "M12 3l7.500 3v5.500c0 4.700-3 7.700-7.500 9.500-4.500-1.800-7.500-4.800-7.500-9.500V6zM9 12l2.200 2.200L15.200 10", db: "M4.500 6.200C4.500 4.700 7.900 3.500 12 3.500s7.500 1.200 7.500 2.700S16.100 9 12 9 4.500 7.700 4.500 6.200zM4.500 6.200v11.600c0 1.500 3.400 2.700 7.500 2.700s7.500-1.200 7.500-2.700V6.200M4.500 12c0 1.500 3.400 2.700 7.500 2.700s7.500-1.200 7.500-2.700",
  history: "M4.500 12a7.500 7.500 0 107.500-7.500c-2.600 0-4.700 1.200-6.200 3M4.500 4.500v4h4M12 8v4.300l2.800 1.700", code: "M8.500 7.500L4 12l4.500 4.500M15.500 7.500L20 12l-4.500 4.500M13.300 5l-2.600 14", chart: "M4 20h16M6.500 20v-6M11 20V8.500M15.500 20v-9M20 20V5", key: "M14.500 4a5.500 5.500 0 11-4.200 9L4 19.300V20.500h3v-2h2v-2h2l1.300-1.300M16 8.500h.01",
  clock: "M12 3.500a8.500 8.500 0 100 17 8.500 8.500 0 000-17zM12 7.500V12l3.200 2", doc: "M6 3.500h8l4 4v13H6zM14 3.500v4h4M9 12h6M9 15.500h6", pen: "M4.500 19.500l1-4L16 5l3 3L8.500 18.500zM13.800 7.200l3 3", turn: "M4 7h9a5 5 0 015 5v7M14.500 15.500L18 19l3.500-3.500", box: "M4 8l8-4.500L20 8v8.500L12 21l-8-4.500zM4 8l8 4.500L20 8M12 12.500V21",
  out: "M14 4.500h5.500V10M19 5l-8 8M17 14v5.500H4.500V7H10", copy: "M9 9h10.500v10.500H9zM15 9V4.500H4.500V15H9", again: "M19.500 12a7.500 7.500 0 11-2.300-5.400M19.500 4v4.200h-4.200", dots: "M5.500 12h.01M12 12h.01M18.500 12h.01", bin: "M4.500 7h15M9.500 7V4.500h5V7M6.500 7l1 13h9l1-13M10.200 11v5.500M13.800 11v5.500",
  down: "M12 4v11M7.500 11l4.500 4.500 4.500-4.500M4.500 20h15", up: "M12 16V5M7.500 9L12 4.500 16.500 9M4.500 20h15", file: "M6 3.500h8l4 4v13H6zM14 3.500v4h4", folder: "M3.500 7a1.800 1.800 0 011.800-1.800h4L11.500 8h7.200a1.800 1.800 0 011.800 1.800v7.400a1.800 1.800 0 01-1.800 1.800H5.300a1.800 1.800 0 01-1.800-1.800z", image: "M4 5h16v14H4zM4 16l4.500-4.500 4 4L15.500 13l4.500 4M15.500 9h.01",
  chev: "M6.500 9.500L12 15l5.500-5.500", back: "M14.500 6L8.500 12l6 6", server: "M4 5h16v6H4zM4 13h16v6H4zM7.500 8h.01M7.500 16h.01", blocks: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 16.500h7M16.500 13v7", eye: "M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12zM12 9.300a2.700 2.700 0 100 5.400 2.700 2.700 0 000-5.400z", zip: "M6 3.500h12v17H6zM11 3.500v2h2v2h-2v2h2v2h-2v3.500h2.500V18H11z", move: "M4 12h15M13.500 6.500L19 12l-5.500 5.500", chat: "M4 5h16v11.500H9.500L4 20.500z", phone: "M8 3.500h8v17H8zM11 17.700h2", bolt: "M13 3L5 13.500h6L10.500 21 19 10h-6.200z"
};
const ic = (n, c) => h`<svg class="ic${c ? " " + c : ""}" viewBox="0 0 24 24" aria-hidden="true"><path d="${raw(PATHS[n] || "")}"/></svg>`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const sydney = t => (t ? new Date(t * 1000) : new Date()).toLocaleDateString("en-CA", { timeZone: "Australia/Sydney" });
const day = (d, short) => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(d || ""); return m ? (+m[3]) + " " + MONTHS[+m[2] - 1] + (short ? "" : " " + m[1]) : (d || ""); };
const clock = c => { const m = /^(\d\d?):(\d\d)/.exec(c || ""); return m ? ((+m[1] % 12) || 12) + ":" + m[2] + (+m[1] < 12 ? " am" : " pm") : ""; };
function when(t) {                                    /* "2026-12-26 00:35", Sydney time, as people say it */
  const p = String(t || "").split(" "); if (!p[0]) return "";
  const now = sydney(), before = new Date(Date.parse(now) - 864e5).toISOString().slice(0, 10);
  const d = p[0] === now ? "Today" : p[0] === before ? "Yesterday" : day(p[0], p[0].slice(0, 4) === now.slice(0, 4));
  return d + (p[1] ? ", " + clock(p[1]) : "");
}
const low = t => t.replace(/^(Today|Yesterday)/, x => x.toLowerCase());
const size = b => { b = +b || 0; const r = (n, d) => String(Math.round(n * (d ? 10 : 1)) / (d ? 10 : 1)); return b >= 1073741824 ? r(b / 1073741824, 1) + " GB" : b >= 1048576 ? r(b / 1048576, b < 10485760) + " MB" : b >= 1024 ? r(b / 1024) + " KB" : b + " bytes"; };
const many = (n, one, more) => n + " " + (n === 1 ? one : (more || one + "s"));
const label = s => s.domain && s.type !== "storage" ? s.domain : s.name;
const kindOf = s => s.type === "domain" ? "Domain name" : s.type === "transfer" ? "Domain name, being moved here" : s.type === "hosting" ? s.name + " website plan" : s.name;
const cost = s => money(s.price) + ({ monthly: " a month", yearly: " a year" }[s.renews] || ", paid once");
const tidy = d => String(d || "").trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/.*$/, "");
const EMAILISH = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/* ------------------------------------------------------------- what we know */
const D = { nav: 0, parts: [], site: null, seen: new Map(), files: {}, about: "", note: null, busy: null, told: "", two: null };
const services = () => (ACCT.data && ACCT.data.services) || [];
const webs = () => services().filter(s => s.type === "hosting" && !/Cancelled/.test(s.status));
const keyOf = s => s.order_id + "/" + s.line;
const runs = s => s.manage === "hosting";
const to = (s, page, more) => "#/account/site/" + keyOf(s) + (page && page !== "overview" ? "/" + page : "") + (more ? "/" + more : "");
const here = (page, more) => to(D.site.s, page, more);

class Quiet extends Error {}
function signedOut(text) {
  ACCT.token = ""; ACCT.data = null; acctKeep(); authBar(); D.seen.clear();
  location.hash = "#/signin"; setTimeout(() => acctMsg(text || "Please sign in again.", true), 60);
}
async function call(path, method, bodyObj) {
  let x;
  try { x = await acctApi(path, method, bodyObj); } catch (e) { throw new Error("We could not reach Hostral. Check your connection and try again."); }
  if (x.status === 401) { signedOut(x.j && x.j.error); throw new Quiet(); }
  if (!x.ok) throw new Error((x.j && x.j.error) || "That did not work. Try again.");
  return x.j;
}
const web = (what, method, b, s) => call("/account/service/" + keyOf(s || D.site.s) + "/" + what, method, b);
async function loadAccount() {
  const j = await call("/account");
  ACCT.data = j; ACCT.email = j.email; ACCT.name = j.name || ""; ACCT.portal = j.portal || ""; acctKeep(); authBar();
}
const seen = (what, s) => { const k = D.seen.get(keyOf(s || D.site.s) + "/" + what); return k && k.j; };
const keep = (what, j, s) => { if (!s && !D.site) return j; D.seen.set(keyOf(s || D.site.s) + "/" + what, { at: Date.now(), j }); return j; };
function forget(s) { if (!s && !D.site) return; const k = keyOf(s || D.site.s) + "/"; Array.from(D.seen.keys()).forEach(x => { if (x.startsWith(k) && x !== k + "overview") D.seen.delete(x); else if (x === k + "overview") D.seen.get(x).at = 0; }); }

/* Shows what is already known at once, then asks again behind it. */
async function show(what, draw, opt) {
  opt = opt || {};
  const n = D.nav, s = opt.site || D.site.s, k = keyOf(s) + "/" + what, had = D.seen.get(k);
  if (had) draw(had.j);
  if (had && Date.now() - had.at < (opt.fresh || 12000)) return had.j;
  try {
    const j = await web(what + (opt.q || ""), "GET", undefined, s);
    keep(what, j, s);
    if (n === D.nav && !(had && JSON.stringify(had.j) === JSON.stringify(j))) draw(j);
    return j;
  } catch (e) { if (n === D.nav && !(e instanceof Quiet) && !had) { if (opt.fail) opt.fail(e); else body(oops(e.message)); } }
}
/* The overview answers from its last look; when that is old, ask for a new one. */
async function overview(s, draw) {
  const n = D.nav, had = D.seen.get(keyOf(s) + "/overview");
  if (had) draw(had.j);
  if (had && Date.now() - had.at < 30000) return;
  try {
    let j = had ? had.j : keep("overview", await web("overview", "GET", undefined, s), s);
    if (n !== D.nav) return;
    if (!had) draw(j);
    if (had || j.age > 40 || !j.php) { j = keep("overview", await web("overview?fresh=1", "GET", undefined, s), s); if (n === D.nav) draw(j); }
  } catch (e) { if (n === D.nav && !(e instanceof Quiet) && !had) draw(null, e.message); }
}

/* ------------------------------------------------------------------ frame */
const MAIN = [["home", "Home", "home"], ["websites", "Websites", "window"], ["domains", "Domains", "globe"], ["email", "Email", "mail"], ["drive", "Drive", "drive"], null,
  ["billing", "Billing", "card"], ["help", "Help", "help"], ["profile", "Account", "user"]];
const SITE = [["overview", "Overview", "home"],
  "Website", ["builder", "Website builder", "pen"], ["wordpress", "WordPress", "blocks"], ["files", "Files", "folder"], ["databases", "Databases", "db"], ["backups", "Backups", "history"],
  "Domain and email", ["domain", "Domains", "globe"], ["email", "Email addresses", "mail"], ["redirects", "Redirects", "turn"],
  "Visitors and safety", ["visitors", "Visitors", "chart"], ["security", "Security", "shield"],
  "Advanced", ["php", "PHP settings", "code"], ["ftp", "FTP access", "key"], ["tasks", "Scheduled tasks", "clock"], ["errors", "Error log", "doc"], null, ["plan", "Plan and storage", "box"]];
/* The other words people use for the same thing, for the search box. */
const WORDS = {
  overview: "dashboard status site preview start", builder: "edit design page template drag change text pictures home page", wordpress: "wp blog cms install plugin theme app admin login", files: "file manager upload public_html images photos html css edit download delete folder zip bin trash",
  databases: "mysql mariadb phpmyadmin sql db user table", backups: "restore recover copy undo lost download history snapshot", domain: "connect dns point a record nameserver subdomain address www website name add website",
  email: "mailbox imap smtp outlook phone spam forward forwarding mx spf dkim webmail password", redirects: "301 move page link old url", visitors: "statistics analytics traffic hits speed slow visits", security: "ssl https padlock certificate malware virus hacked scan secure lock",
  php: "version memory upload limit extension timeout ioncube imagick", ftp: "filezilla sftp host username", tasks: "cron job schedule automatic", errors: "log 404 500 broken problem", plan: "upgrade storage disk space price hosting password move migrate transfer cancel control panel",
  home: "start dashboard", websites: "sites hosting list", domains: "register buy name renew transfer dns whois", drive: "files share team storage staff", billing: "invoice receipt card payment cancel refund gst tax subscription", help: "support chat contact message phone", profile: "name password two-step 2fa security settings sign in", add: "buy new order hosting plan vps server ssl"
};

function shell() {
  if (el("hd")) return;
  appShow(h`<div class="hd" id="hd"><aside class="hd-side" id="hd_side" aria-label="Menu"></aside><div class="hd-scrim" data-do="shut"></div>
    <div class="hd-col"><header class="hd-top"><button class="ib hd-burger" data-do="open" aria-label="Open the menu">${ic("menu")}</button>
      <button class="hd-seek" data-do="seek">${ic("find")}<span>Find a page or a setting</span><kbd>/</kbd></button>
      <div class="hd-tr"><a class="b q s" href="#/account/help">Help</a><div class="hd-me"><button data-do="me" aria-haspopup="true" aria-label="Your account"><i id="hd_i"></i><span id="hd_w"></span>${ic("chev")}</button></div></div></header>
      <main class="hd-main" id="hd_main" tabindex="-1"></main></div>
    <nav class="hd-tabs" id="hd_tabs" aria-label="Shortcuts"></nav></div>`.s);
}
function side() {
  const a = D.parts[0] || "home", s = D.site && D.site.s, on = s ? (D.parts[3] || "overview") : ({ domain: "domains", mailbox: "email", site: "websites" }[a] || a);
  const link = (x, href) => h`<li><a href="${href}" class="${x[0] === on ? "on" : ""}"${raw(x[0] === on ? ' aria-current="page"' : "")}>${ic(x[2])}<span>${x[1]}</span></a></li>`;
  let nav;
  if (s) {
    const j = seen("overview", s), name = (j && j.address) || s.domain, others = webs().length > 1;
    const inner = h`<span class="fav">${name.charAt(0)}</span><span class="tx"><b>${name}</b><small>${s.name} plan</small></span>`;
    nav = h`<a class="hd-back" href="#/account/websites">${ic("back")}All websites</a><div class="hd-pick">${others ? h`<button data-do="switch" aria-haspopup="true">${inner}${ic("chev")}</button>` : h`<div>${inner}</div>`}</div>
      <nav class="hd-nav" aria-label="This website"><ul>${SITE.map(x => x === null ? raw("</ul><hr><ul>") : typeof x === "string" ? raw(`</ul><p class="g">${esc(x)}</p><ul>`) : link(x, x[0] === "builder" ? "#/account/builder/" + keyOf(s) : to(s, x[0])))}</ul></nav>`;
  } else {
    nav = h`<nav class="hd-nav" aria-label="Your account"><ul>${MAIN.map(x => x ? link(x, "#/account/" + x[0]) : raw("</ul><hr><ul>"))}</ul></nav><div class="hd-foot"><a class="b o w" href="#/account/add">${ic("plus")}Add a service</a></div>`;
  }
  const bar = el("hd_side"), was = bar && bar.querySelector(".hd-nav"), at = was ? was.scrollTop : 0, same = bar && bar._for === (s ? keyOf(s) : "");
  set("hd_side", h`<a class="logo" href="#/account" aria-label="Hostral, home">${raw(LOGO)}</a>${nav}`);
  if (bar) { bar._for = s ? keyOf(s) : ""; const nw = bar.querySelector(".hd-nav"); if (nw && same) nw.scrollTop = at; const cur = bar.querySelector("a.on"); if (cur && nw && (cur.offsetTop < nw.scrollTop || cur.offsetTop > nw.scrollTop + nw.clientHeight - 40)) nw.scrollTop = cur.offsetTop - 120; }
  const tabs = s ? [["overview", "Overview", "home", to(s)], ["files", "Files", "folder", to(s, "files")], ["domain", "Domains", "globe", to(s, "domain")], ["email", "Email", "mail", to(s, "email")]]
    : [["home", "Home", "home", "#/account"], ["websites", "Websites", "window", "#/account/websites"], ["email", "Email", "mail", "#/account/email"], ["billing", "Billing", "card", "#/account/billing"]];
  set("hd_tabs", h`${tabs.map(t => h`<a href="${t[3]}" class="${t[0] === on ? "on" : ""}">${ic(t[2])}${t[1]}</a>`)}<button data-do="open">${ic("menu")}Menu</button>`);
  const nm = (ACCT.name || "").trim();
  set("hd_i", h`${(nm || ACCT.email || "?").charAt(0).toUpperCase()}`); set("hd_w", h`${nm.split(/\s+/)[0] || "Account"}`);
}
function page(o) {
  document.title = o.title + " | Hostral";
  const m = el("hd_main"); m._was = null;
  set(m, h`<header class="phd"><div><h1>${o.title}</h1>${o.sub ? h`<p>${o.sub}</p>` : ""}</div>${o.acts ? h`<div class="as" id="hd_acts">${o.acts}</div>` : ""}</header><div id="hd_job" aria-live="polite"></div><div id="hd_note" aria-live="polite"></div><div id="hd_b">${o.body || skel()}</div>`);
  if (D.note) { note(D.note.t, D.note.k); D.note = null; }
}
const body = html => set("hd_b", html);
const skel = n => h`<div aria-busy="true" aria-label="Loading">${Array.from({ length: n || 3 }, (_, i) => h`<div class="skl" style="height:${i ? 74 : 150}px;margin-bottom:14px"></div>`)}</div>`;
const say = (t, k, more) => h`<div class="say ${k || ""}">${ic(k === "ok" ? "ok" : k ? "warn" : "help")}<div>${t}${more || ""}</div></div>`;
const note = (t, k) => set("hd_note", t ? say(t, k == null ? "ok" : k) : raw(""));
const oops = (t, again) => h`<div class="c none"><b>This page did not load</b><p>${t}</p><button class="b o" data-do="${again || "retry"}">Try again</button></div>`;
const spin = () => raw('<span class="spin" aria-hidden="true"></span>');

/* The live picture of a website is the real page, drawn at desktop size and
   scaled down to fit. */
function fit() { all(".bw-v").forEach(v => { if (v.firstElementChild && v.clientWidth) v.style.setProperty("--k", String(v.clientWidth / 1280)); }); }
addEventListener("resize", fit);

/* ------------------------------------------------------------- pop-up menu */
function shutPop() { const p = el("hd_pop"); if (p) { const b = p._by; p.remove(); if (b) b.setAttribute("aria-expanded", "false"); } }
function pop(btn, items, cls) {
  const was = el("hd_pop"), mine = was && was._by === btn; shutPop(); if (mine) return;
  const w = document.createElement("div"); w.id = "hd_pop"; w.className = "popm " + (cls || ""); w._by = btn; btn.setAttribute("aria-expanded", "true");
  items.filter(x => x !== false).forEach(x => {
    if (!x) { w.append(document.createElement("hr")); return; }
    if (x instanceof Html) { const d = document.createElement("div"); d.innerHTML = x.s; w.append(...d.childNodes); return; }
    const b = document.createElement(x.href ? "a" : "button"); if (x.href) { b.href = x.href; if (x.blank) { b.target = "_blank"; b.rel = "noopener"; } }
    b.className = x.k || ""; b.innerHTML = h`${x.i ? ic(x.i) : ""}<span>${x.t}</span>`.s; b.addEventListener("click", () => { shutPop(); if (x.go) x.go(); }); w.append(b);
  });
  btn.parentNode.append(w);
  const r = w.getBoundingClientRect(); if (r.bottom > innerHeight - 12 && r.top > r.height + 80) w.classList.add("up");
  const f = w.querySelector("button,a"); if (f) f.focus({ preventScroll: true });
}

/* ---------------------------------------------------------------- dialogs */
let dgN = 0;
function strong() {                                   /* a password nobody has to think of */
  const set1 = "abcdefghjkmnpqrstuvwxyz", set2 = "ABCDEFGHJKMNPQRSTUVWXYZ", set3 = "23456789", set4 = "-_!@#%+=", any = set1 + set2 + set3, r = n => { const a = new Uint32Array(1); let v; do { crypto.getRandomValues(a); v = a[0]; } while (v >= 4294967296 - (4294967296 % n)); return v % n; };
  const p = Array.from({ length: 13 }, () => any[r(any.length)]); [set1, set2, set3, set4, set4].forEach(s => p.splice(r(p.length + 1), 0, s[r(s.length)])); return p.join("");
}
function field(f, id) {
  const i = id + f.id, hint = f.hint ? h`<span class="ht" id="${i}h">${f.hint}</span>` : "", d = f.hint ? raw(` aria-describedby="${i}h"`) : "";
  if (f.html) return f.html;
  if (f.type === "check") return h`<div class="fi"><label class="ck2"><input type="checkbox" id="${i}"${raw(f.value ? " checked" : "")}><span>${f.label}</span></label>${hint}</div>`;
  const cl = "fi" + (f.full ? " full" : "");
  if (f.type === "select") return h`<div class="${cl}"><label for="${i}">${f.label}</label><select id="${i}"${d}>${f.options.map(o => h`<option value="${o[0]}"${raw(String(o[0]) === String(f.value) ? " selected" : "")}>${o[1]}</option>`)}</select>${hint}</div>`;
  if (f.type === "area") return h`<div class="fi"><label for="${i}">${f.label}</label><textarea id="${i}" rows="${f.rows || 4}" placeholder="${f.ph || ""}"${d}></textarea>${hint}</div>`;
  if (f.type === "password") return h`<div class="fi"><label for="${i}">${f.label}</label><div class="jn"><input type="password" id="${i}" autocomplete="${f.auto || "new-password"}" spellcheck="false"${d}><button type="button" class="ib" data-x="eye" aria-label="Show the password">${ic("eye")}</button></div>${f.make === false ? "" : h`<div class="pwx"><button type="button" class="lnk" data-x="make">Make a strong one</button><button type="button" class="lnk" data-x="copy" hidden>Copy it</button></div>`}${hint}</div>`;
  const inp = h`<input type="${f.type || "text"}" id="${i}" value="${f.value || ""}" placeholder="${f.ph || ""}" autocomplete="${f.auto || "off"}" autocapitalize="none" spellcheck="false"${raw(f.max ? ` maxlength="${+f.max}"` : "")}${d}>`;
  return h`<div class="${cl}"><label for="${i}">${f.label}</label>${f.pre || f.post || f.pick ? h`<div class="jn">${f.pre ? h`<span>${f.pre}</span>` : ""}${inp}${f.post ? h`<span>${f.post}</span>` : ""}${f.pick ? h`<select id="${i}_p" aria-label="Domain" style="max-width:55%">${f.pick.map(o => h`<option value="${o}">${f.joint || "@"}${o}</option>`)}</select>` : ""}</div>` : inp}${hint}</div>`;
}
/* Asks for a few things, does the job, and shows either the answer or what to
   change. run() may return Html to show in place of the form. */
function ask(o) {
  const id = "dg" + (++dgN) + "_", dlg = document.createElement("dialog"), fs = o.fields || [];
  dlg.className = "dg" + (o.wide ? " wide" : "") + (o.cls ? " " + o.cls : ""); dlg.setAttribute("aria-labelledby", id + "t");
  dlg.innerHTML = h`<form novalidate style="display:contents"><div class="dg-h"><h2 id="${id}t">${o.title}</h2><button type="button" class="ib" data-x="close" aria-label="Close">${ic("x")}</button></div>
    <div class="dg-b">${o.text ? h`<p>${o.text}</p>` : ""}${o.html || ""}${fs.map(f => field(f, id))}<div class="err" role="alert"></div></div>
    <div class="dg-f">${o.left ? h`<span class="lft">${o.left}</span>` : ""}${o.ok ? h`<button type="button" class="b o" data-x="close">${o.no || "Cancel"}</button><button class="b ${o.danger ? "d" : "p"}" data-x="ok">${o.ok}</button>` : h`<button type="button" class="b p" data-x="close">${o.no || "Done"}</button>`}</div></form>`.s;
  const app = el("app"); app.append(dlg);
  const err = dlg.querySelector(".err"), ok = dlg.querySelector('[data-x="ok"]'), get = f => { const e = el(id + f.id); return !e ? "" : f.type === "check" ? e.checked : f.type === "password" || f.type === "area" ? e.value : f.pick ? e.value.trim().split("@")[0] + "@" + el(id + f.id + "_p").value : e.value.trim(); };
  const close = () => { if (dlg.isConnected) { dlg.close(); dlg.remove(); if (o.closed) o.closed(); } };
  const bad = (t, f) => { err.innerHTML = t ? say(t, "bad").s : ""; if (t) { const e = f && el(id + f.id); if (e) e.focus(); else err.scrollIntoView({ block: "nearest" }); } };
  dlg.addEventListener("cancel", e => { if (dlg._busy) e.preventDefault(); }); dlg.addEventListener("close", () => { dlg.remove(); });
  dlg.addEventListener("mousedown", e => { if (e.target === dlg && !dlg._busy && !fs.length && !o.keep) close(); });
  dlg.addEventListener("click", e => {
    const b = e.target.closest("[data-x]"); if (!b) return; const x = b.dataset.x;
    if (x === "close" && !dlg._busy) close();
    const box = b.closest(".fi"), inp = box && box.querySelector("input");
    if (x === "eye") { inp.type = inp.type === "password" ? "text" : "password"; b.setAttribute("aria-label", inp.type === "password" ? "Show the password" : "Hide the password"); }
    if (x === "make") { bad(""); inp.value = strong(); inp.type = "text"; box.querySelector('[data-x="copy"]').hidden = false; b.textContent = "Make another"; }
    if (x === "copy") copy(inp.value, b);
  });
  dlg.addEventListener("input", () => bad(""));
  dlg.querySelector("form").addEventListener("submit", async e => {
    e.preventDefault(); if (dlg._busy || !o.run) return; bad("");
    const v = {};
    for (const f of fs) {
      if (f.html) continue; v[f.id] = get(f); let t = "";
      if (f.need && !v[f.id]) t = f.need; else if (f.word && String(v[f.id]).toLowerCase() !== f.word.toLowerCase()) t = "Type " + f.word + " to confirm."; else if (f.type === "password" && v[f.id].length < (f.min || 10)) t = "Choose a password of at least " + (f.min || 10) + " characters."; else if (f.type === "password" && /['"`\\\s]/.test(v[f.id]) && f.make !== false) t = "Leave out spaces, quote marks and backslashes in the password."; else if (f.test) t = f.test(v[f.id], v);
      if (t) { bad(t, f); return; }
    }
    set("hd_note", raw("")); dlg._busy = true; const label = ok.innerHTML; ok.disabled = true; ok.innerHTML = h`${spin()}${o.doing || "One moment"}`.s;
    try {
      const r = await o.run(v, dlg); dlg._busy = false;
      if (r instanceof Html) { dlg.querySelector(".dg-b").innerHTML = r.s; dlg.querySelector(".dg-f").innerHTML = h`<button type="button" class="b p" data-x="close">Done</button>`.s; dlg.querySelector(".dg-f .b").focus(); }
      else close();
    } catch (x) { dlg._busy = false; if (!dlg.isConnected) return; ok.disabled = false; ok.innerHTML = label; if (x instanceof Quiet) { close(); return; } bad(x.message); }
  });
  dlg.showModal();
  const first = dlg.querySelector(".dg-b input:not([type=checkbox]),.dg-b select,.dg-b textarea"); (first || dlg.querySelector(".dg-f .b:last-child")).focus();
  if (o.ready) o.ready(dlg, id);
  return dlg;
}
const typed = (word, label) => ({ id: "confirm", label: label || h`Type <b>${word}</b> to confirm`, word });
const vals = rows => h`<div class="vals">${rows.filter(Boolean).map(r => h`<div><span>${r[0]}</span><code>${r[1]}</code><button type="button" class="ib" data-do="copy" data-v="${r[1]}" aria-label="Copy ${r[0]}">${ic("copy")}</button></div>`)}</div>`;
async function copy(t, b) {
  try { await navigator.clipboard.writeText(t); } catch (e) { const a = document.createElement("textarea"); a.value = t; a.style.cssText = "position:fixed;opacity:0"; (document.querySelector("dialog[open]") || document.body).append(a); a.select(); document.execCommand("copy"); a.remove(); }
  if (!b) return; if (b.classList.contains("ib")) { const w = b.innerHTML; b.innerHTML = ic("ok").s; b.style.color = "#0A7F5C"; setTimeout(() => { b.innerHTML = w; b.style.color = ""; }, 1400); } else { const w = b.textContent; b.textContent = "Copied"; setTimeout(() => { b.textContent = w; }, 1400); }
}

/* ---------------------------------------------------- jobs that take a while */
const DOING = { backup: "Making your backup. You can leave this page; it carries on by itself.", restore: "Putting your backup back. This can take a few minutes; it carries on by itself.", wordpress: "Working on WordPress. This usually takes under a minute.", weekly: "Making your weekly backup." };
function jobDraw(j) {
  if (j && j.state === "working") { D.busy = D.site.key; D.told = ""; set("hd_job", h`<div class="say">${spin()}<div>${DOING[j.what] || "Working on it."}</div></div>`); return; }
  if (j && D.busy === D.site.key) { D.busy = null; D.told = j.said; set("hd_job", say(j.said, j.state === "done" ? "ok" : "bad")); return; }
  if (!j || D.told !== j.said) set("hd_job", raw(""));      /* one that ended before this visit is old news */
}
/* A job has just been asked for: follow it, or show how it ended if it was quick. */
const stale = what => { const k = D.site && D.seen.get(D.site.key + "/" + what); if (k) k.at = 0; };      /* still shown, but asked for again next time */
function begun(r) { forget(); D.busy = D.site && D.site.key; if (r.job && r.job.state === "working") jobWatch(r.job); else redo(); }
function jobWatch(j) {                                /* looks again every few seconds until it is finished */
  if (!D.site) return; clearTimeout(D.timer); const n = D.nav; jobDraw(j);
  if (!j || j.state !== "working") return;
  D.timer = setTimeout(async () => {
    if (n !== D.nav) return;
    try { const x = (await web("job")).job; if (n !== D.nav) return; if (x && x.state === "working") { jobWatch(x); return; } jobDraw(x); forget(); PAGES[D.parts[3] || "overview"].call(null, true); } catch (e) { jobWatch(j); }
  }, 2500);
}

/* ------------------------------------------------- one website, up close */
const MADE = { builder: "Hostral website builder", wordpress: "WordPress", files: "Your own files", empty: "Nothing yet", unknown: "" };
function health(s, j) {                               /* what to say about it, in one line */
  if (!runs(s)) return /Suspended/.test(s.status) ? { k: "bad", t: "Switched off", l: "Payment is overdue. Your website is kept safe and comes back as soon as the account is paid." } : { k: "wait", t: s.status, l: "This usually takes a few minutes. We will email you when it is ready." };
  const p = j.home || {};
  if (j.kind === "empty") return { k: "off", t: "Nothing on it yet", l: "Your hosting is ready. Choose how you would like to start." };
  if (!p.points_to) return { k: "wait", t: "Waiting for the address", l: "This address does not lead here yet. New addresses can take up to an hour to reach everyone." };
  if (j.ip && p.points_to !== j.ip) return { k: "wait", t: "Address leads elsewhere", l: "This address points to a different server, so visitors do not see this website yet." };
  if (p.up) return { k: "ok", t: "Online", l: (p.title && p.title !== j.address ? "“" + p.title + "” " : "Your home page ") + "opens in " + (p.ms / 1000).toFixed(1) + " seconds." };
  if (p.status === 404 || p.status === 403) return { k: "wait", t: "No home page", l: "Visitors see an error because there is no home page in your website folder." };
  if (p.status) return { k: "bad", t: "Showing an error", l: "Your website answered with error " + p.status + ". The error log says why." };
  return { k: "bad", t: "Not answering", l: "Your website did not answer just now. Send us a message if this lasts more than a few minutes." };
}
function picture(s, j, small) {
  const addr = j ? j.address : s.domain, on = j && j.ssl && j.ssl.state === "on", url = (j && j.home && j.home.https ? "https://" : "http://") + addr;
  let inner;
  if (!runs(s)) inner = h`<div class="bw-n"><b>${/Suspended/.test(s.status) ? "Switched off for now" : "Being set up"}</b></div>`;
  else if (!j) inner = h`<div class="skl" style="position:absolute;inset:0;border-radius:0"></div>`;
  else if (j.kind === "empty") inner = h`<div class="bw-n"><b>Your website starts here</b>${small ? "" : h`<p>Design a page yourself, install WordPress, or upload a site you already have.</p><div class="as"><a class="b p" href="#/account/builder/${keyOf(s)}">Design a page</a><a class="b o" href="${to(s, "wordpress")}">Install WordPress</a><a class="b o" href="${to(s, "files")}">Upload files</a></div>`}</div>`;
  else if (j.home && j.home.up && j.home.frame) inner = h`<iframe src="${url}/?hostral_preview=1" title="Your website" loading="lazy" tabindex="-1" aria-hidden="true" sandbox="allow-scripts allow-same-origin" referrerpolicy="no-referrer"></iframe><a class="bw-go" href="${small ? to(s) : url}"${raw(small ? "" : ' target="_blank" rel="noopener"')} aria-label="${small ? "Manage " : "Open "}${addr}"></a>`;
  else inner = h`<div class="bw-n"><span class="ltr">${addr.charAt(0)}</span><b>${(j.home && j.home.title) || addr}</b>${j.home && j.home.up ? "" : h`<p>${health(s, j).t}</p>`}</div>`;
  return h`<div class="bw"><div class="bw-bar"><button class="ib" data-do="reshoot" aria-label="Reload the picture">${ic("again")}</button><a class="bw-url" href="${url}" target="_blank" rel="noopener">${ic("lock", on ? "ok" : "")}<span>${addr}</span></a><button class="ib" data-do="copy" data-v="${url}" aria-label="Copy the address">${ic("copy")}</button></div><div class="bw-v">${inner}</div></div>`;
}
function editButton(s, j) {
  if (!j || !runs(s)) return "";
  if (j.kind === "wordpress") return h`<button class="b p" data-do="wpgo" data-k="${keyOf(s)}">Open WordPress</button>`;
  if (j.kind === "files") return h`<a class="b p" href="${to(s, "files")}">Edit files</a>`;
  return h`<a class="b p" href="#/account/builder/${keyOf(s)}">${j.kind === "empty" ? "Build my website" : "Edit website"}</a>`;
}
/* mailboxes bought on their own at this name; they are not on the website's server */
const boxesAt = n => services().filter(x => x.manage === "mailbox" && String(x.domain).toLowerCase().endsWith("@" + String(n).toLowerCase()));
function facts(s, j) {
  const st = runs(s) && !j ? null : health(s, j), full = j && runs(s), url = full && (j.home && j.home.https ? "https://" : "http://") + j.address;
  if (!st) return h`<div class="skl" style="height:22px;width:120px"></div><div class="skl" style="height:32px;margin-top:14px"></div><div class="skl" style="height:180px;margin-top:22px"></div>`;
  const pct = full && j.disk[1] ? j.disk[0] / j.disk[1] * 100 : 0, post = full ? j.mailboxes + boxesAt(j.address).length : 0;
  return h`<span class="st ${st.k}">${st.t}</span><h2>${full ? j.address : s.domain}</h2><p class="lead">${st.l}${st.k === "bad" && full && j.home.status ? h` <a class="tl" href="${to(s, "errors")}">Open the error log</a>` : ""}</p>
    ${full ? h`<div class="as">${editButton(s, j)}${j.kind === "empty" ? "" : h`<a class="b o" href="${url}" target="_blank" rel="noopener">Visit site</a>`}</div>
    <dl class="facts"><div><dt>Domain</dt><dd>${j.connected ? j.address : "Temporary address"}</dd><a class="tl" href="${to(s, "domain")}">${j.connected ? "Manage" : "Connect yours"}</a></div>
      <div><dt>Email</dt><dd>${post ? many(post, "address", "addresses") : "None yet"}</dd><a class="tl" href="${j.mailboxes || !post ? to(s, "email") : "#/account/email"}">${post ? "Manage" : "Create"}</a></div>
      <div><dt>Backup</dt><dd>${j.last_backup ? when(j.last_backup) : j.weekly ? "First one tonight" : "None yet"}</dd><a class="tl" href="${to(s, "backups")}">${j.last_backup ? "Restore" : "Back up"}</a></div>
      <div><dt>Storage</dt><dd>${size(j.disk[0])}${j.disk[1] ? " of " + size(j.disk[1]) : ""}${pct >= 80 ? h` <span class="pill ${pct >= 95 ? "bad" : "wait"}">${Math.round(pct)}% full</span>` : ""}</dd><a class="tl" href="${to(s, "plan")}">Details</a></div>
      <div><dt>Plan</dt><dd>${s.name}, ${cost(s)}</dd><a class="tl" href="${to(s, "plan")}">Change</a></div></dl>` : /Suspended/.test(s.status) ? h`<div class="as"><a class="b p" href="#/account/billing">Go to billing</a></div>` : ""}`;
}
function steps(s, j) {                                /* what is left to do, worked out from the site itself */
  const L = [["Put something on your website", j.kind !== "empty", "#/account/builder/" + keyOf(s), "Start"], ["Connect your own domain", j.connected, to(s, "domain"), "Connect"],
    ["Create an email address", j.mailboxes > 0 || services().some(x => x.manage === "mailbox"), to(s, "email"), "Create"], ["Get the secure padlock", (j.ssl || {}).state === "on", to(s, "security"), "Check"]];
  if (D.two !== null) L.push(["Turn on two-step sign-in", D.two, "#/account/profile", "Turn on"]);
  const n = L.filter(x => x[1]).length; if (n === L.length) return null;
  return h`<div class="chd"><h3>Finish setting up</h3><span class="rm t">${n} of ${L.length} done</span></div><div class="prog"><i style="width:${Math.max(4, Math.round(n / L.length * 100))}%"></i></div><ul class="steps">${L.map(x => h`<li class="${x[1] ? "done" : ""}"><i class="mark">${x[1] ? ic("ok") : ""}</i><span>${x[0]}</span>${x[1] ? "" : h`<a class="tl" href="${x[2]}">${x[3]}</a>`}</li>`)}</ul>`;
}
async function twoStep() { if (D.two === null) { try { D.two = !!(await call("/account/twostep")).on; } catch (e) { /* the list simply goes without it */ } } }

/* ================================================================ pages */
const PAGES = {}, TOP = {};

/* ---------------------------------------------------------------- home */
const SELL = [["hosting", "A website", "from $14.95 a month", "window", "Hosting in Sydney with a website builder, WordPress in one press, and email at your own name."], ["domains", "A domain name", "from $24.95 a year", "globe", "The name people type to find you. Search for a new one, or bring one you already own."],
  ["email", "A business mailbox", "from $4 a month", "mail", "An address such as hello@yourbusiness.com.au, without needing a website."], ["drive", "Shared team files", "from $9 a month", "drive", "One place for your documents, with a login for each of your people."]];
const sell = () => h`<div class="jobs" style="grid-template-columns:repeat(auto-fit,minmax(210px,1fr))">${SELL.map(x => h`<a href="#/account/add/${x[0]}">${ic(x[3])}<span>${x[1]}<small style="display:block;font-weight:400;color:#5B6577">${x[2]}</small></span></a>`)}</div>`;
function restRow(s) {
  const bad = /Suspended|Cancelled/.test(s.status), k = s.type === "domain" || s.type === "transfer" ? "globe" : s.type === "storage" ? "drive" : s.manage === "mailbox" || (s.links || []).some(l => /webmail/i.test(l.label)) ? "mail" : s.cert ? "lock" : "server";
  const act = s.manage === "domain" ? h`<a class="b o s" href="#/account/domain/${keyOf(s)}">Manage</a>` : s.manage === "mailbox" ? h`<a class="b o s" href="https://webmail.hostral.com.au/?_user=${encodeURIComponent(s.domain)}" target="_blank" rel="noopener">Open mail</a><a class="b o s" href="#/account/mailbox/${keyOf(s)}">Manage</a>`
    : s.team ? h`<a class="b o s" href="#/account/drive">Manage</a>` : s.cert && s.cert.issued ? h`<button class="b o s" data-do="cert" data-c="${s.cert.id}">Download certificate</button>` : h`<button class="b o s" data-do="about" data-o="${s.order_id}">Get help</button>`;
  return h`<li><span class="ri">${ic(k)}</span><div class="rt"><b>${label(s)}</b><small>${label(s) !== kindOf(s) ? kindOf(s) + ", " : ""}${cost(s)}</small></div><span class="st ${bad ? "bad" : /set up|under way|Waiting/.test(s.status) ? "wait" : "ok"}">${s.status}</span><div class="ra">${act}</div></li>`;
}
const rank = s => /domain|transfer/.test(s.type) ? 1 : s.manage === "mailbox" ? 2 : s.type === "storage" ? 3 : 4;
TOP.home = async function () {
  const hr = new Date().getHours(), first = (ACCT.name || "").trim().split(/\s+/)[0], w = webs(), rest = services().filter(s => s.type !== "hosting" && !/Cancelled/.test(s.status)).sort((a, b) => rank(a) - rank(b)), off = services().filter(s => /Suspended/.test(s.status));
  page({ title: (!services().length ? "Welcome" : hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening") + (first ? ", " + first : ""), sub: services().length ? "" : "What would you like to set up first?", body: h`
    ${off.length ? say(h`<b>Payment is overdue.</b> ${off.map(s => s.domain || s.name).join(", ")} ${off.length === 1 ? "is" : "are"} switched off until the account is paid. Nothing has been deleted.`, "bad", h`<div class="as"><a class="b o s" href="#/account/billing">Go to billing</a></div>`) : ""}
    ${w.length === 1 ? h`<section class="site"><div id="hm_v"></div><div class="site-s" id="hm_f"></div></section><section id="hm_s"></section>`
      : w.length ? h`<div class="wg">${w.map((s, i) => h`<article class="wc" id="wc_${i}"></article>`)}</div>`
      : services().length ? "" : h`<div class="start">${SELL.map(x => h`<a href="#/account/add/${x[0]}"><span class="si">${ic(x[3])}</span><span><b>${x[1]}</b><span>${x[4]}</span><em>${x[2]}</em></span></a>`)}</div><p class="t" style="margin-top:20px">Not sure where to begin? <button class="lnk" data-do="chat">Ask a person</button></p>`}
    ${rest.length ? h`<h2>${w.length ? "Everything else you run" : "What you run"}</h2><section class="c flt"><ul class="rows">${rest.map(restRow)}</ul></section>` : ""}
    ${services().length ? h`<h2>Add to your account</h2>${sell()}` : ""}` });
  if (w.length === 1) {
    const s = w[0], draw = (j, e) => { if (e) { set("hm_f", say(e, "bad")); set("hm_v", picture(s, null)); return; } set("hm_v", picture(s, j)); set("hm_f", facts(s, j)); const st = j && runs(s) && steps(s, j); set("hm_s", st ? h`<div class="c" style="margin-top:28px">${st}</div>` : raw("")); };
    if (!runs(s)) { draw(null); return; }
    if (!seen("overview", s)) draw(null);
    const n = D.nav; await Promise.all([overview(s, draw), twoStep()]); if (n === D.nav && seen("overview", s)) draw(seen("overview", s));
  } else w.forEach((s, i) => cardInto("wc_" + i, s));
};
function card(s, j) {
  const st = runs(s) && !j ? { k: "off", t: "Loading" } : health(s, j);
  return h`${picture(s, j, true)}<div class="inn"><h3>${runs(s) ? h`<a href="${to(s)}">${j ? j.address : s.domain}</a>` : s.domain}</h3><span class="st ${st.k}">${st.t}</span><small class="t" style="color:#5B6577">${s.name} plan, ${cost(s)}</small>${runs(s) ? h`<div class="as"><a class="b o s" href="${to(s)}">Manage</a>${j && j.kind !== "empty" ? h`<a class="b q s" href="${(j.home && j.home.https ? "https://" : "http://") + j.address}" target="_blank" rel="noopener">Visit site</a>` : ""}</div>` : ""}</div>`;
}
function cardInto(id, s) { set(id, card(s, seen("overview", s))); if (runs(s)) overview(s, (j, e) => set(id, e ? h`${picture(s, null, true)}<div class="inn"><h3><a href="${to(s)}">${s.domain}</a></h3><span class="st bad">Did not answer</span><small>${e}</small></div>` : card(s, j))); }

TOP.websites = async function () {
  const w = webs();
  page({ title: "Websites", sub: w.length ? "Choose one to change it." : "", body: h`<div class="wg">${w.map((s, i) => h`<article class="wc" id="wc_${i}"></article>`)}<a class="wn" href="#/account/add/hosting">${ic("plus")}Add a website<small>Hosting in Sydney, with the website builder and email included</small></a></div>` });
  w.forEach((s, i) => cardInto("wc_" + i, s));
};

/* ------------------------------------------------------------- a website */
PAGES.overview = async function () {
  const s = D.site.s;
  document.title = s.domain + " | Hostral"; const m = el("hd_main"); m._was = null;
  set(m, h`<h1 class="sr" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)">${s.domain}</h1><div id="hd_job" aria-live="polite"></div><div id="hd_note" aria-live="polite"></div><section class="site" style="margin-top:10px"><div id="ov_v"></div><div class="site-s" id="ov_f"></div></section><section id="ov_h"></section><section id="ov_t"></section><div class="pair" style="margin-top:28px"><section class="c" id="ov_c"></section><section class="c" id="ov_s"></section></div>`);
  if (D.note) { note(D.note.t, D.note.k); D.note = null; }
  const n = D.nav;
  const draw = (j, e) => {
    if (e) { set("ov_f", h`${say(e, "bad")}<button class="b o" data-do="retry">Try again</button>`); return; }
    set("ov_v", picture(s, j)); set("ov_f", facts(s, j)); if (!j) return;
    const php = parseFloat(j.php || 0), pk = !php ? "" : php >= 8.3 ? "ok" : php >= 8.2 ? "wait" : "bad", ssl = (j.ssl || {}).state, sc = j.scan;
    const it = (page, k, i, t, d) => h`<a href="${to(s, page)}"><span class="hi ${k}">${ic(i)}</span><span><b>${t}</b><small>${d}</small></span></a>`;
    set("ov_h", h`<div class="health">${it("security", ssl === "on" ? "ok" : "wait", "lock", ssl === "on" ? "Padlock on" : ssl === "working" ? "Padlock on its way" : "Padlock not on yet", ssl === "on" ? "Renews itself" + (j.ssl.until ? " by " + day(j.ssl.until, true) : "") : "Free, and we ask for it for you")}
      ${it("backups", j.last_backup || j.weekly ? "ok" : "wait", "history", j.weekly ? "Weekly backups on" : j.last_backup ? "Backed up" : "No backup yet", j.last_backup ? "Last one " + low(when(j.last_backup)) : j.weekly ? "The first one runs tonight" : "Make one in one press")}
      ${it("php", pk, "code", php ? "PHP " + j.php : "PHP", !php ? "Checking" : pk === "ok" ? "Up to date" : pk === "wait" ? "Time to move up a version" : "Too old to be safe")}
      ${it("security", !sc ? "" : sc.found ? "bad" : "ok", "shield", !sc ? "Not checked for malware" : sc.found ? many(sc.found, "file") + " to look at" : "No malware found", !sc ? "Takes under a minute" : "Checked " + low(when(sydney(sc.at))))}</div>`);
    set("ov_t", h`<h2>What would you like to do?</h2><div class="jobs">${[["files", "Upload or change files", "folder"], ["email", "Create an email address", "mail"], ["domain", j.connected ? "Manage your domain" : "Connect your own domain", "globe"], ["backups", "Back up or restore", "history"], ["wordpress", j.kind === "wordpress" ? "Manage WordPress" : "Install WordPress", "blocks"], ["databases", "Work with databases", "db"]].map(x => h`<a href="${to(s, x[0])}">${ic(x[2])}<span>${x[1]}</span></a>`)}</div>`);
    const st = steps(s, j);
    set("ov_s", st || h`<h3>All set up</h3><p class="t">Your website, domain, email and padlock are in place. If you want a hand with anything else, press the chat button and a person answers.</p>`);
    side();
  };
  if (!seen("overview")) draw(null);
  set("ov_c", h`<h3>Visitors</h3><div class="skl" style="height:120px;margin-top:16px"></div>`);
  overview(s, draw).then(() => { const j = seen("overview"); if (n === D.nav && j && j.job) jobWatch(j.job); });
  twoStep().then(() => { if (n === D.nav && seen("overview")) draw(seen("overview")); });
  show("visitors", v => set("ov_c", h`<div class="chd"><h3>Visitors</h3><a class="tl" href="${to(s, "visitors")}">See more</a></div>${chart(v.days, true)}`), { fresh: 300000, fail: () => set("ov_c", h`<h3>Visitors</h3><p class="t">The visitor count could not be read just now.</p>`) });
};
function chart(days, small) {
  const top = Math.max(1, ...days.map(d => d.visitors)), sum = days.reduce((a, d) => a + d.visitors, 0), pages = days.reduce((a, d) => a + d.pages, 0);
  return h`<div class="figs"><div><span class="fig">${sum.toLocaleString("en-AU")}<small>${sum === 1 ? "visit" : "visits"} in 30 days</small></span></div>${small ? "" : h`<div><span class="fig">${pages.toLocaleString("en-AU")}<small>pages opened</small></span></div>`}</div>
    <div class="bars${small ? " low" : ""}" role="img" aria-label="Visits each day for the last 30 days, ${sum} in all, ${top} on the busiest day">${days.map(d => h`<span${raw(small ? "" : ' tabindex="0"')} data-t="${day(d.day, true)}: ${many(d.visitors, "visit")}"><i style="height:${d.visitors ? Math.max(3, Math.round(d.visitors / top * 100)) : 0}%"></i></span>`)}</div><div class="barx"><span>${day(days[0].day, true)}</span><span>Today</span></div>`;
}

/* --------------------------------------------------------------- files */
const EDITS = /\.(html?|css|js|json|txt|md|php|xml|svg|csv|ini|ya?ml)$|^\.(htaccess|user\.ini)$/i, PICS = /\.(png|jpe?g|gif|webp|avif|ico|bmp)$/i, PACKS = /\.(zip|tar|tgz|tar\.gz)$/i;
const folderNow = () => D.files[D.site.key] || "public_html";
PAGES.files = async function () {
  if (D.parts[4]) D.files[D.site.key] = decodeURIComponent(D.parts.slice(4).join("/"));
  page({ title: "Files", sub: "Everything your website is made of. What is in this folder is what visitors can open.", acts: h`<button class="b o" data-do="bin">${ic("bin")}Bin</button>` });
  await filesDraw();
};
async function filesDraw(folder) {
  if (folder) D.files[D.site.key] = folder;
  const n = D.nav, f = folderNow(), had = seen("files:" + f);
  const draw = j => {
    D.list = j; const parts = j.folder.split("/");
    body(h`<section class="c flt drop" id="fl"><div class="fbar"><div class="crumb">${parts.map((p, i) => i === parts.length - 1 ? h`<b>${i ? p : "Website folder"}</b>` : h`<button data-do="fgo" data-f="${parts.slice(0, i + 1).join("/")}">${i ? p : "Website folder"}</button><span>/</span>`)}</div>
      <button class="b o s" data-do="fnew" data-k="folder">New folder</button><button class="b o s" data-do="fnew" data-k="file">New file</button><button class="b p s" data-do="fup">${ic("up")}Upload</button><input type="file" id="fl_in" multiple hidden></div><div class="ups" id="ups"></div>
      ${j.files.length ? h`<table class="ft"><thead><tr><th>Name</th><th>Size</th><th>Changed</th><th><span style="position:absolute;opacity:0">More</span></th></tr></thead><tbody>${j.files.map((r, i) => h`<tr><td><button class="fn" data-do="fopen" data-i="${i}">${ic(r.dir ? "folder" : PICS.test(r.name) ? "image" : PACKS.test(r.name) ? "zip" : "file", r.dir ? "dir" : "")}<span>${r.name}</span></button></td><td>${r.size}</td><td>${day(r.when)}</td><td><span class="pr"><button class="ib" data-do="fmore" data-i="${i}" aria-haspopup="true" aria-label="More for ${r.name}">${ic("dots")}</button></span></td></tr>`)}</tbody></table>`
        : h`<div class="none"><b>This folder is empty</b><p>Drop files here, or press Upload.</p></div>`}</section>
      ${j.folder === "public_html" ? h`<div class="c"><div class="chd"><div><h3>Try changes on a copy</h3><p class="t">Makes a copy of your website in a folder called test-copy, with its own address. Your live pages are not touched. A fresh copy replaces the old one.</p></div><button class="b o s" data-do="fcopy">Make a test copy</button></div></div>` : ""}`);
  };
  if (had) draw(had); else body(skel());
  try { const j = await web("files?folder=" + encodeURIComponent(f)); keep("files:" + f, j); if (n === D.nav && folderNow() === f) draw(j); }
  catch (e) { if (n === D.nav && !(e instanceof Quiet)) { if (f !== "public_html") { D.files[D.site.key] = "public_html"; note(e.message, "bad"); filesDraw(); } else body(oops(e.message)); } }
}
const fileAt = i => { const r = D.list.files[+i]; return Object.assign({ path: D.list.folder + "/" + r.name }, r); };
async function fileDo(what, path, more) { const r = await web("file", "POST", Object.assign({ do: what, path }, more)); forget(); await filesDraw(); return r; }
async function download(b) { const t = (await web("ticket", "POST", b)).ticket; const a = document.createElement("a"); a.href = BACKEND + "/account/download/" + encodeURIComponent(t); a.rel = "noopener"; document.body.append(a); a.click(); a.remove(); }
function upload(list) {
  const f = folderNow(), auth = "Bearer " + ACCT.token, files = Array.from(list), key = D.site.key, n = D.nav; let left = files.length;
  files.forEach(file => {
    const row = document.createElement("div"), box = el("ups"); row.innerHTML = h`<span style="flex:none;max-width:45%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${file.name}</span><div class="prog"><i style="width:2%"></i></div><span>0%</span>`.s; if (box) box.append(row);
    const bar = row.querySelector("i"), tx = row.lastElementChild, done = t => { left--; if (t) { tx.textContent = t; tx.style.color = "#B3261E"; row.querySelector(".prog").remove(); } else row.remove(); if (!left && n === D.nav) { forget(); if (!all("#ups div").length) filesDraw().then(() => toast(files.length === 1 ? files[0].name + " uploaded." : files.length + " files uploaded.")); else filesKeep(); } };
    if (file.size > 60000000) { done("Larger than 60 MB. Use an FTP program for this one."); return; }
    const x = new XMLHttpRequest(); x.open("POST", BACKEND + "/account/service/" + key + "/files?upload=" + encodeURIComponent(file.name) + "&folder=" + encodeURIComponent(f)); x.setRequestHeader("Authorization", auth);
    x.upload.onprogress = e => { if (e.lengthComputable) { const p = Math.round(e.loaded / e.total * 100); bar.style.width = p + "%"; tx.textContent = p >= 100 ? "Saving" : p + "%"; } };
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch (e) { /* not ours */ } done(x.status < 300 ? "" : j.error || (x.status === 413 ? "That file is too large." : "That did not upload.")); };
    x.onerror = () => done("The connection dropped. Try that one again."); x.send(file);
  });
}
async function filesKeep() { const u = el("ups"), kids = u ? Array.from(u.children) : []; await filesDraw(); const b = el("ups"); if (b) kids.forEach(k => b.append(k)); }
async function edit(r) {
  let j; try { j = await web("files?open=" + encodeURIComponent(r.path)); } catch (e) { if (!(e instanceof Quiet)) toast(e.message); return; }
  let dirty = false;
  const save = async dlg => { const t = dlg.querySelector("textarea"); await web("files", "POST", { folder: r.path.split("/").slice(0, -1).join("/"), name: r.name, content: t.value }); dirty = false; dlg.querySelector(".lft").textContent = "Saved " + clock(new Date().toTimeString().slice(0, 5)); forget(); };
  const dlg = ask({ wide: true, keep: true, title: r.name, ok: "Save", no: "Close", doing: "Saving", left: " ", html: h`<div class="ed"><pre aria-hidden="true">1</pre><textarea spellcheck="false" wrap="off" aria-label="Contents of ${r.name}"></textarea></div>`,
    run: async (v, d) => { await save(d); throw new Quiet(); }, closed: () => { if (D.parts[3] === "files") filesDraw(); } });
  /* Saving keeps the window open: take over the button. */
  const form = dlg.querySelector("form"), t = dlg.querySelector("textarea"), pre = dlg.querySelector("pre"), lines = () => { const c = t.value.split("\n").length; pre.textContent = Array.from({ length: c }, (_, i) => i + 1).join("\n"); };
  t.value = j.content; lines(); t.setSelectionRange(0, 0); t.focus(); t.scrollTop = 0;
  t.addEventListener("input", () => { dirty = true; dlg.querySelector(".lft").textContent = "Not saved yet"; lines(); }); t.addEventListener("scroll", () => { pre.scrollTop = t.scrollTop; });
  t.addEventListener("keydown", e => { if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); t.setRangeText("  ", t.selectionStart, t.selectionEnd, "end"); dirty = true; } if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", async e => {
    e.preventDefault(); e.stopImmediatePropagation(); const b = dlg.querySelector('[data-x="ok"]'); if (b.disabled) return; b.disabled = true; b.textContent = "Saving";
    try { await save(dlg); } catch (x) { if (!(x instanceof Quiet)) dlg.querySelector(".lft").textContent = x.message; } b.disabled = false; b.textContent = "Save";
  }, true);
  const guard = e => { if (dirty && !dlg._sure) { e.preventDefault(); e.stopImmediatePropagation(); dlg._sure = true; dlg.querySelector(".lft").textContent = "You have changes that are not saved. Press again to close without them."; } };
  dlg.addEventListener("cancel", guard, true); dlg.addEventListener("click", e => { if (e.target.closest('[data-x="close"]')) guard(e); }, true);
}
async function look(r) {
  try {
    const x = await fetch(BACKEND + "/account/service/" + D.site.key + "/files?download=" + encodeURIComponent(r.path), { headers: { Authorization: "Bearer " + ACCT.token } });
    if (!x.ok) throw new Error((await x.json()).error); const u = URL.createObjectURL(await x.blob());
    ask({ cls: "pic", title: r.name, html: h`<img src="${u}" alt="${r.name}">`, text: r.size, closed: () => URL.revokeObjectURL(u) });
  } catch (e) { toast(e.message || "That picture did not open."); }
}

/* ----------------------------------------------------------- WordPress */
PAGES.wordpress = async function (again) {
  if (!again) page({ title: "WordPress", sub: "The most used way to run a blog, a shop or a site with many pages." });
  await show("wordpress", j => {
    const root = j.sites.find(x => !x.folder);
    body(h`${j.sites.length ? h`<section class="c flt"><div class="chd"><h3>Your WordPress</h3><button class="b o s" data-do="wpnew">Install another</button></div><ul class="rows">${j.sites.map(x => h`<li><span class="ri">${ic("blocks")}</span><div class="rt"><b><a href="${x.url}" target="_blank" rel="noopener">${x.url.replace(/^https?:\/\//, "")}</a></b><small>WordPress ${x.version}${x.since ? ", installed " + day(x.since) : ""}. Keeps itself up to date.</small></div><div class="ra"><button class="b p s" data-do="wpin" data-id="${x.id}">Open WordPress</button><span class="pr"><button class="ib" data-do="wpmore" data-id="${x.id}" data-u="${x.url}" aria-haspopup="true" aria-label="More">${ic("dots")}</button></span></div></li>`)}</ul></section>`
      : h`<section class="c none" style="padding:44px 24px"><b>Install WordPress</b><p>Choose a login and we set it up on your website in about a minute, with updates switched on. ${j.kind === "builder" || j.kind === "files" ? "Your current home page is kept in Files under a new name." : ""}</p><button class="b p" data-do="wpnew">Install WordPress</button></section>`}
      ${root ? h`<section class="c"><h3>Signing in without this page</h3><p class="t">Your own WordPress sign-in is at <a href="${root.url.replace(/\/$/, "")}/wp-admin/" target="_blank" rel="noopener">${root.url.replace(/^https?:\/\//, "").replace(/\/$/, "")}/wp-admin</a>, with the login you chose when you installed it.</p></section>` : ""}`);
    jobWatch(j.job);
  });
};
function wpNew() {
  const j = seen("wordpress") || { sites: [] }, taken = j.sites.some(x => !x.folder), o = seen("overview") || {};
  ask({ title: "Install WordPress", text: h`On <b>${o.address || D.site.s.domain}</b>. Keep the login somewhere safe: we do not store it.`, ok: "Install", doing: "Starting",
    fields: [{ id: "title", label: "Website title", ph: "Anna’s Bakery", need: "Give your website a title. You can change it later.", max: 80 }, { id: "user", label: "Login name", ph: "anna", need: "Choose a login name.", test: v => /^[A-Za-z0-9][A-Za-z0-9._-]{2,40}$/.test(v) ? /^admin(istrator)?$/i.test(v) ? "Not admin: it is the first name attackers try." : "" : "Use at least 3 letters or numbers." },
      { id: "password", type: "password", label: "Password", min: 12 }, { id: "folder", label: taken ? "Folder" : "Folder (leave empty for your main website)", ph: "blog", pre: "/", need: taken ? "Your main website already has WordPress. Name a folder for this one." : "", test: v => !v || /^[a-z0-9][a-z0-9-]{0,40}$/i.test(v) ? "" : "Use letters, numbers and dashes for the folder." }],
    run: async v => { begun(await web("wordpress", "POST", v)); } });
}

/* ----------------------------------------------------------- databases */
PAGES.databases = async function (again) {
  if (!again) page({ title: "Databases", sub: "Where WordPress and other software keep their content.", acts: h`<button class="b p" data-do="dbnew">${ic("plus")}Create a database</button>` });
  await show("databases", j => body(h`<section class="c flt">${j.databases.length ? h`<ul class="rows">${j.databases.map(d => h`<li><span class="ri">${ic("db")}</span><div class="rt"><b>${d.name}</b><small>${d.mb ? d.mb + " MB. " : "Empty. "}${d.users.length ? "Login: " + d.users.join(", ") : "No login can open it yet"}</small></div><div class="ra"><button class="b o s" data-do="tool" data-t="phpmyadmin">Open</button><span class="pr"><button class="ib" data-do="dbmore" data-n="${d.name}" data-u="${d.users[0] || ""}" aria-haspopup="true" aria-label="More for ${d.name}">${ic("dots")}</button></span></div></li>`)}</ul>`
    : h`<div class="none"><b>No databases yet</b><p>WordPress makes its own when you install it. Create one here only if other software asks for it.</p></div>`}</section>
    <section class="c"><h3>What to type into your software</h3><p class="t">Use these with the database name, login and password.</p>${vals([["Host", j.host], ["Port", "3306"], ["Server", j.server]])}</section>`));
};
function dbNew() {
  const j = seen("databases") || {};
  ask({ title: "Create a database", text: "We make the database and a login for it together, ready to use.", ok: "Create", doing: "Creating", fields: [{ id: "name", label: "Name", pre: j.prefix || "", ph: "shop", need: "Give it a name.", test: v => /^[a-z0-9][a-z0-9_]{0,30}$/i.test(v) ? "" : "Use letters, numbers and underscores." }, { id: "password", type: "password", label: "Password" }],
    run: async v => { const r = await web("databases", "POST", v); forget(); PAGES.databases(true); return h`${say("Your database is ready. Copy these now: the password is not shown again.", "ok")}${vals([["Database", r.name], ["Login", r.user], ["Password", v.password], ["Host", r.host]])}`; } });
}

/* ------------------------------------------------------------- backups */
PAGES.backups = async function (again) {
  if (!again) page({ title: "Backups", sub: "Copies of your website and its databases. Put one back whenever you need to.", acts: h`<button class="b p" data-do="bknow">Back up now</button>` });
  await show("backups", j => {
    body(h`<section class="c"><ul class="sets" style="margin-top:-22px"><li style="border:0"><div><b>Weekly backups</b><small>Made at night, once a week. The two latest weekly copies are kept; the ones you make yourself stay until you remove them.</small>${j.weekly.said ? h`<small style="color:#8A5B00">${j.weekly.said}</small>` : ""}</div><button class="tog" role="switch" aria-checked="${String(j.weekly.on)}" data-do="bkweek" aria-label="Weekly backups"></button></li></ul></section>
      ${j.backups.length ? j.backups.map(b => h`<section class="c flt"><div class="chd"><div><h3>${when(b.when)}</h3><p class="t">${b.why === "Made by you" ? "You made this one" : b.why === "Weekly" ? "Weekly backup" : b.why}. ${size(b.bytes)}.</p></div><button class="b q s" data-do="bkbin" data-id="${b.id}" data-w="${when(b.when)}">Remove</button></div><ul class="rows">${b.files.map(f => h`<li><span class="ri">${ic(f.file === "website.tar.gz" ? "folder" : "db")}</span><div class="rt"><b>${f.what}</b><small>${size(f.bytes)}</small></div><div class="ra"><button class="b o s" data-do="bkdown" data-id="${b.id}" data-f="${f.file}">Download</button><button class="b o s" data-do="bkback" data-id="${b.id}" data-f="${f.file}" data-n="${f.what}" data-w="${when(b.when)}">Restore</button></div></li>`)}</ul></section>`)
        : h`<section class="c none"><b>No backups yet</b><p>${j.weekly.on ? "The first weekly one is made tonight. You can also make one now, for example before a big change." : "Make one before a big change, so you can always go back."}</p></section>`}
      ${j.more ? h`<p class="t">${many(j.more, "older backup")} not shown. They are in your hosting storage.</p>` : ""}
      <p class="t" style="margin-top:6px">Backups are kept in your own storage and count towards it. For anything you cannot afford to lose, download a copy as well.</p>`);
    jobWatch(j.job);
  });
};

/* ------------------------------------------------------------- domains */
PAGES.domain = async function (again) {
  if (!again) page({ title: "Domains", sub: "The addresses that open this website.", acts: h`<button class="b p" data-do="dmadd">${ic("plus")}Connect a domain</button>` });
  await show("names", j => {
    const own = j.domains.filter(d => (d.kind === "alias" || d.kind === "main") && !d.temporary), subs = j.domains.filter(d => d.kind === "sub"), more = j.domains.filter(d => d.kind === "site"), temp = j.domains.find(d => d.temporary && d.kind === "main"), wp = j.kind === "wordpress";
    const mine = services().filter(s => s.manage === "domain" && !j.domains.some(d => d.name === s.domain));
    const row = d => h`<li><span class="ri">${ic(d.here && d.secure ? "lock" : "globe")}</span><div class="rt"><b>${d.here ? h`<a href="${d.secure ? "https" : "http"}://${d.name}" target="_blank" rel="noopener">${d.name}</a>` : d.name}</b><small>${d.temporary ? "The free address your website started on. It keeps working." : d.kind === "site" ? "A website of its own, in the folder " + d.folder : d.kind === "sub" ? "Opens the folder " + d.folder : d.here ? "Opens this website" : d.points_to ? "Points to " + d.points_to + ", which is not this website" : "Does not point anywhere yet"}</small></div><span class="st ${d.here && d.secure ? "ok" : "wait"}">${d.here ? d.secure ? "Working" : "Padlock on its way" : "Waiting"}</span>
      ${d.kind === "main" ? "" : h`<div class="ra"><span class="pr"><button class="ib" data-do="dmmore" data-n="${d.name}" data-k="${d.kind}" data-h="${d.here ? 1 : ""}" data-wp="${wp ? 1 : ""}" aria-haspopup="true" aria-label="More for ${d.name}">${ic("dots")}</button></span></div>`}</li>`;
    const wait = j.domains.filter(d => !d.here && !d.temporary);
    body(h`${!own.length ? h`<section class="c"><h3>Use your own domain</h3><p class="t">Your website is on a free address for now. Connect the name you own and visitors will find you there.</p>${mine.length ? h`<ul class="rows">${mine.map(s => h`<li><span class="ri">${ic("globe")}</span><div class="rt"><b>${s.domain}</b><small>Registered with us, so we can set it up for you</small></div><div class="ra"><button class="b p s" data-do="dmuse" data-n="${s.domain}">Use this one</button></div></li>`)}</ul>` : h`<div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:16px"><button class="b p" data-do="dmadd">Connect a domain I own</button><a class="b o" href="#/account/add/domains">Find a new name</a></div>`}</section>` : ""}
      ${wait.map(d => h`<section class="c"><div class="chd"><div><h3>Point ${d.name} here</h3><p class="t">${typeof d.ours === "string" ? farOff(d.ours, d.kind === "sub" ? d.parent : d.name) : d.ours ? "This name is registered with us, so one press does it." : "Where you bought this name, open its DNS settings and set " + (d.kind === "sub" ? "this record" : "these two records. Leave any email records as they are") + "."}</p></div>${typeof d.ours === "string" ? farBtn(d.ours) : d.ours ? h`<button class="b p" data-do="dmpoint" data-n="${d.name}">Point it here for me</button>` : h`<button class="b o s" data-do="dmcheck">Check again</button>`}</div>${d.ours ? "" : h`<div class="tw2"><table class="tb2" style="margin-top:10px"><thead><tr><th>Type</th><th>Name</th><th>Value</th><th></th></tr></thead><tbody>${(d.kind === "sub" ? [d.name.slice(0, -d.parent.length - 1)] : ["@", "www"]).map(r => h`<tr><td>A</td><td><code>${r}</code></td><td><code>${j.ip}</code></td><td><button class="b o s" data-do="copy" data-v="${j.ip}">Copy value</button></td></tr>`)}</tbody></table></div><p class="t" style="margin-top:10px">Changes can take up to an hour to reach everyone. Would you rather we did it? Press the chat button.</p>`}</section>`)}
      <section class="c flt"><div class="chd"><h3>Addresses of this website</h3></div><ul class="rows">${own.map(row)}${temp ? row(temp) : ""}</ul></section>
      <section class="c${subs.length ? " flt" : ""}"><div class="chd"><div><h3>Parts of your domain</h3><p class="t">An address such as shop.${(own[0] || temp || {}).name || "yourdomain"} that opens a folder of its own.</p></div><button class="b o s" data-do="dmsub">Add one</button></div>${subs.length ? h`<ul class="rows">${subs.map(row)}</ul>` : ""}</section>
      ${j.sites.limit > 1 || more.length ? h`<section class="c${more.length ? " flt" : ""}"><div class="chd"><div><h3>More websites on this plan</h3><p class="t">You are using ${j.sites.used} of ${j.sites.limit}. Each has its own domain and its own folder.</p></div>${j.sites.used < j.sites.limit ? h`<button class="b o s" data-do="dmsite">Add a website</button>` : ""}</div>${more.length ? h`<ul class="rows">${more.map(row)}</ul>` : ""}</section>` : ""}`);
  });
};
function dmAdd(kind) {
  ask({ title: kind === "site" ? "Add a website" : "Connect a domain", text: kind === "site" ? "It gets a folder of its own, beside the website you have." : "The name you own, such as yourbusiness.com.au. Your email with that name is not touched.", ok: "Connect", doing: "Connecting",
    fields: [{ id: "name", label: "Domain", ph: "yourbusiness.com.au", need: "Enter the domain name.", test: v => /^([a-z0-9-]+\.)+[a-z]{2,}$/.test(tidy(v)) ? "" : "Enter the full name, such as yourbusiness.com.au." }],
    run: async v => { keep("names", await web("names", "POST", { name: tidy(v.name), kind, point: true })); forgetBut("names"); PAGES.domain(true); } });
}
function forgetBut(what) { const j = seen(what); forget(); if (j) keep(what, j); }

/* --------------------------------------------------------------- email */
const mailRow = (x, s) => h`<li><span class="ri">${ic("mail")}</span><div class="rt"><b>${x.address}</b><small>${!x.used || /^0\b(?!\.)/.test(x.used) ? "Empty" : x.used + " used"}</small></div><div class="ra"><a class="b o s" href="https://webmail.hostral.com.au/?_user=${encodeURIComponent(x.address)}" target="_blank" rel="noopener">Open mail</a><span class="pr"><button class="ib" data-do="mlmore" data-a="${x.address}" data-k="${keyOf(s)}" aria-haspopup="true" aria-label="More for ${x.address}">${ic("dots")}</button></span></div></li>`;
const farOff = (k, n) => h`${n} is registered with us, but its records are kept at another company. Bring them here first, and then one press does the rest.`;
const farBtn = k => h`<a class="b p" href="#/account/domain/${k}">Bring its records here</a>`;
const recTable = L => h`<div class="tw2"><table class="tb2" style="margin-top:12px"><thead><tr><th>Record</th><th>Name</th><th>Value</th><th></th></tr></thead><tbody>${L.map(r => h`<tr><td><b style="font-weight:600">${r.type}</b><div class="t" style="font-size:13px;min-width:120px">${r.why}</div></td><td><code>${r.name}</code></td><td><code>${r.type === "MX" ? r.prio + " " : ""}${r.content.length > 90 ? r.content.slice(0, 60) + "…" : r.content}</code></td><td>${r.ok ? h`<span class="st ok">In place</span>` : h`<button class="b o s" data-do="copy" data-v="${r.content}">Copy</button>`}</td></tr>`)}</tbody></table></div>`;
PAGES.email = async function (again) {
  if (!again) page({ title: "Email addresses", sub: "Included with your plan. Read them in Hostral Mail, or in any mail app.", acts: h`<button class="b p" data-do="mlnew">${ic("plus")}Create an address</button>` });
  await show("mail", j => {
    const own = j.domains.filter(d => !d.temporary);
    body(h`${own.length ? "" : say(h`<b>Connect your own domain first.</b> An address on your temporary name works for trying things out, but customers expect name@yourbusiness.com.au.`, "wait", h`<div class="as"><a class="b o s" href="${here("domain")}">Connect a domain</a></div>`)}
      <section class="c flt">${j.mailboxes.length ? h`<ul class="rows">${j.mailboxes.map(x => mailRow(x, D.site.s))}</ul>` : h`<div class="none"><b>No addresses yet</b><p>Create the first one, such as hello@${(own[0] || j.domains[0]).name}. It works straight away.</p></div>`}</section>
      ${own.map(d => {
        const miss = d.records.filter(r => !r.ok), mx = d.records.find(r => r.id === "mx") || {}, away = !mx.ok && mx.now, own1 = boxesAt(d.name).map(x => x.domain);
        if (!d.records.length) return "";
        if (!miss.length) return h`<section class="c"><div class="chd"><div><h3>Mail for ${d.name}</h3><p class="t">Mail arrives here, and what you send is signed as yours.</p></div><span class="st ok">Set up</span></div></section>`;
        return h`<section class="c"><div class="chd"><div><h3>Mail for ${d.name}</h3><p class="t">${away && own1.length ? h`Mail for this name goes to the ${own1.length > 1 ? "mailboxes" : "mailbox"} you bought, <b>${own1.join(", ")}</b>. A name delivers to one place only, so addresses on this page do not receive mail unless you move it here, and then ${own1.length > 1 ? "those stop" : "that one stops"} receiving.` : away ? h`Mail for this name goes to <b>${mx.now}</b> at the moment. Leave it that way if you use another email service. To use the addresses above instead, move it here.` : typeof d.ours === "string" ? farOff(d.ours, d.name) : "Before addresses on this name can receive mail, its DNS needs these records."}</p></div>${typeof d.ours === "string" ? farBtn(d.ours) : d.ours ? h`<button class="b ${away ? "o" : "p"}" data-do="mlfix" data-n="${d.name}" data-w="${away || ""}">${away ? "Move mail here" : "Set it up for me"}</button>` : h`<button class="b o s" data-do="mlcheck">Check again</button>`}</div>
          ${recTable(d.records)}</section>`;
      })}
      <section class="c${j.forwards.length ? " flt" : ""}"><div class="chd"><div><h3>Forwarding</h3><p class="t">Send a copy of what arrives at one address on to another.</p></div><button class="b o s" data-do="fwnew">Add forwarding</button></div>${j.forwards.length ? h`<ul class="rows tight">${j.forwards.map(f => h`<li><span class="ri">${ic("move")}</span><div class="rt"><b>${f.from}</b><small>goes to ${f.to}</small></div><div class="ra"><button class="b q s" data-do="fwdel" data-f="${f.from}" data-t="${f.to}">Stop</button></div></li>`)}</ul>` : ""}</section>`);
    if (D.parts[4] === "new") { D.parts.length = 4; history.replaceState(null, "", here("email")); mlNew(); }
  });
};
function mailDomains(j) { const own = j.domains.filter(d => !d.temporary).map(d => d.name); return own.concat(j.domains.filter(d => d.temporary).map(d => d.name)); }
function mlNew() {
  const j = seen("mail"); if (!j) return;
  ask({ title: "Create an address", ok: "Create", doing: "Creating", fields: [{ id: "address", label: "Address", ph: "hello", pick: mailDomains(j), test: v => /^[a-z0-9]([a-z0-9._-]*[a-z0-9])?@/i.test(v) ? "" : "Type the part before the @, such as hello." }, { id: "password", type: "password", label: "Password" }],
    run: async v => { keep("mail", await web("mail", "POST", v)); forgetBut("mail"); PAGES.email(true); return h`${say(h`<b>${v.address}</b> is ready.`, "ok")}<p>Copy the password now: it is not shown again.</p>${vals([["Address", v.address.toLowerCase()], ["Password", v.password]])}<p style="margin-top:16px"><a class="b o" href="https://webmail.hostral.com.au/?_user=${encodeURIComponent(v.address.toLowerCase())}" target="_blank" rel="noopener">Open Hostral Mail</a></p>`; } });
}
const mailSettings = (a, host) => ask({ title: "Use it in a mail app", text: h`In Outlook, Apple Mail, Gmail or your phone, add an account, choose <b>IMAP</b>, and type these for <b>${a}</b>.`, html: vals([["User name", a], ["Incoming server", host], ["Incoming port", "993, SSL/TLS"], ["Outgoing server", host], ["Outgoing port", "465, SSL/TLS"]]), fields: [] });

/* ----------------------------------------------------------- redirects */
PAGES.redirects = async function (again) {
  if (!again) page({ title: "Redirects", sub: "Send people who open an old page to the right one.", acts: h`<button class="b p" data-do="rdnew">${ic("plus")}Add a redirect</button>` });
  await show("redirects", j => body(h`<section class="c flt">${j.redirects.length ? h`<ul class="rows tight">${j.redirects.map(r => h`<li><span class="ri">${ic("turn")}</span><div class="rt"><b>${r.from}</b><small>goes to ${r.to}${r.lasting ? "" : ", for now"}</small></div><div class="ra"><button class="b q s" data-do="rddel" data-f="${r.from}">Remove</button></div></li>`)}</ul>` : h`<div class="none"><b>No redirects</b><p>Useful when you rename a page or bring over a website whose links people have saved.</p></div>`}</section>`));
};
const rdNew = from => ask({ title: "Add a redirect", ok: "Add", doing: "Adding", fields: [{ id: "from", label: "Old page", value: from || "", ph: "/old-page", need: "Enter the old page, such as /old-page." }, { id: "to", label: "Where it should go", ph: "https://yourbusiness.com.au/new-page", need: "Enter the full new address.", test: v => /^https?:\/\/.{4,}/i.test(v) ? "" : "Start with https://" }, { id: "lasting", type: "check", label: "This is permanent, so search engines should remember it", value: true }],
  run: async v => { keep("redirects", await web("redirects", "POST", v)); if (D.parts[3] === "redirects") PAGES.redirects(true); else toast("Redirect added."); } });

/* ------------------------------------------------------------ visitors */
PAGES.visitors = async function (again) {
  if (!again) page({ title: "Visitors", sub: "Counted on our side, without cookies. Search engines and robots are left out." });
  await show("visitors", j => body(h`<section class="c">${chart(j.days)}</section>
    <div class="pair"><section class="c"><h3>Most opened pages</h3>${j.top.length ? h`<ul class="tops">${j.top.map(x => h`<li><span>${x[0] === "/" ? "Home page" : x[0]}</span><em>${x[1].toLocaleString("en-AU")}</em></li>`)}</ul>` : h`<p class="t">Nobody has opened a page yet.</p>`}</section>
    <section class="c"><h3>Where people came from</h3>${j.sources.length ? h`<ul class="tops">${j.sources.map(x => h`<li><span>${x[0]}</span><em>${x[1].toLocaleString("en-AU")}</em></li>`)}</ul>` : h`<p class="t">Links from other websites and search engines will be listed here.</p>`}</section></div>
    ${j.missing.length ? h`<section class="c"><h3>Pages people looked for but did not find</h3><ul class="tops">${j.missing.map(x => h`<li><span>${x[0]}</span><button class="lnk" data-do="rdfrom" data-f="${x[0]}">Redirect it</button></li>`)}</ul></section>` : ""}
    <section class="c"><div class="chd"><div><h3>Speed</h3><p class="t" id="sp_r">We open your home page once and time it.</p></div><button class="b o s" data-do="speed">Check the speed</button></div></section>
    <p class="t">${size(j.traffic)} sent to visitors this month. Your plan has no traffic limit.</p>`), { fresh: 60000 });
};

/* ------------------------------------------------------------ security */
PAGES.security = async function (again) {
  const s = D.site.s;
  if (!again) page({ title: "Security", body: h`<div id="sc_a">${skel(1)}</div><section class="c" id="sc_b"></section><section class="c"><h3>Good habits</h3><ul class="tops"><li><span style="white-space:normal">Turn on two-step sign-in for your Hostral account</span><a class="tl" href="#/account/profile">Open</a></li><li><span style="white-space:normal">Keep WordPress plugins and themes few, and up to date</span><a class="tl" href="${here("wordpress")}">Open</a></li><li><span style="white-space:normal">Remove FTP logins you no longer use</span><a class="tl" href="${here("ftp")}">Open</a></li></ul></section>` });
  await overview(s, (j, e) => {
    if (e) { set("sc_a", say(e, "bad")); return; } const st = (j.ssl || {}).state;
    set("sc_a", h`<section class="c"><div class="chd"><div><h3>Secure padlock</h3><p class="t">${st === "on" ? h`Your certificate is free and renews itself${j.ssl.until ? "; this one runs to " + day(j.ssl.until) : ""}.` : st === "working" ? "Your free certificate is being issued. This usually takes a few minutes." : "Your free certificate has not been issued yet. It needs your address to point at this hosting."}</p></div>${st === "on" ? h`<span class="st ok">On</span>` : st === "working" ? h`<span class="st wait">On its way</span>` : h`<button class="b p s" data-do="sslgo">Ask for it now</button>`}</div>
      <ul class="sets"><li><div><b>Always use the secure address</b><small>Visitors who type http:// are sent to https:// by themselves.</small></div><button class="tog" role="switch" aria-checked="${String(!!j.force)}" data-do="https" aria-label="Always use the secure address"${raw(st === "on" ? "" : " disabled")}></button></li></ul></section>`);
    if (!el("sc_b")._scan) set("sc_b", h`<div class="chd"><div><h3>Malware check</h3><p class="t">Looks through your website's code for known malware and for the traces break-ins usually leave.${j.scan ? h` Last checked ${low(when(sydney(j.scan.at)))}: ${j.scan.found ? many(j.scan.found, "file") + " to look at." : "nothing found in " + many(j.scan.checked, "file") + "."}` : ""}</p></div><button class="b o s" data-do="scan">Check now</button></div>`);
  });
};

/* ----------------------------------------------------------------- PHP */
const PHPWHAT = { bcmath: "Exact sums, used by shops", exif: "Reads the details inside photos", fileinfo: "Recognises file types", gd: "Resizes and draws pictures", imagick: "Better quality when resizing pictures", intl: "Languages, dates and currencies", ioncube_loader: "Runs paid plugins that come encoded", ionCube_Loader: "Runs paid plugins that come encoded", memcached: "Keeps answers ready, if your software uses it", opcache: "Makes every page faster", redis: "Keeps answers ready, if your software uses it", soap: "Talks to some booking and payment services", sodium: "Modern encryption", zip: "Opens and makes zip files" };
const amount = c => /^[\d.]+[MG]$/.test(c) ? c.slice(0, -1) + (c.endsWith("G") ? " GB" : " MB") : c;
PAGES.php = async function (again) {
  if (!again) page({ title: "PHP settings", sub: "PHP runs WordPress and most website software. Pages made of plain files do not use it." });
  await show("php", j => body(h`${j.bare ? say(h`<b>The add-ons WordPress needs are switched off.</b> Anything that uses a database will show an error.`, "bad", h`<div class="as"><button class="b o s" data-do="phpstd">Put the standard ones back</button></div>`) : ""}
    <section class="c"><h3>Version</h3><ul class="sets"><li class="wide"><div><b>PHP ${j.current}</b><small>${(j.versions.find(v => v.version === j.current) || {}).note || ""}. If a page looks wrong after a change, simply change it back.</small></div><select data-on="phpver" aria-label="PHP version">${j.versions.map(v => h`<option value="${v.version}"${raw(v.version === j.current ? " selected" : "")}>PHP ${v.version}${v.note === "Recommended" || v.note === "Newest" ? " (" + v.note.toLowerCase() + ")" : v.old ? " (too old)" : ""}</option>`)}</select></li></ul></section>
    <section class="c"><h3>Limits</h3><ul class="sets">${j.options.map(o => h`<li><div><b>${o.label}</b></div>${o.choices.join() === "On,Off" ? h`<button class="tog" role="switch" aria-checked="${String(o.value === "On")}" data-do="phpsw" data-n="${o.name}" aria-label="${o.label}"></button>` : h`<select data-on="phpopt" data-n="${o.name}" aria-label="${o.label}">${o.choices.map(c => h`<option value="${c}"${raw(c === o.value ? " selected" : "")}>${amount(c)}</option>`)}</select>`}</li>`)}</ul></section>
    <section class="c"><div class="chd"><div><h3>Add-ons</h3><p class="t">Switch one on if your software asks for it by name.</p></div><button class="b q s" data-do="phpstd">Put the standard ones back</button></div><ul class="sets">${j.extras.map(x => h`<li><div><b>${x.name}</b><small>${PHPWHAT[x.name] || ""}${x.fixed ? ". Always on" : ""}</small></div>${x.fixed ? "" : h`<button class="tog" role="switch" aria-checked="${String(x.on)}" data-do="phpext" data-n="${x.name}" aria-label="${x.name}"></button>`}</li>`)}</ul></section>`), { fresh: 60000 });
};
async function phpDo(b, e) {
  all(".hd-main .tog,.hd-main select").forEach(x => { x.disabled = true; }); note("Changing it. This takes a few seconds.", "");
  try { keep("php", await web("php", "POST", b)); forgetBut("php"); note("Changed."); } catch (x) { if (x instanceof Quiet) return; note(x.message, "bad"); }
  const b1 = el("hd_b"); if (b1) b1._was = null; PAGES.php(true);
}

/* ----------------------------------------------------------------- FTP */
PAGES.ftp = async function (again) {
  if (!again) page({ title: "FTP access", sub: "For moving files with a program such as FileZilla. For everyday changes the Files page is easier.", acts: h`<button class="b p" data-do="ftnew">${ic("plus")}Create a login</button>` });
  await show("ftp", j => { const main = j.logins.find(x => x.main) || {}, more = j.logins.filter(x => !x.main); body(h`<section class="c"><h3>Connection details</h3>${vals([["Server", j.server], ["Port", String(j.port)], ["Main login", main.user || ""], ["Protocol", "FTP over TLS (explicit)"]])}<div style="margin-top:16px"><button class="b o s" data-do="hostpw">Set a new password for the main login</button></div></section>
    <section class="c${more.length ? " flt" : ""}"><div class="chd"><div><h3>Other logins</h3><p class="t">Give a designer their own login, for one folder only. Remove it when they are done; the files stay.</p></div></div>${more.length ? h`<ul class="rows">${more.map(x => h`<li><span class="ri">${ic("key")}</span><div class="rt"><b>${x.user}</b><small>${x.folder === "public_html" ? "The whole website folder" : x.folder.replace(/^public_html\//, "")}</small></div><div class="ra"><button class="b o s" data-do="ftpw" data-u="${x.user}">New password</button><button class="b q s" data-do="ftdel" data-u="${x.user}">Remove</button></div></li>`)}</ul>` : ""}</section>`); });
};

/* ----------------------------------------------------- scheduled tasks */
const OFTEN = [["daily", "Every day"], ["hourly", "Every hour"], ["15min", "Every 15 minutes"], ["5min", "Every 5 minutes"], ["weekly", "Every Monday"], ["monthly", "On the 1st of each month"]];
PAGES.tasks = async function (again) {
  if (!again) page({ title: "Scheduled tasks", sub: "Run a command at set times. Some shops and plugins ask for this and call it a cron job.", acts: h`<button class="b p" data-do="tknew">${ic("plus")}Add a task</button>` });
  await show("cron", j => body(h`<section class="c flt">${j.tasks.length ? h`<ul class="rows tight">${j.tasks.map(t => h`<li><span class="ri">${ic("clock")}</span><div class="rt"><b>${t.when}</b><small style="font-family:var(--m)">${t.command}</small></div><div class="ra"><button class="b q s" data-do="tkdel" data-id="${t.id}" data-c="${t.command}">Remove</button></div></li>`)}</ul>` : h`<div class="none"><b>No scheduled tasks</b><p>Most websites never need one.</p></div>`}</section>`));
};

PAGES.errors = async function (again) {
  if (!again) page({ title: "Error log", sub: "The latest problems your website reported.", acts: h`<button class="b o" data-do="fresh">Look again</button>` });
  await show("errors", j => body(h`<section class="c flt">${j.errors.length ? h`<ul class="rows tight">${j.errors.map(e => h`<li><div class="rt"><b style="font-weight:500;overflow-wrap:anywhere;white-space:normal">${e.text}</b><small>${when(e.when)}${e.times > 1 ? ", " + e.times + " times" : ""}</small></div></li>`)}</ul>` : h`<div class="none"><b>No errors</b><p>Your website is running cleanly.</p></div>`}</section>${j.errors.length ? h`<p class="t">A missing robots.txt, favicon or image is common and does no harm.</p>` : ""}`), { fresh: 4000 });
};

/* ------------------------------------------------------ plan and storage */
PAGES.plan = async function () {
  const s = D.site.s;
  page({ title: "Plan and storage", body: h`<div class="pair"><section class="c" id="pl_a"></section><section class="c" id="pl_b"></section></div><h2>Change plan</h2><p class="t" style="margin:-6px 0 14px;color:#5B6577">Your website stays online. The difference for the rest of the month goes on your next invoice.</p><div id="pl_c">${skel(1)}</div>
    <section class="c" style="margin-top:28px"><div class="chd"><div><h3>Bring a website you already have</h3><p class="t">We move the files, databases and email from your old host for you, free of charge, at a time that suits you.</p></div><button class="b o" data-do="moveit">Ask us to move it</button></div></section>
    <section class="c"><div class="chd"><div><h3>For developers</h3><p class="t">The full control panel of the server, with every technical tool. You do not need it for anything on these pages.</p></div><button class="b o s" data-do="tool" data-t="">Open the control panel</button></div></section>` });
  overview(s, (j, e) => { if (e || !j) return; const p = j.disk[1] ? Math.min(100, j.disk[0] / j.disk[1] * 100) : 0;
    set("pl_a", h`<h3>Storage</h3><div class="figs"><span class="fig">${size(j.disk[0])}<small>${j.disk[1] ? "of " + size(j.disk[1]) : "used"}</small></span></div><div class="prog ${p >= 95 ? "bad" : p >= 80 ? "wait" : ""}"><i style="width:${Math.max(1, p)}%"></i></div><p class="t" style="margin-top:12px">Files, email, databases and backups all count. ${j.files[0].toLocaleString("en-AU")} files in all.</p>`);
    set("pl_b", h`<h3>Your plan</h3><div class="figs"><span class="fig">${s.name}<small>${cost(s)}</small></span></div><p class="t" style="margin-top:14px">With us since ${day(s.since)}. To cancel, or to change your card, go to <a class="tl" href="#/account/billing">Billing</a>.</p>`); });
  await show("plan", j => set("pl_c", h`<div class="pls">${j.plans.map(p => h`<div class="plc${p.id === j.current ? " on" : ""}"><h3>${p.name}${p.id === j.current ? h`<span class="pill ok">Yours</span>` : ""}</h3><div class="pr2">${money(p.price)}<small>a month</small></div><ul><li>${many(p.sites, "website")}</li><li>${p.disk_gb} GB storage</li><li>Unlimited email addresses</li></ul>${p.id === j.current ? "" : h`<button class="b o" data-do="plango" data-id="${p.id}" data-n="${p.name}" data-c="${money(p.price)}">Change to ${p.name}</button>`}</div>`)}</div>`), { fresh: 60000, fail: e => set("pl_c", say(e.message, "bad")) });
};

/* ================================================== the rest of the account */
TOP.domains = async function () {
  const L = services().filter(s => (s.type === "domain" || s.type === "transfer") && !/Cancelled/.test(s.status));
  page({ title: "Domains", sub: L.length ? "Names registered with us. They renew by themselves each year until you cancel." : "", acts: h`<a class="b o" href="#/account/add/domains/move">Move one here</a><a class="b p" href="#/account/add/domains">Find a new name</a>`,
    body: L.length ? h`<section class="c flt"><ul class="rows">${L.map(s => h`<li><span class="ri">${ic("globe")}</span><div class="rt"><b>${s.manage ? h`<a href="#/account/domain/${keyOf(s)}">${s.domain}</a>` : s.domain}</b><small id="dx_${s.order_id}_${s.line}">${cost(s)}</small></div><span class="st ${s.status === "Active" ? "ok" : /Suspended|refused/.test(s.status) ? "bad" : "wait"}">${s.status}</span><div class="ra">${s.manage ? h`<a class="b o s" href="#/account/domain/${keyOf(s)}">Manage</a>` : s.type === "transfer" ? h`<button class="b o s" data-do="dnmove" data-r="${/refused/.test(s.status) ? 1 : ""}" data-n="${s.domain}" data-o="${s.order_id}">${/refused/.test(s.status) ? "What now?" : "What happens next?"}</button>` : ""}</div></li>`)}</ul></section>` : h`<section class="c none" style="padding:48px 24px"><b>No domains here yet</b><p>Register the name of your business, or bring one you already own. Then connect it to your website in one press.</p><a class="b p" href="#/account/add/domains">Find a name</a></section>` });
  L.filter(s => s.manage).forEach(s => show("domain", j => set("dx_" + s.order_id + "_" + s.line, h`${j.expires ? "Renews " + day(j.expires) + ", " : ""}${cost(s)}`), { site: s, fresh: 300000, fail: () => {} }));
};
/* one domain name */
TOP.domain = async function (o, l) {
  const s = services().find(x => x.order_id === o && String(x.line) === String(l));
  if (!s || s.manage !== "domain") return lost();
  D.dom = s; page({ title: s.domain, acts: h`<a class="b o" href="#/account/domains">All domains</a>` });
  await show("domain", j => domDraw(s, j), { site: s });
};
function domDraw(s, j) {
  const au = /\.au$/.test(j.domain), www = j.records.filter(r => r.type === "A" && r.name.replace(/\.$/, "") === j.domain), mx = j.records.filter(r => r.type === "MX"), sites = webs().filter(runs), at = sites.find(w => { const v = seen("overview", w); return v && www.some(r => r.content === v.ip); });
  const away = !j.dns && !j.unread, ns = (j.nameservers || []);
  body(h`<div class="pair"><section class="c"><h3>Registration</h3><dl class="facts" style="border:0;margin-top:6px"><div><dt>Renews</dt><dd>${day(j.expires) || "Being set up"}</dd></div><div><dt>Price</dt><dd>${cost(s)}</dd></div>
      <div><dt>Contact</dt><dd>Your name, email and phone</dd><button class="lnk" data-do="dnwho">Change</button></div>
      <div><dt>Privacy</dt><dd style="white-space:normal">${au ? "Hidden for all .au names" : j.privacy ? "Your details are hidden" : "Your details are public"}</dd>${au ? "" : h`<button class="tog" role="switch" aria-checked="${String(!!j.privacy)}" data-do="dnpriv" aria-label="Hide my details"></button>`}</div></dl></section>
    <section class="c"><h3>Where it leads</h3><dl class="facts" style="border:0;margin-top:6px">${away ? h`<div><dt>Decided by</dt><dd style="white-space:normal">The records at its name servers</dd></div>` : h`<div><dt>Website</dt><dd>${at ? "Your website here" : www.length ? "Another server, " + www[0].content : "Nowhere yet"}</dd>${sites.length && !at ? h`<button class="lnk" data-do="dnuse">Use for my website</button>` : ""}</div><div><dt>Email</dt><dd style="white-space:normal">${!mx.length ? "Nowhere yet" : /(^|\.)ax\.email\.?$/.test(mx[0].content) ? "Your mailbox here" : mx[0].content.replace(/\.$/, "").replace(/^mail\./, "") === j.domain ? "Your addresses here" : "Another service, " + mx[0].content}</dd></div>`}
      <div><dt>Name servers</dt><dd style="white-space:normal">${away || !ns.length ? ns.join(", ") || "Being set up" : "Hostral"}</dd><button class="lnk" data-do="dnns">Change</button></div>
      <div><dt>Leaving</dt><dd style="white-space:normal">Take it to another company</dd><button class="lnk" data-do="dnleave">Get the code</button></div></dl></section></div>
    <section class="c${away ? "" : " flt"}"><div class="chd"><div><h3>DNS records</h3><p class="t">${away ? h`This name’s records are kept at <b>${ns[0] || "another company"}</b>, and changes are made there.${j.moved_in ? " Some companies switch theirs off once a name has left them, so bring them here soon." : ""} Bring them here to change them on this page and connect your website in one press.` : "These decide where your website and email go. Changes can take up to an hour to reach everyone."}</p></div>${away ? h`<button class="b p" data-do="dnbring">Bring its records here</button>` : j.dns ? h`<button class="b o s" data-do="dnnew">${ic("plus")}Add a record</button>` : ""}</div>
      ${away ? "" : j.unread ? h`<div class="none"><p>We could not read the records just now.</p><button class="b o s" data-do="dnagain">Try again</button></div>` : j.records.length ? h`<div class="tw2"><table class="tb2 dn"><thead><tr><th>Name</th><th>Type</th><th>Value</th><th></th></tr></thead><tbody>${inOrder(j).map(r => h`<tr><td><code>${short(r.name, j.domain)}</code></td><td>${r.type}</td><td><code>${r.type === "MX" || r.type === "SRV" ? r.prio + " " : ""}${r.content}</code></td><td style="white-space:nowrap"><button class="b q s" data-do="dnedit" data-id="${r.id}">Edit</button><button class="b q s" data-do="dndel" data-id="${r.id}">Remove</button></td></tr>`)}</tbody></table></div>` : h`<div class="none"><p>No records yet.</p></div>`}</section>`);
}
const short = (n, d) => { n = String(n).replace(/\.$/, ""); return n === d ? "@" : n.replace("." + d, ""); };
/* what most people look for first: where the website goes, then mail, then the rest */
const inOrder = j => { const T = ["A", "AAAA", "CNAME", "MX", "TXT"], t = r => { const i = T.indexOf(r.type); return i < 0 ? 9 : i; }, n = r => { const x = short(r.name, j.domain); return x === "@" ? "" : x; }; return j.records.slice().sort((a, b) => t(a) - t(b) || n(a).localeCompare(n(b)) || (+a.prio || 0) - (+b.prio || 0)); };
const domSay = j => { keep("domain", j, D.dom); domDraw(D.dom, j); };
const DNSWHAT = { A: ["IP address", "203.0.113.10"], AAAA: ["IPv6 address", "2001:db8::10"], CNAME: ["Follows this name", "shops.example.com"], MX: ["Mail server", "mx1.example.com"], TXT: ["Text", "The text you were given"], SRV: ["Weight, port and target", "10 5060 sip.example.com"], CAA: ["Rule", "0 issue \"letsencrypt.org\""] };
function dnsForm(r) {
  const s = D.dom, j = seen("domain", s);
  ask({ title: r ? "Edit the record" : "Add a record", ok: r ? "Save" : "Add", doing: "Saving", fields: [{ id: "type", type: "select", label: "Type", value: r ? r.type : "A", options: j.types.map(t => [t, t]) }, { id: "name", label: "Name", value: r ? short(r.name, j.domain) : "", ph: "www, or @ for the name itself", post: "." + j.domain }, { id: "content", label: "Value", value: r ? r.content : "", need: "Enter the value." }, { id: "prio", label: "Priority", value: r && r.prio !== "" ? r.prio : "10", hint: "Lower numbers are tried first." }],
    ready: (d, id) => { const t = el(id + "type"), f = () => { const w = DNSWHAT[t.value] || ["Value", ""]; d.querySelector(`label[for="${id}content"]`).textContent = w[0]; el(id + "content").placeholder = w[1]; el(id + "prio").closest(".fi").hidden = !/MX|SRV/.test(t.value); }; t.addEventListener("change", f); f(); },
    run: async v => { keep("domain", await web("dns", "POST", { id: r ? r.id : undefined, type: v.type, name: v.name, content: v.content, prio: v.prio }, s), s); domDraw(s, seen("domain", s)); note(r ? "Record saved." : "Record added."); } });
}

/* every mailbox, whatever it came with */
TOP.email = async function () {
  const boxes = services().filter(s => s.manage === "mailbox"), sites = webs().filter(runs), waiting = services().filter(s => !s.manage && (s.links || []).some(l => /webmail/i.test(l.label)));
  page({ title: "Email", acts: h`<a class="b o" href="https://webmail.hostral.com.au" target="_blank" rel="noopener">Open Hostral Mail</a><a class="b p" href="#/account/add/email">Add a mailbox</a>`, body: h`${boxes.length || waiting.length ? h`<section class="c flt"><div class="chd"><h3>Mailboxes</h3></div><ul class="rows">${boxes.concat(waiting).map(restRow)}</ul></section>` : ""}${sites.map((s, i) => h`<div id="em_${i}">${skel(1)}</div>`)}
    ${!boxes.length && !sites.length && !waiting.length ? h`<section class="c none" style="padding:48px 24px"><b>No email here yet</b><p>A mailbox at your own name, such as hello@yourbusiness.com.au, with spam filtering and Hostral Mail.</p><a class="b p" href="#/account/add/email">See mailboxes</a></section>` : ""}` });
  sites.forEach((s, i) => show("mail", j => set("em_" + i, h`<section class="c flt"><div class="chd"><div><h3>Included with ${(seen("overview", s) || {}).address || s.domain}</h3><p class="t">As many addresses as you like, at no extra cost.</p></div><a class="b o s" href="${to(s, "email", "new")}">Create an address</a></div>${j.mailboxes.length ? h`<ul class="rows">${j.mailboxes.map(x => mailRow(x, s))}</ul>` : h`<div class="none" style="padding-top:8px"><p>No addresses yet.</p></div>`}</section>`), { site: s, fail: e => set("em_" + i, say(e.message, "bad")) }));
};
TOP.mailbox = async function (o, l) {
  const s = services().find(x => x.order_id === o && String(x.line) === String(l)); if (!s || s.manage !== "mailbox") return lost();
  D.box = s; page({ title: s.domain, sub: s.name + ", " + cost(s), acts: h`<a class="b p" href="https://webmail.hostral.com.au/?_user=${encodeURIComponent(s.domain)}" target="_blank" rel="noopener">Open mail</a>`,
    body: h`<div id="mb_r"><div class="skl" style="height:84px;margin-bottom:16px"></div></div><section class="c"><div class="chd"><div><h3>Password</h3><p class="t">Forgotten it? Set a new one. The old one stops working straight away.</p></div><button class="b o s" data-do="boxpw">Set a new password</button></div></section><section class="c"><h3>Use it in a mail app</h3><p class="t">In Outlook, Apple Mail or your phone, add an account and choose IMAP.</p>${vals([["User name", s.domain], ["Incoming server", "ax.email"], ["Incoming port", "993, SSL/TLS"], ["Outgoing server", "ax.email"], ["Outgoing port", "465, SSL/TLS"]])}</section>` });
  await show("box", j => boxDraw(j), { site: s, fail: () => set("mb_r", raw("")) });
};
function boxDraw(j) {
  const miss = j.records.filter(r => !r.ok);
  set("mb_r", !miss.length ? h`<section class="c"><div class="chd"><div><h3>Mail for ${j.domain}</h3><p class="t">Mail sent to this address arrives here.</p></div><span class="st ok">Set up</span></div></section>`
    : h`<section class="c"><div class="chd"><div><h3>Mail for ${j.domain}</h3><p class="t">${j.away ? h`Mail for this name goes to <b>${j.away}</b> at the moment. Move it here for this mailbox to receive any.` : typeof j.ours === "string" ? farOff(j.ours, j.domain) : "Before this mailbox can receive mail, its domain needs these records."}</p></div>${typeof j.ours === "string" ? farBtn(j.ours) : j.ours ? h`<button class="b ${j.away ? "o" : "p"}" data-do="boxfix" data-n="${j.domain}" data-w="${j.away}">${j.away ? "Move mail here" : "Set it up for me"}</button>` : h`<button class="b o s" data-do="boxcheck">Check again</button>`}</div>${recTable(j.records)}${j.ours ? "" : h`<p class="t" style="margin-top:10px">Add these where ${j.domain} is managed. Changes can take up to an hour to reach everyone. Would you rather we did it? Press the chat button.</p>`}</section>`);
}

/* --------------------------------------------------------------- Drive */
TOP.drive = async function () {
  const T = services().filter(s => s.team), W = services().filter(s => s.type === "storage" && !s.team && !/Cancelled/.test(s.status));
  if (!T.length && !W.length) { page({ title: "Drive", body: h`<section class="c none" style="padding:48px 24px"><b>One place for your team’s files</b><p>You pay for the space and add as many of your people as you like, each with their own login.</p><a class="b p" href="#/account/add/drive">See Drive plans</a></section>` }); return; }
  page({ title: "Drive", sub: "Your team’s shared files.", acts: h`<a class="b p" href="https://drive.hostral.com.au" target="_blank" rel="noopener">Open Drive</a>`, body: h`${W.map(s => say(h`<b>${s.name}</b>: ${/Suspended/.test(s.status) ? "switched off until the account is paid. Your files are kept." : "being set up. Your team appears here as soon as it is ready."}`, /Suspended/.test(s.status) ? "bad" : "wait"))}${T.map(s => h`<div id="tm_${s.order_id}">${skel(2)}</div>`)}
    ${T.length ? h`<section class="c"><h3>Use Drive like a folder on your computer</h3><p class="t">Nothing to install. Each person signs in with their own Drive email and password.</p>${vals([["Address", "https://drive.hostral.com.au/remote.php/webdav/"]])}<ul class="tops" style="margin-top:14px"><li><span style="white-space:normal"><b>Windows:</b> in File Explorer right-click This PC, choose Map network drive, paste the address, tick Connect using different credentials.</span></li><li><span style="white-space:normal"><b>Mac:</b> in Finder open the Go menu, choose Connect to Server, and paste the address.</span></li><li><span style="white-space:normal"><b>Phone:</b> open drive.hostral.com.au, sign in, and add the page to your home screen.</span></li></ul></section>` : ""}` });
  T.forEach(s => teamLoad(s.order_id));
};
async function teamLoad(o) { const n = D.nav; try { const t = await call("/account/team/" + encodeURIComponent(o)); if (n === D.nav) teamDraw(o, t); } catch (e) { if (n === D.nav && !(e instanceof Quiet)) set("tm_" + o, say(e.message, "bad")); } }
function teamDraw(o, t) {
  const q = +t.quota_gb || 0, u = t.used_gb == null ? null : +t.used_gb, p = u != null && q ? Math.min(100, u / q * 100) : 0, m = t.members || [];
  set("tm_" + o, h`<section class="c flt"><div class="chd"><div><h3>${t.folder || "Team files"}</h3><p class="t">${u != null ? gbs(u) + " of " : ""}${gbs(q)}${u != null ? " used" : ""}, shared by ${many(m.length, "person", "people")}</p>${u != null ? h`<div class="prog ${p >= 95 ? "bad" : p >= 80 ? "wait" : ""}" style="max-width:420px"><i style="width:${Math.max(1, p)}%"></i></div>` : ""}</div><button class="b o s" data-do="tmadd" data-o="${o}">${ic("plus")}Add a person</button></div><ul class="rows tight">${m.map(x => h`<li><span class="ri">${ic("user")}</span><div class="rt"><b>${x.login}</b><small>${x.admin ? "Looks after the team" : "Member"}</small></div><div class="ra">${x.admin ? "" : h`<button class="b q s" data-do="tmdel" data-o="${o}" data-l="${x.login}">Remove</button>`}</div></li>`)}</ul></section>`);
}

/* ------------------------------------------------------------- billing */
TOP.billing = async function () {
  const L = services().filter(s => !/Cancelled/.test(s.status)), od = (ACCT.data && ACCT.data.orders) || [], sum = r => L.filter(s => s.renews === r && !/Suspended/.test(s.status)).reduce((a, s) => a + (+s.price || 0), 0), n = D.nav;
  page({ title: "Billing", acts: ACCT.portal ? h`<a class="b p" href="${ACCT.portal}" target="_blank" rel="noopener">Card, invoices and cancelling</a>` : "", body: h`<div class="pair"><section class="c"><h3>What you pay</h3><div class="figs">${sum("monthly") || !sum("yearly") ? h`<span class="fig">${money(sum("monthly"))}<small>a month</small></span>` : ""}${sum("yearly") ? h`<span class="fig">${money(sum("yearly"))}<small>a year</small></span>` : ""}</div><p class="t" style="margin-top:12px">In Australian dollars, GST included.</p></section>
    <section class="c"><h3>Changing your card or cancelling</h3><p class="t">Payments are handled by Stripe. The button above opens your billing page there; sign in with <b>${ACCT.email}</b>. A cancelled service runs to the end of what you have paid for.</p></section></div>
    ${L.length ? h`<section class="c flt"><div class="chd"><h3>Your services</h3></div><ul class="rows tight">${L.map(s => h`<li><div class="rt"><b>${label(s)}</b><small>${label(s) !== kindOf(s) ? kindOf(s) : "Shared team files"}</small></div><span class="rm">${cost(s)}</span></li>`)}</ul></section>` : ""}
    <section class="c flt" id="bl_i"><div class="chd"><h3>Invoices</h3></div><div style="padding:0 24px 24px"><div class="skl" style="height:60px"></div></div></section>
    ${od.length ? h`<section class="c flt"><div class="chd"><h3>Orders</h3></div><div class="tw2"><table class="tb2"><thead><tr><th>Date</th><th>What you ordered</th><th>Amount</th><th>Status</th></tr></thead><tbody>${od.map(o => h`<tr><td style="white-space:nowrap">${day(o.date)}</td><td>${(o.items || []).join(", ")}<div class="t" style="font-size:13px">Reference ${String(o.id).slice(4, 12).toUpperCase()}</div></td><td>${money(o.total)}</td><td><span class="pill ${/overdue|Cancelled/.test(o.status) ? "bad" : "ok"}">${o.status}</span></td></tr>`)}</tbody></table></div></section>` : ""}` });
  let iv = [], bad = false; try { iv = (await call("/account/invoices")).invoices || []; } catch (e) { if (e instanceof Quiet) return; bad = true; }
  if (n === D.nav) set("bl_i", h`<div class="chd"><h3>Invoices</h3></div>${iv.length ? h`<div class="tw2"><table class="tb2"><thead><tr><th>Date</th><th>Number</th><th>Status</th><th>Amount</th><th></th></tr></thead><tbody>${iv.map(i => h`<tr><td style="white-space:nowrap">${day(sydney(i.date))}</td><td>${i.number || ""}</td><td><span class="pill ${i.status === "paid" ? "ok" : "bad"}">${i.status === "paid" ? "Paid" : i.status === "open" ? "Due" : i.status}</span></td><td>${money(i.amount)}</td><td>${i.pdf || i.url ? h`<a class="b o s" href="${i.pdf || i.url}" target="_blank" rel="noopener">${i.pdf ? "PDF" : "View"}</a>` : ""}</td></tr>`)}</tbody></table></div>` : h`<div class="none" style="padding-top:4px"><p>${bad ? "Your invoices could not be loaded just now. They are also on your billing page." : "No invoices yet. Each payment appears here, with a PDF to download."}</p></div>`}`);
};

/* ---------------------------------------------------------------- help */
TOP.help = async function () {
  const w = webs().filter(runs)[0], q = (t, p) => w ? h`<li><span style="white-space:normal">${t}</span><a class="tl" href="${to(w, p)}">Show me</a></li>` : "";
  page({ title: "Help", sub: "A person answers, day and night.", body: h`<div class="pair"><section class="c"><h3>Send us a message</h3><form data-form="help" novalidate style="margin-top:14px"><div class="fi"><label for="hp_a">What is it about?</label><select id="hp_a"><option value="">Something general</option>${services().map(s => h`<option value="${s.order_id}"${raw(D.about === s.order_id ? " selected" : "")}>${label(s) !== kindOf(s) ? label(s) + " (" + kindOf(s) + ")" : label(s)}</option>`)}</select></div><div class="fi"><label for="hp_m">Your message</label><textarea id="hp_m" rows="6" placeholder="If something is down right now, say so in the first line."></textarea></div><button class="b p" id="hp_b">Send</button><div id="hp_n" style="margin-top:14px" role="alert"></div></form></section>
    <div><section class="c"><h3>Need an answer now?</h3><p class="t">Chat with one of us. You can keep using the dashboard while you wait.</p><button class="b o" style="margin-top:14px" data-do="chat">${ic("chat")}Start a chat</button><p class="t" style="margin-top:14px">Or write to <a href="mailto:support@hostral.com.au">support@hostral.com.au</a></p></section>${w ? h`<section class="c"><h3>Common tasks</h3><ul class="tops">${q("Change something on my website", "files")}${q("Create an email address", "email")}${q("Connect my domain", "domain")}${q("Put back an old version", "backups")}${q("Move my website here", "plan")}</ul></section>` : ""}</div></div>` });
  D.about = "";
};

/* ------------------------------------------------------------- account */
TOP.profile = async function () {
  const n = D.nav;
  page({ title: "Account", body: h`<section class="c"><h3>Your details</h3><form data-form="name" novalidate style="margin-top:14px"><div class="grd2"><div class="fi"><label for="pf_n">Name</label><input type="text" id="pf_n" autocomplete="name" value="${ACCT.name || ""}"></div><div class="fi"><label for="pf_e">Email</label><input type="email" id="pf_e" value="${ACCT.email}" disabled><span class="ht">Your services belong to this address. Ask us if you need to change it.</span></div></div><button class="b o">Save name</button><div class="out" role="status" style="margin-top:12px"></div></form></section>
    <section class="c"><h3>Password</h3><p class="t">Changing it signs you out everywhere else.</p><form data-form="pass" novalidate style="margin-top:14px"><div class="fi" style="max-width:420px"><label for="pf_c">Current password</label><input type="password" id="pf_c" autocomplete="current-password"></div><div class="grd2"><div class="fi"><label for="pf_1">New password</label><input type="password" id="pf_1" autocomplete="new-password"><span class="ht">At least 10 characters</span></div><div class="fi"><label for="pf_2">New password again</label><input type="password" id="pf_2" autocomplete="new-password"></div></div><button class="b o">Change password</button><div class="out" role="status" style="margin-top:12px"></div></form></section>
    <section class="c" id="pf_t"><h3>Two-step sign-in</h3><div class="skl" style="height:50px;margin-top:14px"></div></section>
    <section class="c"><div class="chd"><div><h3>Sign out</h3><p class="t">Ends your sign-in on this device.</p></div><button class="b o" data-do="signout">Sign out</button></div></section>` });
  await twoStep(); if (n === D.nav) twoDraw();
};
const twoDraw = () => set("pf_t", h`<div class="chd"><div><h3>Two-step sign-in</h3><p class="t">${D.two ? "You need a code from the app on your phone as well as your password. Lost the phone? Chat with us and we will check it is you." : "A code from an app on your phone, as well as your password. Someone who learns your password still cannot get in."}</p></div>${D.two ? h`<span class="st ok" style="margin-top:4px">On</span>` : ""}<button class="b ${D.two ? "o" : "p"}" data-do="${D.two ? "twooff" : "twoon"}">${D.two ? "Turn off" : "Turn on"}</button></div>`);

/* ------------------------------------------------------ adding something */
const KINDS = [["hosting", "Website"], ["domains", "Domain name"], ["email", "Mailbox"], ["drive", "Drive"], ["ssl", "Certificate"], ["servers", "Server"]];
TOP.add = async function (kind, more) {
  kind = KINDS.some(k => k[0] === kind) ? kind : "hosting";
  const plan = (n, price, per, L, go, best) => h`<div class="plc${best ? " on" : ""}"><h3>${n}${best ? h`<span class="pill ok">Our pick</span>` : ""}</h3><div class="pr2">${price}<small>${per}</small></div><ul>${L.map(x => h`<li>${x}</li>`)}</ul><button class="b ${best ? "p" : "o"}" data-do="order" data-f="${go[0]}" data-id="${go[1]}">Choose</button></div>`;
  let b = "";
  if (kind === "hosting") b = h`<p class="t" style="margin-bottom:16px">Hosted in Sydney. Every plan has a free padlock, weekly backups, email addresses and the website builder.</p><div class="pls">${PLANS.map(p => plan(p.name, moneyX(planPrice(p)), "a month", [many(p.sites, "website"), p.disk + " GB storage", p.ram + " GB memory"], ["orderHosting", p.id], p.popular))}</div>`;
  if (kind === "domains") b = h`<section class="c"><h3>Find a name</h3><p class="t">We ask the registry as you search, so what shows as available really is.</p><form data-form="dsearch" novalidate style="display:flex;gap:10px;margin-top:14px;flex-wrap:wrap"><input type="text" id="od_q" placeholder="yourbusiness" aria-label="Name" autocomplete="off" style="flex:1;min-width:200px;width:auto"><button class="b p">Search</button></form><div id="od_res" class="dres"></div></section><section class="c"><h3>Bring one you already own</h3><p class="t">A year is added to it. Unlock it where it is now and ask them for its transfer code first.</p><form data-form="dmove" novalidate style="display:flex;gap:10px;margin-top:14px;flex-wrap:wrap"><input type="text" id="od_tr" placeholder="yourbusiness.com.au" aria-label="Domain" autocomplete="off" style="flex:1;min-width:200px;width:auto"><button class="b o">Start</button></form><div id="od_trn" role="status"></div></section>`;
  if (kind === "email") b = h`<p class="t" style="margin-bottom:16px">A mailbox at your own name, with spam filtering and Hostral Mail. Website plans already include email addresses; this is for when you want email only, or more room.</p><div class="pls n3">${EMAIL.map(p => plan(p.name, money(p.price), "a month", [p.desc], ["orderCatalogue", p.id]))}</div>`;
  if (kind === "drive") b = h`<p class="t" style="margin-bottom:16px">You pay for the space and add as many of your people as you like.</p><div class="pls n3">${DATA.products.slice().sort((x, y) => x.gb - y.gb).map(p => plan(p.name, money(p.price), "a month", [gbs(p.gb) + " shared by your team", "A login for each person"], ["orderProduct", p.id]))}</div>`;
  if (kind === "ssl") b = h`<p class="t" style="margin-bottom:16px">Website plans already have a free certificate. These are for one certificate across several names, or for a server elsewhere.</p><div class="pls n3">${SSL.map(p => plan(p.name, money(p.price), "a year", [p.desc], ["orderCatalogue", p.id]))}</div>`;
  if (kind === "servers") b = h`<p class="t" style="margin-bottom:16px">For software that will not run on ordinary hosting. Set up by our team within one business day.</p><div class="pls n2">${VPS.map(p => plan(p.name, money(p.price), "a month", [p.specs, p.desc], ["orderCatalogue", p.id]))}</div>`;
  page({ title: "Add a service", sub: "It joins this account as soon as you pay.", body: h`<nav class="tbs" aria-label="Kinds of service">${KINDS.map(k => h`<a href="#/account/add/${k[0]}" class="${k[0] === kind ? "on" : ""}">${k[1]}</a>`)}</nav>${b}<p class="t" style="margin-top:18px">Not sure which? <button class="lnk" data-do="chat">Ask a person</button></p>` });
  if (kind === "domains") { const f = el(more === "move" ? "od_tr" : "od_q"); if (f) f.focus({ preventScroll: true }); }
};
function lost() { page({ title: "Not here", body: h`<section class="c none"><b>We could not find that</b><p>It may have been cancelled, or it belongs to another account.</p><a class="b p" href="#/account">Back to home</a></section>` }); }

/* ----------------------------------------------------------- search box */
function seek() {
  shutPop(); const w = webs().filter(runs), at = D.site && D.site.s, order = at ? [at].concat(w.filter(x => x !== at)) : w, items = [];
  order.forEach(s => { const nm = (seen("overview", s) || {}).address || s.domain; SITE.filter(Array.isArray).forEach(x => items.push({ t: x[1], sub: nm, i: x[2], href: x[0] === "builder" ? "#/account/builder/" + keyOf(s) : to(s, x[0]), w: (x[1] + " " + (WORDS[x[0]] || "") + " " + nm).toLowerCase(), first: s === order[0] })); });
  MAIN.filter(Boolean).concat([["add", "Add a service", "plus"]]).forEach(x => items.push({ t: x[1], sub: "Your account", i: x[2], href: "#/account/" + x[0], w: (x[1] + " " + (WORDS[x[0]] || "")).toLowerCase(), first: true }));
  services().filter(s => s.manage === "domain" || s.manage === "mailbox").forEach(s => items.push({ t: s.domain, sub: s.name, i: s.manage === "domain" ? "globe" : "mail", href: "#/account/" + s.manage + "/" + keyOf(s), w: (s.domain + " " + s.name).toLowerCase(), first: true }));
  const d = document.createElement("dialog"); d.className = "dg top"; d.setAttribute("aria-label", "Find a page or a setting");
  d.innerHTML = h`<div class="seek"><div class="jn2">${ic("find")}<input type="text" placeholder="Try “password”, “restore” or “https”" aria-label="Find" autocomplete="off" spellcheck="false" role="combobox" aria-expanded="true" aria-controls="sk_l"></div></div><ul class="found" id="sk_l" role="listbox"></ul>`.s;
  el("app").append(d); d.showModal(); const inp = d.querySelector("input"), ul = d.querySelector("ul"); let on = 0, hits = [];
  const draw = () => {
    const q = inp.value.trim().toLowerCase().split(/\s+/).filter(Boolean), score = x => q.reduce((a, t) => a === 0 ? 0 : x.t.toLowerCase().startsWith(t) ? a + 5 : x.t.toLowerCase().includes(t) ? a + 3 : x.w.split(" ").some(y => y.startsWith(t)) ? a + 1 : 0, 1);
    hits = (q.length ? items.map(x => [score(x), x]).filter(x => x[0]).sort((a, b) => b[0] - a[0]).map(x => x[1]) : items.filter(x => x.first)).slice(0, 9); on = Math.min(on, Math.max(0, hits.length - 1));
    ul.innerHTML = hits.length ? hits.map((x, i) => h`<li role="option" aria-selected="${String(i === on)}"><button type="button" class="${i === on ? "on" : ""}" data-i="${i}" tabindex="-1">${ic(x.i)}<span>${x.t}<small>${x.sub}</small></span></button></li>`.s).join("") : h`<li class="nil">Nothing by that name. <button type="button" class="lnk" data-chat="1" style="display:inline;width:auto;padding:0">Ask us in the chat</button></li>`.s;
  };
  const shut = () => { d.close(); d.remove(); }, pick = i => { const x = hits[i]; if (x) { shut(); if (location.hash === x.href) route(); else location.hash = x.href; } };
  inp.addEventListener("input", () => { on = 0; draw(); });
  inp.addEventListener("keydown", e => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); on = (on + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % Math.max(1, hits.length); draw(); const c = ul.querySelector(".on"); if (c) c.scrollIntoView({ block: "nearest" }); } else if (e.key === "Enter") { e.preventDefault(); pick(on); } });
  d.addEventListener("click", e => { if (e.target === d) { shut(); return; } if (e.target.closest("[data-chat]")) { shut(); if (!CHAT.open) chatToggle(); return; } const b = e.target.closest("[data-i]"); if (b) pick(+b.dataset.i); }); d.addEventListener("close", () => d.remove()); draw(); inp.focus();
}

/* ============================================================== actions */
const redo = () => { const p = PAGES[D.parts[3] || "overview"]; if (D.site && p) p(true); };
/* Runs a change behind a button: shows it is working, says how it went. */
async function press(b, run, done) {
  if (b.disabled) return; const n = D.nav, w = b.innerHTML, box = b.classList.contains("tog"); set("hd_note", raw("")); b.disabled = true; if (!box) b.innerHTML = h`${spin()}`.s;
  try { const r = await run(); if (done) toast(done); return r; } catch (e) { if (n === D.nav && !(e instanceof Quiet)) { note(e.message, "bad"); el("app").scrollTop = 0; } } finally { b.disabled = false; if (!box) b.innerHTML = w; }
}
const flip = async (b, run) => { const on = swap(b); try { await run(on); } catch (e) { swap(b); throw e; } };
const swap = b => { const on = b.getAttribute("aria-checked") !== "true"; b.setAttribute("aria-checked", String(on)); return on; };
async function openTool(run, b) { const w = open("about:blank", "_blank"); const u = await press(b, run); if (u) { if (w) w.location = u; else location.href = u; } else if (w) w.close(); }

const DO = {
  retry: () => go(D.parts), fresh: () => { const w = D.parts[3]; D.seen.delete(D.site.key + "/" + (w === "tasks" ? "cron" : w)); body(skel()); redo(); },
  open: () => el("hd").classList.add("open"), shut: () => el("hd").classList.remove("open"), seek, chat: () => { if (!CHAT.open) chatToggle(); },
  copy: b => copy(b.dataset.v, b), signout: () => { D.seen.clear(); acctOut(); }, about: b => { D.about = b.dataset.o; location.hash = "#/account/help"; },
  me: b => pop(b, [h`<div class="whom"><b>${ACCT.name || "Your account"}</b>${ACCT.email}</div>`, { t: "Account and password", i: "user", href: "#/account/profile" }, { t: "Billing", i: "card", href: "#/account/billing" }, { t: "Hostral website", i: "out", go: () => leaveApp() }, null, { t: "Sign out", go: () => DO.signout() }]),
  switch: b => pop(b, webs().filter(runs).map(s => ({ t: (seen("overview", s) || {}).address || s.domain, href: to(s, D.parts[3]) })), "l"),
  reshoot: b => { const f = b.closest(".bw").querySelector("iframe"); if (f) f.src = f.src.replace(/\?.*$/, "?hostral_preview=" + Date.now()); else go(D.parts); },
  wpgo: async b => { const s = services().find(x => keyOf(x) === b.dataset.k); await openTool(async () => { const j = await web("wordpress", "GET", undefined, s), r = j.sites.find(x => !x.folder) || j.sites[0]; if (!r) return "https://" + j.domain + "/wp-admin/"; return (await web("wpopen", "POST", { id: r.id }, s)).url; }, b); },
  wpin: b => openTool(async () => (await web("wpopen", "POST", { id: b.dataset.id })).url, b), wpnew: wpNew,
  wpmore: b => pop(b, [{ t: "Visit site", i: "out", href: b.dataset.u, blank: true }, null, { t: "Remove WordPress", i: "bin", k: "bad", go: () => ask({ title: "Remove WordPress", text: h`This takes <b>${b.dataset.u.replace(/^https?:\/\//, "")}</b> off your website, with its pages, pictures and database. We make a full backup first, so it can be put back.`, danger: true, ok: "Remove it", doing: "Starting", fields: [typed("remove")], run: async v => { begun(await web("wordpress", "DELETE", { id: b.dataset.id, confirm: v.confirm })); } }) }]),
  cert: b => press(b, async () => { const c = await call("/account/cert/" + encodeURIComponent(b.dataset.c)), t = "Hostral SSL certificate for " + c.name + (c.expires ? "\nExpires " + c.expires : "") + "\n\n=== Certificate ===\n" + c.certificate.trim() + "\n\n=== Certificate chain (CA bundle) ===\n" + c.chain.trim() + "\n\n=== Private key: keep this to yourself ===\n" + c.private_key.trim() + "\n"; const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([t], { type: "text/plain" })); a.download = c.name.replace(/[^a-z0-9.-]/gi, "_") + "-ssl.txt"; document.body.append(a); a.click(); a.remove(); }, "Downloaded, with its private key."),
  tool: b => openTool(async () => (await web("panel", "POST", { tool: b.dataset.t })).url, b),
  order: b => ({ orderHosting, orderCatalogue, orderProduct })[b.dataset.f](b.dataset.id),

  fgo: b => filesDraw(b.dataset.f), fup: () => el("fl_in").click(),
  fopen: b => { const r = fileAt(b.dataset.i); if (r.dir) filesDraw(r.path); else if (EDITS.test(r.name)) edit(r); else if (PICS.test(r.name)) look(r); else download({ path: r.path }).catch(e => toast(e.message)); },
  fnew: b => { const dir = b.dataset.k === "folder"; ask({ title: dir ? "New folder" : "New file", ok: "Create", doing: "Creating", fields: [{ id: "name", label: "Name", ph: dir ? "images" : "about.html", need: "Give it a name.", test: v => D.list.files.some(x => x.name === v) ? "There is already something with that name." : "" }], run: async v => { await web("files", "POST", dir ? { newfolder: true, folder: folderNow(), name: v.name } : { folder: folderNow(), name: v.name, content: "" }); forget(); await filesDraw(); if (!dir && EDITS.test(v.name)) setTimeout(() => edit({ name: v.name, path: folderNow() + "/" + v.name }), 50); } }); },
  fmore: b => { const r = fileAt(b.dataset.i); pop(b, [r.dir ? { t: "Open", i: "folder", go: () => filesDraw(r.path) } : EDITS.test(r.name) ? { t: "Edit", i: "pen", go: () => edit(r) } : PICS.test(r.name) ? { t: "View", i: "eye", go: () => look(r) } : false, r.dir ? false : { t: "Download", i: "down", go: () => download({ path: r.path }).catch(e => toast(e.message)) },
    { t: "Rename", i: "pen", go: () => ask({ title: "Rename " + r.name, ok: "Rename", doing: "Renaming", fields: [{ id: "to", label: "New name", value: r.name, need: "Give it a name." }], run: v => fileDo("rename", r.path, { to: v.to }) }) }, { t: "Make a copy", i: "copy", go: () => fileDo("copy", r.path).then(() => toast("Copied."), e => toast(e.message)) },
    { t: "Move to another folder", i: "move", go: () => ask({ title: "Move " + r.name, ok: "Move", doing: "Moving", fields: [{ id: "to", label: "Folder", value: r.path.split("/").slice(1, -1).join("/"), ph: "images", pre: "Website folder /", hint: "Leave empty for the website folder itself." }], run: v => fileDo("move", r.path, { to: "public_html" + (v.to ? "/" + v.to.replace(/^\/|\/$/g, "") : "") }) }) },
    PACKS.test(r.name) ? { t: "Unpack here", i: "zip", go: () => { toast("Unpacking " + r.name); fileDo("unzip", r.path).then(() => toast("Unpacked."), e => toast(e.message)); } } : { t: "Pack into a zip", i: "zip", go: () => { toast("Packing " + r.name); fileDo("zip", r.path).then(() => toast("Packed."), e => toast(e.message)); } },
    null, { t: "Move to the bin", i: "bin", k: "bad", go: async () => { try { await web("files", "DELETE", { path: r.path }); forget(); await filesDraw(); toast(r.name + " is in the bin."); } catch (e) { toast(e.message); } } }]); },
  fcopy: b => press(b, async () => { const r = await web("testcopy", "POST", {}); forget(); await filesDraw(); note(h`Your test copy is at <a href="${r.url}" target="_blank" rel="noopener">${r.url.replace(/^https?:\/\//, "")}</a>. Its files are in the test-copy folder below.`); }),
  bin: async () => {
    const d = ask({ title: "Bin", text: "Files you removed. Put one back, or empty the bin to free the space.", html: h`<div class="bn">${skel(2)}</div>`, closed: () => { if (D.parts[3] === "files") filesDraw(); } }), box = d.querySelector(".bn");
    const draw = j => { box.innerHTML = j.files.length ? h`<ul class="tops">${j.files.map(f => h`<li><span><b style="font-weight:600">${f.name}</b><small style="display:block;color:#5B6577">${f.was ? "Was in " + (f.was.split("/").slice(1, -1).join("/") || "the website folder") : ""}${f.when ? (f.was ? ", " : "") + day(f.when) : ""}</small></span><button type="button" class="b o s" data-r="${f.name}">Put back</button></li>`)}</ul><p style="margin:16px 0"><button type="button" class="b q s" data-e="1" style="color:#B3261E;padding-left:0">Empty the bin</button></p>`.s : h`<div class="none"><b>The bin is empty</b></div>`.s; };
    const go1 = async (m, b) => { try { draw(await web("bin", m, b)); if (m !== "GET") forget(); } catch (e) { if (!(e instanceof Quiet)) box.insertAdjacentHTML("afterbegin", say(e.message, "bad").s); } };
    box.addEventListener("click", e => { const r = e.target.closest("[data-r]"), x = e.target.closest("[data-e]"); if (r) { r.disabled = true; go1("POST", { name: r.dataset.r }); } if (x) { if (x._sure) go1("DELETE", { confirm: "empty" }); else { x._sure = true; x.textContent = "Press again to delete everything in it for good"; } } }); go1("GET");
  },

  dbnew: dbNew, dbmore: b => pop(b, [b.dataset.u ? { t: "Set a new password", i: "key", go: () => ask({ title: "New password", text: h`For the login <b>${b.dataset.u}</b>. Software that uses the old one stops working until you change it there too.`, ok: "Change it", doing: "Changing", fields: [{ id: "password", type: "password", label: "New password" }], run: async v => { await web("dbpassword", "POST", { user: b.dataset.u, password: v.password }); return h`${say("Changed. Copy it now: it is not shown again.", "ok")}${vals([["Login", b.dataset.u], ["Password", v.password]])}`; } }) } : false,
    { t: "Remove", i: "bin", k: "bad", go: () => ask({ title: "Remove " + b.dataset.n, text: "Software that uses this database stops working. A copy is kept under Backups first.", danger: true, ok: "Remove it", doing: "Removing", fields: [typed(b.dataset.n)], run: async v => { await web("databases", "DELETE", { name: b.dataset.n, confirm: v.confirm }); forget(); redo(); toast("Removed. A copy is under Backups."); } }) }]),
  bknow: b => press(b, async () => { const j = await web("backups", "POST", {}); if (D.site) { begun(j); if (j.job && j.job.state === "working") keep("backups", j); } }),
  bkweek: b => press(b, () => flip(b, async on => { keep("backups", await web("weekly", "POST", { on })); stale("overview"); toast(on ? "Weekly backups are on." : "Weekly backups are off."); })),
  bkdown: b => press(b, () => download({ id: b.dataset.id, file: b.dataset.f }), "Your download has started."),
  bkback: b => ask({ title: "Restore " + b.dataset.n.replace(/^W/, "w").replace(/^D/, "d"), text: h`This puts back how it was <b>${low(b.dataset.w)}</b>. Anything newer with the same name is replaced. We copy how it is now first, so you can go back.`, ok: "Restore", doing: "Starting", fields: [], run: async () => { begun(await web("restore", "POST", { id: b.dataset.id, file: b.dataset.f })); } }),
  bkbin: b => ask({ title: "Remove this backup?", text: h`The backup from <b>${low(b.dataset.w)}</b> goes to the bin, on the Files page.`, danger: true, ok: "Remove", doing: "Removing", fields: [], run: async () => { keep("backups", await web("backups", "DELETE", { id: b.dataset.id })); redo(); } }),

  dmadd: () => dmAdd("alias"), dmsite: () => dmAdd("site"), dmcheck: b => press(b, async () => { D.seen.delete(D.site.key + "/names"); await PAGES.domain(true); }),
  dmuse: b => press(b, async () => { keep("names", await web("names", "POST", { name: b.dataset.n, kind: "alias", point: true })); forgetBut("names"); redo(); note(h`<b>${b.dataset.n}</b> is on its way. It usually works within the hour, and its padlock follows by itself.`); }),
  dmpoint: b => press(b, async () => { keep("names", await web("point", "POST", { name: b.dataset.n })); forgetBut("names"); redo(); note(h`Done. <b>${b.dataset.n}</b> can take up to an hour to reach everyone.`); }),
  dmsub: () => { const L = ((seen("names") || {}).domains || []).filter(d => d.kind !== "sub"), roots = L.filter(d => !d.temporary).concat(L.filter(d => d.temporary)).map(d => d.name); ask({ title: "Add a part of your domain", ok: "Add", doing: "Adding", fields: [Object.assign({ id: "name", label: "Address", ph: "shop", test: v => /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(@|$)/i.test(v) ? "" : "Type the first part, such as shop. Use letters, numbers and dashes." }, roots.length > 1 ? { pick: roots, joint: "." } : { post: "." + roots[0] })], text: "It opens a folder of the same name inside your website folder.", run: async v => { const p = v.name.split("@"); keep("names", await web("names", "POST", { name: p[0], root: p[1] || roots[0], kind: "sub" })); forgetBut("names"); redo(); } }); },
  dmmore: b => pop(b, [b.dataset.wp && b.dataset.k === "alias" && b.dataset.h ? { t: "Make WordPress use this address", i: "blocks", go: () => ask({ title: "Use this address in WordPress", text: h`WordPress will send visitors to <b>${b.dataset.n}</b>. Its settings file is copied first.`, ok: "Change it", doing: "Changing", fields: [], run: async () => { await web("wpaddress", "POST", { name: b.dataset.n }); forget(); note(h`WordPress now uses <b>${b.dataset.n}</b>.`); } }) } : false,
    { t: "Take it off this website", i: "bin", k: "bad", go: () => ask({ title: "Take " + b.dataset.n + " off?", text: "People who open it will no longer see this website. Your files stay, and a name registered with us stays yours.", danger: true, ok: "Take it off", doing: "Working", fields: [], run: async () => { keep("names", await web("names", "DELETE", { name: b.dataset.n })); forgetBut("names"); redo(); } }) }]),

  mlnew: mlNew, mlcheck: b => press(b, async () => { keep("mail", await web("mail?fresh=1")); redo(); }),
  mlfix: b => ask({ title: b.dataset.w ? "Move mail here?" : "Set up mail for " + b.dataset.n, text: b.dataset.w ? h`Mail for <b>${b.dataset.n}</b> will arrive at the addresses on this page instead of your current service. Create the addresses you need first. Old mail stays where it is.` : h`We add the records that let <b>${b.dataset.n}</b> receive and send mail here.`, ok: b.dataset.w ? "Move it here" : "Set it up", doing: "Setting up", fields: [], run: async () => { keep("mail", await web("mailfix", "POST", { name: b.dataset.n, move: !!b.dataset.w })); redo(); note("Done. It can take up to an hour to reach everyone."); } }),
  mlmore: b => { const s = services().find(x => keyOf(x) === b.dataset.k), a = b.dataset.a, dom = a.split("@")[1], again = () => { if (D.site) redo(); else TOP.email(); };
    pop(b, [{ t: "Use it in a mail app", i: "phone", go: () => mailSettings(a, dom) }, { t: "Set a new password", i: "key", go: () => ask({ title: "New password", text: h`For <b>${a}</b>. The old one stops working straight away.`, ok: "Change it", doing: "Changing", fields: [{ id: "password", type: "password", label: "New password" }], run: async v => { await web("mailpassword", "POST", { address: a, password: v.password }, s); return h`${say("Changed. Copy it now: it is not shown again.", "ok")}${vals([["Address", a], ["Password", v.password]])}`; } }) }, null,
      { t: "Remove", i: "bin", k: "bad", go: () => ask({ title: "Remove " + a, text: "All the mail in it goes too, and this cannot be undone.", danger: true, ok: "Remove it", doing: "Removing", fields: [typed(a)], run: async v => { keep("mail", await web("mail", "DELETE", { address: a, confirm: v.confirm }, s), s); again(); toast(a + " removed."); } }) }]); },
  fwnew: () => { const j = seen("mail"); ask({ title: "Add forwarding", ok: "Add", doing: "Adding", fields: [{ id: "from", label: "Mail that arrives at", ph: "info", pick: mailDomains(j), test: v => /^[a-z0-9]([a-z0-9._-]*[a-z0-9])?@/i.test(v) ? "" : "Type the part before the @." }, { id: "to", type: "email", label: "Goes to", ph: "you@gmail.com", test: v => EMAILISH.test(v) ? "" : "Enter an email address." }], run: async v => { keep("mail", await web("forwards", "POST", v)); redo(); } }); },
  fwdel: b => press(b, async () => { keep("mail", await web("forwards", "DELETE", { from: b.dataset.f, to: b.dataset.t })); redo(); }, "Forwarding stopped."),
  rdnew: () => rdNew(), rdfrom: b => rdNew(b.dataset.f), rddel: b => press(b, async () => { keep("redirects", await web("redirects", "DELETE", { from: b.dataset.f })); redo(); }, "Redirect removed."),
  speed: b => press(b, async () => { const j = await web("speed", "POST", {}); set("sp_r", h`${!j.status ? "Your website did not answer. If you have just pointed a domain here, give it an hour." : h`<b style="color:#101828">${(j.ms / 1000).toFixed(2)} seconds</b> for your home page (${j.kb} KB). ${!j.ok ? "It answered with error " + j.status + "." : j.ms < 800 ? "That is quick." : j.ms < 2000 ? "That is fine for most websites." : "That is slow. Large pictures are the usual cause."}`}`); }),
  sslgo: b => press(b, async () => { await web("ssl", "POST", {}); stale("overview"); note("Asked. Your padlock is usually on within a few minutes."); }),
  https: b => press(b, () => flip(b, async on => { await web("https", "POST", { on }); const j = D.site && seen("overview"); if (j) j.force = on; toast(on ? "Visitors now always use the secure address." : "Switched off."); })),
  scan: async b => { const c = el("sc_b"); c._scan = true; set(c, h`<div class="chd"><div><h3>Malware check</h3><p class="t">Looking through your files. This usually takes under a minute.</p></div>${spin()}</div>`); let r;
    try { const j = await web("scan", "POST", {}); r = j.found.length ? h`${say(h`<b>${many(j.found.length, "file")} to look at</b>, out of ${j.checked}. This does not prove a break-in: some plugins use similar code. If you did not put these there, send us a message.`, "bad")}<ul class="tops">${j.found.map(f => h`<li><span style="white-space:normal"><b style="font-weight:600">${f.file}</b><small style="display:block;color:#5B6577">${f.why}</small></span></li>`)}</ul>` : say(h`<b>Nothing found</b> in ${many(j.checked, "code file")}.${j.partial ? " Your website is large, so only part of it was checked." : ""} No check catches everything, so keep your software up to date.`, "ok"); stale("overview"); } catch (e) { if (e instanceof Quiet) return; r = say(e.message, "bad"); }
    c._scan = false; set(c, h`<div class="chd" style="margin-bottom:16px"><h3>Malware check</h3><button class="b o s" data-do="scan">Check again</button></div>${r}`); c._scan = true; },
  phpsw: b => phpDo({ option: b.dataset.n, value: swap(b) ? "On" : "Off" }), phpext: b => phpDo({ extra: b.dataset.n, on: swap(b) }), phpstd: () => phpDo({ standard: true }),
  ftnew: () => { const j = seen("ftp") || {}; ask({ title: "Create an FTP login", ok: "Create", doing: "Creating", fields: [{ id: "user", label: "Login name", ph: "designer", post: "@" + (j.domain || ""), need: "Choose a login name.", test: v => /^[a-z0-9]([a-z0-9._-]*[a-z0-9])?$/i.test(v) ? "" : "Use letters, numbers, dots or dashes." }, { id: "password", type: "password", label: "Password" }, { id: "folder", label: "Folder they can open", ph: "all of it", pre: "Website folder /", hint: "Leave empty for the whole website folder." }], run: async v => { const r = await web("ftp", "POST", { user: v.user, password: v.password, folder: "public_html" + (v.folder ? "/" + v.folder.replace(/^\/|\/$/g, "") : "") }); keep("ftp", r); redo(); return h`${say("The login is ready. Copy these now: the password is not shown again.", "ok")}${vals([["Server", r.server], ["Port", String(r.port)], ["Login", r.made], ["Password", v.password]])}`; } }); },
  ftpw: b => ask({ title: "New password", text: h`For <b>${b.dataset.u}</b>.`, ok: "Change it", doing: "Changing", fields: [{ id: "password", type: "password", label: "New password" }], run: async v => { await web("ftppassword", "POST", { user: b.dataset.u, password: v.password }); return h`${say("Changed. Copy it now: it is not shown again.", "ok")}${vals([["Login", b.dataset.u], ["Password", v.password]])}`; } }),
  ftdel: b => ask({ title: "Remove this login?", text: h`<b>${b.dataset.u}</b> can no longer sign in. The files stay.`, danger: true, ok: "Remove", doing: "Removing", fields: [], run: async () => { keep("ftp", await web("ftp", "DELETE", { user: b.dataset.u })); redo(); } }),
  hostpw: () => ask({ title: "New password for the main login", text: "We make a strong one and show it once. The old one stops working straight away. Nothing on your website changes.", ok: "Make a new password", doing: "Working", fields: [], run: async () => { const r = await web("password", "POST", {}); return h`${say("Copy it now: it is not shown again.", "ok")}${vals([["Password", r.password]])}`; } }),
  boxcheck: b => press(b, async () => { boxDraw(keep("box", await web("box", "GET", undefined, D.box), D.box)); }),
  boxfix: b => ask({ title: b.dataset.w ? "Move mail here?" : "Set up mail for " + b.dataset.n, text: b.dataset.w ? h`Every address at <b>${b.dataset.n}</b> will be delivered here instead of your current service, so create a mailbox for each one you use first. Old mail stays where it is.` : h`We add the records that let <b>${b.dataset.n}</b> receive and send mail with this mailbox.`, ok: b.dataset.w ? "Move it here" : "Set it up", doing: "Setting up", fields: [], run: async () => { boxDraw(keep("box", await web("boxfix", "POST", { move: !!b.dataset.w }, D.box), D.box)); note("Done. It can take up to an hour to reach everyone."); } }),
  boxpw: () => ask({ title: "New password", text: h`We make a strong one for <b>${D.box.domain}</b> and show it once. The old one stops working straight away.`, ok: "Make a new password", doing: "Working", fields: [], run: async () => { const r = await web("password", "POST", {}, D.box); return h`${say("Copy it now: it is not shown again. Change it in your phone and mail apps too.", "ok")}${vals([["Address", D.box.domain], ["Password", r.password]])}`; } }),
  tknew: () => ask({ title: "Add a scheduled task", ok: "Add", doing: "Adding", fields: [{ id: "often", type: "select", label: "How often", value: "daily", options: OFTEN }, { id: "hour", type: "select", label: "At", value: 3, options: Array.from({ length: 24 }, (_, i) => [i, clock((i < 10 ? "0" : "") + i + ":00")]) }, { id: "command", label: "Command", ph: "php public_html/cron.php", need: "Enter the command to run." }], ready: (d, id) => { const o = el(id + "often"), f = () => { el(id + "hour").closest(".fi").hidden = /min|hourly/.test(o.value); }; o.addEventListener("change", f); f(); }, run: async v => { keep("cron", await web("cron", "POST", { often: v.often, hour: +v.hour, command: v.command })); redo(); } }),
  tkdel: b => ask({ title: "Remove this task?", text: h`<code>${b.dataset.c}</code> will no longer run.`, danger: true, ok: "Remove", doing: "Removing", fields: [], run: async () => { keep("cron", await web("cron", "DELETE", { id: b.dataset.id })); redo(); } }),
  plango: b => ask({ title: "Change to " + b.dataset.n, text: h`Your plan becomes <b>${b.dataset.n}</b> at <b>${b.dataset.c} a month</b>. The difference for the rest of this month goes on your next invoice. Your website stays online.`, ok: "Change my plan", doing: "Changing", fields: [], run: async () => { const r = await web("plan", "POST", { plan_id: b.dataset.id }); forget(); D.note = { t: "Your plan is now " + r.name + ", at " + money(r.price) + " a month." }; await loadAccount(); go(D.parts); } }),
  moveit: () => ask({ title: "Bring your website over", text: h`Tell us where it is now. A person writes to <b>${ACCT.email}</b> to arrange access and a time. Please do not put passwords here.`, ok: "Send", doing: "Sending", fields: [{ id: "from", label: "Who hosts it now?", ph: "Name of the company", need: "Tell us who hosts it now." }, { id: "site", label: "Website address", ph: "yourbusiness.com.au", need: "Enter its address." }, { id: "what", type: "area", rows: 3, label: "What should we move, and when?", ph: "The website and four mailboxes. Any evening this week." }], run: async v => { await call("/account/request", "POST", { order_id: D.site.s.order_id, kind: "move", message: "SITE MOVE REQUEST\nCurrently hosted with: " + v.from + "\nWebsite to move: " + v.site + "\nDetails: " + (v.what.trim() || "(none given)") }); return say("We have your request and will write to you soon.", "ok"); } }),

  dnagain: b => press(b, async () => domSay(await web("domain", "GET", undefined, D.dom))),
  dnmove: b => b.dataset.r ? ask({ title: "The move did not go through", text: h`<b>${b.dataset.n}</b> is still with your current provider and still works there.`, html: h`<p>The usual reasons are a lock on the name, an old transfer code, or an email from your provider that asked you to approve the move. Unlock the name there, get a fresh code, and send it to us. There is nothing more to pay.</p>`, no: "Close", ok: "Send us a message", fields: [], run: async () => { setTimeout(() => DO.about(b)); } })
    : ask({ title: "On its way to us", html: h`<ul class="steps" style="margin-top:0"><li><i class="mark"></i><span>Your current provider may email you to approve the move. Approving it speeds things up.</span></li><li><i class="mark"></i><span>It usually finishes within five days. Your website and email keep working throughout.</span></li><li><i class="mark"></i><span>We email you when <b>${b.dataset.n}</b> arrives, and you can manage it here.</span></li></ul>` }),
  dnwho: b => press(b, async () => {
    const j = await web("contact", "GET", undefined, D.dom), c = j.contact, need = t => "Enter " + t + ".";
    ask({ title: "Contact details", cls: "two", ok: "Save", doing: "Saving", text: h`${c.organisation ? h`Registered to <b>${c.organisation}</b>. ` : ""}The registry writes to this email address about the name, so use one you read.`,
      fields: [{ id: "firstname", label: "First name", value: c.firstname, need: need("a first name"), auto: "given-name" }, { id: "lastname", label: "Last name", value: c.lastname, need: need("a last name"), auto: "family-name" }, { id: "email", type: "email", label: "Email", value: c.email, need: need("an email address"), auto: "email" }, { id: "phone", type: "tel", label: "Phone", value: c.phone.replace(/^\+61\.?/, "0"), need: need("a phone number"), auto: "tel" }, { id: "address", full: true, label: "Street address", value: c.address, need: need("a street address"), auto: "street-address" }, { id: "suburb", label: "Suburb", value: c.suburb, need: need("a suburb"), auto: "address-level2" }, { id: "postcode", label: "Postcode", value: c.postcode, need: need("a postcode"), auto: "postal-code" }]
        .concat(!c.country || c.country === "AU" ? [{ id: "state", type: "select", full: true, label: "State", value: c.state, options: j.states.map(x => [x, x]) }] : []),
      run: async v => { await web("contact", "POST", v, D.dom); note("Contact details saved."); } });
  }),
  dnns: () => { const j = seen("domain", D.dom), own = !j.dns && !j.unread, n = own ? j.nameservers || [] : [];
    ask({ title: "Name servers", ok: "Save", doing: "Changing", text: "Name servers hold the records that decide where your website and email go. Most people never need to change them.",
      fields: [{ id: "who", type: "select", label: "Keep the records", value: own ? "own" : "us", options: [["us", "Here, with Hostral"], ["own", "At another company"]] }].concat([1, 2, 3, 4].map(i => ({ id: "s" + i, label: i < 3 ? "Name server " + i : "Name server " + i + ", if you were given one", value: n[i - 1] || "", ph: "ns" + i + ".example.com" }))),
      ready: (d, id) => { const w = el(id + "who"), f = () => { [1, 2, 3, 4].forEach(i => { el(id + "s" + i).closest(".fi").hidden = w.value === "us"; }); }; w.addEventListener("change", f); f(); },
      run: async v => {
        if (v.who === "us") { if (own) { setTimeout(() => DO.dnbring()); return; } return; }
        domSay(await web("nameservers", "POST", { servers: [v.s1, v.s2, v.s3, v.s4] }, D.dom)); note("Name servers changed. It can take up to a day to reach everyone.");
      } }); },
  dnbring: async b => {
    const go = async () => {
      const j = await web("records", "GET", undefined, D.dom);
      ask({ title: "Bring the records of " + j.domain + " here?", wide: true, ok: "Bring them here", doing: "Copying and switching",
        text: j.found.length ? h`These are the ${many(j.found.length, "record")} we can see from outside. We copy them first and switch straight after, so your website and email keep working.` : "We could not see any records for this name, so it does not lead anywhere yet. You can set it up here afterwards.",
        html: h`${j.found.length ? h`<div class="tw2" style="max-height:260px;overflow:auto"><table class="tb2 lf"><thead><tr><th>Name</th><th>Type</th><th>Value</th></tr></thead><tbody>${j.found.map(r => h`<tr><td><code>${short(r.name, j.domain)}</code></td><td>${r.type}</td><td><code>${r.type === "MX" || r.type === "SRV" ? r.prio + " " : ""}${r.content.length > 70 ? r.content.slice(0, 60) + "…" : r.content}</code></td></tr>`)}</tbody></table></div><p style="margin-top:14px">Do you use a part of this name that is not in the list, such as portal.${j.domain}? Add its record here right after the switch.</p>` : ""}`,
        run: async () => { const r = await web("ourdns", "POST", { copy: true }, D.dom); domSay(r); note(r.missed.length ? h`Switched. These could not be copied, so add them by hand: <b>${r.missed.join(", ")}</b>.` : "Done. The records are kept here now, and you can change them below."); } });
    };
    if (b) press(b, go); else { try { await go(); } catch (e) { if (!(e instanceof Quiet)) note(e.message, "bad"); } }
  },
  dnleave: () => { const j = seen("domain", D.dom), au = /\.au$/.test(j.domain);
    ask({ title: "Take " + j.domain + " to another company", ok: "Show the code", doing: "Asking the registry", text: h`The name is yours, and you can move it whenever you like. The other company asks for its transfer code.${au ? "" : " A name cannot move in its first 60 days."}`,
      fields: [{ id: "password", type: "password", label: "Your Hostral password", make: false, min: 1, need: "Enter your password.", auto: "current-password", hint: "We ask again because this code is all anyone needs to take the name." }],
      run: async v => { const r = await web("leave", "POST", v, D.dom); return h`<p>Give this code to the company you are moving to, and approve the move when they email you.</p>${vals([["Transfer code", r.code]])}<p style="margin-top:14px">The name stays with us until the move finishes. Its records do not move with it, so copy the ones you need first.</p>`; } }); },
  dnnew: () => dnsForm(), dnedit: b => dnsForm(seen("domain", D.dom).records.find(r => r.id === b.dataset.id)),
  dndel: b => { const r = seen("domain", D.dom).records.find(x => x.id === b.dataset.id); ask({ title: "Remove this record?", text: h`${r.type} <b>${r.name}</b>, ${r.content}. If your website or email uses it, that stops working.`, danger: true, ok: "Remove", doing: "Removing", fields: [], run: async () => { keep("domain", await web("dns", "DELETE", { id: r.id }, D.dom), D.dom); domDraw(D.dom, seen("domain", D.dom)); note("Record removed."); } }); },
  dnpriv: b => press(b, () => flip(b, async on => { keep("domain", await web("privacy", "POST", { on }, D.dom), D.dom); domDraw(D.dom, seen("domain", D.dom)); }), "Saved."),
  dnuse: () => { const w = webs().filter(runs); ask({ title: "Use " + D.dom.domain + " for a website", text: "We point the name and connect it. Your email with this name is not touched.", ok: "Use it", doing: "Connecting", fields: [{ id: "k", type: "select", label: "Website", options: w.map(s => [keyOf(s), (seen("overview", s) || {}).address || s.domain]) }], run: async v => { const s = w.find(x => keyOf(x) === v.k), had = (await web("names", "GET", undefined, s)).domains.some(d => d.name === D.dom.domain); await (had ? web("point", "POST", { name: D.dom.domain }, s) : web("names", "POST", { name: D.dom.domain, kind: "alias", point: true }, s)); forget(s); D.seen.delete(keyOf(D.dom) + "/domain"); location.hash = to(s, "domain"); } }); },

  tmadd: b => ask({ title: "Add a person", text: "They get an email with a link to choose their own password.", ok: "Add", doing: "Adding", fields: [{ id: "email", type: "email", label: "Their email", ph: "name@yourbusiness.com.au", test: v => EMAILISH.test(v) ? "" : "Enter their email address." }], run: async v => { const r = await call("/account/team/" + encodeURIComponent(b.dataset.o), "POST", { email: v.email.toLowerCase() }); teamDraw(b.dataset.o, r.team); note(r.invited ? h`<b>${v.email}</b> has been emailed a link to choose a password.` : h`<b>${v.email}</b> already had a Drive login and is now in this team.`); } }),
  tmdel: b => ask({ title: "Remove " + b.dataset.l + "?", text: "Their login is switched off. Their files stay with the team.", danger: true, ok: "Remove", doing: "Removing", fields: [], run: async () => { const r = await call("/account/team/" + encodeURIComponent(b.dataset.o), "DELETE", { login: b.dataset.l }); if (r.team) teamDraw(b.dataset.o, r.team); else teamLoad(b.dataset.o); toast(b.dataset.l + " removed."); } }),
  twoon: async b => { const s = await press(b, () => call("/account/twostep", "POST", {})); if (!s) return; ask({ title: "Turn on two-step sign-in", html: h`<p>Open an authenticator app on your phone, such as Google Authenticator or Microsoft Authenticator, add an account, and scan this:</p><div id="ts_qr" class="ts-qr"></div>${vals([["Or type this key", s.secret.replace(/(.{4})/g, "$1 ").trim()]])}<p style="margin-top:12px">On your phone now? <a href="${s.uri}">Add it to your app</a></p>`, ok: "Turn on", doing: "Checking", ready: () => tsQr(s.uri), fields: [{ id: "code", label: "The six digits the app shows", ph: "123456", auto: "one-time-code", test: v => /^\d{6}$/.test(v.replace(/\s/g, "")) ? "" : "Type the six digits from your app." }], run: async v => { await call("/account/twostep", "POST", { code: v.code }); D.two = true; twoDraw(); toast("Two-step sign-in is on."); } }); },
  twooff: () => ask({ title: "Turn off two-step sign-in", ok: "Turn off", danger: true, doing: "Checking", fields: [{ id: "password", type: "password", label: "Your password", auto: "current-password", make: false, min: 1 }], run: async v => { await call("/account/twostep", "DELETE", { password: v.password }); D.two = false; twoDraw(); toast("Two-step sign-in is off."); } })
};
const ON = { phpver: e => phpDo({ version: e.value }), phpopt: e => phpDo({ option: e.dataset.n, value: e.value }) };
const FORMS = {
  dsearch: () => searchDomain("od_q", "od_res"), dmove: () => orderTransfer("od_tr", "od_trn"),
  help: async () => { const m = el("hp_m").value.trim(), b = el("hp_b"); if (!m) { set("hp_n", say("Write a line about what you need.", "bad")); el("hp_m").focus(); return; } b.disabled = true; b.textContent = "Sending"; try { await call("/account/request", "POST", { order_id: el("hp_a").value, message: m }); el("hp_m").value = ""; set("hp_n", say(h`Sent. We will reply to <b>${ACCT.email}</b>.`, "ok")); } catch (e) { if (!(e instanceof Quiet)) set("hp_n", say(e.message, "bad")); } b.disabled = false; b.textContent = "Send"; },
  name: f => saving(f, async () => { const v = el("pf_n").value.trim(); if (!v) throw new Error("Enter your name."); const r = await call("/account/profile", "POST", { name: v }); ACCT.name = r.name; if (ACCT.data) ACCT.data.name = r.name; acctKeep(); side(); return "Saved."; }),
  pass: f => saving(f, async () => { const c = el("pf_c").value, a = el("pf_1").value, b = el("pf_2").value; if (!c) throw new Error("Enter your current password."); if (a.length < 10) throw new Error("Choose a new password of at least 10 characters."); if (a !== b) throw new Error("The two new passwords are not the same."); await call("/account/password", "POST", { current: c, new: a }); f.reset(); return "Your password is changed. Other devices have been signed out."; })
};
async function saving(f, run) { const b = f.querySelector("button.b"), o = f.querySelector(".out"), w = b.textContent; b.disabled = true; b.textContent = "Saving"; try { set(o, say(await run(), "ok")); } catch (e) { if (!(e instanceof Quiet)) set(o, say(e.message, "bad")); } b.disabled = false; b.textContent = w; }

/* ================================================================ going */
const OLD = { overview: "home", services: "websites", support: "help", settings: "profile", order: "add" };
async function go(parts) {
  const n = ++D.nav; clearTimeout(D.timer); D.told = ""; shutPop(); all("#app dialog").forEach(d => { d.close(); d.remove(); });
  parts = parts.filter(x => x !== ""); const fresh = !el("hd"); shell(); el("hd").classList.remove("open");
  parts[0] = OLD[parts[0]] || parts[0] || "home"; D.parts = parts; D.site = null;
  if (APP.note) { D.note = { t: APP.note }; APP.note = ""; }
  if (!ACCT.data) {
    side(); page({ title: fresh ? "Welcome back" : "One moment", body: skel(3) });
    try { await loadAccount(); } catch (e) { if (n === D.nav && !(e instanceof Quiet)) body(oops(e.message)); return; }
    if (n !== D.nav) return;
  }
  if (parts[0] === "manage") {                        /* addresses from before this dashboard */
    const s = services().find(x => x.order_id === parts[1] && String(x.line) === String(parts[2]));
    location.replace(s && s.type === "hosting" ? to(s) : s && s.manage ? "#/account/" + s.manage + "/" + keyOf(s) : "#/account"); return;
  }
  if (parts[0] === "site") {
    const s = services().find(x => x.type === "hosting" && x.order_id === parts[1] && String(x.line) === String(parts[2]));
    if (!s) { side(); lost(); return; }
    if (!runs(s)) { side(); page({ title: s.domain, body: h`<section class="site"><div>${picture(s, null)}</div><div class="site-s">${facts(s, null)}</div></section>` }); return; }
    D.site = { s, key: keyOf(s) }; const p = PAGES[parts[3] || "overview"]; if (!p) { location.replace(to(s)); return; }
    side(); el("app").scrollTop = 0; await p(); if (n === D.nav && !fresh) el("hd_main").focus({ preventScroll: true }); return;
  }
  side(); el("app").scrollTop = 0; const p = TOP[parts[0]]; if (!p) { location.replace("#/account"); return; }
  await p(parts[1], parts[2]); if (n === D.nav && !fresh && !/^(INPUT|TEXTAREA)$/.test((document.activeElement || {}).tagName || "")) el("hd_main").focus({ preventScroll: true });
}

const app = el("app");
app.addEventListener("click", e => {
  const b = e.target.closest("[data-do]"); if (!e.target.closest(".popm") && !(b && b.getAttribute("aria-haspopup"))) shutPop();
  if (e.target.closest(".hd-side a") && el("hd")) el("hd").classList.remove("open");
  if (!b || !DO[b.dataset.do]) return; if (b.tagName === "A") e.preventDefault(); Promise.resolve(DO[b.dataset.do](b, e)).catch(x => { if (!(x instanceof Quiet)) toast(x.message); });
});
app.addEventListener("change", e => { const t = e.target; if (t.id === "fl_in" && t.files.length) { upload(t.files); t.value = ""; } if (t.dataset && t.dataset.on && ON[t.dataset.on]) ON[t.dataset.on](t); });
app.addEventListener("submit", e => { const f = e.target.dataset && e.target.dataset.form; if (f && FORMS[f]) { e.preventDefault(); FORMS[f](e.target); } });
let deep = 0; const dropAt = e => e.target.closest && e.target.closest("#fl"), hasFiles = e => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
app.addEventListener("dragenter", e => { const f = dropAt(e); if (f && hasFiles(e)) { deep++; f.classList.add("over"); } });
app.addEventListener("dragleave", e => { const f = dropAt(e); if (f && hasFiles(e) && --deep <= 0) { deep = 0; f.classList.remove("over"); } });
app.addEventListener("dragover", e => { if (hasFiles(e) && el("fl")) e.preventDefault(); });
app.addEventListener("drop", e => { if (!hasFiles(e) || !el("fl")) return; e.preventDefault(); deep = 0; el("fl").classList.remove("over"); if (dropAt(e) && e.dataTransfer.files.length) upload(e.dataTransfer.files); });
document.addEventListener("keydown", e => {
  if (!el("hd") || app.hidden) return; if (e.key === "Escape") { shutPop(); el("hd").classList.remove("open"); }
  const t = e.target, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable; if (document.querySelector("dialog[open]")) return;
  if ((e.key === "/" && !typing) || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k")) { e.preventDefault(); seek(); }
});

window.hostralDash = { go, seen: D };
})();
