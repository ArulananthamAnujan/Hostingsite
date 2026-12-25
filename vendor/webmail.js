/* Hostral Mail: the parts of the mailbox the stock webmail does not have.
   - an account button at the right of the top bar
   - a ribbon across the top: New mail, then reply, forward, delete and the rest
   - Focused / Other / All tabs above the inbox
   - a coloured initial beside each sender
   Loaded on every webmail page; does nothing on the sign-in page or inside the
   message frame. If anything here fails, the stock layout carries on working. */
(function () {
  'use strict';
  var rc = window.rcmail;
  if (!rc || !rc.addEventListener) return;
  var INK = ['#2F6BFF', '#0E8A6A', '#B4541A', '#8A3FD1', '#C2255C', '#1B7A99', '#5B6B12', '#7A4B2A'];
  function initials(name) {
    var parts = String(name || '').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).filter(Boolean);
    return ((parts[0] || '?').charAt(0) + (parts.length > 1 ? parts[parts.length - 1].charAt(0) : '')).toUpperCase();
  }
  function ink(name) {
    var n = 0, i;
    for (i = 0; i < name.length; i++) n = (n * 31 + name.charCodeAt(i)) >>> 0;
    return INK[n % INK.length];
  }
  if (window.self !== window.top) {
    rc.addEventListener('init', function () { setTimeout(function () { try { reading(); } catch (e) { /* stock view stays */ } }, 0); });
    return;
  }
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

  /* ---- Focused / Other / All ----
     "Other" is mail sent through a mailing list: newsletters, offers,
     automatic notices. Those carry an unsubscribe header; mail a person
     wrote to you does not. The mail server does the sorting, so it is the
     same on every device and nothing is moved or deleted.

     This part runs before the mailbox first loads, so the inbox is asked for
     once, already sorted, instead of loaded whole and then loaded again. */
  var LIST = 'HEADER List-Unsubscribe ""';
  var TABS = [['focused', 'Focused', 'NOT ' + LIST], ['other', 'Other', LIST], ['all', 'All', 'ALL']];
  var tab = { cur: keep('hm_tab') || 'focused', applied: null, quiet: false };
  if (!TABS.some(function (t) { return t[0] === tab.cur; })) tab.cur = 'focused';
  function wantFor(folder) {
    if (folder !== 'INBOX') return 'ALL';
    return TABS.filter(function (t) { return t[0] === tab.cur; })[0][2];
  }
  if (typeof rc.list_mailbox === 'function' && typeof rc.filter_mailbox === 'function') {
    var plainList = rc.list_mailbox, say = rc.display_message;
    rc.list_mailbox = function (mbox, page, sort, url, updateOnly) {
      var folder = mbox || rc.env.mailbox || 'INBOX', fresh = folder !== rc.env.mailbox || !rc.env.search_request;
      var here = rc.env.task === 'mail' && !rc.env.action && rc.gui_objects && rc.gui_objects.messagelist;
      if (here && fresh && !updateOnly && !sort && (!page || +page === 1)) {
        var w = wantFor(folder);
        tab.applied = w;
        if (w !== 'ALL') {
          if (folder !== rc.env.mailbox) { rc.env.search_scope = 'base'; rc.select_all_mode = false; }
          rc.select_folder(folder, '', true);
          rc.unmark_folder(folder, 'recent', '', true);
          rc.env.mailbox = folder;
          tab.quiet = true;
          return rc.filter_mailbox(w);
        }
      }
      return plainList.apply(rc, arguments);
    };
    /* Switching tabs is not a search, so skip the "N messages found" pop-up. */
    rc.display_message = function (msg, type) {
      if (type === 'confirmation') {
        var box = rc.gui_objects && rc.gui_objects.qsearchbox, found = '';
        try { found = rc.get_label('searchsuccessful') || ''; } catch (e) { /* label not loaded */ }
        var shape = found && new RegExp('^' + found.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\$nr/g, '\\d+') + '$');
        if (tab.quiet || (((shape && shape.test(String(msg))) || /^\d+ messages? found\.?$/i.test(String(msg))) && !(box && box.value))) return null;
      }
      return say.apply(rc, arguments);
    };

  }

  /* ---- the open message: sender's initials, and reply buttons under the text ---- */
  function reading() {
    if (rc.env.task !== 'mail' || (rc.env.action !== 'preview' && rc.env.action !== 'show')) return;
    var head = document.getElementById('message-header');
    if (!head || document.getElementById('hm-quick')) return;
    var pic = head.querySelector('img.contactphoto'), who = head.querySelector('.header-summary .rcmContactAddress, .rcmContactAddress');
    var name = who ? who.textContent.trim() : '';
    if (pic && name && /contactpic/.test(pic.getAttribute('src') || '')) {
      var av = document.createElement('span');
      av.className = 'hm-av hm-av-lg';
      av.setAttribute('aria-hidden', 'true');
      av.textContent = initials(name);
      av.style.background = ink(name);
      pic.parentNode.replaceChild(av, pic);
    }
    var top = window.parent && window.parent !== window ? window.parent.rcmail : rc;
    var body = document.getElementById('messagebody') || document.querySelector('#layout-content .content, #layout-content');
    if (!top || !body) return;
    var bar = document.createElement('div');
    bar.id = 'hm-quick';
    [['reply', 'Reply'], ['reply-all', 'Reply all'], ['forward', 'Forward']].forEach(function (c) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'hm-q hm-q-' + c[0];
      b.textContent = c[1];
      b.addEventListener('click', function (ev) { top.command(c[0], '', this, ev); });
      bar.appendChild(b);
    });
    body.parentNode.insertBefore(bar, body.nextSibling);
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
    if (task === 'mail' && rc.env.action === 'compose') compose();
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

  /* ---- writing a message: Send sits at the top left, where people look for it ---- */
  function compose() {
    var head = document.querySelector('#layout-content > .header');
    if (!head || document.getElementById('hm-send')) return;
    var send = el('a', { id: 'hm-send', href: '#', role: 'button' }, 'Send');
    send.addEventListener('click', function (ev) { ev.preventDefault(); rc.command('send', '', this, ev); });
    var drop = el('a', { id: 'hm-discard', href: '#', role: 'button', title: 'Close this message without sending' }, 'Discard');
    drop.addEventListener('click', function (ev) { ev.preventDefault(); rc.command('switch-task', 'mail', this, ev); });
    head.insertBefore(drop, head.firstChild);
    head.insertBefore(send, head.firstChild);
    root.classList.add('hm-compose');

    /* Cc and Bcc as plain words on the To line, the way other mail programs show them. */
    var to = document.getElementById('compose_to') || (document.getElementById('_to') || {}).parentNode;
    var group = to && (to.querySelector('.input-group') || to);
    if (group) {
      var more = el('span', { id: 'hm-ccs' });
      ['cc', 'bcc'].forEach(function (k) {
        var row = document.getElementById('compose_' + k);
        if (!row) return;
        var b = el('button', { type: 'button' }, k === 'cc' ? 'Cc' : 'Bcc');
        function sync() { b.hidden = !row.classList.contains('hidden'); }
        b.addEventListener('click', function () {
          row.classList.remove('hidden');
          var box = row.querySelector('.recipient-input input, textarea, input');
          if (box) box.focus();
          sync();
        });
        if (window.MutationObserver) new MutationObserver(sync).observe(row, { attributes: true, attributeFilter: ['class'] });
        sync();
        more.appendChild(b);
      });
      var tail = group.querySelector('.input-group-append');
      if (tail) group.insertBefore(more, tail); else group.appendChild(more);
    }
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

    /* Wide windows get the ribbon and the search in the bar. Phones and narrow
       windows keep the stock buttons, which are built for touch, and get the
       tabs as a row of their own under the search box. */
    var listBox = document.getElementById('layout-list');
    function place() {
      var c = root.classList, wide = !(c.contains('layout-small') || c.contains('layout-phone'));
      if (wide !== c.contains('hm')) c.toggle('hm', wide);
      if (wide === c.contains('hm-s')) c.toggle('hm-s', !wide);
      if (wide && tools.parentNode !== slot) slot.appendChild(tools);
      if (!wide && tools.parentNode === slot) home.insertBefore(tools, mark);
      if (typeof bar !== 'undefined' && bar) {
        var find = listBox && listBox.querySelector('.searchbar');
        if (wide && bar.parentNode !== head) head.insertBefore(bar, head.firstChild);
        if (!wide && find && bar.parentNode !== listBox) listBox.insertBefore(bar, find.nextSibling);
      }
    }
    place();

    /* ---- Focused / Other / All: the buttons (the logic is at the top) ---- */
    var bar = el('div', { id: 'hm-tabs', role: 'tablist', 'aria-label': 'Inbox view' });
    function paint() {
      head.classList.toggle('hm-plain', rc.env.mailbox !== 'INBOX');
      Array.prototype.forEach.call(bar.children, function (b) {
        b.setAttribute('aria-selected', String(b.getAttribute('data-tab') === tab.cur));
      });
    }
    function apply() {
      paint();
      var w = wantFor(rc.env.mailbox);
      if (tab.applied === w) return;
      tab.applied = w;
      tab.quiet = true;
      rc.filter_mailbox(w);
    }
    TABS.forEach(function (t) {
      var b = el('button', { type: 'button', role: 'tab', 'data-tab': t[0] }, t[1]);
      b.addEventListener('click', function () {
        tab.cur = t[0];
        keep('hm_tab', tab.cur);
        apply();
      });
      bar.appendChild(b);
    });
    place();
    paint();
    rc.addEventListener('listupdate', function () { setTimeout(function () { tab.quiet = false; paint(); }, 0); });
    /* When the window is resized across the phone/desktop line, move the
       buttons and drop or restore the tab's filter to match. */
    if (window.MutationObserver) {
      new MutationObserver(function () {
        place();
      }).observe(root, { attributes: true, attributeFilter: ['class'] });
    }

    /* ---- a coloured initial beside each sender ---- */
    rc.addEventListener('insertrow', function (p) {
      var tr = p && p.row && (p.row.obj || document.getElementById(p.row.id));
      if (!tr && p && p.uid && rc.message_list && rc.message_list.rows[p.uid]) tr = rc.message_list.rows[p.uid].obj;
      var cell = tr && tr.querySelector('td.subject');
      if (!cell || cell.querySelector('.hm-av')) return;
      var from = cell.querySelector('.fromto'), name = from ? from.textContent.trim() : '';
      var av = el('span', { 'class': 'hm-av', 'aria-hidden': 'true' }, initials(name));
      av.style.background = ink(name);
      cell.insertBefore(av, cell.firstChild);
    });
  }
})();
