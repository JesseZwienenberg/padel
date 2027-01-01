# Padel

A personal [NiceGUI](https://nicegui.io) app for analysing KNLTB padel matches and ratings from
saved MijnKNLTB pages: rating over time, a match explorer, a leaderboard, partners, opponents,
records, scouting of a tournament's players, a what-if calculator and data checks. It belongs to the same family as
[hub](https://github.com/JesseZwienenberg/hub) (which links to it) and
[nutrition](https://github.com/JesseZwienenberg/nutrition).

`SPEC.md` is the original specification. Its feature list (§5 and §6) still holds; its stack
section predates the move from Streamlit to NiceGUI.

> The app's database holds other players' names and ratings, and the app itself has no login: when it
> is hosted, access control is handled by the host, not by the app. None of that is in this repository:
> the pages in `tests/fixtures/` hold made-up players. Never commit a page you saved yourself.

---

## Setup (Windows, PyCharm-friendly)

From the project root, in a terminal:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
```

In PyCharm, set the interpreter to `.venv` and you're done. (`[dev]` adds pytest; leave it out if
you only want to run the app.)

## Running

```bat
python -m padel.main
```

Then open http://localhost:8081. Or double-click **`run.bat`**, which also opens the browser.
The hub's `run_all.py` starts it too.

| Environment variable | Purpose |
|---|---|
| `PADEL_PORT` | Port of the web server. Default `8081`. |
| `PADEL_DATA` | Folder for local data. Default `data/` in the project root. |
| `DATABASE_URL` | SQLAlchemy URL. Default: SQLite at `data/padel.db`. A Neon `postgres://…` URL works as is. |
| `PADEL_STORAGE_SECRET` | Signs the cookie that remembers the chosen player and seasons. Set a real secret when hosting. |
| `IDLE_MINUTES` | Online only: pause a tab after this many idle minutes (see below). Off when unset. |

## Tests

```bat
pytest
```

About 300 tests (a few more with Postgres): the parser, rating formula, importer and metrics against
saved pages with made-up players, the database migrations, and a smoke test of every page (NiceGUI's
`user` fixture, no browser needed).
To run the migration tests against Postgres as well, point `TEST_POSTGRES_URL` at an **empty
scratch database** (its tables are dropped):

```bat
set TEST_POSTGRES_URL=postgresql://user:password@localhost:5432/padel_test
pytest
```

---

## The online version

The app also runs online on Google Cloud Run, behind a Google sign-in, with its data on Neon.
**Every merge into `main` puts the new version online automatically**: GitHub runs the tests,
builds the container (`Dockerfile`) and deploys it (`.github/workflows/deploy.yml`). A pull
request only runs the tests. The one-time setup is described in the hub repo:
`deploy/GO_ONLINE.md`.

Online, the app starts with `python -m padel.serve`. That is the same app plus one safeguard: a
tab left alone for 20 minutes (`IDLE_MINUTES`) moves to a small "Paused" page, so a forgotten tab
doesn't keep the server running. One tap brings you back. On your PC nothing changes: `run.bat`
works as before.

**Copying your local data online.** Once, before the first deploy:

```bat
python scripts\migrate_to_cloud.py --target "postgresql://user:password@host/dbname"
```

It copies every table from `data/padel.db` into the target and prints the row counts before and
after; your local data is only read. Rows are matched on their key, so running it again later only
sends what is new. If the target already holds *different* data under the same keys, nothing is
written and the script says so: run it again with `--overwrite` (your local copy wins) or
`--keep-target`. `--dry-run` shows what would happen without saving anything.

To see what the online version does: the **Actions** tab of the repo on GitHub (a red cross means
the tests or the deploy failed, and nothing changed online), or the `padel` service in the Cloud
Run console (its **Logs** tab shows what the app printed).

---

## Where your data lives

Everything personal lives in the git-ignored `data/` folder: by default one SQLite file,
`data/padel.db`. Back it up by copying that folder.

Coming from the Streamlit version? Its `padel.db` sat in the project root. On first start the app
moves it to `data/padel.db` and keeps all matches and annotations.

The database schema is managed by [Alembic](https://alembic.sqlalchemy.org). Migrations run
automatically at startup, on SQLite and Postgres, so there is nothing to do by hand.

## Importing data

**With the bookmark, on a phone or a PC.** Once: copy the bookmark on the **Import** page ("Every season
and page in one go") and make a Chrome bookmark of it, named `psave`. Copy it from the online app if you
want to use it on your phone: it sends to the app it was copied from. Then, for every player:

1. Open the player's **Wedstrijdgeschiedenis** (match history) on profiel.knltb.nl, **Padel** tab. Your own:
   tap **Alle wedstrijden** on the Dashboard (the Dashboard itself shows only the latest matches; started
   there, the bookmark offers a button to the full list).
2. Start the bookmark. On a PC, click it. On an Android phone, tap the address bar, type `psave` and tap the
   suggestion with the star (Chrome does not run it from the bookmarks menu, and pressing Go searches
   instead). It goes through every season and page at a calm pace (a few seconds a page).
3. Tap **Send to padel app**: the Import page opens with what was read. **Download file** gives the same
   as a file to upload yourself, for when sending does not work.
4. Check the preview, then confirm. Each line is one season: player, season, matches, how many are new and
   whether every check passed. It opens to the full validation report, and opens by itself when something
   needs a look. With more than six seasons the total and the Import button come first; below them only the
   seasons that need an answer from you are listed, and the others are folded away.

It runs in your own browser, only reads the page and sends the matches to your own app, when you tap the
button. The bookmark itself is short (Chrome on Android does not run a long one): it loads the script
from this repository through jsDelivr, pinned to the version the app runs and checked by its hash, so
the browser runs exactly that file or shows that it could not. **Copy script** gives the whole script,
for the browser console on a PC. The app itself still never contacts the KNLTB site.

**More players at once.** Start the bookmark anywhere on profiel.knltb.nl (the Dashboard is fine) and tap
**More players**. The app opens and asks what to collect:

- *Update my players*: new matches of everyone you imported before. You first, then the players who are most
  often in your matches. Of each player only the pages that can hold new matches are read: the newest season
  from the top down to the last match the app has, and seasons the app does not have yet.
- *Starred players I never imported* and *Everyone I played with or against, never imported* (starred players
  included): the players *Update my players* skips, because their own match history was never brought in. Every
  season of each is read, the starred players first and then the ones you met most, so you can stop at any moment
  and have the most useful part. After importing that, start again for the rest. "Only players I met at least …
  times" shortens the second list; starred players are always read. A player without a known profile link is looked
  for on the pages of up to three players they played last. Someone whose match history turns out to be empty is
  left out for 30 days. From then on these players are part of *Update my players*, so those runs take longer. "What's new" does
  not count their old matches for who moved or passed whom.
- *A group* from Scouting (its page has a button that chooses the group for you): every player of the group.
  A player whose profile link the app does not know yet (a tournament page does not give it, and
  profiel.knltb.nl has no search: a link is only found next to a name in someone's match history) is read as
  soon as they turn up as partner or opponent on a page that is read. If the tournament page came in with the
  bookmark (see Scouting), the app knows whom each missing player played and when: the people among them with
  a link are read first, from their newest match down to the day they met, until the missing player turns up.
  When no group player is left to read and some are still missing, it looks further: it reads the newest two
  seasons of the partners and opponents it met, the ones met most often first, only to find links (their
  matches are not imported). It gives up after 40 of them, or after 15 in a row that found nobody; Stop ends
  it sooner.

"Leave out players imported in the last … days" (4 at first) skips whoever you brought in recently; 0 reads
everyone. In a group those players are still read when the others bring no new links. Tap **Start**, go back to
the KNLTB tab and keep it on screen: it reads one player after the other at the same calm pace. **Stop and keep
what was read** ends it early; a season that was only half read is left out, so nothing is ever half there. Then
**Send to padel app** and **Import**, as for one player. Importing is what makes a player count as up to date.
After an update of the app, copy the bookmark again: it loads exactly the version it was copied for.

**By hand, on a PC.** Choose **Padel** and the season, wait until the matches appear, save with Ctrl+S →
"Webpage, Complete" and upload the `.html` on the **Import** page. A page saved as one file (`.mht` or
`.mhtml`: "Webpage, Single File", or "save page" in a phone's browser) works as well. The list shows 10 matches a page and only
the page on screen is saved: click each page number below the list, save that page too, and upload the pages
together. Pages of the same player and season are put together into one; the preview says when a page is
missing. Pages saved from the old **Rating** tab (with the **Dubbel** list opened) and its bare
`RatingMatchList` fragment still work; the app tells the layouts apart.

Importing is idempotent. A match that appears on several players' pages is stored once, and
annotations (side, notes, exclusions, genders) are never touched by an import.

The table under the uploader lists every imported page, oldest first, with the day it was imported,
its last match, and "Newer elsewhere": matches of that player that arrived through other players'
pages since, which means their page is out of date. The link in the last column opens the player's
rating page on MijnKNLTB for you to save by hand; the app itself never contacts that site.

The match history page shows a rating change only next to the player who was logged in when it was
saved (no change shown means 0). The page owner's other changes are worked out from their rating
before the next match (the formula check then compares them with the formula, as before). League
matches count like any other since KNLTB took the ratings over (December 2026); on pages saved before
that they showed the league's own rating, which the app recognises and leaves out of the chain. The
newest match waits for a later page. A match the site has not rated yet is imported without ratings and
completed by a later page. A match the site lists without any score or result yet (not processed by KNLTB)
is left out, with a note in the preview; import the page again later and it comes in with its score. That
page also shows no
member numbers: its players are matched to the stored ones by their KNLTB profile (remembered after
the first import) and name, so matches already imported from old pages are recognised. A player without
a member number is told apart by their KNLTB profile, so two people of one name stay two. Players that
earlier imports stored twice (once by name only) are listed on the Import page with a Merge button: check
the names, untick any that are really two people, and merge. The link in
the overview opens the match history page for players whose profile is known, else the old Rating tab.

Special cases the preview handles:
- **A match without a date** (seen on one-set finals of "Xpress" tournaments) gets the date of the
  nearest dated match of the same event and is listed under "Dates" in the report.
- **A file with fewer matches than its header says** (cut off, or saved too early) is only imported
  after ticking "Import anyway".
- **A corrected score**: when a match on the page has the same date and players as a stored match but
  another score, and the stored score is no longer on the page, the preview says so. Tick "Update the
  stored score" to change the stored match in place (its side, note and exclusion are kept); without
  the tick the match is added next to the old one, as before.

Validation per file: match count vs the header, the owner's rating chain, the end rating vs the
header, and reported vs predicted change (from the cut-off season onward). Problems are warnings;
only an unreadable page blocks an import.

## The pages

The round icons at the top right (a menu button on a phone) lead to:

- **My players**: everyone who played a match with you, as partner or opponent, and anyone you add with
  the star on their profile or in the Leaderboard (tap it again to remove them). In the
  Leaderboard the stars stay out of sight until you turn on "Star players" above the list; then every name
  outside your players has a small, faint star, and a tap changes that row where it is, so you can go down
  the list. Everyone else is shown in
  grey all through the app, also in the player pickers and the search, which list your players first. The
  Leaderboard shows only your players unless you switch "Only my players" off, and "Update my players"
  (More players in the bookmark) only checks your players.
- **Leaderboard**: your players (or, with "Only my players" off, everyone) in one table, strongest rating first. Tap a column
  header to sort on any stat (the first tap puts the best first, a second tap turns the order round),
  and use the column picker to add more. The small number before each name is the rank on the column
  you sorted on; equal values share a rank. The player picker highlights that player's row, and when
  they are further down than the top 10 a copy of the row stays pinned under the header.
  - *How complete a row is.* A player whose own page was imported has a **full** history. Everyone
    else is tagged **partial**: only their matches against or with imported players are known, which is
    a biased sample. A rating older than 60 days is shown in grey. "Only full histories" hides the
    partial ones; the columns History, Coverage and Rating as of show the details.
  - *Filters.* Minimum matches (default 10), an optional rating cutoff, a group (see Scouting), gender,
    and "played since". Everything you set here, the columns and the sort order included, is remembered.
  - *Form rating* is the performance rating over the last 10 rated matches: the rating someone has
    been playing at lately. The all-time performance rating is still in the column picker.
  - *Pairs*, the second view (the buttons at the top): every pair over the matches they played together, at
    least 5 of them at first. "Team perf. rating" is the average rating they played at, so the pair on top
    played the strongest padel. Filters: men / women / mixed, a group, played since, only my players.
  - *Head-to-head*, the third view: a grid with everyone's record against everyone, or as partners, for the
    8 to 24 of my players (or of a group) who met each other most. Tap a record for the matches.
  - On a phone the filters and the columns fold away behind one button.
- **Match explorer**: preset views, filters (result, dates, partner, opponent, event, side,
  'check' flag, min/max of any numeric column) and a column picker. Tap a column header to sort. The
  view and its columns are remembered.
- **A match**: tap one in any list for its detail: the four players' ratings before and after, how the rating
  change comes about step by step, what every other score would have done, and your side and note.
- **A player**: a name anywhere, or the magnifying glass, opens their profile: rating, level, record and form,
  your record against and with them, the rating chart, their partners and latest matches. "See every page for
  this player" shows the other pages from their side.
- **Compare**: rating over time and key stats side by side (a dot marks the better value on each
  line), common opponents and head-to-head. "What if I play them?" opens the calculator with the
  players filled in. `/compare?with=<player id>` opens with that player.
- **Dashboard**: current rating with the period's change, level (with the distance to the neighbouring
  levels: exact for a boundary entered in Settings, otherwise an estimate), the record of the season
  (or of the last 12 months while the new season has fewer than five matches), the last 10, the rating
  chart and the latest matches.
- **What's new**, on top of your Dashboard after an import that brought matches: your new matches and what they did
  to your rating, records you set, your place among your players, who you passed and who passed you, and which of
  your players moved most. Imports within six hours count as one. "Got it" puts it away until the next import; it
  only knows imports made since this was added.
- **Tournaments**: every tournament and league you played, side by side: how far you got, your record and the rating
  change. Tap one for its story: rating before and after, best win, time on court, and the matches in order, per
  category when you played two. Tournaments of which KNLTB's page gives no rounds say "Round not known".
- **Scouting**: groups of players. The quickest way to make one is from a tournament: on MijnKNLTB open
  the tournament, go to *Onderdelen* and click your category (the page with the list *Inschrijvingen*; it
  exists before the schedule does). Start the bookmark there and tap **Send to padel app**: the category
  becomes a group with its registered teams. The bookmark also reads, for every registered player, the padel
  matches on their MijnKNLTB profile (tournaments of this year and last, padel leagues of the last two
  seasons; no ratings, MijnKNLTB only shows those to the player), about a minute for a whole category. The
  app uses them to find each player in your data through a match you already have (also when their name is
  written differently, and telling two people of one name apart), and to look in the right places when the
  group is collected on profiel.knltb.nl. Saving the page by hand and uploading it still works, without
  those matches. Per player the roster shows whether their own rating page is imported, when, and
  whether it is out of date, with a link to open their page yourself (the app never contacts
  MijnKNLTB). Do it again when more teams have registered: the group is updated.
  Once the draw is made, the bookmark also brings the groups of the category (Groep A, B, ...): *My group* then
  shows every team's chance to win it and to end in the first two (on the ratings and on form), your win chance
  against each, and the schedule with the results (the rounds, as long as there are no dates). To update only the groups, start the bookmark on the page of a
  group (a few seconds), or save that page and upload it. "Teams
  against me" puts every registered team against you and your partner: win chance, the win chance on form
  (everyone's form rating, over their last 10 rated matches, in place of their rating), the rating gap between
  the two of them, and what a normal win or loss would do to your rating. Tap a pair for the *team report*: who
  is the weaker one, their record together and how they play as a pair compared with their ratings, your and
  your partner's earlier meetings with them, common opponents, and their latest matches. A group can also be made by hand (your club,
  people you know) by picking players or pasting names; then "Pairs against me" lists the pairs in the
  group who have played together.
- **Partners**, **Opponents**, **Records**, **Time**: the aggregations of SPEC §6. Records has the
  bests and the low points; Opponents shows each opponent's rating when you last met and now.
  The second view of Records, *Everyone*, has the best five of each record among my players, a group or the
  whole database, over all seasons or one. Of players whose own page is not imported only some matches are
  known, so their streaks and totals can be incomplete.
- **Season review**: one season of a player on a page: record, rating, highlights, partners and opponents, the
  change per month, and all key stats next to the season before.
- **Stats**: averages, medians and totals over the chosen matches, each with your place among the
  leaderboard's players ("5th of 68") where there is a leaderboard column for it.
  "By rating gap" and "By situation" split the win % and the performance: clear favourite, about even
  or clear underdog; first match of the day or later; new or familiar opponents; even or uneven pairs.
  "By round", "By category" and "By match length" do the same for group and knock-out matches, men's and mixed, and
  short and long matches, and "By club" is a table of where you played. The length is only on pages of the old
  MijnKNLTB site, so newer matches have none. A group shows from 5 matches.
- **What-if calculator**: expected score, win chance, break-even margin and the rating change per
  scoreline. `/whatif?a=<id>,<id>&b=<id>,<id>` fills the players in.
- **Annotations**: side (L/R) per match, player genders, notes and exclusions. Saved as you tap.
  Genders are inferred from the draws (HD / Heren = man, DD / Dames = woman, the partner in a
  mixed GD draw is the opposite); a gender you set by hand always wins and is never overwritten.
- **Import**, **Data checks**, **Settings**.

### Glass & Glory

The game [Glass & Glory](https://jessezwienenberg.github.io/Glass-Glory/) can have your players as opponents and partners. In
the game open Settings, *Players*, and tap **Get my players**: this app opens at its page for the game (also under Settings here),
and **Send to Glass & Glory** sends them to the tab you came from. They stay on that phone or PC. Do it again when ratings have
changed. If sending does not work, **Download as a file** and open that in the game.

Everyone in the database goes along, also players you never met (or choose *Only my players*). Someone without a rating gets the
average of the people they played with.

With each player go their name, rating, gender and the partners they play with most; no member numbers and no matches. On the same
page you can upload an Excel file with how some of them look and play: columns *Player* (the number in the address of their profile,
`/player?id=12`), *Description*, *Traits*, *Side* and *Other*. You see the names before you save. A new upload replaces the whole
list. It is stored in the database, so it is in the backup too.

### Backup

Settings has **Download a backup**: everything in the app as one file, `padel-backup-<date>.db`. Your notes, sides,
stars and hand-set genders are only in the app, so make one now and then. It has other players' names and ratings
in it: keep it to yourself.

The file is a complete padel database. To put it back:

- **On your PC**: close the app, rename the file to `padel.db` and put it in the `data` folder (keep the old one
  under another name).
- **Online**: into an empty database, with
  `python scripts/migrate_to_cloud.py --source sqlite:///C:/path/to/padel-backup-2026-12-25.db --target <DATABASE_URL>`.
  Into the database you already have, add `--dry-run` first to see what would change. `--overwrite` makes the
  backup win where both have a row; matches that came in after the backup stay.

The player picker at the top of the analysis pages chooses whose matches you look at (`/?player=<id>` does the
same); on someone else's Dashboard, "Compare with me" and "Back to me" take you on. A player's name in any
table links to their profile (`/player?id=<id>`) and leaves that choice alone. The choice, the season filter and the settings of the
leaderboard, explorer, Compare and Scouting are stored in the database (the `ui_…` rows of the
settings table), so they survive a restart online and follow you from PC to phone. On a phone the match lists
and the Partners, Opponents and Time tables become lists with a "Sort by" picker (turn the phone and they are
tables again); other wide tables scroll sideways inside their card with the first column pinned.

## Project layout

```
padel/
├─ padel/              the app
│  ├─ main.py          entry point: registers the pages, runs migrations, starts NiceGUI
│  ├─ serve.py         startup for the online version (main.py + idle safeguard)
│  ├─ parser.py        saved HTML -> ParsedPage / ParsedMatch      (bs4, no DB, no UI)
│  ├─ rating.py        the rating formula and derived quantities   (pure functions)
│  ├─ importer.py      validation, de-duplication, idempotent import
│  ├─ db.py            SQLAlchemy 2 models, settings, DataFrame loaders
│  ├─ backup.py        everything as one SQLite file (the button in Settings)
│  ├─ metrics.py       the derived match table + all aggregations  (pandas only)
│  ├─ ui.py            shared NiceGUI helpers: data context, pickers, tables, charts
│  ├─ core/            config (paths, env vars), theme (look + page shell), db (migration runner)
│  ├─ pages/           one file per page, each with a render() function
│  └─ migrations/      Alembic: env.py and versions/
├─ tests/              pytest; tests/fixtures/ holds saved pages with made-up players
├─ scripts/            migrate_to_cloud.py: copy the local database online
│                      anonymise_page.py: saved page -> test page with made-up players
├─ .github/workflows/deploy.yml   tests every PR; deploys every merge to main
├─ Dockerfile          the container Cloud Run runs
├─ data/               local SQLite (git-ignored, made on first run)
├─ alembic.ini         for the alembic command line only
├─ run.bat             Windows double-click launcher
└─ pyproject.toml      editable install (pip install -e .)
```

Only `main.py`, `ui.py`, `core/theme.py` and `pages/` import NiceGUI. `CLAUDE.md` explains the
conventions and how to add a feature or a migration.

**The derived match table.** `metrics.player_table(raw, player_id, …)` returns one row per match
from one player's perspective (default: "me"), with every column listed in SPEC §5. Every page is
sort + filter + group-by on that table.

**Conventions**
- Lower rating = stronger. The UI shows every rating delta (change, net change, performance,
  clamp effect, what-if) as the change of the rating number, so an improvement is negative and
  green, a setback positive and red; the same direction as the rating itself. Internally
  (`rating.py`, `metrics.py`) a "gain" stays positive for an improvement; `kit.table`'s `gain4`
  format and `metrics.change_text` turn it around for display.
- **Expected score is not win chance.** The formula's E predicts the game margin (50% + margin / 24).
  The chance to win the match uses the same curve with a steeper slope k (`rating.win_chance`,
  default 1.65, fitted on the author's 889 rated matches): favourites "expected 55-60%" won 68% of
  the time. "Wins above expected" counts against the win chance. Data checks shows the fit and a
  calibration table and can refit k; Settings holds k and a switch that puts "wins above expected"
  back on the expected score.
- **Performance ratings stay on the rating scale.** One match with a 6-0 set can "play at" -0.8 or
  11.9; such a value is shown as "≤ 1.00" / "≥ 9.00". The player performance rating is only shown for
  five or more matches. The calculation itself is unchanged (`metrics.perf_text`,
  `metrics.PLAYER_PERF_MIN_MATCHES`).
- `matches.reported_change` is stored from the *winners'* perspective (≤ 0, change of the rating
  number); the losers get the opposite.
- The formula only applies from the season in Settings (default `2025 - 2026`). Older seasons are
  stored and charted, but predicted gain, mismatch, performance, clamp effect, break-even margin
  and the performance ratings stay empty.
- Performance ratings (lower = better) all come from one offset x, the shift of the team's average
  at which the results would have been exactly as expected (`rating.match_performance_offset` per
  match, `rating.period_performance_offset` over a period): **performance rating** = own rating + x
  (shared equally by both players), **player performance rating** = own rating + 2x (the partner is
  assumed to have played at their rating), **team performance rating** = team average + x.

## What the real sample taught the parser

- There is **no source match id** on the page, so matches are de-duplicated on
  `(date, sorted member numbers per team, score)`.
- Players link to event-local ids. The global id is the **member number** from the H2H link
  (`T1P1MemberID…`). That link does not always list the teams in row order (2 of 62 matches in
  the sample), so member numbers are matched to names using the other matches on the page.
- Some matches have **no date** on the page (one-set finals of an "Xpress" tournament). They get the
  date of the nearest dated match of the same event (`matches.date_inferred`), and the importer puts
  same-date matches in the order that fits the rating chain.
- A player's own list order is kept even when a newer match of theirs arrives from someone else's
  page: that match is slotted in where the rating chain fits (`metrics._merge_unlisted`). A league
  round played late is processed in round order, so a date sort would break the chain.
- The list is newest first **in rating-processing order**, which is not strictly by date when a
  tournament and a league round overlap. That order is stored per player and used for the chain.
- **Walkovers** have no ratings, score or change. They count towards the header "Wedstrijden"
  (62 = 58 played + 4 walkovers), are stored, and are left out of the analysis.
- The header start rating (9.0000) is not the rating at the first match (6.3000); this is shown
  as information, not as an error.
- The season label comes from the active tab; the sample's "2025 - 2026" holds matches from 2026.

Result on the sample: 62 matches, the rating chain is unbroken, the end rating equals the header
(5.7310), and the formula reproduces all 58 reported changes. The players and the level of the ratings are
made up (`scripts/anonymise_page.py`); the rating changes are KNLTB's own.
