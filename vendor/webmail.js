/* Hostral Mail: the parts of the mailbox the stock webmail does not have.
   - writing opens in a window over the mailbox: minimise, enlarge, close, undo send
   - an account button at the right of the top bar
   - a ribbon across the top: New mail, then reply, forward, delete and the rest
   - Focused / Other / All tabs above the inbox
   - a coloured initial beside each sender, and reply buttons under a message
   Loaded on every webmail page. If anything here fails, the stock layout
   carries on working. */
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
  var root = document.documentElement, inside = window.self !== window.top;
  /* what the browser tab says: "Inbox | Hostral Mail", with the number of unread in front as before */
  function tabName() {
    var t = document.title, m = /^(\(\d+\)\s+)?Hostral Mail :: (.*)$/.exec(t);
    if (m) document.title = (m[1] || '') + (/^Welcome/.test(m[2]) ? 'Sign in' : m[2]) + ' | Hostral Mail';
  }
  if (!inside && document.querySelector('title')) {
    tabName(); new MutationObserver(tabName).observe(document.querySelector('title'), { childList: true });
  }
  var writing = rc.env.task === 'mail' && rc.env.action === 'compose';
  if (writing) { write(); if (inside) return; }
  if (inside) {
    rc.addEventListener('init', function () { setTimeout(function () { try { reading(); } catch (e) { /* stock view stays */ } }, 0); });
    return;
  }
  var started = false;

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
    if (!writing) desk(layout);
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
    a.appendChild(el('a', { href: 'https://hostral.com.au/email' }, 'See email plans'));
    b.appendChild(document.createTextNode('Stuck? '));
    b.appendChild(el('a', { href: 'mailto:support@hostral.com.au' }, 'support@hostral.com.au'));
    foot.appendChild(a);
    foot.appendChild(b);
    form.parentNode.insertBefore(foot, form.nextSibling);
    root.classList.add('hm-login');
  }

  /* ---- writing a message ----
     The same page serves three places: the window over the mailbox, a page of
     its own on a phone, and a page of its own on a computer. The stock form,
     its fields and its commands do the work; this rearranges them the way
     people know: recipients, subject, message, then one row with Send,
     formatting, attach, picture, emoji, more and the bin. */
  function write() {
    var desk = null;
    try { desk = inside && window.parent.hmDesk ? window.parent.hmDesk : null; } catch (e) { desk = null; }
    root.classList.add('hm-w');
    if (desk) root.classList.add('hm-docked');
    if (keep('hm_fmt') === 'off' || (keep('hm_fmt') === null && window.innerWidth < 480)) root.classList.add('hm-nofmt');

    /* The editor: formatting along the bottom, and no "switch to plain text"
       button dressed up as a close button. */
    var TOOLS = 'fontselect fontsizeselect | bold italic underline forecolor backcolor | bullist numlist outdent indent | alignleft aligncenter alignright | blockquote table | undo redo removeformat';
    rc.addEventListener('editor-init', function (o) {
      var c = o.config, fixed = {
        toolbar: TOOLS, toolbar_location: 'bottom', toolbar_mode: 'sliding', toolbar_drawer: 'sliding',
        plugins: 'autolink charmap directionality link lists image nonbreaking paste table tabfocus',
        height: '100%', min_height: 120, resize: false, statusbar: false, placeholder: 'Write your message',
        content_style: (c.content_style || '') + ' body.mce-content-body{margin:14px 18px!important;padding:0!important;line-height:1.5;color:#1F2430} .mce-content-body[data-mce-placeholder]::before{color:#8A91A0!important;left:0!important;margin:0!important;padding:0!important} p{margin:0 0 .6em} pre,.pre{font-family:inherit!important;white-space:pre-wrap} blockquote{border-left:3px solid #D5DBE6!important;margin:0 0 0 2px;padding:0 0 0 12px;color:#5E6472}'
      };
      Object.keys(fixed).forEach(function (k) {
        Object.defineProperty(c, k, { configurable: true, enumerable: true, get: function () { return fixed[k]; }, set: function () { /* ours stays */ } });
      });
    });
    rc.addEventListener('editor-load', function (o) {
      var ed = o && o.ref && o.ref.editor;
      if (!ed) return;
      [].forEach.call(ed.getBody().querySelectorAll('[style*=monospace], pre'), function (q) { q.style.fontFamily = ''; q.style.whiteSpace = 'pre-wrap'; });
      setTimeout(function () { try { if (!ed.isDirty()) rc.cmp_hash = rc.compose_field_hash(); } catch (e) { /* the stock check carries on */ } }, 50);
      ed.on('keydown', keys);
      ed.on('dragenter dragover', function (e) {
        var t = e.dataTransfer && e.dataTransfer.types;
        if (t && [].indexOf.call(t, 'Files') >= 0) drop.classList.add('active');
      });
    });

    /* Files can be dropped anywhere on the message, not only on a box. */
    var drop = el('div', { id: 'hm-drop' });
    drop.appendChild(el('span', {}, 'Drop files here to attach them'));
    document.body.appendChild(drop);
    if (rc.gui_objects && rc.gui_objects.filedrop) rc.gui_objects.filedrop = 'hm-drop';

    var S = { sending: false, timer: null, closing: false, warned: {} }, note, saved, form;

    /* What the program says goes in the message window itself: "saved" beside
       the buttons, problems in a line above them. */
    var say = rc.display_message;
    rc.display_message = function (msg, type) {
      var t = el('div'); t.innerHTML = String(msg || ''); t = t.textContent.trim();
      if (!note) return say.apply(rc, arguments);
      if (type === 'loading') { if (!S.sending) stamp(/sav/i.test(t) ? 'Saving\u2026' : ''); return say.apply(rc, arguments); }
      if (type === 'confirmation' && /saved/i.test(t)) {
        stamp('Saved to Drafts');
        if (S.closing) { S.closing = false; done('Saved to Drafts.'); }
        return null;
      }
      if (type === 'error' || type === 'warning') {
        S.closing = false;
        if (S.sending) { S.sending = false; lock(false); if (desk) desk.back(window); }
        tell(t || 'That did not work. Try again.');
        return null;
      }
      if (type === 'confirmation' || type === 'notice') { stamp(t); return null; }
      return say.apply(rc, arguments);
    };
    var wasSent = rc.sent_successfully;
    rc.sent_successfully = function (type, msg, folders, notKept) {
      S.sending = false;
      rc.compose_skip_unsavedcheck = true;
      if (!desk) return wasSent.apply(rc, arguments);
      if (notKept) { rc.env.is_sent = true; lock(false); desk.back(window); tell('Your message was sent, but a copy could not be saved in Sent.'); return; }
      desk.sent(window, folders);
    };

    rc.addEventListener('init', function () { setTimeout(function () { try { build(); } catch (e) { root.classList.remove('hm-w'); if (window.console) console.log('Hostral Mail writing layout not applied:', e); if (desk) desk.ready(window); } }, 0); });

    function stamp(t) { if (saved) saved.textContent = t || ''; }
    function lock(on) { root.classList.toggle('hm-busy', !!on); var b = document.getElementById('hm-send'); if (b) { b.disabled = !!on; b.textContent = on ? 'Sending\u2026' : 'Send'; } }
    function tell(text, acts) {
      note.innerHTML = '';
      note.hidden = !text;
      if (!text) return;
      note.appendChild(el('span', {}, text));
      (acts || []).forEach(function (a) {
        var b = el('button', { type: 'button' }, a[0]);
        b.addEventListener('click', function () { tell(''); a[1](); });
        note.appendChild(b);
      });
      if (!acts) {
        var x = el('button', { type: 'button', 'class': 'hm-x', 'aria-label': 'Dismiss' }, '\u00d7');
        x.addEventListener('click', function () { tell(''); });
        note.appendChild(x);
      }
    }
    function field(n) { return document.getElementsByName(n)[0]; }
    function filled(n) { var f = field(n); return !!(f && f.value.trim()); }
    function editor() { return rc.editor && rc.editor.editor; }
    function words() {
      var ed = editor(), box, t;
      if (!ed) { t = field('_message'); return t ? t.value.replace(/^>.*$/gm, '').trim() : ''; }
      box = el('div'); box.innerHTML = ed.getContent();
      [].forEach.call(box.querySelectorAll('blockquote'), function (q) { q.remove(); });
      return box.textContent.trim();
    }
    function empty() { var ed = editor(); return ed ? !ed.getContent({ format: 'text' }).trim() && !/<(img|table|hr)/i.test(ed.getContent()) : !filled('_message'); }
    function changed() { try { return rc.cmp_hash !== rc.compose_field_hash(); } catch (e) { return true; } }
    function done(text) { if (desk) desk.close(window, text); else rc.command('list'); }

    /* ---- Send: check, then give five seconds to change your mind ---- */
    function send() {
      if (S.sending) return;
      var row = document.getElementById('compose_to'), pending = Object.keys(rc.env.attachments || {}).some(function (k) { var a = rc.env.attachments[k]; return a && typeof a === 'object' && !a.complete; });
      tell('');
      if (pending) { tell('A file is still being added. Send again when it has finished.'); return; }
      if (!filled('_to') && !filled('_cc') && !filled('_bcc')) {
        tell('Add at least one person to send this to.');
        if (row) { row.classList.add('hm-need'); var i = row.querySelector('input'); if (i) i.focus(); }
        return;
      }
      if (!filled('_subject') && !S.warned.subject) { S.warned.subject = true; tell('This message has no subject.', [['Send anyway', send], ['Add a subject', function () { field('_subject').focus(); }]]); return; }
      if (empty() && !S.warned.body) { S.warned.body = true; tell('This message is empty.', [['Send anyway', send], ['Keep writing', focus]]); return; }
      if (!S.warned.file && /\b(attached|attachment|attachments|enclosed)\b/i.test(words()) && !document.querySelector('#attachment-list li')) {
        S.warned.file = true; tell('You mention an attachment, but nothing is attached.', [['Send anyway', send], ['Attach a file', pick]]); return;
      }
      rc.env.nosubject_warned = true;
      var ask = window.confirm, ok = false;
      window.confirm = function () { return true; };          /* an empty message was asked about above */
      try { ok = rc.check_compose_input('send'); } finally { window.confirm = ask; }
      if (!ok) return;
      S.sending = true; lock(true);
      clearTimeout(rc.save_timer);
      function go() { S.timer = null; rc.command('send', { nocheck: true }); }
      if (!desk) { go(); return; }
      desk.sending(window, function () { clearTimeout(S.timer); S.timer = null; S.sending = false; lock(false); rc.auto_save_start(); focus(); });
      S.timer = setTimeout(function () { desk.leaving(window); go(); }, 5000);
    }
    function pick() { rc.upload_input('uploadform'); }
    function focus() {
      var ed = editor(), to = document.querySelector('#compose_to input');
      if (!filled('_to') && to) { to.focus(); return; }
      if (!filled('_subject')) { field('_subject').focus(); return; }
      if (ed) ed.focus(); else field('_message').focus();
    }
    function keys(e) {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); send(); }
      if (e.key === 'Escape' && desk && !document.querySelector('.ui-dialog, .tox-dialog')) desk.minimise(window);
    }

    function build() {
      form = document.querySelector('#compose-content > form');
      var box = document.getElementById('compose-content');
      if (!form || !box) throw new Error('no form');

      /* From is only worth a line when there is a choice to make. */
      var from = field('_from'), fromRow = document.getElementById('compose_from');
      if (fromRow && (!from || !from.options || from.options.length < 2)) fromRow.classList.add('hm-one');
      var subject = field('_subject');
      subject.setAttribute('placeholder', 'Subject');
      function title() { if (desk) desk.title(window, subject.value.trim()); }
      subject.addEventListener('input', title);

      /* Cc and Bcc as plain words on the To line. */
      var toRow = document.getElementById('compose_to'), group = toRow && (toRow.querySelector('.input-group') || toRow);
      if (group) {
        var more = el('span', { id: 'hm-ccs' });
        ['cc', 'bcc'].forEach(function (k) {
          var row = document.getElementById('compose_' + k);
          if (!row) return;
          var b = el('button', { type: 'button' }, k === 'cc' ? 'Cc' : 'Bcc');
          function sync() { b.hidden = !row.classList.contains('hidden'); }
          b.addEventListener('click', function () {
            row.classList.remove('hidden');
            var i = row.querySelector('.recipient-input input, textarea, input');
            if (i) i.focus();
            sync();
          });
          if (window.MutationObserver) new MutationObserver(sync).observe(row, { attributes: true, attributeFilter: ['class'] });
          sync();
          more.appendChild(b);
        });
        var tail = group.querySelector('.input-group-append');
        if (tail) group.insertBefore(more, tail); else group.appendChild(more);
        toRow.addEventListener('input', function () { toRow.classList.remove('hm-need'); });
      }

      /* Attachments as chips under the message. */
      var files = el('div', { id: 'hm-files' }), list = document.getElementById('attachment-list');
      if (list) files.appendChild(list);

      note = el('div', { id: 'hm-note', role: 'alert' }); note.hidden = true;

      /* The one row of buttons. */
      var bar = el('div', { id: 'hm-bar', role: 'toolbar', 'aria-label': 'Message' });
      var go = el('button', { type: 'button', id: 'hm-send', title: 'Send (Ctrl + Enter)' }, 'Send');
      go.addEventListener('click', send);
      bar.appendChild(go);
      function icon(k, label, fn) {
        var b = el('button', { type: 'button', 'class': 'hm-i hm-i-' + k, title: label, 'aria-label': label });
        b.addEventListener('click', function (e) { fn(b, e); });
        bar.appendChild(b);
        return b;
      }
      var fmt = icon('fmt', 'Formatting', function (b) {
        var off = root.classList.toggle('hm-nofmt');
        b.setAttribute('aria-pressed', String(!off));
        keep('hm_fmt', off ? 'off' : 'on');
      });
      fmt.setAttribute('aria-pressed', String(!root.classList.contains('hm-nofmt')));
      icon('file', 'Attach files', pick);
      icon('link', 'Add a link', function () { var ed = editor(); if (ed) { ed.focus(); ed.execCommand('mceLink'); } });
      var pic = el('input', { type: 'file', accept: 'image/*', id: 'hm-pic', 'aria-label': 'Choose a picture' });
      pic.addEventListener('change', function () {
        var f = pic.files[0], ed = editor(); pic.value = '';
        if (!f || !ed) return;
        if (f.size > 8e6) { tell('That picture is over 8 MB. Attach it as a file instead.', [['Attach a file', pick]]); return; }
        var r = new FileReader();
        r.onload = function () { ed.focus(); ed.insertContent('<img src="' + r.result + '" alt="' + rc.quote_html(f.name) + '" style="max-width:100%">'); };
        r.readAsDataURL(f);
      });
      icon('pic', 'Put a picture in the message', function () { pic.click(); });
      var menu = el('div', { id: 'hm-more' }); menu.hidden = true;
      var faces = el('div', { id: 'hm-emoji', role: 'listbox', 'aria-label': 'Emoji' }); faces.hidden = true;
      '\u{1F600} \u{1F603} \u{1F604} \u{1F601} \u{1F605} \u{1F602} \u{1F642} \u{1F609} \u{1F60A} \u{1F60D} \u{1F618} \u{1F60E} \u{1F914} \u{1F610} \u{1F60F} \u{1F644} \u{1F62C} \u{1F614} \u{1F634} \u{1F615} \u{1F622} \u{1F62D} \u{1F621} \u{1F631} \u{1F973} \u{1F929} \u{1F917} \u{1F64F} \u{1F44D} \u{1F44E} \u{1F44F} \u{1F44B} \u{1F91D} \u{1F4AA} \u{1F440} \u{1F64C} \u{2764}\u{FE0F} \u{1F499} \u{1F49A} \u{1F49B} \u{1F389} \u{1F381} \u{1F382} \u{2B50} \u{1F525} \u{2705} \u{274C} \u{26A0}\u{FE0F} \u{2753} \u{2757} \u{1F4A1} \u{1F4C5} \u{23F0} \u{1F4DE} \u{1F4E7} \u{1F4CE} \u{1F4C4} \u{1F4F7} \u{1F4BB} \u{1F6E0}\u{FE0F} \u{1F697} \u{2708}\u{FE0F} \u{1F3E0} \u{2600}\u{FE0F} \u{1F327}\u{FE0F} \u{1F333} \u{1F338} \u{2615} \u{1F355} \u{1F37A} \u{1F3C6} \u{1F680}'.split(' ').forEach(function (c) {
        var b = el('button', { type: 'button', role: 'option', 'aria-label': c }, c);
        b.addEventListener('click', function () { var ed = editor(); faces.hidden = true; if (ed) { ed.focus(); ed.insertContent(c); } });
        faces.appendChild(b);
      });
      var smile = icon('smile', 'Emoji', function (b, e) { e.stopPropagation(); faces.hidden = !faces.hidden; menu.hidden = true; });
      document.addEventListener('mousedown', function (e) { if (!faces.hidden && !faces.contains(e.target) && e.target !== smile) faces.hidden = true; });

      /* More: the choices most people never need, kept out of the way. */
      var opts = document.getElementById('compose-options'), sig = document.querySelector('#messagetoolbar a.signature, #toolbar-menu a.signature');
      function item(text, fn) { var b = el('button', { type: 'button', 'class': 'hm-mi' }, text); b.addEventListener('click', function (e) { shut(); fn(e); }); menu.appendChild(b); return b; }
      item('Save as draft', function () { rc.command('savedraft'); });
      if (rc.env.signatures || (sig && !sig.classList.contains('disabled'))) item('Insert my signature', function () { rc.command('insert-sig'); });
      var replies = document.getElementById('responseslist');
      if (replies && replies.querySelector('li a:not(.disabled)') && !replies.querySelector('.placeholder')) {
        var holder = el('div', { 'class': 'hm-replies' }); holder.appendChild(el('span', { 'class': 'hm-mh' }, 'Saved replies')); holder.appendChild(replies); menu.appendChild(holder);
        holder.addEventListener('click', shut);
      }
      var plain = item('Switch to plain text', function (e) {
        var html = !!editor();
        rc.command('toggle-editor', { id: 'composebody', html: !html }, '', e);
        root.classList.toggle('hm-plain-text', html);
        plain.textContent = html ? 'Switch back to formatting' : 'Switch to plain text';
      });
      if (!rc.env.html_editor_enabled && !editor() && field('_is_html') && field('_is_html').value !== '1') { root.classList.add('hm-plain-text'); plain.textContent = 'Switch to formatting'; }
      if (opts) { var h = opts.querySelector('h2'); if (h) h.remove();
        [['compose-mdn', 'Ask for a read receipt'], ['compose-dsn', 'Tell me when it is delivered'], ['compose-priority', 'Importance'], ['compose-store-target', 'Keep a copy in']].forEach(function (w) { var l = opts.querySelector('label[for=' + w[0] + ']'); if (l) l.textContent = w[1]; });
        var kf = opts.querySelector('label[for=compose-keep-formatting]'); if (kf) kf.parentNode.style.display = 'none'; menu.appendChild(el('span', { 'class': 'hm-mh' }, 'Options')); menu.appendChild(opts); }
      function shut() { menu.hidden = true; dots.setAttribute('aria-expanded', 'false'); }
      var dots = icon('dots', 'More options', function (b, e) { e.stopPropagation(); menu.hidden = !menu.hidden; b.setAttribute('aria-expanded', String(!menu.hidden)); });
      dots.setAttribute('aria-expanded', 'false');
      document.addEventListener('mousedown', function (e) { if (!menu.hidden && !menu.contains(e.target) && e.target !== dots) shut(); });
      saved = el('span', { id: 'hm-saved', role: 'status' });
      bar.appendChild(saved);
      icon('bin', 'Discard this message', function () {
        if (!changed() && !rc.env.draft_id) { leave(); return; }
        tell('Discard this message?', [['Discard', leave], ['Keep writing', focus]]);
      });
      function leave() {
        rc.compose_skip_unsavedcheck = true;
        clearTimeout(rc.save_timer);
        try { rc.remove_compose_data(rc.env.compose_id); } catch (e) { /* nothing kept locally */ }
        done(rc.env.draft_id ? 'Message closed. The copy already saved is in Drafts.' : 'Message discarded.');
      }

      box.appendChild(files); box.appendChild(note); box.appendChild(bar); box.appendChild(menu); box.appendChild(faces); box.appendChild(pic);
      document.addEventListener('keydown', keys);
      drop.addEventListener('dragleave', function () { drop.classList.remove('active', 'hover'); });
      drop.addEventListener('drop', function () { drop.classList.remove('active', 'hover'); });

      window.hmWrite = {
        focus: focus,
        close: function () {
          if (S.sending) return;
          if (!changed()) { rc.compose_skip_unsavedcheck = true; done(rc.env.draft_id ? 'Saved to Drafts.' : ''); return; }
          S.closing = true; stamp('Saving\u2026'); rc.command('savedraft');
        }
      };
      title();
      root.classList.add('hm-ready');
      if (desk) desk.ready(window);
    }
  }

  /* ---- the windows messages are written in, on the main page ----
     A new message, a reply or a forward opens at the bottom right over the
     mailbox, up to three at once. On a phone, writing keeps a page of its own. */
  function desk(layout) {
    var tray = el('div', { id: 'hm-tray' }), all = [], spare = null, toastTimer = null;
    layout.parentNode.appendChild(tray);
    var tip = el('div', { id: 'hm-toast', role: 'status' }); tip.hidden = true;
    document.body.appendChild(tip);
    var shade = el('div', { id: 'hm-shade' }); shade.hidden = true;
    document.body.appendChild(shade);

    function toast(text, label, fn, stay) {
      clearTimeout(toastTimer);
      tip.innerHTML = ''; tip.hidden = !text;
      if (!text) return;
      tip.appendChild(el('span', {}, text));
      if (label) { var b = el('button', { type: 'button' }, label); b.addEventListener('click', function () { toast(''); fn(); }); tip.appendChild(b); }
      if (!stay) toastTimer = setTimeout(function () { tip.hidden = true; }, 5000);
    }
    function small() { var c = root.classList; return c.contains('layout-small') || c.contains('layout-phone') || window.innerWidth < 769; }
    function of(win) { return all.filter(function (d) { return d.frame.contentWindow === win; })[0]; }
    function size(d, how) {
      d.box.classList.toggle('hm-min', how === 'min');
      d.box.classList.toggle('hm-max', how === 'max');
      d.max.setAttribute('aria-label', how === 'max' ? 'Make smaller' : 'Make larger'); d.max.title = d.max.getAttribute('aria-label');
      d.min.setAttribute('aria-label', how === 'min' ? 'Open' : 'Minimise'); d.min.title = d.min.getAttribute('aria-label');
      shade.hidden = !all.some(function (x) { return x.box.classList.contains('hm-max') && !x.box.classList.contains('hm-away'); });
      if (how !== 'min') focusIn(d);
    }
    function focusIn(d) { try { d.frame.contentWindow.focus(); d.frame.contentWindow.hmWrite.focus(); } catch (e) { /* still opening */ } }
    function drop(d) {
      all = all.filter(function (x) { return x !== d; });
      if (spare === d) spare = null;
      d.box.remove();
      shade.hidden = !all.some(function (x) { return x.box.classList.contains('hm-max'); });
    }
    function make(url, waiting) {
      var d = { ready: false, url: url, at: Date.now() };
      d.box = el('section', { 'class': 'hm-dock' + (waiting ? ' hm-idle' : ''), role: 'dialog', 'aria-label': 'New message' });
      var bar = el('header', { 'class': 'hm-dbar' });
      d.name = el('b', {}, /_reply_uid/.test(url) ? 'Reply' : /_forward_uid/.test(url) ? 'Forward' : /_draft_uid/.test(url) ? 'Draft' : 'New message');
      d.kind = d.name.textContent;
      function btn(k, label, fn) { var b = el('button', { type: 'button', 'class': 'hm-db hm-db-' + k, 'aria-label': label, title: label }); b.addEventListener('click', function (e) { e.stopPropagation(); fn(); }); bar.appendChild(b); return b; }
      bar.appendChild(d.name);
      d.min = btn('min', 'Minimise', function () { size(d, d.box.classList.contains('hm-min') ? '' : 'min'); });
      d.max = btn('max', 'Make larger', function () { size(d, d.box.classList.contains('hm-max') ? '' : 'max'); });
      btn('x', 'Close and keep as a draft', function () { try { d.frame.contentWindow.hmWrite.close(); } catch (e) { drop(d); } });
      bar.addEventListener('click', function () { if (d.box.classList.contains('hm-min')) size(d, ''); });
      d.frame = el('iframe', { title: 'Message', src: url });
      d.wait = el('div', { 'class': 'hm-wait' }); d.wait.appendChild(el('i')); d.wait.appendChild(el('span', {}, 'Opening\u2026'));
      d.box.appendChild(bar); d.box.appendChild(d.frame); d.box.appendChild(d.wait);
      d.frame.addEventListener('load', function () {
        var w; try { w = d.frame.contentWindow; if (w.rcmail && w.rcmail.env.task === 'login') { window.location.reload(); return; } } catch (e) { return; }
        /* If the page did not turn into a message, use the ordinary page instead. */
        setTimeout(function () { if (!d.ready && all.indexOf(d) >= 0) { if (d === spare) drop(d); else { var u = d.url; drop(d); window.location.href = u; } } }, 6000);
      });
      all.push(d); tray.appendChild(d.box);
      return d;
    }
    var goThere = rc.open_compose_step;
    rc.open_compose_step = function (p) {
      if (small()) return goThere.apply(rc, arguments);
      p = p || {};
      var busy = all.filter(function (d) { return d !== spare; });
      if (busy.length >= 3) { toast('Finish or close one of your open messages first.'); return; }
      busy.forEach(function (d) { if (!d.box.classList.contains('hm-away') && (busy.length > 1 || window.innerWidth < 1360)) size(d, 'min'); });
      var fresh = Object.keys(p).every(function (k) { return k === '_mbox' || k === '_search' || p[k] === undefined || p[k] === ''; });
      if (fresh && spare && Date.now() - spare.at < 15 * 60000) {
        var d = spare; spare = null;
        d.box.classList.remove('hm-idle');
        size(d, '');
        return;
      }
      if (spare && Date.now() - spare.at >= 15 * 60000) drop(spare);
      make(rc.url('mail/compose', p));
    };
    /* One empty message is made ready in the background, so New mail opens at once. */
    function ahead() {
      if (spare || small() || document.hidden) return;
      spare = make(rc.url('mail/compose', { _mbox: rc.env.mailbox || 'INBOX' }), true);
    }
    if (rc.env.task === 'mail' && !rc.env.action) {
      var once = false;
      rc.addEventListener('listupdate', function () { if (once) return; once = true; setTimeout(ahead, 1500); });
    }

    window.hmDesk = {
      ready: function (w) { var d = of(w); if (!d) return; d.ready = true; d.box.classList.add('hm-open'); if (d !== spare) focusIn(d); },
      title: function (w, t) { var d = of(w); if (d) { d.name.textContent = t || d.kind; d.box.setAttribute('aria-label', t || d.kind); } },
      minimise: function (w) { var d = of(w); if (d) { size(d, 'min'); window.focus(); } },
      sending: function (w, undo) { var d = of(w); if (!d) return; d.box.classList.add('hm-away'); shade.hidden = true; toast('Sending\u2026', 'Undo', function () { d.box.classList.remove('hm-away'); undo(); }, true); },
      leaving: function () { toast('Sending\u2026', '', null, true); },
      back: function (w) { var d = of(w); if (d) d.box.classList.remove('hm-away', 'hm-min'); toast(''); },
      sent: function (w, folders) {
        var d = of(w); if (d) drop(d);
        toast('Message sent.');
        if (folders && folders.indexOf(rc.env.mailbox) >= 0) rc.command('checkmail');
        setTimeout(ahead, 1500);
      },
      close: function (w, text) { var d = of(w); if (d) drop(d); if (text) toast(text); if (rc.env.mailbox === rc.env.drafts_mailbox) rc.command('checkmail'); setTimeout(ahead, 1500); }
    };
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

    /* ---- nothing open yet: say so plainly instead of showing a grey box ---- */
    var pane = document.getElementById('messagecontframe');
    if (pane) {
      var none = el('div', { id: 'hm-empty', 'aria-hidden': 'true' });
      none.appendChild(el('i')); none.appendChild(el('b', {}, 'Choose a message to read')); none.appendChild(el('span', {}, 'Or press New mail to write one.'));
      pane.parentNode.appendChild(none);
      var look = function () { var u = ''; try { u = pane.contentWindow.location.href; } catch (e) { u = ''; } none.hidden = !/watermark|about:blank/.test(u); };
      pane.addEventListener('load', look); look();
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
