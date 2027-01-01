# CLAUDE.md: working on padel

A personal NiceGUI app that analyses KNLTB padel ratings from saved MijnKNLTB pages. One user
(Jesse), who uses it online, mostly on an Android phone; Windows + PyCharm locally,
hosted with Postgres (Neon). Sibling apps: `hub` (launcher) and `nutrition`; keep the three consistent. README.md has the user-facing story,
SPEC.md the original feature spec (§5 columns, §6 pages), TODO.md the known gaps.

## Folder map

```
padel/main.py        ROUTES (url -> page module), startup: migrate, then ui.run on PADEL_PORT (8081)
padel/serve.py       online entry point (the container's CMD): idle.install(), then main.main()
padel/parser.py      saved HTML -> ParsedPage / CategoryPage   no DB, no UI (two page layouts, see Pitfalls)
padel/rating.py      rating formula                      pure functions
padel/genders.py     gender inferred from draw names     pure functions
padel/importer.py    validate + idempotent import        uses db
padel/db.py          SQLAlchemy models, settings, DataFrame loaders, get_engine/session_scope
padel/backup.py      make(): every table as one SQLite file (Settings), itself a complete padel database
padel/metrics.py     player_table() + every aggregation  pandas only
padel/ui.py          "kit": Ctx (cached data), perspective pickers, table(), charts
padel/core/config.py paths and env vars (PADEL_PORT, PADEL_DATA, PADEL_STORAGE_SECRET)
padel/core/theme.py  palette, CSS, page_shell(), NAV, card/grid/metric/heading/note
padel/core/db.py     URL normalising + Alembic runner (upgrade at startup)
padel/core/idle.py   online only (IDLE_MINUTES): idle tab -> /paused; lost connection -> reload
padel/browser/       save_history.js: the browser script (bookmark) that collects a whole match history, or
                     on MijnKNLTB a tournament category with its players' matches;
                     receive_history.js: takes the file from the KNLTB tab on the Import / Scouting page
padel/pages/*.py     one page each, exposing render() (scouting.py = groups), except pair_board.py and matrix.py
                     (the 2nd and 3rd view of the Leaderboard: section(c)), match_detail.py (a dialog: show())
                     and news.py (What's new on the Dashboard: card(c))
padel/game.py        the players for the game Glass & Glory, and the list with what was written about them
padel/migrations/    Alembic env.py + versions/
tests/               logic tests, test_migrations.py, test_app.py (NiceGUI user fixture),
                     test_migrate_to_cloud.py, test_idle.py
scripts/migrate_to_cloud.py   local SQLite -> another database (every table, matched on key)
scripts/anonymise_page.py     saved page -> test fixture with made-up players (see Pitfalls)
Dockerfile, .dockerignore     the Cloud Run container (python -m padel.serve, port 8080)
.github/workflows/deploy.yml  PR: tests (incl. Postgres). Merge to main: tests, then deploy
```

## Run and test

```bat
pip install -e .[dev]
python -m padel.main        :: http://localhost:8081
pytest                      :: all tests, about 50 s
```

`TEST_POSTGRES_URL=postgresql://…/scratch_db pytest` also runs the migration tests and the
`migrate_to_cloud` tests on Postgres (the scratch database is wiped). Tests never touch
`data/`: `conftest.py` points `PADEL_DATA` elsewhere and each test gets its own SQLite file
through the `db_url` fixture.

## Conventions

- **Logic separate from UI.** Only `main.py`, `ui.py`, `core/theme.py` and `pages/` import
  NiceGUI. A new number or aggregation goes in `metrics.py` (or `rating.py`) with a test; the page
  only lays it out.
- **Every schema change goes through Alembic.** Never call `create_all` in app code and never
  edit a migration that has been merged. See "Add a migration".
- **SQLite and Postgres must both work.** Use the ORM / SQLAlchemy Core, no raw SQL, no
  SQLite-only functions. `render_as_batch=True` is on, so use `op.batch_alter_table` for ALTERs.
- **Writes**: `with db.session_scope() as s: …` then `kit.refresh()`, otherwise pages keep showing
  the cached `Ctx`.
- **Theme.** All colours and CSS live in `core/theme.py` (`ph-` classes, shared with nutrition).
  Pages use `theme.page_shell`, `theme.card`, `theme.grid`, `theme.metric`, `theme.heading`,
  `theme.note`, and `kit.table` / `kit.plot`; avoid inline colours in pages. Win/loss/series
  colours are `theme.WIN`, `LOSS`, `SERIES`.
- **Tables**: `kit.table(df, columns)`. Labels and number formats come from `kit.COLUMNS`; add
  new columns there, or pass `labels=` / `formats=` for one-off frames. Rows hold raw values and
  are formatted in the browser, so sorting stays numeric.
