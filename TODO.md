# TODO / known issues

The app is online (Cloud Run + Neon, behind Google sign-in); see README. The ideas of the November 2026
review are built, except importing a whole folder (N3), which turned out not to be needed.

## Open

- **Browser-level tests.** The page tests run no JavaScript, so table slots (player links, the leaderboard's
  name cell, the list rows on a phone) and layouts are only checked by hand in a headless browser.
- **Some wide tables still scroll sideways on a phone**: the Leaderboard and its views (on purpose: the names
  stay in view), Compare's common opponents, the tables on Scouting, Data checks and "By side" on Stats.
  `kit.stat_table` would turn the last ones into lists.

## Known limits

- **What the new KNLTB page leaves out.** profiel.knltb.nl gives no match length, and often no round for a
  tournament match: those are left out of "By match length" and shown as "Round not known". The tournament's own
  pages on MijnKNLTB may have them (not checked); the category run does not read them.
- **"What's new" starts with the first import after 25 December 2026** (`matches.news_at` is empty for what was stored
  before). A match that gets its rating in a later import counts as news up to 60 days after it was played.
- **Records for everyone and the pair leaderboard** count the matches in the database. Of a player without an
  own imported page only the matches with or against imported players are there, so a streak or a total of theirs
  can be wrong; both views say so or can be cut to a group.
- **Two matches between the same two pairs on one day with the same score** share a de-duplication
  key and are stored once (the key is date + players + score; the page has no match id).
- **Dateless matches** get the date of the nearest dated match of the same event. A dateless match of
  an event without any dated match on the page is still skipped (and listed under "Skipped entries").
  Three such matches on two of the author's pages ("Ronde" matches, not one-set finals) have not been
  seen as HTML; check their match count after re-importing.
- **Ratings that change without a match.** On a few pages the rating jumps between two matches while
  the page has as many matches as its header counts. Data checks lists these apart from real chain
  breaks; the cause (a correction, or a match the site does not list) is unknown.
- **Level boundaries are estimates** from the imported headers (`metrics.estimate_level_boundaries`),
  using today's ratings while the level was set on a reference date. Boundaries entered in Settings
  take precedence, per boundary.
- **Tournament rosters** saved by hand are matched by name (the category page has no member numbers); two
  players of one name are told apart by the rating on the list. Read with the bookmark, a player is found by
  their MijnKNLTB profile or member number, or through a stored match they played (same day, partner and
  opponents). The groups are read (checked on the real site for a tournament without dates yet, and
  on the page of a finished one), the knock-out draw is not.
- **The category run on MijnKNLTB** was built against the real pages (their markup was looked at in the
  browser, and four players' profiles were read the same way in 6 seconds) and tested end to end against a
  stand-in; a whole run of the finished bookmark on the real site has not been watched yet. On
  profiel.knltb.nl the targeted look still finds the missing player by name: a name written otherwise there
  than on MijnKNLTB is not found that way (the match's date and the others in it could tell).
- **The win-chance slope** (1.65) is a one-parameter fit on one region's results; refit it on Data
  checks when the database has grown. It is offered from 300 rated matches.
- **Member numbers** are assigned team-wise from the H2H link. If the link ever swaps the two players
  *within* a team for players who appear only once, their numbers would be swapped. Data checks would
  not catch that; a second page with those players would create a duplicate player.
- Players without a member number are matched by name.
- The data context is cached in memory per database and cleared on every write. With several server
  processes (not the case today) each would keep its own cache.

- **More players in one run** was tested against a stand-in for profiel.knltb.nl (several players, seasons,
  pages, a stop halfway) and, for the one thing that could not be faked, on the real site: a match history
  opened inside another page of the site loads and can be read. A whole run on the real site has not been
  watched yet. A group player is found by name on profiel.knltb.nl: two people of one name can be mixed up. The wider
  search (partners and opponents, at most 40, newest two seasons) can still miss someone who only played
  people outside that circle, or only in older seasons.
- **Players never imported** (More players): only run against a stand-in so far. Not known: what the match history of
  someone without padel matches looks like on the real site (the app takes "no matches and no count" as empty), and
  how long a run over dozens of players with all their seasons takes there.
- **Match history page (profiel.knltb.nl)**: seen as another player's page, the author's own (page 1 of 2)
  and, live in the browser, three seasons (6, 24, 12 matches) through the browser script. Not seen
  yet: a retirement (the team that gave up is taken to be the losing one), league team names (not on
  the page). A file from the browser script has not yet gone through the app end to end on real data
  (the tests build one from the saved pages); check the first one.
- **The bookmark on a phone and "Send to padel app"** were built against a replica of the page at phone size
  in Chrome, not yet tried on a real Android phone, on the live site or through Google's sign-in (a page
  that moves to another site and back works in the replica). If the app's Import page keeps waiting, the
  site cuts the link between the two tabs: use "Download file".
- **The browser script depends on the page's markup** (card and button selectors, see CLAUDE.md). If
  the site changes, it stops with a message in the corner of the page; fix the selectors in
  `padel/browser/save_history.js`.
- **League matches on old pages.** Until KNLTB took the ratings over (December 2026) a league match
  showed the league's own rating (the author's from before the season, 0.24 above his tournament
  matches) and its change was not in the running rating. Now it is in the chain like any other. The
  parser tells the two apart by the shown changes (`parser._league_shows_own_rating`). League matches
  imported from old pages are stored with the old league rating, so a rating chart can jump there.
