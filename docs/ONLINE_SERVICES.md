# Running Chessly on online PostgreSQL and Redis

Chessly only needs two lines in `.env` to move its database and Redis online:
`DATABASE_URL` and `REDIS_URL`. Nothing else in the code changes. This guide uses two
free hosted services that suit the site:

| Service | What it holds | Free plan suits Chessly because |
|---|---|---|
| **Neon** (neon.com), PostgreSQL | players, games, moves, results | real PostgreSQL, Singapore region (close to Bangladesh), TLS built in |
| **Redis Cloud** (redis.io), Redis | live messages between server processes, rate limits | small free database with no monthly command cap |

Why not Upstash for Redis: Channels keeps asking Redis "any new message?" every few seconds
from every server process, even when nobody is playing. Upstash's free plan counts every
command against a monthly cap, so it would run out. Redis Cloud's free database does not
count commands. (Upstash still works if you pay for it: use its `rediss://` URL.)

Pick the region closest to where the site will be hosted. Until the site has a public
server, pick the one closest to you: **Singapore** (Neon `AWS ap-southeast-1`) and
**Mumbai** (Redis Cloud `asia-south1`) or Singapore.

## 1. PostgreSQL on Neon

1. Sign up at https://neon.com (Google sign-in works).
2. Create a project: name `chessly`, PostgreSQL version 16 or newer, region
   **AWS Asia Pacific (Singapore)**.
3. On the project dashboard press **Connect**. Leave "Connection pooling" **off** and copy the
   connection string. It looks like
   `postgresql://neondb_owner:PASSWORD@ep-name-123456.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`
4. Put it in `.env`:
   ```
   DATABASE_URL=postgresql://neondb_owner:PASSWORD@ep-name-123456.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
   DATABASE_CONN_MAX_AGE=60
   ```
   If you later turn pooling on (host contains `-pooler.`), the settings notice and switch
   to pooler-safe mode on their own.

The free Neon database goes to sleep after a few minutes without traffic. The first page
after that takes a second or so longer while it wakes up. That is normal.

## 2. Redis on Redis Cloud

1. Sign up at https://redis.io/try-free/.
2. Create a database on the **Free** (Essentials 30 MB) plan, cloud and region closest to
   you (e.g. Google Cloud `asia-south1` Mumbai, or AWS `ap-southeast-1` Singapore).
3. Open the database. Under **Connect** / **General** copy the **public endpoint**
   (`redis-12345.c1.asia-south1-1.gce.cloud.redislabs.com:12345`) and, under **Security**,
   the password of the `default` user.
4. Put them together in `.env`:
   ```
   REDIS_URL=redis://default:PASSWORD@redis-12345.c1.asia-south1-1.gce.cloud.redislabs.com:12345
   REDIS_KEY_PREFIX=pc:
   ```
   If the password contains `@`, `:` or `/`, regenerate it or write those characters as
   `%40`, `%3A`, `%2F`.

`REDIS_KEY_PREFIX` matters once two copies of the site use the same Redis database (your PC
and the public server): give each its own prefix (`pc:` and `live:`), otherwise games from
one copy would receive the other's live messages.

## 3. Check and create the tables

```powershell
cd "H:\Chess Django"
.\.venv\Scripts\python.exe manage.py check_services   # shows both connections and timings
.\.venv\Scripts\python.exe manage.py migrate          # creates the tables on Neon
.\.venv\Scripts\python.exe manage.py check_services   # should end with "All services OK."
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

`check_services` hides passwords in its output and exits with an error code if either
service is unreachable, so it can also be used by a deploy script.

## 4. Optional: copy existing games from the PC database

Only needed if the games already played on the PC should be kept. With the **old** local
`DATABASE_URL` still in `.env`:

```powershell
.\.venv\Scripts\python.exe manage.py dumpdata --natural-foreign --natural-primary `
  --exclude contenttypes --exclude auth.permission --exclude sessions --exclude admin.logentry `
  -o chessly_data.json
```

Then switch `DATABASE_URL` to the Neon URL and run:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py loaddata chessly_data.json
```

Redis holds nothing that needs copying: it only carries messages that are live at the moment.

## 5. Going back to the PC services

Put the old lines back in `.env`:
```
DATABASE_URL=postgres://chess:PASSWORD@localhost:5432/chess
REDIS_URL=redis://localhost:6379/0
```
The WSL PostgreSQL and Redis are untouched by all of the above.

## Keep the URLs secret

Both URLs contain passwords. They live only in `.env` (which git ignores) and in the
hosting provider's environment settings. If one leaks, reset the password in the Neon or
Redis Cloud dashboard and update `.env`.
