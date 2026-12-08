# Web Hosting Bot (with cloud storage)

Telegram bot that hosts customers' `.py` / `.js` bots.

## What the cloud storage does
* **Nothing is lost on redeploy.** The bot database (users, premium, bans, file records) and every customer file
  (scripts, zips, data files their bot writes) are copied to MongoDB every ~45 s, right after each upload/delete,
  and again when Render stops the service. On start-up everything is restored.
* **Bots come back by themselves.** Bots that were running before a restart are started again automatically
  (the customer gets a message).
* **Database pool, round robin.** Add up to 20 free database servers (MongoDB, MySQL, PostgreSQL in any mix) as
  `CUSTOMER_DB_1`, `CUSTOMER_DB_2`, ... The engine is detected from the URL. The 1st customer who registers gets server 1,
  the 2nd gets server 2, and so on; after the last server it starts again at server 1. A customer stays on their server
  forever. Servers that are offline (or over `DB_MAX_PER_SERVER`, default 0 = unlimited) are skipped.
  Each customer's bot automatically receives its database as environment variables (`DATABASE_URL`, `DB_ENGINE`, plus
  `MONGO_URI`/`MONGO_DB_NAME`, `MYSQL_*` or `POSTGRES_URL`/`PG*`) - for wallets, transactions, orders, users, etc.
  * MySQL / PostgreSQL: every customer gets their **own database and own login** that can only access that database
    (the admin login you give needs CREATE USER / CREATEDB rights).
  * MongoDB: every customer gets their own database name (`cust_<telegram id>`). Note: Atlas free clusters cannot make
    per-database logins, so a Mongo customer's bot receives the cluster login. Use Mongo servers only if you trust
    your customers, or prefer MySQL/PostgreSQL servers for isolation.
  * Admins: `/dbstats` shows customers per server.
* **Automatic backup to the customer.** If a customer's bot crashes, the bot sends them a ZIP with their files
  + their database export (`database_export.json`, `mysql_backup.sql` or `postgres_export.json`). Customers can also
  press **💾 My Backup** or send `/backup`. **🗄️ My Database** (or `/mydb`) shows how to use their database.

## Customer tools
* **Upload and it runs.** A customer sends `bot.py` / `bot.js` and it starts automatically (re-uploading replaces the running copy).
* **`requirements.txt`** -> packages are installed into the customer's own private folder (never the host's), then their bots restart.
  Only plain names with version pins are accepted (no URLs, paths or pip options). After a redeploy they are reinstalled automatically.
