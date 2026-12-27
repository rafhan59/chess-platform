# Chessly: live chess with a friend (Django + Channels)

Create a game, send the link, play live. The server (python-chess) is the only judge of
legal moves and results; PostgreSQL is the permanent record; Redis carries live messages
between server processes.

> **Status: Phase 1 + first milestone.** Two browsers, one invitation link, live legal moves,
> reconnect after a server restart, running clocks with loss on time. Draw offers, history, statistics, browser caching,
> admin tooling and production hardening come in later phases (see the checklist below).
> This is **not production-ready yet**.

## Architecture

```
Player A browser ──WebSocket──► Django Channels consumer (games/consumers.py)
                                   │  who is this? → session cookie → Player (never from the payload)
                                   ▼
                     Game service (games/services.py) + python-chess (games/rules.py)
                                   │  lock game row, check seat/turn/ply, validate, save Move
                                   ▼
                 PostgreSQL (moves, results, room state)   Redis (channel layer)
                                   │                               │
                                   └──── broadcast move_made ──────┘
                                                   ▼
                                         Player B browser (and A)
```

### How one move travels
1. A drags a piece. `static/js/game.js` checks it with chess.js only to draw hints, then sends
   `{"type":"move","uci":"e2e4","ply":0,"request_id":"…"}`.
2. `GameConsumer` checks size, rate and shape, then calls `services.make_move`.
3. `make_move` opens a transaction and `SELECT … FOR UPDATE`s the game row. It checks: you hold a
   seat, the game is active, `ply` matches the current position version (stale boards are
   rejected), it is your colour's turn, and python-chess says the move is legal. It writes the
   `Move` (unique per game+ply and per request id), bumps `ply`, and detects automatic endings.
4. After commit, the consumer sends `move_made` with the new FEN, SAN list and status to the
   game's Channels group. Redis delivers it to every worker that has one of the two players.
5. Both boards redraw from the server's FEN. If the server rejected the move, the mover's board
   rolls back to the last confirmed position.

## Project layout

| Path | Purpose |
|---|---|
| `config/settings/{base,dev,test,prod}.py` | Settings; secrets and URLs from env vars |
| `config/asgi.py` | HTTP → Django, WebSocket → Channels (Origin check + session auth) |
| `config/logfilters.py` | Redacts invitation tokens from all logs |
| `accounts/models.py` | `Player`: a name bound to a browser session (no sign-in) |
| `accounts/identity.py` | Finds the Player for a request or WebSocket |
| `games/models.py` | `Game`, `Move`, `GameEvent`, `DrawOffer` with DB constraints |
| `games/rules.py` | python-chess wrapper: legality, automatic endings, draw claims |
| `games/services.py` | Create/join/cancel rooms, moves, resign, claim draw, state snapshot |
| `games/consumers.py` | WebSocket protocol (documented at the top of the file) |
| `games/views.py` | Home, create, room/join/cancel, rules pages |
| `static/js/game.js` | Board UI (cm-chessboard), socket, reconnect, promotion dialog |
| `games/voice.py`, `static/js/voice.js` | Voice chat: relay settings; the call itself |
| `static/vendor/` | cm-chessboard 8.15.8 (MIT), chess.js 1.4.0 (BSD-2), vendored, no CDN |
| `games/tests/` | Rules, rooms, concurrency, WebSocket and security tests |

## Run it locally

Needs Python 3.12+ (tested on 3.13), PostgreSQL 16 and Redis 7 (or Docker for those two).

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
docker compose up -d                                   # PostgreSQL + Redis (optional)
cp .env.example .env                                   # then edit; set DATABASE_URL password to chess-dev-only
python manage.py migrate
python manage.py createsuperuser                       # optional, for /admin/
python manage.py runserver                             # Daphne ASGI server on :8000
```

Open http://localhost:8000, create a game, and open the invite link in a second browser
(or a private window). With `DATABASE_URL` and `REDIS_URL` left empty it falls back to SQLite
and an in-memory channel layer, which works for a single process.

To use hosted PostgreSQL and Redis instead of local ones (Neon + Redis Cloud), see
[docs/ONLINE_SERVICES.md](docs/ONLINE_SERVICES.md). `python manage.py check_services` tests
whatever `DATABASE_URL` and `REDIS_URL` point at.

To play from a phone on the same Wi-Fi, run `python manage.py runserver 0.0.0.0:8000`, add your
computer's LAN IP to `DJANGO_ALLOWED_HOSTS`, and open `http://<that-ip>:8000`. For voice chat
on that Wi-Fi use `python manage.py runserver_lan` instead (next section).