- **Reactivity**: a page builds its controls once and puts everything that depends on them in an
  `@ui.refreshable` function; controls write to a plain `state` dict and call `.refresh()`.
  Sliders and free-text fields refresh on the `change` event (release / blur), not on every tick.
- **Genders**: `players.gender` holds only the manual value. The loaders return the effective
  gender (manual, else inferred by `genders.infer`, computed on load and never stored), so an
  inference can never overwrite a manual choice.
- **Player links.** A name column becomes a link to that player when the frame given to `kit.table`
  also has the id column (`kit.PLAYER_LINKS`: partner → partner_id, opponent → opp_id, opp1 / opp2,
  player → player_id, and "opponents" with opp1 / opp2). So keep the id columns in frames you pass on.
  The link is the player's profile (`kit.profile_url`, `/player?id=`), which leaves the perspective alone.
  `/?player=<id>` sets the perspective on any page (`kit.player_url`, `kit.apply_query`); `kit.query` /
  `kit.query_ids` read other URL parameters (`/compare?with=`, `/whatif?a=&b=`, `/leaderboard?sort=&view=`,
  `/records?view=`, `/season?season=`).
- **Lists on a phone.** `kit.match_table` (matches) and `kit.stat_table` (a row per partner, opponent, month, ...)
  are one Quasar table that switches to its `grid` mode below `PHONE_PX`: the `item` slot draws a block per
  row, a "Sort by" picker replaces the header and a long list starts short (`ph-cap-…`). Prefer them to
  `kit.table` for anything with more columns than fit on a phone. What a block shows and is not a column goes
  in the row dict (`_m`, `_line`). Controls that take much room go in `with kit.phone_filters(...)`.
- **A tap on a match opens its detail** (`pages/match_detail.show(match_id, player_id)`): `kit.match_table` does
  this by itself, for the player its rows are about (`metrics.match_owner`). A link inside a row needs
  `@click.stop`. Its side and note go through `kit.set_annotation`, which keeps the cached data like a star does.
- **Remembered page state** goes through `kit.load_prefs(name, defaults)` / `kit.save_prefs(name, values)`
  (settings rows `ui_<name>`), not `app.storage.user`: online that storage is lost at every restart.
  `save_prefs` does not call `kit.refresh()`. Values of another type than the default are dropped on
  load, so changing a default's type retires old saved values safely.
- **Expected score vs win chance.** `rating.f` / the `expected` column is the formula's expected score
  and must stay as it is (SPEC §3). The chance to win is `rating.win_chance(d, k)` / the `win_chance`
  column; `win_expect` is the one "wins above expected" counts against (Settings chooses). New
  win-probability features use `win_chance`, never `expected`.
- **Performance ratings** are shown through `metrics.perf_text` or the `prf2` table format (they clamp
  the display to the rating scale); the player version only for `PLAYER_PERF_MIN_MATCHES` or more.
- **Small samples.** A "best", "worst", "nemesis" or similar needs a minimum number of matches
  (`metrics.NEMESIS_MIN_MATCHES`, `BEST_MONTH_MIN_MATCHES`); say "not enough matches yet" below it. The
  win % groups on Stats need `SPLIT_MIN_MATCHES` (add one with `add_split` in `metrics.stats`), the
  consistency `CONSISTENCY_MIN_MATCHES`.
- **"Met before" is by calendar and over all seasons** (`metrics.faced_before`): pass `metrics.stats` the
  player's whole table as `history`, or an opponent from an earlier season counts as new.
- **Match lists** are shown with `metrics.newest_first` (date first). Calculations keep `match_no`
  (rating-processing order), which is not the date order.
- **Rating conventions**: lower rating = stronger; in code "gain" is positive for an improvement;
  `matches.reported_change` is from the winners' side (≤ 0). The UI shows every rating delta as
  the change of the rating number (improvement = negative, green): give a gain column the `gain4`
  format (a change of the rating number gets `chg4`) and use `kit.change_text` / `kit.change_tone`
  for text, never `f"{gain:+.4f}"`.
- Jesse's house style: package folder, `pyproject.toml` + `pip install -e .`, `run.bat`,
  `python -m padel.main`, data in git-ignored `data/`, README written for Windows/PyCharm.
- Work on a branch and open a PR. A session may merge it when it is right, without asking (Jesse, 30 December
  2026): checked in a browser, unchanged since, checks green; then follow the deploy to the end. Jesse does not
  build or test on his PC at the moment but tries changes in the online app. A session cannot open that app (it
  is behind his Google sign-in), so say what to look at after the deploy.

## Add a migration

