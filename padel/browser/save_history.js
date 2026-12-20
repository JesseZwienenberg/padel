// Padel app: collect a whole match history in one go.
// Run it on a match history page of profiel.knltb.nl (Wedstrijdgeschiedenis, Padel tab): yours or another
// player's. It clicks through every season and every page the way you would, at a calm pace, and then offers
// two buttons: send the matches to your own padel app (its Import page opens with them), or download them as
// one .html file to upload there.
// It only reads what the page shows and does not use your login itself. Nothing leaves the page until you
// tap one of the buttons, and "send" only goes to your own app (APP); receive_history.js is the other half.
// The bookmark is a short loader that runs this file (browser.loader: Chrome on Android does not run a long
// bookmark) and passes the app's address in padelAppOptions.app; a copied script has it filled in here.
(async () => {
  const APP = '' || (window.padelAppOptions || {}).app || '';
  const opts = window.padelAppOptions || {};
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
  document.body.appendChild(box);
  const say = text => { box.textContent = 'Padel app · ' + text; };
  const done = text => { delete box.dataset.busy; say(text); setTimeout(() => box.remove(), 15000); };

  if (!/wedstrijdgeschiedenis/i.test(location.pathname)) {
    // The Dashboard (or a player's profile) shows only the latest few matches: offer the page with all of
    // them ("Alle wedstrijden"). A bookmark stops when the page changes, so it has to be started again there.
    const site = 'https://profiel.knltb.nl';
    const here = location.origin === site ? (location.pathname.match(/^\/profiel\/[^/]+/) || [''])[0] : '';
    const link = [...document.querySelectorAll('a[href*="wedstrijdgeschiedenis"]')]
      .map(a => new URL(a.href, location.href))
      .find(u => u.origin === site && u.pathname.startsWith(here + '/wedstrijdgeschiedenis'));
    const to = link || new URL(here + '/wedstrijdgeschiedenis', site);
    to.searchParams.set('sport', 'Padel');
    delete box.dataset.busy;
    say('this page shows only the latest matches. Open all matches, then start the bookmark (psave) again there.');
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin-top:10px';
    const go = document.createElement('a');
    go.href = to.href;
    go.textContent = 'Open all matches';
    go.style.cssText = 'padding:10px 12px;border-radius:8px;background:#c8f04a;color:#1e1b4b;'
      + 'font:600 14px/1.2 system-ui,sans-serif;text-decoration:none';
    const close = document.createElement('button');
    close.type = 'button';
    close.textContent = 'Close';
    close.style.cssText = 'padding:10px 12px;border:0;border-radius:8px;background:rgba(255,255,255,.16);color:#fff;'
      + 'font:600 14px/1.2 system-ui,sans-serif;cursor:pointer';
    close.onclick = () => box.remove();
    row.append(go, close);
    box.appendChild(row);
    return;
  }
  const sport = document.querySelector('nav button[aria-current="true"]');
  if (sport && !/padel/i.test(sport.textContent)) {
    return done('Choose the Padel tab first, then run this again.');
  }

  const cards = () => [...document.querySelectorAll('main h3')]
    .map(h => h.closest('div.rounded-xl'))
    .filter(c => c && c.querySelectorAll('ol').length >= 2);
  const signature = () => cards().map(c => c.textContent.replace(/\s+/g, ' ').trim()).join('|');
  const button = label => document.querySelector(`main button[aria-label="${label}"]`);
  const pastFirstPage = () => Boolean(button('First Page') && !button('First Page').disabled);
  // (on a phone the season buttons are there but hidden: the page shows a menu instead)
  const seasonButtons = () => [...document.querySelectorAll('main li button')]
    .filter(b => /^\s*Seizoen\s+\d{4}/.test(b.textContent));
  const activeSeason = () => {
    const li = [...document.querySelectorAll('main li')].find(l => l.classList.contains('bg-white')
      && /Seizoen\s+\d{4}/.test(l.textContent));
    const span = [...document.querySelectorAll('main span.bg-white')].find(s => /Seizoen\s+\d{4}/.test(s.textContent));
    return ((li || span || {}).textContent || '').trim();
  };
  // the header's number of matches in the season on screen ("24 gespeeld"); 0 when it is not there
  const played = () => parseInt(([...document.querySelectorAll('main dd')]
    .find(d => /gespeeld/.test(d.textContent)) || {}).textContent, 10) || 0;

  // Wait until the list shows something else than `before`, and then until it stops changing. An empty list
  // is usually one that is still loading (a slow phone connection): it only counts after a while, for a
  // season that may have no matches or a page number that this season does not have.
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

  async function allPages(label) {
    if (pastFirstPage()) {
      const before = signature();
      button('First Page').click();
      if (!await settled(before) && pastFirstPage()) throw new Error(`page 1 of ${label} did not load`);
      await pause();
    }
    const found = cards().map(c => c.outerHTML);
    for (let page = 2; page < 100; page++) {
      const next = button('Next Page');
      if (!next || next.disabled) break;
      say(`${label}: page ${page}…`);
      const before = signature();
      next.click();
      if (!await settled(before)) throw new Error(`page ${page} of ${label} did not load`);
      found.push(...cards().map(c => c.outerHTML));
      await pause();
    }
    return found;
  }

  function snapshot(found) {
    const main = document.querySelector('main').cloneNode(true);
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

  // What to do with the result, `file` = {name, html}. The buttons stay until you close the box, so a tab
  // that did not open or a file that got lost costs one tap, not another round through the pages.
  function offer(file, text) {
    say(text);
    const add = (parent, label, style, onTap) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = label;
      b.style.cssText = 'border:0;border-radius:8px;font:600 14px/1.2 system-ui,sans-serif;cursor:pointer;' + style;
      b.onclick = onTap;
      parent.prepend(b);
    };
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin-top:10px';
    add(row, 'Download file', 'padding:10px 12px;background:rgba(255,255,255,.16);color:#fff', () => download(file));
    if (APP) add(row, 'Send to padel app', 'padding:10px 12px;background:#c8f04a;color:#1e1b4b', () => send(file));
    add(box, '✕', 'float:right;margin:-6px -8px 4px 8px;padding:8px 10px;background:transparent;color:#fff', () => box.remove());
    box.appendChild(row);
  }

  function download(file) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([file.html], { type: 'text/html' }));
    a.download = file.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    offer(file, 'downloaded. Upload the file on the Import page of the app.');
  }

  // Opens the app's Import page in a new tab. That page says when it is ready (it may have to start up, or
  // ask you to sign in) and then gets the file. Only that tab, and only while it shows your own app.
  let appTab = null;
  function send(file) {
    appTab = window.open(APP + '/import?from=knltb', '_blank');
    offer(file, appTab ? 'opening the app… If no matches show up there, come back here and send them again.'
      : 'the browser blocked the new tab. Allow pop-ups for this site and send again, or download the file.');
  }

  let awake = null;
  try {
    // keep a phone's screen on meanwhile: with the screen off the page comes to a halt
    try { awake = await navigator.wakeLock.request('screen'); } catch (err) { awake = null; }
    say('looking for the matches…');
    if (!signature()) await settled('', true);         // started before the page had loaded
    const start = activeSeason();
    const labels = seasonButtons().map(b => b.textContent.trim());
    if (!labels.length && start) labels.push(start);
    const sections = [];
    for (const label of labels) {
      if (activeSeason() !== label) {
        const b = seasonButtons().find(x => x.textContent.trim() === label);
        if (!b) continue;
        say(`${label}…`);
        const before = signature();
        b.click();
        for (let i = 0; i < 60 && activeSeason() !== label; i++) await wait(300);
        if (!await settled(before, true) && signature()) throw new Error(`${label} did not load`);
        await pause();
      }
      say(`${label}: page 1…`);
      const found = await allPages(label);
      sections.push(`<section class="padel-app-season" data-season="${label}">${snapshot(found)}</section>`);
    }
    if (start && activeSeason() !== start) {           // leave the page as it was
      const b = seasonButtons().find(x => x.textContent.trim() === start);
      if (b) b.click();
    }

    const owner = ((document.querySelector('main h1.text-3xl') || {}).textContent || '').trim();
    const name = (owner || 'My') + ' padel history ' + new Date().toISOString().slice(0, 10);
    const html = '<!DOCTYPE html>\n<!-- saved from url=' + location.href + ' -->\n'
      + '<html><head><meta charset="utf-8"><meta name="padel-app-export" content="1">'
      + '<link rel="canonical" href="' + location.href.split('?')[0] + '">'
      + '<title>Wedstrijdgeschiedenis | KNLTB</title></head><body>' + sections.join('\n') + '</body></html>';
    const matches = (html.match(/<h3/g) || []).length;
    window.padelAppResult = { seasons: labels, matches, bytes: html.length };
    if (opts.dryRun) return done(`dry run: ${labels.length} season(s), ${matches} matches.`);
    if (!matches) return done('no matches found here. Wait until the page shows them, then run this again.');
    const file = { name: name.replace(/[^\p{L}\p{N} ._-]/gu, '') + '.html', html };
    window.addEventListener('message', e => {
      if (!appTab || e.source !== appTab || e.origin !== APP || !e.data || e.data.padelApp !== 'ready') return;
      appTab.postMessage({ padelApp: 'matches', name: file.name, html: file.html }, APP);
      offer(file, 'sent. Check the matches in the app and tap Import there.');
    });
    delete box.dataset.busy;
    offer(file, `${owner || 'Your history'}: ${matches} matches in ${labels.length} season${labels.length > 1 ? 's' : ''}.`);
  } catch (err) {
    window.padelAppResult = { error: String(err) };
    done('stopped: ' + err.message + '. Reload the page and try again.');
  } finally {
    if (awake) awake.release();
  }
})();
