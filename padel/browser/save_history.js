// Padel app: save a whole match history in one go.
// Run it on a match history page of profiel.knltb.nl (Wedstrijdgeschiedenis, Padel tab): yours or another
// player's. It clicks through every season and every page the way you would, at a calm pace, and then
// downloads one .html file with all of them. Upload that file on the app's Import page.
// It only reads what the page shows; it sends nothing anywhere and does not use your login itself.
(async () => {
  const opts = window.padelAppOptions || {};
  const pause = () => new Promise(r => setTimeout(r, opts.fast ? 300 : 1500 + Math.random() * 1500));
  const wait = ms => new Promise(r => setTimeout(r, ms));

  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:99999;max-width:340px;padding:12px 14px;'
    + 'border-radius:10px;background:#1e1b4b;color:#fff;font:14px/1.4 system-ui,sans-serif;'
    + 'box-shadow:0 6px 24px rgba(0,0,0,.3)';
  document.body.appendChild(box);
  const say = text => { box.textContent = 'Padel app · ' + text; };
  const done = text => { say(text); setTimeout(() => box.remove(), 15000); };

  if (!/wedstrijdgeschiedenis/i.test(location.pathname)) {
    return done('Open a match history page first (Wedstrijdgeschiedenis, Padel tab), then run this again.');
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
  const seasonButtons = () => [...document.querySelectorAll('main li button')]
    .filter(b => /^\s*Seizoen\s+\d{4}/.test(b.textContent));
  const activeSeason = () => {
    const li = [...document.querySelectorAll('main li')].find(l => l.classList.contains('bg-white')
      && /Seizoen\s+\d{4}/.test(l.textContent));
    const span = [...document.querySelectorAll('main span.bg-white')].find(s => /Seizoen\s+\d{4}/.test(s.textContent));
    return ((li || span || {}).textContent || '').trim();
  };

  // wait until the list shows something else than `before`, then until it stops changing
  async function settled(before, timeout = 20000) {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      await wait(300);
      const now = signature();
      if (now !== before) {
        await wait(600);
        if (signature() === now) return true;
      }
    }
    return false;
  }

  async function allPages(label) {
    const first = button('First Page');
    if (first && !first.disabled) {
      const before = signature();
      first.click();
      await settled(before);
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

  try {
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
        await settled(before, 8000);     // a season without matches does not change the list for long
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

    const owner = (document.querySelector('main h1.text-3xl') || {}).textContent;
    const name = (owner ? owner.trim() : 'My') + ' padel history ' + new Date().toISOString().slice(0, 10);
    const html = '<!DOCTYPE html>\n<!-- saved from url=' + location.href + ' -->\n'
      + '<html><head><meta charset="utf-8"><meta name="padel-app-export" content="1">'
      + '<link rel="canonical" href="' + location.href.split('?')[0] + '">'
      + '<title>Wedstrijdgeschiedenis | KNLTB</title></head><body>' + sections.join('\n') + '</body></html>';
    const matches = (html.match(/<h3/g) || []).length;
    window.padelAppResult = { seasons: labels, matches, bytes: html.length };
    if (opts.dryRun) return done(`dry run: ${labels.length} season(s), ${matches} matches.`);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    a.download = name.replace(/[^\p{L}\p{N} ._-]/gu, '') + '.html';
    document.body.appendChild(a);
    a.click();
    a.remove();
    done(`saved ${matches} matches from ${labels.length} season(s). Upload the file on the Import page.`);
  } catch (err) {
    window.padelAppResult = { error: String(err) };
    done('stopped: ' + err.message + '. Reload the page and try again.');
  }
})();