- **KNLTB recalculated the ratings** when it took them over: a re-import shows other ratings for
  matches already stored, and an import only fills in missing ratings, never replaces stored ones.
- **The header's current rating lags**: on the author's page it was 0.0268 behind his matches (on the
  other page it matched). It is shown as "End rating" info, never used for a change.
- **Worked-out changes** (match history page) follow the page order within a day; a wrong order or a
  rating jump without a match ends up in a match's change and shows as a formula "check". They come
  from ratings rounded to 4 decimals, so can be 0.0001 off the site's number; a value already stored
  is never replaced by one from another page. "No change shown" is read as 0 for the logged-in player
  (seen twice, both fit the formula).
- **Players first seen on the match history page** have no member number: the dedupe key uses their
  KNLTB profile id. If their own page later shows their number it is not stored (that would change the
  keys of their stored matches). A player whose stored matches were keyed by a name they no longer
  have (renamed before migration 0007) keeps those keys, so a re-import adds those matches again.

## Formula
- Gender inference (`padel/genders.py`) knows HD/DD/GD, Heren/Dames/Gemengd. Open categories
  ("(4D)", "D5") give nothing; a player seen in both men's and women's draws gets nothing.
- Gender: the team with more women gets a bonus on its average by the pairing of women
  (`rating.gender_bonus`): c1 / 2 for 1 v 0, c2 for 2 v 0, c3 / 2 for 2 v 1. Data checks estimates each
  from its own matches: the median of the per-match fits over all rated matches with four known
  genders, flagged or not.
  Jesse's data, 18 November 2026: c1 = 1.6 (8 matches to 4 decimals), c2 = 1.4 (3), c3 = 1.6 (one 2 v 1
  to 4 decimals, one clamped 1 v 2 that needs c3 >= 1.55). The per-team model (2 v 1 = c2 - c1/2 =
  0.6 on the average) failed. c3 equals c1 so far: maybe the rule is "one woman more: 0.8, two more:
  1.4"; kept separate until more 2 v 1 matches confirm it. c3 is not saved in the author's database, so
  it falls back to c1 (Data checks says so on the tile).
  One 1 v 0 match (30-05-2026, a league match with a player at exactly 9.0000) only fits with no
  bonus: a cap at 9.0, a default rating for new players, or a wrong gender? It is the only one of 889
  rated matches the formula does not reproduce.
- Super tiebreak = any set where a side has 10 or more games.
- Retirements (`rating.completions`): the rest of the match counts as lost by the retiring team (set
  in progress to 6-x / 7-5 / 7-6, further sets 6-0). Confirmed on two league matches. A third set can
  be a full set or a super tiebreak: the one closest to the reported change is used, else the full
  set. The page tags the retiring team's row "Opgave"; that is stored in `matches.retired`. Matches
  imported before it was read have NULL and fall back to the score. Re-importing a page fills in the
  tag.
- `expected` (E), `win_chance`, `upset` and `bad_loss` are filled for all seasons; the other formula
  columns only from the cut-off season.