## Voice chat

Under the board each player can press **Join voice** and talk to the other. Nobody's microphone
opens without that press and the browser's own permission question. The sound goes straight
between the two browsers (WebRTC, `static/js/voice.js`), encrypted; it is not recorded and never
passes through Django. The game's WebSocket only carries the call set-up messages. In a direct
call each player's browser learns the other's IP address, as in any peer-to-peer call.

**https is required.** Browsers give the microphone only to https pages (and `localhost`). A public
site has https anyway. On your own Wi-Fi run

```bash
python manage.py runserver_lan        # http on :8000 as before, plus https on :8443
```

It makes its own certificate in `.certs/` (keep `lan.key` private). The http game page then shows an
**Open secure page** button that leads to the same game and seat. Each device shows a warning the first
time because nobody vouches for that certificate: choose *Advanced*, then *Proceed*. iPhones and
iPads may refuse the live connection with such a certificate; they work once the site is public.
This command is for home use only.

**Different networks need a relay (TURN)** for the pairs that cannot connect directly, often on
mobile data. Without one those calls end in "The voice call could not connect". Cloudflare Realtime
TURN is supported: create a TURN key in the Cloudflare dashboard and set `CLOUDFLARE_TURN_KEY_ID`
and `CLOUDFLARE_TURN_API_TOKEN` in `.env`. Its first 1,000 GB are free (checked December 2026). Any other TURN
server works through `TURN_URLS`, `TURN_USERNAME` and `TURN_CREDENTIAL`.

## Tests

```bash
DJANGO_SETTINGS_MODULE=config.settings.test python manage.py test                 # uses DATABASE_URL from .env
# Full integration run (row-locking races need PostgreSQL; channel layer over Redis):
DATABASE_URL=postgres://chess:…@localhost:5432/chess TEST_USE_REDIS=1 REDIS_URL=redis://localhost:6379/1 \
  DJANGO_SETTINGS_MODULE=config.settings.test python manage.py test
```

## Design

Bright and game-like (inspired by wordly.org, not copied): white pages, soft grey "key" tiles
for choices, one green for actions, rounded cards, heavy Montserrat headings (self-hosted, OFL).
Logo: a white knight on a light green rounded square (`static/images/favicon.svg`). Light and dark
themes (moon button, remembered per browser). The game page uses a three.js 3D board
(`static/js/board3d.js`) with a flat 2D fallback (`static/js/board2d.js`). The player who created a
game picks the piece set (wood, glass, marble, metal) and board design (classic oak, rosewood,
glass, marble); both players see it. Light squares stay slightly grey so white pieces stand out.

Moves and captures make a wooden sound, generated in the browser by `static/js/sound.js` (no audio
files). The *Sound* button on the game page turns it off, remembered per browser.

## Languages

English, Bangla, French, Chinese (Simplified), Spanish, Japanese, Korean, Hindi, Tamil,
Malayalam, Sinhala and Burmese. The header menu lists each language under its own name with a
flag of a country where it is spoken (`LANGUAGES` and `LANGUAGE_FLAGS` in
`config/settings/base.py`; flags from flag-icons, MIT, in `static/vendor/flag-icons/`). The
choice goes through Django `set_language` and is kept in the `django_language` cookie.

Bangla text uses Kalpurush (OFL, subset to Bengali in `static/fonts/kalpurush-bengali.woff2`).
Other scripts use the visitor's system font for that script (Nirmala UI, Microsoft YaHei, Yu
Gothic, Malgun Gothic, Myanmar Text on Windows; the Apple and Noto equivalents elsewhere), set
per language with `:lang()` in `site.css`.