1. Change the model in `padel/db.py`.
2. `alembic revision --autogenerate -m "add matches.court"` (uses `DATABASE_URL` or the local
   SQLite file, which must be at the current head: start the app once first).
3. Open the new file in `padel/migrations/versions/`, give it the next number as revision id
   (`0002`, …) and file name, and check the operations. Use `op.batch_alter_table` for column
   changes and add a `server_default` when adding a NOT NULL column to a table with rows.
4. `pytest tests/test_migrations.py` (with `TEST_POSTGRES_URL` if you can): it fails when the
   migrations and the models disagree.

## Add a feature: worked example

"Show the win percentage per event type (tournament / league) on the Time page."

1. **Logic** in `padel/metrics.py`: `group_stats(t, "event_type")` already does it; if it needed
   new maths you would add a function there and a test in `tests/test_metrics.py`.
2. **Column labels**: `event_type` is in `kit.COLUMNS`; a new column would get a
   `"name": ("Label", "fmt", "help")` entry.
3. **Page** in `padel/pages/time_stats.py`, inside `_body(t)`:
   ```python
   theme.heading("By type")
   kit.table(metrics.group_stats(t, "event_type"), ["event_type", "matches", "wins", "losses", "win_pct", "net_gain"])
   ```
4. **Test**: `tests/test_app.py` already loads `/time` with the sample; add
   `await user.should_see("By type")` if the section matters.

A whole new page: add `padel/pages/x.py` with `render()`, add it to `ROUTES` in `main.py` and to
`theme.NAV` (a test checks the two agree), or to `DETAIL_ROUTES` when it is only reached from another page
(`/player`) and has no place in the menu. At 1251 px the menu has about 38 px left, so it is full: make a new
page a view of an existing one, or take an icon out. The four pages in `theme.NAV_NAMED` show their name in
the navigation on a wide screen; the rest are icons. Needs a new stored field? Model → migration →
loader in `db.py` → use it.

## Pitfalls

- **In a cell slot, `props.value` is the formatted value** ("–" for a missing one, which is truthy):
  read raw values from `props.row.<col>` (a link would otherwise point to "–").
- **The magnifying glass** in the top bar (`theme.search_button`) calls `theme.player_search`, which
  `padel.ui` sets to `open_player_search` (theme cannot import the kit: the kit imports theme). It picks
  from `Ctx.player_labels()` and opens `profile_url(id)`, the player's profile. On a phone Quasar shows the
  select's options in its own full-width view; in browser tests pick them by `role=option`.
- **Pages saved as one file** (`.mht` / `.mhtml`, a phone browser's "save page") are a MIME archive:
  `parser._text` takes the first HTML part out (as is, quoted-printable or base64), and every parse
  function reads through it. Both upload fields accept `kit.SAVED_PAGES`; Quasar's uploader drops any
  other file without a word, so they call `kit.upload_refused` (`on_rejected`) to say so.
- **My players** (`Ctx.mine`, `metrics.my_players`): everyone in a played match with me, me, and the players
  added with the star on their profile or Dashboard (`db.get_added_players` / `set_player_added`, a settings row;
  `merge_players` moves an added copy to the kept player). Nothing is stored for the rest: it is worked out
  on load. Outside it a name is grey: `kit.who(pid)` gives the class (`ph-other` in the theme), and every
  place that draws a player's name passes it (`_player_links` / the ranked table add `_who_<col>` / `_who`
  to the rows, the phone match list and the Dashboard header use it directly). A new place that shows a
  name must do the same. `Ctx.player_labels` lists my players first, so `kit.grey_others(select)` can grey
  the other options of a player picker with one index (NiceGUI numbers the options in order); use it on
  every new player picker. The Leaderboard's "Only my players" (`mine_only`, on by default) and the update
  run (`update_job(entries, mine)`) leave the others out. **A star changes my players only**: use
  `kit.set_my_player`, never `kit.refresh()`, which would throw away the leaderboard rows. In the Leaderboard
  a row's star (`kit.star_state`, `ranked_table(on_star=…)`) changes that row in place (`kit.set_star_rows`):
  drawing the list again would scroll back to the top. The stars are hidden until "Star players" (`starring`,
  remembered) adds `ph-starring` to the table; the theme then shows them small and faint, with a 32 px tap
  area (negative margins, so the rows keep their height).
- **A tap inside a table cell** (`$parent.$emit('x', …)` in a cell slot, `t.on("x", …)`) only arrives when the
  table has no `virtual-scroll`: that wraps the rows in another component. `kit.table` sets it, so take it off
  (`t.props(remove="virtual-scroll")`, see the pairs table on Scouting). The Python tests cannot see this.
