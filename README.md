# Fieldhouse

Statistical analysis and player projections for the NBA and NFL, with real sportsbook prop lines compared against them. Built so any sport can be added.

## Run it

Needs Python 3.12+ and Node 20+.

```sh
cp .env.example .env
pip install -r backend/requirements.txt
cd frontend && npm ci && npm run build && cd ..
cd backend && uvicorn app.main:app --port 8000
```

Open http://localhost:8000. The first start downloads several seasons and trains the models, which takes about two minutes. No keys are needed, except for sportsbook lines; Kalshi's lines work without one.

With Docker and PostgreSQL: set `POSTGRES_PASSWORD` in `.env`, then `docker compose up --build`.

For interface work: run the backend, then `npm run dev` in `frontend`. API reference: `/api/docs`.


## Put it on a server

`render.yaml` sets everything up on [Render](https://render.com): the app, a 5 GB disk, a password in front of the whole site and automatic HTTPS.

1. Put this folder in a **private** GitHub repository.
2. On Render choose **New > Blueprint** and pick the repository.
3. Render asks for `SITE_PASSWORD` (12 characters or more; you sign in with it) and `PROPLINE_API_KEY`.
4. Press **Apply**. The first start downloads the seasons and trains the models. Each league appears when it is ready.

### Railway

1. On [Railway](https://railway.com) choose **New Project > GitHub Repository** and pick the repository. It finds the `Dockerfile` by itself.
2. Attach a volume to the service with the mount path `/data`.
3. On the service's **Variables** tab add `SITE_PASSWORD` (12 characters or more), `PROPLINE_API_KEY` and `ADMIN_TOKEN` (any long random text; it opens the feed controls). `start.sh` sets the rest. Deploy.
4. Under **Settings > Networking** press **Generate Domain**.

The site stays closed until `SITE_PASSWORD` is set. To open the feed controls under Settings, copy `ADMIN_TOKEN` from the service's **Environment** page on Render. Any other host works too if it can run the `Dockerfile` with 2 GB of memory and a disk; use the same settings as in `render.yaml`. Run one copy only, because the schedule and the SQLite file belong to one process.

## Data

| League | Source | Updates |
| --- | --- | --- |
| NBA | [sportsdataverse](https://github.com/sportsdataverse/sportsdataverse-data) releases: box scores, schedules, injury report | Daily, usually the next morning |
| NFL | [nflverse](https://github.com/nflverse/nflverse-data) releases: play-by-play, player stats, snaps, injuries, schedules | After each game day |
| Live scores | ESPN's public scoreboard, which is unofficial and may change | Every 3 minutes |

All are free. Check each source's terms before any commercial use. Team logos and player photos load from the leagues' and ESPN's media hosts and belong to their owners; if one cannot load, a plain team chip or initials appear.

Missing data is shown as missing. Not available from free sources, and labelled so in the app: individual defender matchups, on/off-court ratings, confirmed lineups, and NFL yards per route run for the current season (the participation file comes out after the season).

## How predictions are made

1. **Inputs.** For each player and category: a season average shrunk toward last season, recent form, expected playing time, what the opponent allows to that position, team-mates out or returning, home, rest, pace or implied team score. Every input uses earlier games only; a test enforces this.
2. **Model.** Each category in each league has its own model, the average of a Poisson regression and gradient-boosted trees.
3. **Probability.** A negative binomial distribution fitted to past misses, then calibrated on games the model had not seen.
4. **Selection.** A normal-line call needs at least 58%, a line that is close to a coin flip for that player, and a shift of at least 6 points from the player's own normal game. A high-floor call needs at least 80%. A type of call that hit clearly less often than claimed in back-testing is paused until a retrained model passes. Nothing else is published.
5. **Explanation.** Written by rules from the exact numbers used. Claude is optional and only rewrites those numbers as prose; text containing a figure not in the evidence is rejected.

Lines on the Predictions page come from the player's own level, not from a sportsbook, so a 65% probability there says nothing about whether a bet has value. Sportsbook lines have their own pages, described next.

**Record keeping.** Predictions and results are append-only, enforced by database triggers. If new data changes a view before the game, the old prediction is marked superseded and stays visible. Models retrain at most once a day, when new results arrive.

## Sportsbook lines

**Prop tracking** (`#/tracking`) lists every tracked player prop with all sportsbooks side by side, the best number for each side, the line's movement and the player's record at that line. Every player name opens the player's profile, which holds the same comparison next to averages, splits, game logs and results against the opponent.

DraftKings, FanDuel, BetMGM, Caesars, theScore Bet (formerly ESPN BET), bet365, Fanatics, BetRivers, Hard Rock Bet, Bovada, Underdog and PrizePicks have no odds API open to the public, and reading their sites would break their terms. Their lines arrive through the feeds below. Several feeds can run together: the app merges them into one prop per player and category, and keeps the freshest quote for each sportsbook.

| Feed | Key | Price (read 28 December 2026) | What it brings |
|---|---|---|---|
| [Kalshi](https://docs.kalshi.com/getting_started/quick_start_market_data) | none | Free | Kalshi's own player markets: NBA, NFL, NHL, WNBA. An exchange, not a sportsbook |
| [PropLine](https://prop-line.com/docs) | `PROPLINE_API_KEY` | Free: 1,000 requests a day, no card. Hobby $9 a month | DraftKings, FanDuel, BetMGM, BetRivers, Fanatics, Hard Rock Bet, theScore Bet, Pinnacle, Bovada, Underdog, PrizePicks and more. Caesars, bet365 and Circa need a plan of $39 a month or more. One request covers a whole league |
| [The Odds API](https://the-odds-api.com) | `THE_ODDS_API_KEY` | Free: 500 credits a month. Then $30, $59, $119 or $249 a month | Most US sportsbooks, no US bet365. Fanatics and Caesars need a paid plan. One credit per market per game, again for every ten sportsbooks |
| [SportsGameOdds](https://sportsgameodds.com/pricing) | `SPORTSGAMEODDS_API_KEY` | Free: 2,500 games a month, 9 sportsbooks. Then $99 or $299 a month | Up to 82 sportsbooks. One unit per game per update. Supplies opening lines |
| [ParlayAPI](https://parlay-api.com/docs) | `PARLAYAPI_API_KEY` | Free: 1,000 credits a month. Then from $5 a month | Most US sportsbooks and pick'em apps. Self-serve plans are for internal use only: showing the data to the public needs an agreement with them |
| [TheRundown](https://docs.therundown.io) | `THERUNDOWN_API_KEY` | Player lines start at $69 a month; commercial display at $249 | Major US sportsbooks, Pinnacle, bet365. The free plan has no player lines |

Looked into and left out: Pinnacle's own API (closed to the public since July 2025), OpticOdds, Sportradar and SportsDataIO (sold by contract), and odds-api.io (from $65 a month).

Kalshi was tested against its live service. The five feeds that need a key are built from their published documentation and tested against stand-in replies; run **Check connection** in Settings after entering a key.

Set the variable in `.env`, or open **Settings**, unlock it with the admin token and paste the key. A pasted key is encrypted in the database and never sent back to a browser. The encryption key is `ODDS_SECRET_KEY`, or a file created in `data/`. Settings also shows each feed's checks, errors, response times, usage and next update, and controls leagues, update frequency, a monthly limit and each sportsbook. Limited plans are spread over the day or month so they do not run out early.

**What is kept out of the comparison.** Pick'em apps (PrizePicks, Underdog, Sleeper and others) pay by the whole entry, so the odds most feeds print for them are placeholders; the app keeps their line, drops those odds and never calls them a best price. Kalshi's odds include its trading fee. Offshore sportsbooks are marked. A line not confirmed within `ODDS_MAX_AGE_MINUTES` is shown as stale and compared with nothing.

**How a price is judged.** The bookmaker's margin is removed using both sides, and the median across sportsbooks at the same line is the market's probability. The model gives its own probability at that exact line. A prop is listed as an opportunity only if all of these hold:

- at least one sportsbook prices it, not only an exchange
- the gap is larger than the model's usual lean in that category, so that one bias is not listed as fifty opportunities
- it still returns at least 2% on a cautious estimate, where that lean is removed and the market gets half the say with one or two sportsbooks at the line, up to 80% with five or more
- the line was confirmed within `ODDS_MAX_AGE_MINUTES`, and the game has not started
- the model is at least 4 points above the market, and the average return at the price is at least 3%
- the average return stays above zero when the market's view counts as much as the model's
- the category passed its back-test: 400 or more unseen games, better than a season average, and percentages within 3.5 points on average
- the gap is under 18 points, because larger ones usually mean missing news
- the player is not out or doubtful

Expected value is hidden for categories that fail the back-test. The thresholds are at the top of `backend/app/odds/value.py`.

**Limits.** The back-tests use past results, not past sportsbook lines, so they do not show that the model beats the market. That record starts from zero when a feed is connected and is kept under Historical performance. Line history also starts then, except for opening lines where the feed supplies them. A closing line counts only if it was confirmed within 60 minutes of the start. Players or markets that cannot be matched with certainty are shown without a projection, or left out and reported in Settings.

**Add a sportsbook.** Add one file to `backend/app/odds/books/` with its name, its kind and its id in each feed; it is picked up at the next start. **Add a feed.** Subclass `Provider` in `backend/app/odds/providers/` and list it in that folder's `__init__.py`. **Add markets for a sport.** Extend `LEAGUES` in `backend/app/odds/markets.py`.

This is a research tool. It takes no bets and guarantees nothing. Lines differ by state, and not every sportsbook operates everywhere. In the US, help with gambling is free at 1-800-GAMBLER.

## Add a sport

Open **Sports and data**, unlock it with the admin token, and choose **Add a sport**. Ten steps cover the league, data files, statistics, formulas, history, models, matchups and categories. WNBA, NHL and college basketball come with free sources already mapped. Others have their statistics defined and show “Integration incomplete” until a source is connected.

A source must be CSV, Parquet or JSON files over HTTPS with one row per game and one row per player per game. For a provider that needs a key or has its own format, write a module: subclass `SportModule` in `backend/app/sports/`, implement `sync`, `features` and `market_features`, read the key from `config.py`, and register the class in `core/registry.py`. `nba.py` and `nfl.py` are complete examples.

## Layout

```
backend/app/core/     shared engine: downloads, features, models, evidence, explanations, records
backend/app/sports/   one module per sport, plus declarative.py for sports added on screen
backend/app/odds/     sportsbook lines: feeds, sportsbooks, matching, value, records
backend/app/main.py   API
frontend/src/         React interface
```

## Tests

```sh
pip install -r backend/requirements-dev.txt
cd backend && python -m pytest
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/empty_db python -m pytest
```

## Before putting it online

Set a long `ADMIN_TOKEN`, use PostgreSQL, and serve it over HTTPS behind a reverse proxy. Run one server process, because the refresh schedule lives in it. Rate limiting is per IP address in memory. There are no user accounts: saved predictions belong to a browser.
