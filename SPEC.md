# Padel Stats: build spec (v0.1)

A personal app for analysing KNLTB padel matches and ratings. It is one of several apps that a personal "hub" (a separate launcher repo) will link to, alongside a food tracker (Streamlit + SQLite) and a .NET expenses app.

Owner: Jesse. UI language: **English**. Main user: Jesse, but the data model must support the match histories of any number of players, so Jesse can compare himself to others.

---

## 1. Tech choices

- **Python 3.12 + Streamlit**, same as the food tracker, so both can later become pages of one hub app.
- **SQLAlchemy 2.x**: SQLite locally and Postgres (Neon) in production, with the same code. The connection string comes from the `DATABASE_URL` environment variable, defaulting to `sqlite:///padel.db`.
- **pandas** for derived metrics and **plotly** for charts.
- **pytest** for tests.
- Core logic lives in plain Python modules with no Streamlit imports, so the UI can be swapped later: `parser.py`, `rating.py`, `metrics.py`, `db.py`. Streamlit only lives in `app.py` and `pages/`.
- **Standalone repo** (`JesseZwienenberg/padel`), with the app at the repo root. Every app gets its own repo; the separate `hub` repo is only a launcher that links to the apps. The padel app has its own database (a Neon project in production). Include a `requirements.txt` and a README with run instructions.
- Layout must be usable on a phone. Avoid very wide tables by default: use column presets and let the user add columns.

## 2. Data source: MijnKNLTB

- Player rating page: `https://mijnknltb.toernooi.nl/player-profile/{profileGuid}/Rating`
- The padel section is "KNLTB Padel DSS" with `RatingCode=9c3976b2-15cb-434d-a613-65f9bac9f9c1`. The tennis codes, such as `55d9ce5f-…`, are ignored.
- Each season has a snapshot GUID. The match list is loaded via AJAX from:
  `/player-profile/{profileGuid}/rating/{snapshotGuid}/RatingMatchList?RatingCode=9c3976b2-15cb-434d-a613-65f9bac9f9c1&ranktype=2`
- The page header contains: name, member number (e.g. 99000024), profile GUID, padel level ("speelsterkte") now and the next year's level (tooltip "Padel Dubbel: 5 vanaf 1-1-2027"), current rating, and per season the start rating, match count ("Wedstrijden"), end rating and total change.
- Numbers use a **Dutch decimal comma** ("5,4124"). Ratings have 4 decimals.
- **Lower rating = stronger.**
- Jesse attaches one real sample page in the build session. Save it to `tests/fixtures/` (since replaced by pages with made-up players). **Build the parser against that real sample; do not guess the format.** Support both the full saved page (with the list expanded) and the bare match-list fragment.
- **Important:** the match list only loads after clicking the arrow next to "Dubbel" in the Padel DSS section. A page saved before that contains only the summary, not the matches. If an uploaded file has a padel summary but no matches, show a clear message: "This page was saved without the match list. Open the Padel 'Dubbel' section, wait for the matches to appear, then save with Ctrl+S → 'Webpage, Complete'."
- Skip any non-padel matches if they appear (e.g. a tennis match).
- Fields expected per match (confirm against the sample): date, event/competition name, for all 4 players their name, profile link/ID and rating at the start of the match, set scores (including a super tiebreak, e.g. "10-8"), the winning team, and the rating change.

### Import behaviour
- The user uploads one or more saved HTML files. Show a preview of the parsed matches plus a validation report, then confirm.
- A match appears on several players' pages, so matches must be de-duplicated: use the source match ID if there is one, otherwise `(date, sorted player IDs per team, score)`.
- Re-importing must be idempotent and must **never overwrite manual annotations** (see §4).
- Validation on import:
  - The match count equals the header "Wedstrijden" for that season. A difference is a warning, not an error.
  - **Rating chain:** for the page owner, the start rating of match k+1 equals the start rating of match k minus the improvement in match k (to 4 decimals). Also use this to confirm the chronological order when several matches share a date.
  - The final rating equals the header end rating.
  - The reported change equals the formula's prediction (§3). Flag a mismatch rather than rejecting it.

## 3. Rating formula (reverse-engineered by Jesse; treat as ground truth)

From the **winning team's** perspective:

```
D  = avg rating of opponents − avg rating of own team
f(D) = 1 / (1 + exp(−0.9 · D))          # expected score of the winners
V  = games won − games lost by winners  # super tiebreak counts as one game, 1–0; clamp V to ≥ 0
raw = 0.5 · (f(D) − 0.5 − V/24)
```

- Winners: new = old + min(0, raw). Losers: new = old − min(0, raw). Winners never get worse and losers never get better: when raw > 0, nobody's rating changes.
- A negative change in the rating number is an improvement. **In the UI, always show "rating gained" as positive for an improvement.**
- The rating of female players gets an unknown constant `c` added before averaging. Store `c` in settings with a default of 0. It only matters when the teams have different numbers of women, which is rare. *(Later: one
  constant did not fit; it is now a per-team bonus by number of women, c1 / 2 or c2, see `rating.py`.)*
- Implement this as a pure function, e.g. `predict(team_a: [r1, r2], team_b: [r1, r2], sets: [(a, b), ...], genders=None, c=0) -> PredictedResult`, with unit tests.
- **Mismatch flag:** |reported − predicted| > 0.0002 means "check". It may be a gender-asymmetric match or a data issue.
- **The formula only applies from season "2025 - 2026" onward.** For older seasons, other players' history is imported and charted, but predicted changes, mismatch flags and formula-based metrics (performance, clamp effect, break-even margin, performance rating) are left empty. Store the cut-off season as a setting.
- **Estimating c:** once the user has marked genders on some flagged matches, solve for `c` (least squares over those matches) and show the estimate with the number of matches used.