- **The team report** (Scouting, tap a pair: `scouting._team_report`) is `metrics.team_report(ours, theirs)`:
  match tables of me and my partner against those of the opponents in the database (0, 1 or 2). Each match counts
  once per side and matches within a side are left out. `metrics.form_win_chance` is the ordinary win chance with
  form ratings filled in; someone without one counts with their rating, and it is None when neither opponent has one.
- **Table rows are copied when the table is made.** Anything a cell slot needs (`_id_<col>`, `_note`)
  must be in the row dicts before `ui.table(...)` is called; adding it afterwards silently does nothing.
- **Missing values sort last** through the table's own `:sort-method` (`kit._SORT_METHOD`): Quasar puts them first
  before it asks a column's `sort`, so a `:sort` on a column cannot do it.
- **Everybody at once is one long table** (`metrics.match_tables`, kept as `Ctx.tables()`): one row per match and
  player, the same rows as `player_table` (both use `_team_side` / `_player_row`), each player's matches together
  and in order. `metrics.summaries(t, by)` gives the leaderboard numbers per player or per pair in one go;
  `test_leaderboard.py` checks that it equals `group_stats`, `streaks`, `performance_offsets` and `consistency`,
  so a change in one of those needs the same change there. A new view over all players starts from
  `kit.with_tables(c, draw)`, never from a loop over `player_table` (that took 14 s).
- **Leaderboard rows are kept per player** (`Ctx.leaderboard(min_matches, only)`, `_leaderboards`): a row
  depends on that player alone, so only the players that can be shown (cutoff, my players, group) are
  computed, each once, until `refresh()`. Parts are put together with `metrics.finish_leaderboard`
  (namesakes, order); `metrics.leaderboard(..., finish=False)` gives a part.
- **Never do slow work while a page is being built.** NiceGUI gives up on a page that is not sent
  within 3 seconds. Slow work (more than `kit.QUICK_BUILD_PLAYERS` / `QUICK_BUILD_MATCHES`) shows a note, starts from a
  `ui.timer(0.05, build, once=True)` that awaits `run.io_bound(...)`, and refreshes when done. (A page's
  `render()` may be async and `main.py` awaits it, but only await quick things there.)
- **The Import button** runs the import (and the reload of the cached data) through `run.io_bound`:
  done in the event loop it froze the page for seconds with no sign the tap had landed. While it runs
  the button has Quasar's `loading` spinner, a status line says so, and a second tap does nothing
  (`busy`, also kept when the previews redraw). A notification says when it is done.
- **`theme.grid()` sets CSS variables, not `grid-template-columns`.** An inline grid template would beat
  the phone rule in the stylesheet (two tiles per row). Wide cards: `theme.grid(320)` keeps one per row
  on a phone. The same applies to nutrition if its `grid()` sets an inline template.
- **The CSS in `core/theme.py` is an f-string:** braces are doubled, colours come in as `{ACCENT}`.
- **Page order vs date order.** A player's list order (`seq`) can differ from the calendar (a league
  round played late). Never re-sort a player table by date for a calculation; see
  `metrics.sort_chronological` and `_merge_unlisted`.

- **Old import names in tests.** `tests/conftest.py` aliases `parser`, `rating`, `db`, `importer`
  and `metrics` to the `padel.*` modules so the original logic tests run unchanged. New code and
  new tests import from `padel`.
- **pandas NaN.** Missing values come out of the loaders as NaN, not None. Use `kit.is_set(v)`
  and `.fillna(False).astype(bool)` before boolean indexing on `mismatch` / `exclude`.
- **Icons** are Material Icons (the classic set). Material *Symbols* names such as `swords` or
  `monitoring` render as text or the wrong glyph.
- **Buttons with a custom colour** need `color=None`, otherwise Quasar's primary colour wins.
- **`app.storage.user`** (remembered player / seasons) needs the `storage_secret` passed in
  `main.py`; it only exists inside a page request.
- **NiceGUI versions.** Tested on 3.15 and 4.x. Uploads use the 3.x+ API (`e.file.read()`). On 3.15
  `test_hub_button_opens_the_hub_url` fails (on `main` too); it passes on 4.x.
- **User-fixture tests run no JavaScript.** They see labels and values, not table cells; assert
  on labels (or `.mark()` an element). Things done in a worker thread need `retries=`.
- **`db.get_engine(url)` caches engines per URL** and migrates on first use; tests that need a
  clean Postgres must pop the URL from `db._engines`.