Translations live in `locale/<lang>/LC_MESSAGES/django.po` (Chinese is `zh_Hans`); strings for
the game page's JavaScript come from `games/jsstrings.py`. After changing text run
`python manage.py makemessages -a`, translate every language, then
`python manage.py compilemessages` (needs GNU gettext; the compiled `.mo` files are committed
so you don't need it to run the site).

## Ads (Google AdSense)

Ad space is reserved in three places: a banner on the home page, a rectangle under the
game sidebar, and a banner under the rules. Nothing renders until you set
`ADSENSE_CLIENT_ID` (and the slot ids) in `.env`; set `ADSENSE_ADS_TXT` to serve `/ads.txt`.
`SHOW_AD_PLACEHOLDERS=1` draws dashed boxes where ads will go. Ads never cover the board.
Before enabling ads for visitors in the EU/UK you need a Google-certified consent banner (CMP).

## Decisions and policies

* **No sign-in:** players only give a name, which is required to create or join a game. Each
  browser gets a server-side `Player` whose id lives in the Django session (HttpOnly cookie), so
  the seat belongs to that browser. Django accounts exist only for `/admin/`.
* **Invitation tokens:** 192-bit `secrets.token_urlsafe`, only the SHA-256 hash is stored. The
  WebSocket uses the internal game UUID, which is useless without a seat. Rooms expire after
  `CHESS_INVITE_TTL_HOURS` (24) while waiting; the creator can cancel a waiting room.
* **Room capacity:** first person to press Join gets the free seat (row lock); everyone else
  sees "Both seats are taken". Spectators are not implemented.
* **Draw rules:** checkmate, stalemate, insufficient material, 75-move rule and fivefold
  repetition end the game automatically. Threefold repetition and the 50-move rule only end it
  when the player to move presses *Claim draw* (claims about the current position only).
* **Disconnects:** never a resignation. The page reconnects with backoff and resyncs from the DB.
* **Public vs private:** game state is only sent to the two seated players. The invite link is
  the only way in; tokens are redacted from logs and `Referrer-Policy: same-origin` keeps them
  out of Referer headers.

## Requirements checklist

| Area | Status |
|---|---|
| Project, settings (dev/test/prod), env vars, PostgreSQL, Redis | Implemented, tested |
| Models + constraints + migrations (Player, Game, Move, GameEvent, DrawOffer) | Implemented, tested |
| python-chess integration, legal moves, special moves, automatic endings | Implemented, tested |
| Threefold / fifty-move claims | Implemented, tested (current-position claims only) |
| Resignation | Implemented, tested (UI button) |
| Invitation create / join / cancel / expiry, seat locking | Implemented, tested (incl. concurrent joins on PostgreSQL) |
| WebSocket auth, Origin check, live moves, stale/duplicate rejection, reconnect | Implemented, tested |
| Rate limits (create, join, socket messages), message size limit | Implemented, tested |
| Token redaction in logs | Implemented, tested (dev server; daphne CLI access log: see limitations) |
| Board UI: orientation, click/drag/touch, legal-move dots, last move, check, promotion dialog, flip | Implemented, checked in headless Chrome (desktop + mobile size) |
| Play by name, no sign-in (name required to create and join) | Implemented, tested |
| Clocks, increments, time forfeits, timeout vs insufficient material | **Done**: server-side clocks, each side's clock starts after its first move, server timer ends the game on time |
| Voice chat between the two players | Implemented, tested between two browsers; the TURN relay path needs a real key to test |
| Draw offers / accept / withdraw | **Pending (Phase 5)**: model exists |
| Captured pieces display | Pending (Phase 6) |
| History, replay, PGN, filtering | Pending (Phase 6) |
| Statistics dashboard, APIs, browser cache | Pending (Phase 7) |
| Admin polish, cleanup command, backups, health checks | Partial: basic admin; rest pending (Phase 8) |
| Production Docker image, HTTPS/wss deployment docs | Pending (Phase 9); `prod.py` security settings exist |
