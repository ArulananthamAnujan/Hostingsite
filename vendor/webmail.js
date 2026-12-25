/* Hostral Mail: the parts of the mailbox the stock webmail does not have.
   - an account button at the right of the top bar
   - a ribbon across the top: New mail, then reply, forward, delete and the rest
   - Focused / Other / All tabs above the inbox
   - a coloured initial beside each sender
   Loaded on every webmail page; does nothing on the sign-in page or inside the
   message frame. If anything here fails, the stock layout carries on working. */
(function () {
  'use strict';
  if (window.self !== window.top) return;
  var rc = window.rcmail;
  if (!rc || !rc.addEventListener) return;
  var root = document.documentElement, started = false;

  function el(tag, attrs, text) {
    var e = document.createElement(tag), k;
    for (k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text) e.textContent = text;
    return e;
  }
  function keep(k, v) {
    try {
      if (v === undefined) return window.localStorage.getItem(k);
      window.localStorage.setItem(k, v);
    } catch (e) { /* private browsing: nothing is remembered */ }
    return null;
  }

  function go() {
    if (started) return;
    started = true;
    try { start(); } catch (e) {
      root.classList.remove('hm');
      if (window.console) console.log('Hostral Mail layout not applied:', e);
    }
  }
  rc.addEventListener('init', function () { setTimeout(go, 0); });
  window.addEventListener('load', function () { setTimeout(go, 50); });

  function start() {
    var task = rc.env.task, layout = document.getElementById('layout');
    if (task === 'login' || task === 'logout') { signin(); return; }
    if (!layout || !task || rc.env.framed) return;
    account(layout);
    if (task === 'mail' && !rc.env.action) mailbox(layout);
  }

  /* ---- sign-in page: show password, forgot password, where to get a mailbox ---- */
  function signin() {
    var form = document.getElementById('login-form'), pw = document.getElementById('rcmloginpwd');
    if (!form || !pw || document.getElementById('hm-forgot')) return;
    var user = document.getElementById('rcmloginuser');
    if (user) {
      user.setAttribute('type', 'email');
      user.setAttribute('autocomplete', 'username');
      user.setAttribute('placeholder', 'Email address');
      user.setAttribute('inputmode', 'email');
    }
    pw.setAttribute('autocomplete', 'current-password');
    pw.setAttribute('placeholder', 'Password');
    var eye = el('button', { type: 'button', id: 'hm-eye', 'aria-pressed': 'false' }, 'Show');
    eye.addEventListener('click', function () {
      var on = pw.type === 'password';
      pw.type = on ? 'text' : 'password';
      eye.textContent = on ? 'Hide' : 'Show';
      eye.setAttribute('aria-pressed', String(on));
      pw.focus();
    });
    pw.parentNode.classList.add('hm-pwrow');
    pw.parentNode.appendChild(eye);
    var buttons = form.querySelector('.formbuttons');
    var forgot = el('a', { id: 'hm-forgot', href: '/forgot' }, 'Forgot password?');
    if (buttons) buttons.insertBefore(forgot, buttons.firstChild); else form.appendChild(forgot);
    var foot = el('p', { id: 'hm-foot' });
    var a = el('span'), b = el('span');
    a.appendChild(document.createTextNode('No mailbox yet? '));
    a.appendChild(el('a', { href: 'https://hostral.com.au/#/email' }, 'See email plans'));
    b.appendChild(document.createTextNode('Stuck? '));
    b.appendChild(el('a', { href: 'mailto:support@hostral.com.au' }, 'support@hostral.com.au'));
    foot.appendChild(a);
    foot.appendChild(b);
    form.parentNode.insertBefore(foot, form.nextSibling);
    root.classList.add('hm-login');
  }

  /* ---- who is signed in, with Settings and Sign out ---- */
  function account(layout) {
    var shown = document.querySelector('.header-title.username');
    var who = (shown && shown.textContent.trim()) || '';
    try {
      if (who) window.sessionStorage.setItem('hm_who', who);
      else who = window.sessionStorage.getItem('hm_who') || '';
    } catch (e) { /* no storage */ }

    var box = el('div', { id: 'hm-acct' });
    var btn = el('button', { type: 'button', id: 'hm-ava', 'aria-haspopup': 'true', 'aria-expanded': 'false',
      title: who ? 'Signed in as ' + who : 'Account' }, (who.charAt(0) || '?').toUpperCase());
    var menu = el('div', { id: 'hm-menu', role: 'menu' });
    menu.hidden = true;
    if (who) menu.appendChild(el('div', { 'class': 'hm-who' }, who));
    [['settings', 'Settings'], ['logout', 'Sign out']].forEach(function (it) {
      var a = el('a', { href: '#', role: 'menuitem' }, it[1]);
      a.addEventListener('click', function (ev) {
        ev.preventDefault();
        rc.command('switch-task', it[0], this, ev);
      });
      menu.appendChild(a);
    });
    function shut() { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
    btn.addEventListener('click', function (ev) {
      ev.stopPropagation();
      menu.hidden = !menu.hidden;
      btn.setAttribute('aria-expanded', String(!menu.hidden));
    });
    document.addEventListener('click', shut);
    document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') shut(); });
    if (who) box.appendChild(el('span', { 'class': 'hm-mail' }, who));
    box.appendChild(btn);
    box.appendChild(menu);
    layout.appendChild(box);
  }

  function mailbox(layout) {
    var tools = document.getElementById('toolbar-menu');
    var head = document.getElementById('messagelist-header');
    if (!tools || !head) return;

    /* ---- ribbon: the stock buttons, moved to one strip under the bar ---- */
    var home = tools.parentNode, mark = document.createComment('toolbar');
    home.insertBefore(mark, tools);
    var ribbon = el('div', { id: 'hm-ribbon', role: 'toolbar', 'aria-label': 'Mail actions' });
    var fresh = el('a', { id: 'hm-new', href: '#', role: 'button' }, 'New mail');
    fresh.addEventListener('click', function (ev) { ev.preventDefault(); rc.command('compose', '', this, ev); });
    var slot = el('div', { id: 'hm-tools' });
    ribbon.appendChild(fresh);
    ribbon.appendChild(slot);
    layout.appendChild(ribbon);

    /* Phones and narrow windows keep the stock layout, which is built for them. */
    function place() {
      var c = root.classList, wide = !(c.contains('layout-small') || c.contains('layout-phone'));
      if (wide !== c.contains('hm')) c.toggle('hm', wide);
      if (wide && tools.parentNode !== slot) slot.appendChild(tools);
      if (!wide && tools.parentNode === slot) home.insertBefore(tools, mark);
    }
    place();

    /* ---- Focused / Other / All ----
       "Other" is mail sent through a mailing list: newsletters, offers,
       automatic notices. Those carry an unsubscribe header; mail a person
       wrote to you does not. The mail server does the sorting, so it is the
       same on every device and nothing is moved or deleted. */
    var LIST = 'HEADER List-Unsubscribe ""';
    var TABS = [['focused', 'Focused', 'NOT ' + LIST], ['other', 'Other', LIST], ['all', 'All', 'ALL']];
    var cur = keep('hm_tab') || 'focused', applied = null;
    if (!TABS.some(function (t) { return t[0] === cur; })) cur = 'focused';
    var bar = el('div', { id: 'hm-tabs', role: 'tablist', 'aria-label': 'Inbox view' });
    function want() {
      if (rc.env.mailbox !== 'INBOX' || !root.classList.contains('hm')) return 'ALL';
      return TABS.filter(function (t) { return t[0] === cur; })[0][2];
    }
    function paint() {
      var inbox = rc.env.mailbox === 'INBOX';
      head.classList.toggle('hm-plain', !inbox);
      Array.prototype.forEach.call(bar.children, function (b) {
        b.setAttribute('aria-selected', String(b.getAttribute('data-tab') === cur));
      });
    }
    function apply() {
      paint();
      var w = want();
      if (applied === w || rc.env.search_request && applied === null && w === 'ALL') { applied = w; return; }
      applied = w;
      quiet = true;
      rc.filter_mailbox(w);
    }
    /* Switching tabs is not a search, so skip the "N messages found" pop-up. */
    var quiet = false, say = rc.display_message;
    rc.display_message = function (msg, type) {
      if (quiet && type === 'confirmation') return null;
      return say.apply(rc, arguments);
    };
    TABS.forEach(function (t) {
      var b = el('button', { type: 'button', role: 'tab', 'data-tab': t[0] }, t[1]);
      b.addEventListener('click', function () {
        cur = t[0];
        keep('hm_tab', cur);
        apply();
      });
      bar.appendChild(b);
    });
    head.insertBefore(bar, head.firstChild);
    paint();
    rc.addEventListener('listupdate', function () { setTimeout(function () { quiet = false; apply(); }, 0); });
    /* When the window is resized across the phone/desktop line, move the
       buttons and drop or restore the tab's filter to match. */
    if (window.MutationObserver) {
      new MutationObserver(function () {
        var was = root.classList.contains('hm');
        place();
        if (was !== root.classList.contains('hm') && applied !== null) apply();
      }).observe(root, { attributes: true, attributeFilter: ['class'] });
    }

    /* ---- a coloured initial beside each sender ---- */
    var INK = ['#2F6BFF', '#0E8A6A', '#B4541A', '#8A3FD1', '#C2255C', '#1B7A99', '#5B6B12', '#7A4B2A'];
    rc.addEventListener('insertrow', function (p) {
      var tr = p && p.row && (p.row.obj || document.getElementById(p.row.id));
      if (!tr && p && p.uid && rc.message_list && rc.message_list.rows[p.uid]) tr = rc.message_list.rows[p.uid].obj;
      var cell = tr && tr.querySelector('td.subject');
      if (!cell || cell.querySelector('.hm-av')) return;
      var from = cell.querySelector('.fromto'), name = from ? from.textContent.trim() : '';
      var parts = name.replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).filter(Boolean);
      var ini = ((parts[0] || '?').charAt(0) + (parts.length > 1 ? parts[parts.length - 1].charAt(0) : '')).toUpperCase();
      var n = 0, i;
      for (i = 0; i < name.length; i++) n = (n * 31 + name.charCodeAt(i)) >>> 0;
      var av = el('span', { 'class': 'hm-av', 'aria-hidden': 'true' }, ini);
      av.style.background = INK[n % INK.length];
      cell.insertBefore(av, cell.firstChild);
    });
  }
})();