- **Never commit a saved page, or anything else about real players.** A page names other people, with
  their ratings, the repository can be public, and git keeps every version, also after a delete. The
  fixtures hold made-up players: `python scripts/anonymise_page.py saved.html` makes one (names, numbers,
  places and links are replaced, every player's ratings move by one amount of their own, the rating
  changes stay KNLTB's). git ignores every .html except `tests/fixtures/made_up_*`, and
  `tests/test_fixtures_are_made_up.py` fails on a page with real players. No real names, member numbers
  or ratings in tests, docs, commit messages or pull requests either.
- **Merging to `main` deploys.** The workflow puts every merge online (after the tests pass, on
  SQLite and Postgres). Work on a branch; a pull request only runs the tests.
- **The repository must keep the name `padel`.** Google Cloud only lets a repository of that name deploy the app.
- **Online, the server's disk is temporary.** Each Cloud Run start begins from the image, so
  nothing written to disk survives a restart; keep what matters in the database. That includes
  `app.storage.user` (the remembered player and seasons): online it lives in the container's
  `.nicegui/` folder, so after a quiet spell the picker is back at "me" and all seasons.
- **Migrations run against real data online.** Every start runs `upgrade()` on the Neon
  database; a migration must be safe on a database that already holds all your matches.
- **Two rating page layouts.** `parser.parse_page` detects the match history page of profiel.knltb.nl
  (`is_history_page`, `ParsedPage.layout == "history"`), which replaced the old Rating tab (`"rating"`,
  still supported, as is its bare fragment). It shows a rating change only next to the logged-in player
  (none shown = 0): that one is used (turned to the owner's side); the owner's other changes are worked
  out from the owner's rating before the next match, in page order (`ParsedMatch.change_derived`). Never
  from the header's current rating (it lags behind the matches). League matches are in the chain like
  any other, except on pages saved before KNLTB took the ratings over (December 2026): there they showed
  the league's own rating and their change was not in the running one. `_league_shows_own_rating` tells
  them apart by the shown changes and sets `ParsedPage.league_own_rating`; then `owner_view` and the
  worked-out changes skip them. Your own page has no name/member number
  line: the owner is the player without a link in every match. The list shows 10 matches a page and
  only the page on screen is saved: the Import page puts pages of one player and season together
  (`parser.merge_history_pages`, `history_key`). A match not rated yet has no ratings; a later import
  fills them in (`importer._fill_ratings`). A match with no score, no winner and no walkover tag has not been
  processed by KNLTB yet (`parser.no_result_yet`; a walkover always shows its winner and the tag): it is
  left out (`page.pending`, an info line; the header's match count includes it) and comes in later with
  its score. One stored before that rule (a walkover without a winner, key ending `|wo`) is filled in by
  the page with the score (`_stored_without_result`, `ImportResult.n_filled`), not offered as a corrected score. Every season says "Huidige rating"; only the newest one is
  the current season.
- **The browser script** (`padel/browser/save_history.js`, offered on the Import page as a bookmark and
  as plain script) runs in the user's own browser on the match history page: it clicks through every
  season and page at a calm pace (1.5-3 s) and makes one file, one `<section class="padel-app-season"
  data-season=…>` with a copy of `<main>` per season. `parser.parse_file` turns it into one page per
  season. It reads only the page (no token, no API), so the app still never contacts the KNLTB site.
  **Chrome on Android does not run a long bookmark** (7,800 characters did nothing, 490 ran; characters
  were ruled out), so "Copy bookmark" gives `browser.loader(app_url)`: a short loader that sets
  `window.padelAppOptions.app` and adds a `<script>` from jsDelivr (this public repository), pinned to
  the deployed commit (`PADEL_COMMIT`, set by the deploy workflow) with an `integrity` hash of the file;
  locally, without that variable, it loads `@main` unchecked. Its `onerror` says so in a pop-up (a site
  that blocks outside scripts). The whole script (`browser.script`, "Copy script") is for the console;
  `browser.bookmarklet(app_url)` is that script on one line, used by the browser tests: every statement
  ends with `;` or `}`, no `%`; `tests/test_history_page.py` checks them with node when it is installed. Selectors it relies on:
  `main h3` in a `div.rounded-xl` card, `button[aria-label="Next Page"|"First Page"]`, season buttons
  in `main li` (the chosen one `.bg-white`; hidden on a phone, but there), "N gespeeld" in a `main dd`.
  An empty list means "still loading", except for a season without matches (`settled`).
- **More players in one run** ("More players" in the browser script). The script opens `/import?collect=1`
  (`import_data._collect`), where Jesse chooses "update my players" or a group and the days setting; the page
  posts the job to the KNLTB tab that opened it (`window.opener.postMessage`, to profiel.knltb.nl only) and
  closes. The job is made by `metrics.collect_entries` → `update_job` / `group_job`: per player the profile id
  ("" = you), `last` (newest match on their own imported pages), `seasons` ({season: "done" | "part"}) and
  `newest`. The script opens each player's match history in a same-origin iframe (checked on the real site:
  it loads and can be read) and reads: a season the app does not have, or has "part" of, in full; the newest
  "done" season from the top until a page has a match more than 14 days older than `last`
  (`data-partial="1"`); older "done" seasons not at all. "Stop" (and a page that fails) drops the season in
  progress: **a season is in the file whole, or down to the cut-off, or not at all**, otherwise a later
  update would stop above the gap. Group players without a link (`find`) are matched by name to the links on
  every page read. Then **the targeted look** (`via`, `metrics.roster_bridges`): stored players with a link who
  played a `find` player in what the category run read on MijnKNLTB, most recent meeting first; each is read
  from the top down to 14 days before the oldest day they met (`aim.until`), and no further once the players
  it is for are found (`aim.enough`); their matches are not in the file. Players imported in the last days
  (`recent`) are only read when that brings nothing new. Then **the wider search**: the partners and opponents met on the pages read (`met`, weighted 3 on a group
  player's page, 1 on a wider-search page) are read, most met first, newest `BRIDGE_SEASONS` (2) seasons
  only, into a scratch list: they only feed links, their matches are not in the file (they would become
  "imported" players and join every update). It stops at `BRIDGE_MAX` (40) or after `BRIDGE_DRY` (15) in a
  row without a find; `padelAppOptions.bridgeMax` / `bridgeDry` lower them for tests. profiel.knltb.nl has
  no player search and the tournament site never links to it: a match history is the only place a link is.
  The file has one `<section>` per player and season with its own `data-url` (`parser.parse_file`), and a
  `padel-app-note` meta the Import page shows (`parser.export_note`). `padelAppOptions.job` starts a job
  without the app (console, tests).
- **The KNLTB tab must stay on screen during a run**: a phone pauses a hidden tab, and three failed players in a
  row end the run. After "Send to padel app", stay until the Import button is there; after tapping it you can leave.
- **A partly read season** (`ParsedPage.partial`) is no "short page": the match count is info, no "Import
  anyway". Its matches continue the stored list order of the season (`importer._order_shift`); never store
  its places from 0. More than `MANY_FILES` seasons in one upload: the checks are made in a worker thread
  and kept with the file (`_check`), a line sums them up with the Import button right below it, and the season lines are folded
  away under the button (`_needs_answer`: only those with something to tick, fill in or fix stay in sight). Never
  put a list that grows with the number of players above that button. A preview's details are only built when it
  is opened.
- **My players who were never imported** (`metrics.never_imported` = `c.mine` minus the players in `c.seasons`, minus
  me; `new_players_job`, mode "new", in the shape of `group_job`): starred first, then most met. A player without a
  link is only in `find` when `stored_bridges` knows from the stored matches on whose page to look (`via`, at most
  `STORED_BRIDGES` each, never your own page): anyone else in `find` would start the wider search. A player whose
  history is empty brings no season, so the upload remembers them (`parser.players_without_matches` →
  `db.add_empty_histories`, a settings row, `EMPTY_HISTORY_DAYS`). For that the script writes a section with an empty
  `data-season` when the page has no seasons at all; a bookmark from before that only reports players whose page does
  list (empty) seasons.
- **Old matches are not news about others**: `metrics.old_news` takes the matches that are only on the pages of players
  imported for the first time, and were played before the previous import, out of what `players_news` gets.
- **`parser.parse_file` cuts the file up as text** and parses one season at a time. Never parse the whole file: 60
  players of 3 seasons took 350 MB that way (now about 50), and the server has 1 GiB.
- **The Dashboard is not the match history.** profiel.knltb.nl opens on `/dashboard`, which shows only the
  latest three matches and links to the full list ("Alle wedstrijden": `/wedstrijdgeschiedenis?sport=Padel`;
  another player's is `/profiel/<id>/wedstrijdgeschiedenis`). Started anywhere else, the script offers a
  button to that list; a bookmark stops when the page changes, so it is started again there. Say
  "profiel.knltb.nl" for this site in texts: MijnKNLTB (mijnknltb.toernooi.nl) is the tournament site.
- **Sending instead of downloading.** "Send to padel app" opens `/import?from=knltb` at the address the script
  was copied from (`const APP`, filled in by `browser.script(app_url)`; the browser is asked for it, because
  behind Google's sign-in the server does not know it). `receive_history.js` then posts `ready` to the
  profiel.knltb.nl tab (`window.opener.postMessage`), gets the file and gives it to the uploader, so it takes the
  same route as an upload and nothing is stored before Import is tapped. Both sides check the other's
  origin; keep it that way. It needs the link between the two tabs: a `Cross-Origin-Opener-Policy` on
  MijnKNLTB or on the app would cut it, and then "Download file" is the way. Never put the matches in a URL.
- **Testing the browser script without the site:** serve a page with the fixture's markup at the real
  address with Playwright's `route()`, run `browser.bookmarklet("http://localhost:8081")` on it at 390 px, and
  let the list be slow and empty while it loads.
- **No member numbers on the match history page** (only the owner's, in the header). Players carry
  their profile id (`players.profile_id`). `importer.resolve_players` finds the stored player by profile id,
  else by name (closest last rating among namesakes; never one with another profile id or member
  number) and gives the parsed player the stored member number, so the de-duplication key is the same
  as from an old page. It must run before any dedupe key of such a page is made: `count_new`,
  `score_conflicts` and `import_page` call it. **In the dedupe key a player is their member number, else
  `pid:<profile id>`, else `name:<name>`** (`ParsedPlayer.key`; migration 0007 moved stored keys from name
  to profile id, only where the stored key is exactly the old rule's). A player first seen there has no
  member number and keeps the profile id identity even if their own page later shows their number. A
  stored player known by name only (an old Rating page without their number, or a bookmark file from
  before the relative-link fix) keeps their name key in the preview (`ParsedPlayer.stored_key`, set by
  `resolve_players`); `import_page` then gives them the page's profile id and moves their stored matches
  to it (`_adopt_profile_ids` → `_rekey_matches`, which folds a match that then has another's key).
  `_get_or_create_player` never sets a profile id on such a player itself. You on someone else's page link to your own
  Dashboard, so you have no profile id there: you are found by name (and have a member number).
  **Links in a file from the browser script are relative** (`/profiel/<id>`; a page saved with Ctrl+S has
  them absolute): `_PROFILE_RE` takes both. `resolve_players` keeps every appearance of the page's owner
  in one group (name = owner's), because `count_new` (the preview) runs first and gives some of them a
  member number; split, the owner became a second player of your name. A parsed player without a
  profile id may still be a stored player that has one (found by name).
- **Players stored twice** by imports before those fixes (a name-only copy next to the same player with a
  member number or profile id) are listed on the Import page (`importer.find_doubles`) and merged when
  Jesse taps Merge (`importer.merge_players`): the copy's matches, page order, seasons, imports, notes and
  group places move to the kept player, a match that then has the key of a stored one is folded into it
  (`_fold_match`), and the copy is deleted. Never merged on its own (no migration): two name-only players,
  two with ids, or a pair that plays in one match may be two people. `importer.match_key` / `stored_key`
  build a key from stored rows by the same rule as `dedupe_key` / `ParsedPlayer.key`.
- **A group's roster is matched to players on load.** `group_roster` holds the registered
  players of a saved tournament category page (`parser.parse_category_page`, `importer.import_category`);
  the page has no member numbers and most of those players are not in `players` yet. `kit.ctx()` adds
  the matched ids to the group's `members` (`metrics.match_roster`); never store that link. A row from the
  category run (below) is found by `profile_guid` (= `players.profile_guid`), else `member_no`, else through
  a stored match (`_SharedMatches`: same day, the partner and both opponents fit = 2 votes, two of the three = 1;
  at least 2 and nobody else as many), else by name. Member numbers count there only when the player's own is
  known: the H2H link lists all four, not reliably in row order.
- **The category run on MijnKNLTB** (the bookmark on `mijnknltb.toernooi.nl`, `category()` in the script). On
  the page with the "Inschrijvingen" table it reads, for every registered player, with plain `fetch` of that
  site (no iframe, no clicking; 0.4-0.8 s between pages): their page in the tournament (`/sport/player.aspx`,
  which the site sends on to `/tournament/<id>/player/<n>`), the profile link there
  (`.page-subhead a[href*="/player-profile/"]`), `<profile>/tournaments` (the year marked
  `.page-nav__item--active`) and the year before it (`a.page-nav__link` to `/tournaments/<year>`), and the
  newest two `/leagues/<year>` pages, following "Wedstrijden van …" in every `.module--card` whose `.tag` says
  Padel. Tournament matches are kept only under an `h4.module-divider` "Onderdeel: Padel …" (the profile has
  tennis too). Another player's Rating tab is empty: no ratings here. The file: `<section
  class="padel-app-category">` (the page's body, links made absolute) and per player `<section
  class="padel-app-played" data-player=… data-name=… data-profile=…>` with the `div.match` blocks
  (`parser.parse_played` → `PlayedHistory`; doubles with a date and a result; their member number is the one in
  ≥ 80 % of their matches and only if no other is as frequent). Players are joined to the roster with
  `parser.player_key` (tournament id + player number, however the link is written). "Send to padel app" opens
  `/scouting?from=mijnknltb`, where `browser.receiver(id, browser.TOURNAMENT_SITE)` gives the file to the
  category uploader (it imports at once, as an upload does). Stored per roster row as `profile_guid`,
  `member_no` and `played` (JSON of `PlayedMatch.to_json`, migration 0008); a later file, or a page saved by
  hand, without a player's matches keeps the ones stored before (`import_category`). The fixture
  `made_up_category_bundle.html` is the made-up category page in this format; `test_fixtures_are_made_up`
  also checks the names in its matches.
- **The groups of the draw** (`groups.draws`, JSON, migration 0009). `parser.parse_draws` reads a group's page
  (`/tournament/<id>/draw/<n>`): teams from the standings table (heads "Spelers" and "Pt"; without it, a knock-out
  draw, nothing), matches with time and result from the `div.match` blocks (a bye has one side without links; one
  not played has no winner). The category run fetches every draw linked on the category page
  (`<section class="padel-app-draw">`); started on a draw page, the bookmark reads the groups in that page's menu
  or links only (`groupsOnly`). **A draw page arrives empty**: the standings and matches are two `form.js-async`
  (`…/GetStandings`, `…/GetMatchesContent`) that the site fills in afterwards; `fill` in the script does the same,
  and needs the `X-Requested-With` header (without it the answer is an empty page). With few groups the page has
  links instead of the menu; the draw's number is then only in the "Favoriet" button (`_draw_key`). Before the
  times are known a match has a round only (`DrawMatch.round`), and the page does not list them in that order. `importer.import_draws` finds the category by player keys (more than half must be registered
  there: a mixed group shares players with a men's one). `metrics.pool_view` / `pool_forecast`: every outcome of the
  open matches by its probability; order = wins, then the matches between equals, a circle shares its places
  (an assumption, not KNLTB's sets-and-games rule); a finished group keeps the page's order. The made-up page for
  tests is `tests/test_draw.draw_html`.
- **A new table** is picked up by `scripts/migrate_to_cloud.py` and by the backup automatically (they copy every
  model in `db.Base.metadata`, parents first); give it a primary key.
- **Round, category, club** of a match are read from the page's texts by `metrics.match_stage`, `match_category` /
  `match_class` and `match_club` / `club_names`; nothing is stored. A numbered round ("Ronde 2") is a group match, the
  knock-out rounds have names. The new match history page often gives no round: that is `STAGE_UNKNOWN`, never a
  guess. `metrics.match_minutes` drops lengths outside 15-240 minutes (clocks that were never stopped).
- **An event** (`metrics.with_editions`) is one name with less than 60 days between two matches; its key is the id of
  its first match, and `/events?match=<any match of it>` opens it (`&id=` for another player's side). Walkovers are not
  in the match table but do count for how far someone got (`metrics.walkovers_of`).
- **`matches.news_at`** (migration 0010) is when a match came in, or got its result or rating later. `import_page(now=)`
  sets it; everything of one tap on Import shares one moment. It stays empty for matches from before that column, and
  `metrics.latest_news` then finds nothing. What was seen is the setting `ui_news`.
- **An older schema in a test** (after `command.downgrade`) has not got the newest columns: select the columns you
  need, not whole models (`select(db.Match)` asks for all of them).
- **A sort order of its own for a text column**: put the key in the row as `_s_<col>` (`kit.stat_table(sort_keys=)`).
- **The game Glass & Glory** (repository Glass-Glory, a public page) gets its players from here. Its settings open `/game`
  (`pages/game.py`, a detail route; Settings links to it), which fetches `/game/players.json` and posts it to the tab that
  opened it, only to the game's own address (`GAME`; `GAME_ORIGIN` for trying it locally, with `VITE_PADEL=http://localhost:8081`
  on the game's side). The Google sign-in of this app is the login, so the route must never get a CORS header or leave IAP. When the
  tabs have lost each other (sign-in, a `Cross-Origin-Opener-Policy`), "Download as a file" is the way. What a player holds is in
  `game.people`, and in docs/REAL_PLAYERS.md there: change both sides, and the game keeps reading the old form. Never send a member
  number, profile id or match. Everybody goes along, also without a rating (`game.guesses`: the average of who they played
  with). Ids are keyed hashes (`game_secret`, a settings row made once: with another one careers in the game
  lose their people). The list with descriptions (`game.read_list`, an .xlsx with the player's id from `/player?id=`) is the settings
  row `game_said`, replaced by every upload; its words go along as they are and the game makes sense of them.
  `merge_players` moves them to the kept player.
- **Cold starts.** Online, the first request after a quiet spell starts the app (a few seconds,
  plus Neon waking up). Import-time work in `main.py` and the page modules makes that slower.