* **`package.json`** -> `npm install` runs for the customer. **`.env`** -> its variables are given to the customer's bot
  (`PATH`, `PYTHONPATH`, `LD_*` etc. and the host's token are never passed on).
* **Terminal:** `/term COMMAND` (or the Terminal button). Allowed: pip (install/list/show/freeze), python, node, npm (install/ci/ls),
  ls, cat, head, tail, pwd, mkdir, rm, mv, cp - always limited to the customer's own folder, 90 s limit, no shell (no pipes / `&&`).

## Setup (10 minutes)
1. **Revoke the old bot token** in @BotFather (`/revoke`) if it was ever committed to GitHub, and use the new one.
2. Create a free cluster on https://cloud.mongodb.com (MongoDB Atlas).
   * Database Access -> add a user with a password (role: *Read and write to any database*).
   * Network Access -> *Add IP address* -> `0.0.0.0/0` (Render has no fixed IP).
   * Connect -> Drivers -> copy the `mongodb+srv://...` string.
3. Customer databases (optional) - free, no card: MongoDB Atlas (new cluster/project each), Neon (PostgreSQL),
   Supabase (PostgreSQL), Aiven (MySQL/PostgreSQL), TiDB Cloud (MySQL-compatible). Put each connection string in Render ->
   Environment as `CUSTOMER_DB_1`, `CUSTOMER_DB_2`, ... (see `.env.example`; never reuse `MONGO_URI`). Also set
   `DB_SECRET` = any long random text (never change it afterwards). SQL providers must let the admin login create
   databases/users; a service that gives you only one fixed database (e.g. some free MySQL hosts) will not work.
4. Render -> Environment: `MONGO_URI` = the main Atlas string (host data), `MONGO_DB_NAME` = `hostbot` (optional).
5. Push to GitHub; Render redeploys. The owner receives a Telegram message: *"Cloud storage connected"*.

## Notes / limits
* Atlas free tier = 512 MB per cluster. Files over `PERSIST_MAX_FILE_MB` (25 MB), `node_modules`, `__pycache__`,
  `.log` files are not copied to the cloud (Python packages are re-installed automatically on start).
* Without `MONGO_URI` the bot still works exactly as before, but everything is lost on redeploy (a warning is sent to the owner).
* If MongoDB is unreachable at start-up, cloud saving is paused for that run so existing cloud data is never overwritten.

## Multi-bot fleet management (Marvel)

The `/mybots` and `/addbot` commands add a separate fleet workflow alongside the legacy file-hosting workflow:

1. `/addbot` (or **Add bot** in `/mybots**) asks for a customer bot token.
2. The token is checked against Telegram's `getMe` API before a bot record is created.
3. Each verified bot receives its own 12-character ID, directory, encrypted token record, files, log, and process.
4. `/mybots` lets the owner upload/replace files, start/stop the selected bot, and view its logs.
5. Admins can use `/fleetadmin` to list bots and `/fleetadmin stop|disable|enable BOT_ID` to control them.

The default customer limit is five bots and can be changed with `MAX_BOTS_PER_USER`. Set a dedicated stable `FLEET_SECRET` of at least 32 random characters in Render. There is no fallback to `DB_SECRET` or `BOT_TOKEN`. Losing/changing this secret makes existing encrypted fleet tokens unreadable.

### Deployment and security caveats

- This fleet module keeps bots in separate folders and processes, but **it is not a security sandbox**. Do not expose it to untrusted users until customer workloads are isolated with containers or OS-level sandboxing, CPU/memory/PID quotas, network policy, and a dedicated non-root runtime.
- Current fleet files live on the application filesystem. Configure a persistent disk or extend cloud persistence to include `upload_bots/fleet` before relying on Render redeploys; ephemeral storage can be lost.
- Token verification and encryption are implemented; tokens are never displayed in the customer UI. Bot scripts receive their own token in `BOT_TOKEN` and `TELEGRAM_BOT_TOKEN` environment variables.
- Fleet bots have bounded crash recovery, automatic daily ZIP backups (7 retained by default), per-file version history, encrypted environment variables, resource usage reporting, and crash-loop notifications. Subprocess limits are best-effort and are not a security boundary.
- Existing legacy upload/run behavior remains available and has not been migrated into fleet records.

## Credential hygiene

The previous `.env.example` contained live-looking credentials. They have been removed from this archive. If any were real or previously deployed, rotate the host Telegram token with @BotFather and rotate database credentials/passwords immediately. Never commit `.env` or production secrets.


## Multi-bot fleet operations

Customer commands: `/mybots` to list bots and `/addbot` to verify/register a Telegram token.
Each bot has its own directory under `upload_bots/0/fleet/<bot-id>`, encrypted token metadata in
the host SQLite database, process, log, and controls. Uploaded files are limited to 25 MiB and
supported text/config/script formats. Replacing a file restarts only that bot if it was running.
The fleet data directory is included in MongoDB persistence because it lives below `upload_bots/0`.

Admin commands: `/fleetadmin` lists fleet bots; `/fleetadmin stop BOT_ID`,
`/fleetadmin disable BOT_ID`, and `/fleetadmin enable BOT_ID` manage a bot. The default per-user
limit is five and can be changed with `MAX_BOTS_PER_USER`.

## Important isolation and deployment notes

- Fleet execution defaults to `BOT_EXECUTION_MODE=docker`. A Docker-capable worker with the Docker CLI and access to a trusted Docker daemon is required. The Render blueprint is for the control bot/web service; Render's standard service does not provide a nested Docker daemon. Run customer bot workloads on a separate VPS/worker/orchestrator and configure the control plane to reach that worker. Do not expose the Docker socket or worker credentials to customers.
- `BOT_EXECUTION_MODE=subprocess` is refused unless `BOT_ALLOW_UNSAFE_SUBPROCESS=true` is explicitly set. It is only for trusted development: customer code runs as the host service user and can read host files/processes. Never enable it for public customer uploads.
- Docker containers receive only their own bot token and customer-defined environment variables. The host process environment is not inherited. `CUSTOMER_DB_*`, `UPDATE_CHANNEL`, host bot credentials, database credentials, and `FLEET_SECRET` are never passed to customer containers.
- Each container has memory, CPU, and PID cgroup limits, a read-only root filesystem, a per-bot writable bind mount, dropped capabilities, and `no-new-privileges`. Python `requirements.txt` packages are installed inside the bot container into `/tmp/customer-packages`, not into the host environment. Node bots use a Node image. Docker bridge networking permits outbound Telegram access; apply host firewall/network policy to limit egress where practical.
- Fleet files and ZIP backups are stored below `upload_bots/0/fleet`, which MongoDB persistence synchronizes. Plaintext Docker `runtime.env` files are excluded from cloud sync and recreated at startup. Configure persistent storage and test a redeploy/restore in staging. Logs are excluded from cloud sync.
- Set a dedicated stable `FLEET_SECRET` of at least 32 random characters. There is no fallback to `DB_SECRET` or `BOT_TOKEN`; changing or losing it makes existing encrypted customer tokens unreadable.
- Rotate any credentials previously committed or shared, keep `.env` out of Git, and use a non-root worker account. Container isolation reduces host exposure but does not prevent customer code from abusing outbound network access or its own bot token.

The authenticated `/admin/api` payload now includes `fleet_bots`. The authenticated `/admin/action`
endpoint also accepts `fleet_stop`, `fleet_disable`, `fleet_enable` (with `bot_id`),
`fleet_suspend`, `fleet_activate` (with `user_id`), and `fleet_limit` (with `user_id` and `limit`).
These use the same panel authentication and `X-Panel: 1` request guard as existing admin actions.


## Fleet file management, backups, and plans

From `/mybots` → Manage bot, customers can upload/replace files, browse and delete files, download a ZIP backup, inspect logs, and view process CPU/RAM usage. Replacing or deleting a file keeps a bounded version history; use `/botversions BOT_ID filename` and `/botrestore BOT_ID filename VERSION` to inspect and restore versions. Environment variables are stored encrypted and can be set with `/botenv BOT_ID KEY value`, listed by name in the bot menu, and removed with `/botenvdel BOT_ID KEY`. In **🔑 Environment** the owner can **⬇️ Download .env** (a file with the values, removed from the chat after 3 minutes) and **✏️ Edit** it: paste `KEY=value` lines or send the file back. The whole list is replaced, the message is deleted, and the bot restarts if it is running.

Editing files: **✏️ Edit / Replace** on any file accepts pasted text or a sent file; the message is deleted after it is saved and the old copy stays in the version history.

Checklist: every bot card shows a standard setup checklist (✅ done · ❌ required and missing · ⚪ optional). **▶️ Start** is blocked until language and main file are ✅, and tells the owner what is missing.

Staying online: a bot stays online until its owner or an admin stops it. Crashes, redeploys and failed restores do not turn it off. After a redeploy the host starts each wanted bot again and retries any that fail to start (every minute, up to 20 tries). Bots are saved to MongoDB (`MONGO_URI`); without it, nothing survives a redeploy.

Uploading a file that already exists: the new copy is saved under the next free name (`boot.py` → `boot2.py` → `boot3.py`), and the bot tells you which file it was copied from. Phone copies named like `boot (1).py` are treated the same way. Use **✏️ Edit / Replace** to overwrite a file on purpose. `boot.py` is recognised as a main file.

Guided screens: every customer menu button and old command (/help, /term, /backup, /mydb, /search, Statistics, Old Files, Terminal, Bot Speed) opens a guided screen with numbered steps and buttons. The old dashboard and old file list are no longer shown to customers. The 🧭 *What do you want to do?* screen asks what the customer wants, then shows the steps.

Health scores (admins): 0 to 100. Each bot: uptime 40 · stability 30 (−10 per crash in the last 5 minutes) · status 20 · setup 10. Website: cloud save 25 · CPU, memory and disk headroom 25 each. Shown in the Telegram admin home (🛠 Admin home, 🩺 Health) and on the web dashboard overview.

Stopping: **⏹ Stop** force-kills the container (Docker) or the whole process group (subprocess), including bots left over from before a host restart.

Fleet backups run every 24 hours by default and retain 7 archives per bot. Configure `BOT_BACKUP_INTERVAL_SECONDS` (minimum 3600) and `BOT_BACKUP_RETENTION`. Fleet files and ZIP backups live below `upload_bots/0/fleet` and are included in MongoDB file synchronization. Runtime `runtime.env` files are explicitly excluded from cloud persistence because they contain plaintext bot tokens; they are regenerated on each start. Verify a restore/redeploy in staging before relying on backups. Crash-looping bots notify their owner after the bounded restart policy gives up.

Admins can assign a time-limited plan with `/fleetadmin plan USER_ID BOT_COUNT DAYS`; it updates the account's bot limit and expiry. `/fleetadmin limit USER_ID COUNT` changes only the limit. **Payment collection and automatic renewal are not connected**: integrate a payment provider and call the plan assignment only after verifying a signed payment webhook. Do not trust a client-side payment success redirect.

Security note: uploaded customer code can still exfiltrate data or abuse network access unless the worker is isolated. Use a dedicated Docker-capable worker host, non-root execution, restricted egress, persistent volumes, and monitoring. Do not expose the Docker daemon/socket to customers. The current subprocess mode is for trusted development only.


## Bot deletion, ZIP uploads and the file manager

* **Delete a bot:** `/mybots` → Manage bot → **🗑 Delete bot** → confirm. The bot is stopped immediately, the owner
  receives a final backup ZIP, and its files, versions, backups and settings are removed. It can no longer be started or
  auto-restarted. To use it again, add the token back with ➕ Add bot (it starts with an empty folder).
  Bots disabled by an admin cannot be deleted by the customer.
* **ZIP upload:** after 📤 Upload, send a `.zip`. It is unpacked automatically; a single wrapping folder
  (e.g. `MyBot-main/`) is removed, sub-folders are kept, clutter (`__MACOSX`, `__pycache__`, `node_modules`, `.git`) and
  files with unsafe names or paths are skipped. Every file type is accepted, so bots with many folders
  (`lib/`, `core/`, `handlers/`, `assets/`, data files, compiled modules) run as they are. The main file is detected (`package.json` "main", then `bot.py`, `main.py`,
  `app.py`, `index.js`, …) and the bot is started or restarted. Limits: Telegram's 20 MB download limit,
  `BOT_ZIP_MAX_FILES` (3000) and `BOT_ZIP_MAX_MB` unpacked (150). Node bots get `npm install` when `package.json` changes.
* **File manager:** 📂 Files lists every file, including files in sub-folders (paged). Tap a file → **⬇️ Download**, **🔄 Replace** (the next file you send replaces it,
  whatever it is called) or **🗑 Delete** (with confirmation). Old copies stay in the version history (`/botversions`).
* **Download all files:** **⬇️ Download all files (ZIP)** (in Manage bot and in 📂 Files) packs every current file of the bot,
  with its folders, into one ZIP, even while the bot is running. Installed packages, caches, logs and the bot token are
  not included. Telegram lets bots send files up to 50 MB.

## Standard bot setup: token → language → database server → files

1. **Token** - `/addbot` (or ➕ Add bot): the token is checked with Telegram.
2. **Language** - 🐍 Python or 🟢 Node.js. Only scripts of that language are used as the main file. It can be changed
   later with 🔤 Language in Manage bot (a running bot is restarted).
3. **Database server** - the customer picks one server from the `CUSTOMER_DB_*` pool (each button shows the engine and
   how many bots use it; ⛔ = full by `DB_MAX_PER_SERVER` / `<ENGINE>_MAX_PER_SERVER`), or "No database". The server is
   checked and a private database `bot_<bot id>` (own login on MySQL/PostgreSQL) is created right away; if it is offline the
   customer picks another. The choice is final for that bot. The bot receives `DATABASE_URL`, `DB_ENGINE` and the
   engine's variables (`MONGO_URI`/`MONGO_DB_NAME`, `MYSQL_*`, `POSTGRES_URL`/`PG*`) every time it starts; the customer's
   own environment variables override them. If no pool is configured this step is skipped.
4. **Files** - a file or a ZIP, as above.

Bots that were added before this update are taken through steps 2-3 the next time their owner opens them.
**⬇️ Download all** and the final backup on deletion include a database export under `_database/`.
**Deleting a bot also deletes its database** from the server. `/dbstats` counts customers and fleet bots per server.
In Docker mode Python bots use `BOT_DOCKER_IMAGE_PYTHON` (or `BOT_DOCKER_IMAGE`, default `python:3.12-slim`) and Node bots
`BOT_DOCKER_IMAGE_NODE` (default `node:22-slim`).


## Customer features (panel upgrade)

* **Bot card:** 🟢 / 🟡 / 🔴 status, RAM / CPU / disk bars, uptime %, plan and expiry. Screens edit one message in place.
* **Buttons:** ▶️ Start · 🔁 Restart · ⏹ Stop on top, then Files / Logs / Usage, Upload / GitHub, ⚙️ Settings (Language, Database, Auto-restart, Environment, Backup, Download, Delete).
* **Live logs:** the log message updates in place for about 2 minutes.
* **Auto-restart:** daily at a chosen hour (`HOST_TZ_OFFSET` sets the clock, hours from UTC).
* **GitHub deploy:** public repos only; paste a link, then 🔄 Pull latest.
* **Guides:** `/guide` (or 📘 Guide in the main menu) is a paged user guide. Admins also get `/adminguide` (or 📘 Admin Guide in the admin panel). The text lives in `guides.py`: edit it to change the guides.
* Optional settings: `HOST_TZ_OFFSET` (default 0), `BOT_STORAGE_MB` (default 500, shown to customers, not enforced yet).

## Web panel (Telegram Mini App)

Customers and admins open the panel from the bot's **🖥 Open panel** button. It is served at `/app` by the same web server.

Environment variables to add in Render:

- `WEBAPP_URL`: the public address of the panel, for example `https://hosting-bot.onrender.com/app`. The button appears only when this is set.
- `ADMIN_PANEL_PASSWORD` (optional): lets an admin sign in from a normal browser. Leave it empty to allow only Telegram.

Who can open what:

- **Customers** see and manage only their own bots: status, health, checklist, Start, Restart, Stop, and logs.
- **Admins** (the Telegram IDs listed as admins in the bot) also see the admin view: website health, every bot's health, users, and banned users.
- Telegram login data is checked with the bot token on every request, so it cannot be faked. Old login data expires after 24 hours.
- The browser password sign-in is limited to 5 wrong tries per 10 minutes per address. Its session lasts 12 hours.
- The old web dashboard at `/admin` now redirects to `/app`.