### Derived per-team quantities (for every match, from team T's perspective)
- `E_T = f(opp_avg − own_avg)` is the expected score (pre-match favourite if > 0.5).
- `S_T` is the actual score on the same scale: 0.5 + V/24 for the winners (with the winners' clamped V), and 1 − that for the losers.
- **Performance** `perf_T = −0.5 · (E_T − S_T)` = how much better than expected the team did. It is positive for overperforming and *unclamped*, so it is the honest measure.
- **Official gain** `gain_T` is the clamped change, positive for an improvement.
- **Clamp effect** `clamp_T = perf_T − gain_T` is the part hidden by the "winners never worse, losers never better" rule. It is non-zero only when the favourite wins narrowly. It is negative for the winners (rating *saved*: they underperformed but lost nothing) and positive for the losers (rating *missed*: a good loss that earned nothing).
- **Break-even margin** `V* = 24 · (E_winner − 0.5)` is the number of games a favourite must win by before gaining anything.
- **Match performance rating:** clip S to [0.02, 0.98], let `D* = ln(S/(1−S)) / 0.9`, `team_perf = opp_avg − D*`, and `player_perf = own_rating + (team_perf − own_avg)`.
- **Period performance rating:** find the offset x (by bisection) such that Σ f(opp_avg_i − own_avg_i − x) = Σ S_i over the period. The period performance rating is mean(own_rating_i) + x.

## 4. Data model (suggested)

- `players`: id, profile_guid (unique, nullable), member_no, name, gender (nullable M/F, entered manually), notes
- `matches`: id, source_match_id (unique, nullable), dedupe_key (unique), date, season, event_name, event_type, score_text, sets (JSON), team1_p1/p2, team2_p1/p2 (FK to players), the start rating of each of those 4 players, winner (1/2), reported_change, source_order
- `player_seasons`: player_id, season, start_rating, end_rating, n_matches, level, next_level (from page headers)
- `imports`: id, filename, imported_at, owner player_id, season, n_matches, validation_report (JSON)
- `match_annotations` (kept separate so re-imports never touch it): match_id, player_id, side ('L'/'R', Jesse's own matches only), note, exclude flag
- `settings`: gender_constant c, the "me" player_id
- `level_boundaries`: year, level, max_rating (configurable; do not hardcode guessed values)

## 5. Derived match table (the core)

All analysis runs on one enriched DataFrame built from a chosen **player's perspective** (default: Jesse). One row per match, with these columns:

date, season, event, partner, partner_rating, opponents (names), opp1/opp2 rating, own_rating, team_avg, opp_avg, rating_diff (D), partner_minus_own, expected (E), result W/L, sets, games_won, games_lost, game_diff, sets_won/lost, three_setter, tiebreaks (7-6) won/lost, super_tiebreak won/lost, lost_first_set_but_won, bagels for/against, gain (official), predicted_gain, mismatch flag, performance (unclamped), clamp_effect, break_even_margin, upset (won with E < 0.5), bad_loss (lost with E > 0.5), match_perf_rating, side (if annotated), note.

Almost every feature is then sort + filter + group-by on this table.

## 6. Pages

1. **Import:** upload, preview, validation report, confirm. List the imported players and seasons.
2. **Dashboard:**
   - Current rating, level and next year's level, distance to the next level.
   - Season record and form (last 5/10 matches: W-L and net gain).
   - Rating chart: line plus one dot per match, coloured green for a win and red for a loss, with hover showing opponents, score and gain.
   - Current and longest win streak.
3. **Match explorer:**
   - Filters: result, date range/season, partner, opponent, event, side, mismatch flag, and a minimum/maximum for any numeric column. The user can sort any column and choose which columns to show.
   - **Preset views:** "Strongest teams I beat" (wins sorted by opp_avg, strongest first), "Biggest upsets" (wins by lowest E), "Worst losses" (losses by highest E), "Biggest gains", "Biggest drops", "Best performances", "Good losses that earned nothing" (highest positive clamp_effect), "Lucky escapes" (most negative clamp_effect), "Closest matches".
4. **Partners:** one row per partner with matches, W-L, win %, net gain, total and average performance, average partner rating, average team and opponent averages, average game diff, three-set and tiebreak record.
   - Split by "partner stronger than me" vs "weaker", with adjustable bins.
   - Split by side (L/R) for annotated matches.
5. **Opponents:** per opponent player and per opponent pair: record, net gain, average D, games won %. Highlight the "nemesis" (most net rating lost) and the "favourite opponent". Also show players Jesse beat who later became much stronger (using their ratings in later matches anywhere in the database).
6. **Records:** best win (strongest opponents beaten), biggest upset, biggest single gain and drop, best match performance rating, longest win streak, peak rating and date, most matches with one partner, most-faced opponent, total rating saved and total rating missed by the clamp rule.
7. **What-if calculator:**
   - Pick 4 players with autocomplete; each player's latest known rating is filled in and can be overridden. Optional genders.
   - Shows E, the break-even margin, and a grid of the gain/loss for every common scoreline (2-set results 6-0…7-6, and 3-setters including a super tiebreak).
8. **Compare:**
   - Jesse vs one or more players: overlaid rating-over-time chart and key stats side by side (win %, performance per match, average opponent strength, three-set/tiebreak record, form).
   - Common opponents: how each did against the same opponents.
   - Head-to-head: their matches against each other, and matches together as partners.
9. **Annotations:** quickly mark L/R for Jesse's matches (a fast list, ideally one tap per match), set player genders, and add notes.
10. **Data checks:** mismatched matches with predicted vs reported change, rating-chain breaks, the estimate of `c`.
11. **Time:** stats by month and season, a calendar heatmap of when matches were played, and best and worst months by performance.

## 7. Build order (MVP first; commit and push after each step)

1. Project skeleton, DB models, settings.
2. Parser and importer with validation, tested against the real fixtures.
3. `rating.py` (formula, derived quantities, period performance) with unit tests. **Check that predicted = reported for the sample matches** and report how many mismatch.
4. Derived match table (`metrics.py`) with tests for the tricky columns: super tiebreak, V clamp, comeback, three-setters.
5. Pages: Import → Dashboard → Match explorer with presets → Partners → Opponents → What-if.
6. Then: Records → Compare → Annotations → Data checks → Time.
7. Finish with a README (run locally, data import how-to, architecture) and `TODO.md` (what's left, known issues), so a later session can continue.

## 8. Definition of done (MVP)

- Importing the fixture files gives the right match count, rating chain checks pass, and the end rating matches the header.
- The formula reproduces the reported changes for all non-flagged matches.
- `pytest` passes and `streamlit run app.py` starts cleanly.
- The pages in step 5 work with the imported data, including on a narrow (phone) screen.

## 9. Notes

- The data contains other players' names. Never publish the app without a login, and never commit a saved page.
- Keep raw imported HTML out of the database; store only parsed data plus import metadata.
