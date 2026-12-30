// Padel app: collect match histories from profiel.knltb.nl in one go.
// One player: run it on a match history page (Wedstrijdgeschiedenis, Padel tab), yours or another player's.
// It clicks through every season and every page the way you would, at a calm pace.
// More players: the button "More players" opens your padel app, where you choose "update my players" or a
// group; the app tells this script who to read and what it already has. The script then opens each player's
// match history inside this page, one after the other, and reads only what can be new: the newest season
// from the top down to the last match the app has, and seasons the app does not have. Group players without
// a known link are found on the pages read, if need be by looking at their partners and opponents too.
// "Stop" ends it early and keeps every season read so far.
// At the end it offers two buttons: send the matches to your own padel app (its Import page opens with
// them), or download them as one .html file to upload there.
// It only reads what the pages show and does not use your login itself. Nothing leaves the page until you
// tap one of the buttons, and "send" only goes to your own app (APP); receive_history.js is the other half.
// The bookmark is a short loader that runs this file (browser.loader: Chrome on Android does not run a long
// bookmark) and passes the app's address in padelAppOptions.app; a copied script has it filled in here.
(async () => {
  const APP = '' || (window.padelAppOptions || {}).app || '';
  const opts = window.padelAppOptions || {};
  const SITE = 'https://profiel.knltb.nl';
  const OLDER_DAYS = 14;      // an update reads on until a page has a match this much older than the last one
  const pause = () => new Promise(r => setTimeout(r, opts.fast ? 300 : 1500 + Math.random() * 1500));
  const wait = ms => new Promise(r => setTimeout(r, ms));

  const previous = document.getElementById('padel-app-box');
  if (previous && previous.dataset.busy) return;       // still running: a second tap changes nothing
  if (previous) previous.remove();
  const box = document.createElement('div');
  box.id = 'padel-app-box';
  box.dataset.busy = 'yes';
  box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:99999;max-width:340px;padding:12px 14px;'
    + 'border-radius:10px;background:#1e1b4b;color:#fff;font:14px/1.4 system-ui,sans-serif;'
    + 'box-shadow:0 6px 24px rgba(0,0,0,.3)';
  const line = document.createElement('div');
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin-top:10px';
  box.append(line, row);
  document.body.appendChild(box);
  const say = text => { line.textContent = 'Padel app · ' + text; };
  const LOOK = { main: 'background:#c8f04a;color:#1e1b4b', plain: 'background:rgba(255,255,255,.16);color:#fff' };
  // the buttons under the text, each {label, look, tap} or {label, look, href}
  function buttons(list) {
    row.replaceChildren(...list.map(b => {
      const el = document.createElement(b.href ? 'a' : 'button');
      if (b.href) { el.href = b.href; } else { el.type = 'button'; el.onclick = b.tap; }
      el.textContent = b.label;
      el.style.cssText = 'padding:10px 12px;border:0;border-radius:8px;font:600 14px/1.2 system-ui,sans-serif;'
        + 'cursor:pointer;text-decoration:none;' + LOOK[b.look || 'plain'];
      return el;
    }));
  }
  const close = { label: 'Close', tap: () => box.remove() };
  const done = text => { delete box.dataset.busy; say(text); buttons([close]); setTimeout(() => box.remove(), 15000); };

  // "Stop": the run ends at the next page; the season it was reading is left out (a season is in the
  // file whole or not at all, so the app knows what it has)
  class Halt extends Error {}
  const stop = { asked: false };
  const check = () => { if (stop.asked) throw new Halt('stopped'); };

  const seasonKey = label => label.replace(/^\s*Seizoen\s+/i, '').replace(/(\d{4})\s*-\s*(\d{4})/, '$1 - $2').trim();
  const nameKey = name => (name || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const attr = text => String(text).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  const dateOf = card => {
    const labels = [...card.querySelectorAll('span[data-slot="label"]')].map(s => s.textContent).join(' ');
    const m = (labels + ' ' + card.textContent).match(/(\d{2})-(\d{2})-(\d{4})/);
    return m ? m[3] + '-' + m[2] + '-' + m[1] : '';
  };

  // The match history page in `doc`: this page, or a player's page opened inside it.
  const on = doc => {
    const cards = () => [...doc.querySelectorAll('main h3')]
      .map(h => h.closest('div.rounded-xl'))
      .filter(c => c && c.querySelectorAll('ol').length >= 2);
    const signature = () => cards().map(c => c.textContent.replace(/\s+/g, ' ').trim()).join('|');
    const button = label => doc.querySelector(`main button[aria-label="${label}"]`);
    const pastFirstPage = () => Boolean(button('First Page') && !button('First Page').disabled);
    // (on a phone the season buttons are there but hidden: the page shows a menu instead)
    const seasonButtons = () => [...doc.querySelectorAll('main li button')]
      .filter(b => /^\s*Seizoen\s+\d{4}/.test(b.textContent));
    const activeSeason = () => {
      const li = [...doc.querySelectorAll('main li')].find(l => l.classList.contains('bg-white')
        && /Seizoen\s+\d{4}/.test(l.textContent));
      const span = [...doc.querySelectorAll('main span.bg-white')].find(s => /Seizoen\s+\d{4}/.test(s.textContent));
      return ((li || span || {}).textContent || '').trim();
    };
    // the header's number of matches in the season on screen ("24 gespeeld"); 0 when it is not there
    const played = () => parseInt(([...doc.querySelectorAll('main dd')]
      .find(d => /gespeeld/.test(d.textContent)) || {}).textContent, 10) || 0;

    // Wait until the list shows something else than `before`, and then until it stops changing. An empty
    // list is usually one that is still loading (a slow phone connection): it only counts after a while,
    // for a season that may have no matches or a page number that this season does not have.
    async function settled(before, mayBeEmpty = false) {
      const start = Date.now();
      while (Date.now() - start < 30000) {
        await wait(300);
        const now = signature();
        if (now ? now !== before : mayBeEmpty && (pastFirstPage() || !played()) && Date.now() - start > 6000) {
          await wait(600);
          if (signature() === now) return true;
        }
      }
      return false;
    }
    return { doc, cards, signature, button, pastFirstPage, seasonButtons, activeSeason, settled };
  };

  // Every page of the season on screen; with `cut` (a date) only down to the first page that has a match
  // older than it: the app has the rest. `seen(cards)` is told about every page read. With `enough` it
  // also stops as soon as that says so (a targeted look found the players it was for).
  async function allPages(s, label, tell, cut, seen, enough) {
    if (s.pastFirstPage()) {
      const before = s.signature();
      s.button('First Page').click();
      if (!await s.settled(before) && s.pastFirstPage()) throw new Error(`page 1 of ${label} did not load`);
      await pause();
    }
    const old = () => Boolean(cut) && s.cards().some(c => { const d = dateOf(c); return d && d < cut; });
    seen(s.cards());
    const found = s.cards().map(c => c.outerHTML);
    let partial = false;
    for (let page = 2; page < 100; page++) {
      const next = s.button('Next Page');
      if (!next || next.disabled) break;
      if (old() || (enough && enough())) { partial = true; break; }
      check();
      tell(`${label}: page ${page}…`);
      const before = s.signature();
      next.click();
      if (!await s.settled(before)) throw new Error(`page ${page} of ${label} did not load`);
      seen(s.cards());
      found.push(...s.cards().map(c => c.outerHTML));
      await pause();
    }
    return { found, partial };
  }

  function snapshot(doc, found) {
    const main = doc.querySelector('main').cloneNode(true);
    const list = main.querySelector('h3') && main.querySelector('h3').closest('div.rounded-xl');
    if (list) {
      list.parentElement.innerHTML = found.join('');
    } else if (found.length) {
      main.insertAdjacentHTML('beforeend', '<div>' + found.join('') + '</div>');
    }
    main.querySelectorAll('nav[data-slot="root"]').forEach(n => n.remove());   // every page is in here
    main.querySelectorAll('img').forEach(i => i.removeAttribute('src'));
    return main.outerHTML;
  }

  // One player's match history in `doc`: a <section> per season is added to `out` as soon as the season is
  // read. `plan` is what the app has of this player ({seasons: {season: 'done' | 'part'}, newest, last});
  // without it every season is read in full. `aim` ({until, enough}): a targeted look for links only, from
  // the newest match down to the date `until`, and no further once `enough()` says the players are found.
  async function collect(doc, plan, tell, out, seen = () => {}, limit = 0, aim = null) {
    const s = on(doc);
    tell('looking for the matches…');
    if (!s.signature()) await s.settled('', true);     // started before the page had loaded
    const tabs = [...doc.querySelectorAll('nav button')];
    const sport = tabs.find(b => b.getAttribute('aria-current') === 'true');
    if (sport && !/padel/i.test(sport.textContent)) {
      const padel = tabs.find(b => /^\s*padel\s*$/i.test(b.textContent));
      if (!padel) throw new Error('no Padel tab on this page');
      const before = s.signature();
      padel.click();
      await s.settled(before, true);
      await pause();
    }
    const start = s.activeSeason();
    const labels = s.seasonButtons().map(b => b.textContent.trim());
    if (limit) labels.splice(limit);                    // the newest ones: the list starts with them
    if (!labels.length && start) labels.push(start);
    const url = doc.location.href;
    let matches = 0;
    for (const label of labels) {
      const key = seasonKey(label);
      let cut = aim ? aim.until : '';
      if (aim && aim.enough()) break;
      if (plan && plan.seasons && plan.seasons[key] === 'done') {
        if (key !== plan.newest || !plan.last) continue;      // the app has it, and it is too old to change
        cut = new Date(Date.parse(plan.last) - OLDER_DAYS * 864e5).toISOString().slice(0, 10);
      }
      check();
      if (s.activeSeason() !== label) {
        const b = s.seasonButtons().find(x => x.textContent.trim() === label);
        if (!b) continue;
        tell(`${label}…`);
        const before = s.signature();
        b.click();
        for (let i = 0; i < 60 && s.activeSeason() !== label; i++) await wait(300);
        if (!await s.settled(before, true) && s.signature()) throw new Error(`${label} did not load`);
        await pause();
      }
      tell(`${label}: page 1…`);
      const read = await allPages(s, label, tell, cut, seen, aim && aim.enough);
      matches += read.found.length;
      if (aim) {
        if (read.partial) break;          // down to the day they met (or found): older seasons are older still
        continue;
      }
      out.push(`<section class="padel-app-season" data-season="${attr(label)}" data-url="${attr(url)}"`
        + (read.partial ? ' data-partial="1"' : '') + `>${snapshot(doc, read.found)}</section>`);
    }
    // a player without any season: an empty section says that they were read and have no matches
    if (!labels.length && !aim && !s.signature()) {
      out.push(`<section class="padel-app-season" data-season="" data-url="${attr(url)}">${snapshot(doc, [])}</section>`);
    }
    if (doc === document && start && s.activeSeason() !== start) {          // leave the page as it was
      const b = s.seasonButtons().find(x => x.textContent.trim() === start);
      if (b) b.click();
    }
    return { seasons: labels.length, matches, owner: ((doc.querySelector('main h1.text-3xl') || {}).textContent || '').trim() };
  }

  // ---- what to do with the result, `file` = {name, html}. The buttons stay until you close the box, so a
  // tab that did not open or a file that got lost costs one tap, not another round through the pages.
  let file = null;
  let appTab = null;
  let jobTab = null;
  function offer(text) {
    say(text);
    const list = [{ label: 'Download file', tap: download }, close];
    if (APP) list.unshift({ label: 'Send to padel app', look: 'main', tap: send });
    buttons(list);
  }

  function download() {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([file.html], { type: 'text/html' }));
    a.download = file.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    offer('downloaded. Upload the file on the Import page of the app.');
  }

  // Opens the app's Import page in a new tab. That page says when it is ready (it may have to start up, or
  // ask you to sign in) and then gets the file. Only that tab, and only while it shows your own app.
  let sendTo = '/import?from=knltb';    // the category run sends to the Scouting page
  function send() {
    appTab = window.open(APP + sendTo, '_blank');
    offer(appTab ? 'opening the app… If no matches show up there, come back here and send them again.'
      : 'the browser blocked the new tab. Allow pop-ups for this site and send again, or download the file.');
  }

  function wrap(sections, title, note, pageTitle = 'Wedstrijdgeschiedenis | KNLTB') {
    const html = '<!DOCTYPE html>\n<!-- saved from url=' + location.href + ' -->\n'
      + '<html><head><meta charset="utf-8"><meta name="padel-app-export" content="1">'
      + (note ? '<meta name="padel-app-note" content="' + attr(note) + '">' : '')
      + '<link rel="canonical" href="' + location.href.split('?')[0] + '">'
      + '<title>' + attr(pageTitle) + '</title></head><body>' + sections.join('\n') + '</body></html>';
    const name = title + ' ' + new Date().toISOString().slice(0, 10);
    return { name: name.replace(/[^\p{L}\p{N} ._-]/gu, '') + '.html', html };
  }

  // ---- MijnKNLTB: the category page (see `category` below)
  const TOURNEY = 'https://mijnknltb.toernooi.nl';
  const calm = () => wait(opts.fast ? 0 : 400 + Math.random() * 400);
  async function load(url) {
    const r = await fetch(url, { credentials: 'same-origin' });
    if (!r.ok) throw new Error('a page answered ' + r.status);
    const doc = new DOMParser().parseFromString(await r.text(), 'text/html');
    await calm();
    return { doc, url: r.url };
  }
  const bare = el => { el.querySelectorAll('svg, img, script, style, iframe').forEach(x => x.remove()); return el; };
  const links = (doc, re) => [...doc.querySelectorAll('a.page-nav__link')].map(a => a.getAttribute('href') || '')
    .filter(h => re.test(h));
  // the padel matches of a profile's tournament page: each match is under its category ("Onderdeel: Padel HD5")
  function padelMatches(doc) {
    const heads = [...doc.querySelectorAll('h4.module-divider')];
    return [...doc.querySelectorAll('div.match')].filter(m => {
      const before = heads.filter(h => h.compareDocumentPosition(m) & Node.DOCUMENT_POSITION_FOLLOWING);
      return before.length && /^\s*Onderdeel:\s*Padel/i.test(before[before.length - 1].textContent);
    }).map(m => bare(m.cloneNode(true)).outerHTML);
  }
  // one registered player: their page in the tournament links to their profile
  async function played(link, name) {
    const p = await load(link);
    const a = p.doc.querySelector('.page-subhead a[href*="/player-profile/"]');
    if (!a) return `<section class="padel-app-played" data-player="${attr(link)}" data-name="${attr(name)}"></section>`;
    const base = new URL(a.getAttribute('href'), p.url).pathname.replace(/\/+$/, '');
    const found = [];
    const t = await load(base + '/tournaments');
    found.push(...padelMatches(t.doc));
    const years = links(t.doc, /\/tournaments\/\d{4}$/);
    const shown = years.findIndex(h => t.doc.querySelector(`.page-nav__item--active a[href="${h}"]`));
    const before = years[shown + 1];     // the page shows the newest year: the one before it too
    if (before) found.push(...padelMatches((await load(before)).doc));
    const l = await load(base + '/leagues');
    for (const y of links(l.doc, /\/leagues\/\d{4}$/).slice(0, 2)) {
      const d = (await load(y)).doc;
      const theirs = [...d.querySelectorAll('a')].filter(x => /Wedstrijden van/i.test(x.textContent)
        && [...((x.closest('.module--card') || d).querySelectorAll('.tag'))].some(g => /padel/i.test(g.textContent)));
      for (const x of theirs) {
        const m = (await load(new URL(x.getAttribute('href'), y.startsWith('http') ? y : TOURNEY + y).href)).doc;
        found.push(...[...m.querySelectorAll('div.match')].map(e => bare(e.cloneNode(true)).outerHTML));
      }
    }
    return `<section class="padel-app-played" data-player="${attr(link)}" data-name="${attr(name)}"`
      + ` data-profile="${attr(base)}">${found.join('')}</section>`;
  }

  // A group's page comes without its standings and matches: the site asks for those two right after, with the
  // header below (without it, it answers with an empty page). `what` is the end of that address.
  async function fill(doc, what) {
    const form = [...doc.querySelectorAll('form[action]')]
      .find(f => f.getAttribute('action').split('?')[0].toLowerCase().endsWith('/' + what.toLowerCase()));
    if (!form) return;
    const r = await fetch(new URL(form.getAttribute('action'), TOURNEY).href,
      { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    if (!r.ok) throw new Error('a page answered ' + r.status);
    const part = new DOMParser().parseFromString(await r.text(), 'text/html');
    form.replaceWith(...part.body.childNodes);
    await calm();
  }

  // The groups (Groep A, B, ...) of a category: the pages behind `urls`, each with its standings and matches.
  // A knock-out draw has no standings and is left out.
  async function draws(urls) {
    const found = [];
    let trouble = null;               // a page that fails is left out: the others still count
    for (const url of urls) {
      if (stop.asked) break;
      say(`group ${found.length + 1}…`);
      let d;
      try {
        d = await load(url);
        await fill(d.doc, 'GetStandings');
      } catch (err) { trouble = err; continue; }
      const heads = [...d.doc.querySelectorAll('table thead th')].map(x => x.textContent.trim().toLowerCase());
      if (!heads.includes('spelers') || !heads.includes('pt')) continue;
      try { await fill(d.doc, 'GetMatchesContent'); } catch (err) { trouble = err; continue; }
      const parts = [...d.doc.querySelectorAll('.page-subhead, .module--card')].map(x => bare(x.cloneNode(true)).outerHTML);
      found.push(`<section class="padel-app-draw" data-url="${attr(d.url)}">${parts.join('')}</section>`);
    }
    if (trouble && !found.length) throw trouble;
    return found;
  }

  // started on the page of a group: all groups of the category, nothing else. The top of that page has them in a
  // menu, or as links (then without the group itself)
  async function groupsOnly() {
    const number = u => (/\/draw\/(\d+)/i.exec(u) || [])[1];
    const others = [...document.querySelectorAll('.page-subhead select option, .page-subhead a[href]')]
      .map(o => o.value || o.getAttribute('href') || '').filter(number);
    const urls = [...new Map([location.href, ...others].map(u => [number(u) || u, u])).values()];
    stop.asked = false;
    let found = [];
    let problem = '';
    try { found = await draws(urls); } catch (err) { problem = err.message; }
    delete box.dataset.busy;
    window.padelAppResult = { mode: 'groups', groups: found.length, problem };
    if (!found.length) {
      return done(problem ? 'the groups could not be read (' + problem + ').' : 'there are no groups on this page (a knock-out draw?).');
    }
    sendTo = '/scouting?from=mijnknltb';
    const note = `${found.length} group${found.length === 1 ? '' : 's'} read.`;
    file = wrap(found, 'Groups', note, document.title || 'MijnKNLTB');
    offer(note);
  }

  async function category() {
    if (/\/draw(\/\d+|\.aspx)/i.test(location.pathname)) return groupsOnly();
    const table = [...document.querySelectorAll('table')]
      .find(t => /^\s*Inschrijvingen/i.test((t.caption || {}).textContent || ''));
    if (!table) {
      return done('open the tournament, then Onderdelen and your category: the page with the list '
        + 'Inschrijvingen. Start the bookmark there (or on the page of a group, for the groups alone).');
    }
    const people = [...new Map([...table.querySelectorAll('tbody a[href]')]
      .filter(a => /player/i.test(a.getAttribute('href')))
      .map(a => [a.href, a.textContent.replace(/\s+/g, ' ').trim()])).entries()];
    const page = bare(document.body.cloneNode(true));
    page.querySelectorAll('#padel-app-box').forEach(x => x.remove());
    page.querySelectorAll('a[href]').forEach(a => a.setAttribute('href', new URL(a.getAttribute('href'), location.href).href));
    const sections = [`<section class="padel-app-category" data-url="${attr(location.href)}">${page.innerHTML}</section>`];
    let awake = null;
    try { awake = await navigator.wakeLock.request('screen'); } catch (err) { awake = null; }
    stop.asked = false;
    buttons([{ label: 'Stop and keep what was read', tap: () => { stop.asked = true; say('stopping after this player…'); } }]);
    const failed = [];
    let read = 0;
    let fails = 0;
    let problem = '';
    let groups = 0;
    let groupTrouble = '';
    const drawLinks = [...new Set([...document.querySelectorAll('table tbody a[href]')].map(a => a.href)
      .filter(h => /\/draw(\.aspx\?|\/\d)/i.test(h)))];
    try {
      const found = await draws(drawLinks);
      groups = found.length;
      sections.push(...found);
    } catch (err) { groupTrouble = 'The groups could not be read (' + err.message + ')'; }
    for (const [link, name] of people) {
      if (stop.asked) break;
      say(`player ${read + failed.length + 1} of ${people.length} · ${name}…`);
      try {
        sections.push(await played(link, name));
        read += 1;
        fails = 0;
      } catch (err) {
        failed.push(name);
        fails += 1;
        if (fails >= 3) { problem = 'three players in a row could not be read (' + err.message + ')'; break; }
      }
    }
    if (awake) awake.release();
    sendTo = '/scouting?from=mijnknltb';
    const parts = [`${people.length} registered player${people.length === 1 ? '' : 's'}, the matches of ${read} read${groups ? `, ${groups} group${groups === 1 ? '' : 's'}` : ''}`];
    if (groupTrouble) parts.push(groupTrouble);
    if (stop.asked && read + failed.length < people.length) parts.push('Stopped early');
    if (problem) parts.push('Ended early: ' + problem);
    if (failed.length) parts.push('Could not be read: ' + failed.join(', '));
    const note = parts.join('. ') + '.';
    window.padelAppResult = { mode: 'category', groups, players: people.length, read, failed, problem, sections: sections.length };
    delete box.dataset.busy;
    const title = (document.title || 'Category').replace(/^\s*MijnKNLTB\s*-\s*/i, '');
    file = wrap(sections, title, note, document.title || 'MijnKNLTB');
    offer(note);
  }

  // ---- more players: the app says who (`job`), each is opened inside this page
  const profileId = /^[A-Za-z0-9]{15,18}$/;
  const pathOf = p => (p.id ? '/profiel/' + p.id : '') + '/wedstrijdgeschiedenis?sport=Padel';

  async function open(frame, p) {
    const loaded = new Promise(r => { frame.onload = r; });
    frame.src = pathOf(p);
    await Promise.race([loaded, wait(30000)]);
    for (let i = 0; i < 80; i++) {
      const doc = frame.contentDocument;
      if (doc && doc.location.origin !== SITE) break;
      if (doc && /wedstrijdgeschiedenis/.test(doc.location.pathname) && doc.querySelector('main h1')) return doc;
      if (doc && doc.readyState === 'complete' && !/wedstrijdgeschiedenis/.test(doc.location.pathname)) break;
      await wait(250);
    }
    throw new Error('the match history did not open (signed out?)');
  }

  // The wider search: when no group player is left to read and some still have no link, the partners and
  // opponents met on the pages read so far are read too, the ones met most first (met on a group player's
  // page counts more). Only their newest seasons, and only to find links: their matches are not kept.
  // It ends when everyone is found, after BRIDGE_MAX such players, or after BRIDGE_DRY in a row found nobody.
  const BRIDGE_MAX = opts.bridgeMax || 40;
  const BRIDGE_DRY = opts.bridgeDry || 15;
  const BRIDGE_SEASONS = 2;

  async function many(job) {
    const usable = p => p && typeof p.name === 'string' && (p.id === '' || profileId.test(p.id || ''));
    const queue = (job.players || []).filter(usable);
    const recent = (job.recent || []).filter(usable);      // read a few days ago: only when stuck
    // players who met someone in `find` (the app saw it on MijnKNLTB), each with the days they met
    const via = (job.via || []).filter(b => b && profileId.test(b.id || '') && typeof b.name === 'string'
      && Array.isArray(b.dates) && b.dates.length && Array.isArray(b.for));
    const wanted = new Map((job.find || []).filter(p => p && p.name).map(p => [nameKey(p.name), p]));
    const known = new Set([...queue, ...recent].map(p => p.id));
    const met = new Map();      // profile id -> {id, name, n}: the others on the pages read, for the wider search
    // the players read already, by name too: you are read by your own page's address, without your id
    const readNames = new Set([...queue, ...recent].map(p => nameKey(p.name)));
    // a player the app has no link for turns up as partner or opponent on a page: now there is one
    const seenWith = weight => cards => {
      if (!wanted.size) return;
      for (const card of cards) {
        for (const a of card.querySelectorAll('a[href*="/profiel/"]')) {
          const m = (a.getAttribute('href') || '').match(/\/profiel\/([A-Za-z0-9]{15,18})(?![A-Za-z0-9])/);
          if (!m) continue;
          const name = a.textContent.replace(/\s+/g, ' ').trim();
          const p = wanted.get(nameKey(name));
          if (p) {
            wanted.delete(nameKey(name));
            met.delete(m[1]);
            if (!known.has(m[1])) { known.add(m[1]); readNames.add(nameKey(name)); queue.push({ ...p, id: m[1] }); }
          } else if (!known.has(m[1]) && !readNames.has(nameKey(name))) {
            const x = met.get(m[1]) || { id: m[1], name, n: 0 };
            x.n += weight;
            met.set(m[1], x);
          }
        }
      }
    };
    const frame = document.createElement('iframe');
    frame.title = 'Padel app';
    frame.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;border:0;opacity:0;'
      + 'pointer-events:none;z-index:1';
    document.body.appendChild(frame);
    const out = [];
    const failed = [];
    let read = 0;
    let fails = 0;
    let bridged = 0;            // players read in the wider search
    let aimed = 0;              // players read because they met someone without a link (`via`)
    let dry = 0;                // of them, in a row without finding a group player
    let current = null;         // 'group' or 'bridge': who was being read when it stopped
    let partly = false;         // stopped inside a player: the seasons read whole are kept
    let problem = '';
    stop.asked = false;
    box.dataset.busy = 'yes';
    buttons([{ label: 'Stop and keep what was read', tap: () => { stop.asked = true; say('stopping after this page…'); } }]);
    try {
      for (;;) {
        let p = queue.shift();
        let bridge = false;
        let aim = null;
        let aimFor = [];
        while (!p && wanted.size && via.length) {
          const b = via.shift();
          aimFor = b.for.filter(n => wanted.has(nameKey(n)));
          if (!aimFor.length || known.has(b.id)) continue;
          known.add(b.id);
          readNames.add(nameKey(b.name));
          const keys = aimFor.map(nameKey);
          const oldest = [...b.dates].sort()[0];
          aim = { until: new Date(Date.parse(oldest) - OLDER_DAYS * 864e5).toISOString().slice(0, 10),
            enough: () => !keys.some(k => wanted.has(k)) };
          p = { id: b.id, name: b.name };
        }
        if (!p && wanted.size && recent.length) p = recent.shift();
        if (!p && wanted.size && bridged < BRIDGE_MAX && dry < BRIDGE_DRY) {
          const next = [...met.values()].sort((x, y) => y.n - x.n || x.name.localeCompare(y.name))[0];
          if (next) {
            met.delete(next.id);
            known.add(next.id);
            readNames.add(nameKey(next.name));
            p = { id: next.id, name: next.name };
            bridge = true;
          }
        }
        if (!p) break;
        check();
        current = bridge || aim ? 'bridge' : 'group';
        const left = queue.length;
        const tell = aim
          ? text => { if (!stop.asked) say(`${job.label}: looking for ${aimFor.join(', ')} via ${p.name}, who played them · ${text}`); }
          : bridge
          ? text => { if (!stop.asked) say(`${job.label}: looking further for ${wanted.size} player${wanted.size === 1 ? '' : 's'} without a link · via ${p.name} (${bridged + 1}) · ${text}`); }
          : text => { if (!stop.asked) say(`${job.label}: player ${read + failed.length + 1} of ${read + failed.length + 1 + left} · ${p.name} · ${text}`); };
        const had = out.length;
        const missing = wanted.size;
        try {
          tell('opening…');
          if (aim) {
            aimed += 1;
            await collect(await open(frame, p), null, tell, [], seenWith(1), 0, aim);
          } else if (bridge) {
            bridged += 1;
            await collect(await open(frame, p), null, tell, [], seenWith(1), BRIDGE_SEASONS);
          } else {
            await collect(await open(frame, p), p, tell, out, seenWith(3));
            read += 1;
          }
          fails = 0;
        } catch (err) {
          partly = !bridge && err instanceof Halt && out.length > had;
          if (err instanceof Halt) throw err;
          if (!bridge && !aim) failed.push(p.name);
          fails += 1;
          if (fails >= 3) throw new Error('three players in a row could not be read (' + err.message + ')');
        }
        if (bridge) dry = wanted.size < missing ? 0 : dry + 1;
        current = null;
        await pause();
      }
    } catch (err) {
      if (!(err instanceof Halt)) problem = err.message;
    }
    frame.remove();
    delete box.dataset.busy;
    const matches = (out.join('').match(/<h3/g) || []).length;
    const parts = [`${job.label}: ${read} player${read === 1 ? '' : 's'} read`
      + (partly ? ' and 1 partly' : '') + `, ${matches} matches`];
    const unread = queue.length + (current === 'group' && !partly ? 1 : 0);
    if (stop.asked) parts.push('Stopped early' + (unread ? `, ${unread} not read` : ''));
    if (problem) parts.push('Ended early: ' + problem);
    if (failed.length) parts.push('Could not be read: ' + failed.join(', '));
    const looked = bridged + aimed;
    if (looked) parts.push('To find links, ' + (looked === 1 ? '1 partner or opponent was' : `${looked} partners and opponents were`) + ' looked at too (not imported)');
    if (wanted.size) parts.push('No link found for: ' + [...wanted.values()].map(p => p.name).join(', '));
    const note = parts.join('. ') + '.';
    window.padelAppResult = { mode: job.mode, players: read, matches, sections: out.length, failed, bridged, aimed,
      notFound: [...wanted.values()].map(p => p.name), stopped: stop.asked, problem };
    if (!out.length) return done(note + ' Nothing to send.');
    file = wrap(out, 'Padel ' + String(job.label || 'players'), note);
    offer(note);
  }

  // "More players": the app's Import page opens and tells this page who to read
  function askJob() {
    jobTab = window.open(APP + '/import?collect=1', '_blank');
    stop.asked = true;          // the player on this page is not read any further
    say(jobTab ? 'choose in the app what to collect; this page then starts by itself.'
      : 'the browser blocked the new tab. Allow pop-ups for this site and tap again.');
    buttons([{ label: 'More players', look: 'main', tap: askJob }, close]);
  }
  const more = APP && location.origin === SITE ? [{ label: 'More players', tap: askJob }] : [];

  let single = Promise.resolve();
  let running = false;
  window.addEventListener('message', async e => {
    if (e.origin !== APP || !e.data || !document.body.contains(box)) return;
    if (appTab && e.source === appTab && e.data.padelApp === 'ready' && file) {
      appTab.postMessage({ padelApp: 'matches', name: file.name, html: file.html }, APP);
      offer(sendTo.startsWith('/scouting') ? 'sent. The app makes the group of it on its Scouting page.'
        : 'sent. Check the matches in the app and tap Import there.');
    }
    if (jobTab && e.source === jobTab && e.data.padelApp === 'job' && e.data.job && !running) {
      running = true;
      let awake = null;
      try { awake = await navigator.wakeLock.request('screen'); } catch (err) { awake = null; }
      await single;
      try { await many(e.data.job); } finally { running = false; if (awake) awake.release(); }
    }
  });

  // ---- MijnKNLTB (the tournament site): the page of one tournament category, with the list Inschrijvingen.
  // It brings that list to the Scouting page together with, for every registered player, the padel
  // matches on their MijnKNLTB profile (tournaments of the newest two years, padel leagues of the newest two
  // seasons): who they played with and against, and when. No ratings: the app uses it to find them in its
  // data, or on profiel.knltb.nl through the people they played. These pages are read as plain page loads
  // of this site, one after the other at a calm pace, without clicking anything.
  if (location.origin === TOURNEY) {
    await category();
    return;
  }

  if (opts.job) {             // a job given with the options (the console, a test): no need to ask the app
    running = true;
    try { await many(opts.job); } finally { running = false; }
    return;
  }
  if (!/wedstrijdgeschiedenis/i.test(location.pathname)) {
    // The Dashboard (or a player's profile) shows only the latest few matches: offer the page with all of
    // them ("Alle wedstrijden"). A bookmark stops when the page changes, so it has to be started again there.
    const here = location.origin === SITE ? (location.pathname.match(/^\/profiel\/[^/]+/) || [''])[0] : '';
    const link = [...document.querySelectorAll('a[href*="wedstrijdgeschiedenis"]')]
      .map(a => new URL(a.href, location.href))
      .find(u => u.origin === SITE && u.pathname.startsWith(here + '/wedstrijdgeschiedenis'));
    const to = link || new URL(here + '/wedstrijdgeschiedenis', SITE);
    to.searchParams.set('sport', 'Padel');
    delete box.dataset.busy;
    say('this page shows only the latest matches. Open all matches, then start the bookmark (psave) again there'
      + (more.length ? '. Or collect more players at once from here.' : '.'));
    buttons([{ label: 'Open all matches', look: 'main', href: to.href }, ...more, close]);
    return;
  }

  let finish = () => {};
  single = new Promise(r => { finish = r; });
  let awake = null;
  const sections = [];
  try {
    // keep a phone's screen on meanwhile: with the screen off the page comes to a halt
    try { awake = await navigator.wakeLock.request('screen'); } catch (err) { awake = null; }
    buttons(more);
    const got = await collect(document, null, say, sections);
    file = wrap(sections, (got.owner || 'My') + ' padel history', '');
    const matches = (file.html.match(/<h3/g) || []).length;
    window.padelAppResult = { seasons: sections.map(x => (x.match(/data-season="([^"]*)"/) || [])[1]), matches, bytes: file.html.length };
    if (opts.dryRun) return done(`dry run: ${got.seasons} season(s), ${matches} matches.`);
    if (!matches) return done('no matches found here. Wait until the page shows them, then run this again.');
    delete box.dataset.busy;
    offer(`${got.owner || 'Your history'}: ${matches} matches in ${got.seasons} season${got.seasons > 1 ? 's' : ''}.`);
  } catch (err) {
    if (err instanceof Halt) {
      delete box.dataset.busy;      // "More players" was tapped: that run takes over
    } else {
      window.padelAppResult = { error: String(err) };
      done('stopped: ' + err.message + '. Reload the page and try again.');
    }
  } finally {
    if (awake) awake.release();
    finish();
  }
})();
