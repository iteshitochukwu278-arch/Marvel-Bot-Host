"""Independent Telegram bot fleet manager for the hosting bot.

This module provides persistent per-bot metadata, Telegram token verification,
per-bot file storage, isolated process handles, logs, and owner-scoped controls.
It intentionally does not execute uploaded code in a security sandbox; deploy behind
container/OS isolation before accepting untrusted public workloads.
"""
from __future__ import annotations
import asyncio, base64, hashlib, io, json, os, re, sqlite3, subprocess, sys, time, threading, signal, shutil, zipfile, tempfile
from pathlib import Path
from typing import Optional
import aiohttp
import psutil
from cryptography.fernet import Fernet

BOT_ID_RE = re.compile(r"^[a-f0-9]{12}$")
# One part of a file path: any characters (letters in any language, spaces, brackets, ...) except
# control characters and the few that are unsafe in paths on Linux/Windows.
SAFE_NAME_RE = re.compile(r'^[^\x00-\x1f\x7f/\\:*?"<>|]{1,150}$')
# Folders that are generated at runtime: never listed, never accepted from ZIPs, never backed up.
HIDDEN_DIRS = {'.packages', 'node_modules', '__pycache__', '.git', 'venv', '.venv', '.cache', '.npm'}
# Clutter that ZIP tools add; silently ignored.
ZIP_JUNK_DIRS = HIDDEN_DIRS | {'__MACOSX', '.idea', '.vscode'}
ZIP_JUNK_FILES = {'.DS_Store', 'Thumbs.db', 'desktop.ini'}
ZIP_MAX_FILES = max(1, int(os.getenv('BOT_ZIP_MAX_FILES', '3000')))
ZIP_MAX_TOTAL_BYTES = max(1, int(os.getenv('BOT_ZIP_MAX_MB', '150'))) * 1024 * 1024
RESERVED_ENV = {'PATH','PYTHONPATH','LD_PRELOAD','LD_LIBRARY_PATH','BOT_TOKEN','TELEGRAM_BOT_TOKEN'}
ENV_NAME_RE = re.compile(r'[A-Z][A-Z0-9_]{0,63}')
SEND_MAX_BYTES = 50 * 1024 * 1024   # Telegram's limit for files a bot sends
FILE_MAX_BYTES = 25 * 1024 * 1024
# Main-file names, in order of preference, when a bot has several scripts.
ENTRY_NAMES = ('bot.py', 'boot.py', 'main.py', 'app.py', 'run.py', 'start.py', 'index.py', '__main__.py',
               'bot.js', 'index.js', 'main.js', 'app.js', 'server.js', 'bot.mjs', 'index.mjs')
NOT_ENTRY = {'__init__.py', 'setup.py', 'config.py', 'settings.py', 'conftest.py', 'config.js'}
RUNNABLE_SUFFIXES = ('.py', '.js', '.mjs', '.cjs')
RUNTIME_SUFFIXES = {'python': ('.py',), 'node': ('.js', '.mjs', '.cjs')}
RUNTIME_LABELS = {'python': 'Python', 'node': 'Node.js'}

class FleetError(Exception): pass

class BotFleet:
    def __init__(self, root: Path, db_path: Path, secret: str, default_limit: int = 5):
        self._retry = {}   # bot_id -> pending restore info
        if not secret or len(secret) < 16:
            raise ValueError("FLEET_SECRET must be at least 16 characters")
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path)
        self.limit = max(1, int(default_limit))
        key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
        self.fernet = Fernet(key)
        self.processes: dict[str, subprocess.Popen] = {}
        self.logs: dict[str, object] = {}
        self._lock = threading.RLock()
        self.max_memory_mb = max(64, int(os.getenv("BOT_MEMORY_MB", "512")))
        self.max_cpu_seconds = max(10, int(os.getenv("BOT_CPU_SECONDS", "3600")))
        self.max_restarts = max(0, int(os.getenv("BOT_MAX_RESTARTS", "5")))
        self.restart_window = max(60, int(os.getenv("BOT_RESTART_WINDOW_SECONDS", "300")))
        self._restart_history: dict[str, list[float]] = {}
        self._restart_counts: dict[str, int] = {}
        self._stop_event = threading.Event()
        self.backup_dir = self.root / ".backups"
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.backup_interval = max(3600, int(os.getenv("BOT_BACKUP_INTERVAL_SECONDS", "86400")))
        self.backup_retention = max(1, int(os.getenv("BOT_BACKUP_RETENTION", "7")))
        self._last_backup = {}
        self.tz_offset = int(os.getenv("HOST_TZ_OFFSET", "0"))          # hours added to UTC for the auto-restart schedule
        self.storage_limit_mb = max(1, int(os.getenv("BOT_STORAGE_MB", "500")))
        self._up_add: dict[str, float] = {}
        self._tot_add: dict[str, float] = {}
        self._last_flush = time.time()
        self._last_schedule_check = 0.0
        self.schedule_events: list[dict] = []
        self.extra_env = None    # optional callable(bot_id, db_slot) -> dict of extra variables (database)
        self._init_db()
        self._monitor_thread = threading.Thread(target=self._monitor, name="fleet-supervisor", daemon=True)
        self._monitor_thread.start()

    def _conn(self):
        c = sqlite3.connect(self.db_path, timeout=20)
        c.row_factory = sqlite3.Row
        return c

    def _init_db(self):
        with self._conn() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS hosted_bots (
                id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, name TEXT NOT NULL,
                username TEXT NOT NULL, token_enc TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'stopped',
                disabled INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
                UNIQUE(owner_id, username))''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_hosted_bots_owner ON hosted_bots(owner_id)')
            c.execute("CREATE TABLE IF NOT EXISTS fleet_accounts (owner_id INTEGER PRIMARY KEY, suspended INTEGER NOT NULL DEFAULT 0, bot_limit INTEGER, updated_at REAL NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS bot_file_versions (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL, filename TEXT NOT NULL, version INTEGER NOT NULL, backup_path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(bot_id,filename,version))")
            c.execute("CREATE INDEX IF NOT EXISTS idx_bot_file_versions ON bot_file_versions(bot_id,filename,version DESC)")
            c.execute("CREATE TABLE IF NOT EXISTS bot_environment (bot_id TEXT NOT NULL, name TEXT NOT NULL, value_enc TEXT NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(bot_id,name))")
            c.execute("CREATE TABLE IF NOT EXISTS bot_backups (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id TEXT NOT NULL, path TEXT NOT NULL, size INTEGER NOT NULL, created_at REAL NOT NULL)")
            cols={r[1] for r in c.execute('PRAGMA table_info(fleet_accounts)').fetchall()}
            if 'plan_name' not in cols: c.execute("ALTER TABLE fleet_accounts ADD COLUMN plan_name TEXT NOT NULL DEFAULT 'free'")
            if 'expires_at' not in cols: c.execute('ALTER TABLE fleet_accounts ADD COLUMN expires_at REAL')
            c.execute("CREATE TABLE IF NOT EXISTS fleet_alerts (bot_id TEXT PRIMARY KEY, status TEXT NOT NULL, notified_at REAL NOT NULL)")
            bot_cols={r[1] for r in c.execute('PRAGMA table_info(hosted_bots)').fetchall()}
            # runtime: 'python' | 'node' | NULL (= detect from files). db_slot: server key, '' = no database, NULL = not chosen yet.
            if 'runtime' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN runtime TEXT')
            if 'db_slot' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN db_slot TEXT')
            if 'github_url' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN github_url TEXT')
            if 'github_branch' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN github_branch TEXT')
            if 'restart_hour' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN restart_hour INTEGER')
            if 'want_running' not in bot_cols:
                # Owner intent: 1 = keep this bot running (survives crashes, redeploys and failed restores).
                # Only the owner/admin turning it on or off changes it.
                c.execute('ALTER TABLE hosted_bots ADD COLUMN want_running INTEGER NOT NULL DEFAULT 0')
                c.execute("UPDATE hosted_bots SET want_running=1 WHERE status IN ('running','crashloop')")
            if 'last_auto_restart' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN last_auto_restart REAL')
            if 'up_seconds' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN up_seconds REAL NOT NULL DEFAULT 0')
            if 'tracked_seconds' not in bot_cols: c.execute('ALTER TABLE hosted_bots ADD COLUMN tracked_seconds REAL NOT NULL DEFAULT 0')

    def _bot_dir(self, bot_id: str) -> Path:
        if not BOT_ID_RE.fullmatch(bot_id): raise FleetError('Invalid bot ID')
        path = (self.root / bot_id).resolve()
        if self.root not in path.parents: raise FleetError('Invalid bot path')
        path.mkdir(parents=True, exist_ok=True)
        return path

    def account(self, owner_id: int):
        with self._conn() as c:
            row = c.execute('SELECT * FROM fleet_accounts WHERE owner_id=?', (int(owner_id),)).fetchone()
        return dict(row) if row else {'owner_id': int(owner_id), 'suspended': 0, 'bot_limit': None, 'plan_name':'free', 'expires_at':None}

    def set_account(self, owner_id: int, suspended=None, bot_limit=None):
        current = self.account(owner_id)
        suspended = current['suspended'] if suspended is None else int(bool(suspended))
        bot_limit = current['bot_limit'] if bot_limit is None else int(bot_limit)
        if bot_limit is not None and bot_limit < 1:
            raise FleetError('Bot limit must be at least 1.')
        with self._conn() as c:
            c.execute("INSERT INTO fleet_accounts(owner_id,suspended,bot_limit,updated_at) VALUES(?,?,?,?) "
                      "ON CONFLICT(owner_id) DO UPDATE SET suspended=excluded.suspended,bot_limit=excluded.bot_limit,updated_at=excluded.updated_at",
                      (int(owner_id), suspended, bot_limit, time.time()))
        if suspended:
            for b in self.list_bots(int(owner_id)):
                self.stop(int(owner_id), b['id'], intent=False)

    def set_plan(self, owner_id: int, plan_name: str, bot_limit: int, days: int):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,32}',plan_name) or bot_limit < 1 or days < 1:
            raise FleetError('Plan name, bot limit, or duration is invalid.')
        expires=time.time()+int(days)*86400
        with self._conn() as c:
            c.execute("INSERT INTO fleet_accounts(owner_id,suspended,bot_limit,updated_at,plan_name,expires_at) VALUES(?,0,?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET suspended=0,bot_limit=excluded.bot_limit,updated_at=excluded.updated_at,plan_name=excluded.plan_name,expires_at=excluded.expires_at",(int(owner_id),int(bot_limit),time.time(),plan_name,expires))
        return expires

    def pending_crashloop_alerts(self):
        with self._conn() as c:
            rows=c.execute("SELECT b.id,b.owner_id,b.name FROM hosted_bots b LEFT JOIN fleet_alerts a ON a.bot_id=b.id AND a.status=b.status WHERE b.status='crashloop' AND a.bot_id IS NULL").fetchall()
            for r in rows: c.execute('INSERT OR REPLACE INTO fleet_alerts(bot_id,status,notified_at) VALUES(?,?,?)',(r['id'],'crashloop',time.time()))
        return [dict(r) for r in rows]

    def owner_limit(self, owner_id: int):
        account = self.account(owner_id)
        return int(account['bot_limit']) if account.get('bot_limit') else self.limit

    async def verify_token(self, token: str) -> dict:
        token = token.strip()
        if len(token) > 256 or not re.fullmatch(r"[0-9]{5,15}:[A-Za-z0-9_-]{20,}", token):
            raise FleetError('Token format is invalid')
        timeout = aiohttp.ClientTimeout(total=12)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f'https://api.telegram.org/bot{token}/getMe') as r:
                data = await r.json(content_type=None)
        if not data.get('ok') or not isinstance(data.get('result'), dict):
            raise FleetError('Telegram rejected this token. Check it in @BotFather.')
        me = data['result']
        return {'id': int(me['id']), 'name': str(me.get('first_name') or 'Telegram bot'),
                'username': str(me.get('username') or '')}

    def add_verified(self, owner_id: int, token: str, verified: dict) -> dict:
        account = self.account(owner_id)
        if account['suspended']: raise FleetError('Your hosting account is suspended. Contact support.')
        if account.get('expires_at') and float(account['expires_at']) <= time.time(): raise FleetError('Your hosting plan has expired. Contact support to renew.')
        bots = self.list_bots(owner_id)
        limit = self.owner_limit(owner_id)
        if len(bots) >= limit: raise FleetError(f'Bot limit reached ({limit}).')
        username = verified.get('username') or str(verified['id'])
        with self._conn() as c:
            existing = c.execute('SELECT id FROM hosted_bots WHERE owner_id=? AND username=?',
                                 (owner_id, username)).fetchone()
            if existing: raise FleetError('This Telegram bot is already registered to your account.')
            bot_id = hashlib.sha256(f'{owner_id}:{verified["id"]}:{time.time_ns()}'.encode()).hexdigest()[:12]
            c.execute('INSERT INTO hosted_bots(id,owner_id,name,username,token_enc,created_at) VALUES(?,?,?,?,?,?)',
                      (bot_id, owner_id, verified['name'], username,
                       self.fernet.encrypt(token.encode()).decode(), time.time()))
        self._bot_dir(bot_id)
        return self.get_bot(owner_id, bot_id)

    def list_bots(self, owner_id: int):
        with self._conn() as c:
            rows = c.execute('SELECT id,name,username,status,disabled,created_at,runtime,db_slot FROM hosted_bots WHERE owner_id=? ORDER BY created_at',
                             (owner_id,)).fetchall()
        return [dict(r) for r in rows]

    def get_bot(self, owner_id: int, bot_id: str, admin: bool = False):
        with self._conn() as c:
            row = c.execute('SELECT * FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
        if not row or (not admin and int(row['owner_id']) != int(owner_id)):
            raise FleetError('Bot not found or access denied.')
        d = dict(row); d.pop('token_enc', None)
        return d

    def set_runtime(self, owner_id: int, bot_id: str, runtime: str):
        """Choose Python or Node.js for a bot. A running bot is restarted with the new choice."""
        self._check_writable(owner_id, bot_id)
        if runtime not in RUNTIME_LABELS: raise FleetError('Choose Python or Node.js.')
        with self._conn() as c: c.execute('UPDATE hosted_bots SET runtime=? WHERE id=?', (runtime, bot_id))
        return self._restart_if_running(owner_id, bot_id)

    def set_db_slot(self, owner_id: int, bot_id: str, slot_key: str):
        """Remember the database server of a bot ('' = no database). Can be chosen once."""
        bot = self._check_writable(owner_id, bot_id)
        if bot.get('db_slot') is not None: raise FleetError('The database server of this bot is already chosen.')
        if not re.fullmatch(r'[a-f0-9]{12}|', slot_key or ''): raise FleetError('Invalid database server.')
        with self._conn() as c: c.execute('UPDATE hosted_bots SET db_slot=? WHERE id=? AND db_slot IS NULL', (slot_key or '', bot_id))

    def db_slot_counts(self):
        """{server key: number of bots using it} - used to balance and limit database servers."""
        with self._conn() as c:
            rows = c.execute("SELECT db_slot,COUNT(*) AS n FROM hosted_bots WHERE db_slot IS NOT NULL AND db_slot!='' GROUP BY db_slot").fetchall()
        return {r['db_slot']: int(r['n']) for r in rows}

    def bot_record(self, bot_id: str):
        """Everything the panels show about one bot (no secrets)."""
        with self._conn() as c:
            row = c.execute('SELECT id,owner_id,name,username,status,disabled,want_running,runtime,db_slot '
                            'FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
        return dict(row) if row else None

    def all_bots(self):
        """Every hosted bot, for the admin panel (no secrets)."""
        with self._conn() as c:
            rows = c.execute('SELECT id,owner_id,name,username,status,disabled,want_running,runtime,db_slot '
                             'FROM hosted_bots ORDER BY created_at').fetchall()
        return [dict(r) for r in rows]

    def _bot_row(self, bot_id: str):
        with self._conn() as c:
            row = c.execute('SELECT runtime,db_slot FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
        return dict(row) if row else {'runtime': None, 'db_slot': None}

    def _token(self, bot_id: str):
        with self._conn() as c:
            row = c.execute('SELECT token_enc FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
        if not row: raise FleetError('Bot not found')
        return self.fernet.decrypt(row['token_enc'].encode()).decode()

    # ------------------------------------------------------------------ file paths
    def _safe_rel(self, rel: str) -> str:
        """Validate a path relative to a bot folder (e.g. "bot.py" or "handlers/start.py")."""
        rel = str(rel or '').replace('\\', '/').strip('/')
        parts = rel.split('/') if rel else []
        if not parts or len(parts) > 20 or len(rel) > 500:
            raise FleetError('Unsafe filename')
        for part in parts:
            if part in ('', '.', '..') or part != part.strip() or not SAFE_NAME_RE.fullmatch(part):
                raise FleetError('Unsafe filename')
        if any(part in HIDDEN_DIRS for part in parts[:-1]):
            raise FleetError('Unsafe filename')
        return '/'.join(parts)

    _safe_file = _safe_rel

    def _path(self, bot_id: str, rel: str) -> Path:
        folder = self._bot_dir(bot_id)
        path = (folder / self._safe_rel(rel)).resolve()
        if folder not in path.parents:
            raise FleetError('Invalid file path')
        return path

    @staticmethod
    def _allowed_type(rel: str) -> bool:
        """Every file type is accepted (libraries, data, assets, compiled modules, ...);
        only runtime-generated or temporary names are refused."""
        name = rel.rsplit('/', 1)[-1]
        return name not in {'.token', 'bot.log', 'runtime.env'} and not name.endswith(('.uploading', '.restoring'))

    @staticmethod
    def file_key(rel: str) -> str:
        """Short stable key for a file, small enough for Telegram button data."""
        return hashlib.sha1(rel.encode()).hexdigest()[:10]

    def file_by_key(self, owner_id: int, bot_id: str, key: str) -> str:
        for rel in self.files(owner_id, bot_id):
            if self.file_key(rel) == key:
                return rel
        raise FleetError('File not found. It may have been deleted already.')

    def file_size(self, owner_id: int, bot_id: str, rel: str) -> int:
        self.get_bot(owner_id, bot_id)
        path = self._path(bot_id, rel)
        return path.stat().st_size if path.is_file() else 0

    def files(self, owner_id: int, bot_id: str):
        """All customer files of a bot as relative paths (top-level files first)."""
        self.get_bot(owner_id, bot_id)
        folder = self._bot_dir(bot_id)
        out = []
        for root, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in HIDDEN_DIRS]
            for name in names:
                if name == '.token' or name.startswith('bot.log') or name.endswith(('.uploading', '.restoring')):
                    continue
                out.append((Path(root) / name).relative_to(folder).as_posix())
        return sorted(out, key=lambda r: (r.count('/'), r.lower()))

    def _check_writable(self, owner_id: int, bot_id: str):
        bot = self.get_bot(owner_id, bot_id)
        if self.account(owner_id)['suspended']: raise FleetError('Your hosting account is suspended.')
        if bot['disabled']: raise FleetError('This bot has been disabled by an administrator.')
        return bot

    def _write_file(self, bot_id: str, rel: str, data: bytes):
        path = self._path(bot_id, rel)
        if path.is_dir(): raise FleetError(f'{rel} is a folder.')
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists(): self._snapshot_file(bot_id, rel, path)
        tmp = path.with_name(path.name + '.uploading')
        tmp.write_bytes(data); os.replace(tmp, path)

    _COPY_MARK_RE = re.compile(r'\s*\(\d+\)$|\s*-?\s*copy(\s*\d+)?$', re.IGNORECASE)

    def upload_name(self, owner_id: int, bot_id: str, filename: str):
        """Pick the name an uploaded file is saved under, in the bot's top folder.

        - "boot.py" (not there yet)            -> boot.py
        - "boot.py" again (boot.py exists)     -> boot2.py, then boot3.py ... (the original is never overwritten)
        - "boot (1).py" / "boot copy.py"       -> a copy of boot.py -> boot2.py
        - "boot2.py" (not there yet)           -> boot2.py
        - "boot2.py" (already there)           -> boot3.py
        Returns (saved_name, origin): origin is the name the file was copied from, or None.
        """
        self.get_bot(owner_id, bot_id)
        name = os.path.basename(str(filename or '').replace('\\', '/')).strip() or 'file'
        stem, dot, ext = name.rpartition('.') if '.' in name else (name, '', '')
        ext_part = f'.{ext}' if dot else ''
        existing = {f.lower() for f in self.files(owner_id, bot_id) if '/' not in f}
        # 1) duplicate markers from phones/Telegram: "boot (1)", "boot copy"
        root = self._COPY_MARK_RE.sub('', stem).strip() or stem
        is_copy = root != stem
        # 2) a number at the end, when the plain name is already there: "boot2" -> "boot"
        digits = re.match(r'^(.*?[^\d\s])(\d+)$', root)
        if digits and (digits.group(1) + ext_part).lower() in existing:
            root = digits.group(1); is_copy = True
        base_name = (root + ext_part) if is_copy else name
        if base_name.lower() not in existing:
            return base_name, None
        # the base name is taken: count up from 2 on the root
        counter_root = re.sub(r'\d+$', '', root) or root
        n = 2
        while f'{counter_root}{n}{ext_part}'.lower() in existing: n += 1
        return f'{counter_root}{n}{ext_part}', base_name

    def save_file(self, owner_id: int, bot_id: str, filename: str, data: bytes, max_bytes=FILE_MAX_BYTES, restart=True):
        self._check_writable(owner_id, bot_id)
        rel = self._safe_rel(filename)
        if len(data) > max_bytes: raise FleetError('File exceeds the upload size limit.')
        if not self._allowed_type(rel): raise FleetError('Unsupported file type')
        self._write_file(bot_id, rel, data)
        if restart: self._restart_if_running(owner_id, bot_id)
        return rel

    def save_zip(self, owner_id: int, bot_id: str, data: bytes):
        """Unpack an uploaded ZIP into the bot folder.

        A single wrapping folder (e.g. "MyBot-main/") is removed so the main files land at the top.
        Existing files with the same name are replaced (the old copy is kept as a version);
        other existing files are left alone. Returns {'saved': [...], 'skipped': [...], 'entry': name|None}.
        """
        self._check_writable(owner_id, bot_id)
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise FleetError('That is not a valid ZIP file.')
        saved, skipped = [], []
        with archive:
            entries = []
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise FleetError('Password-protected ZIP files are not supported.')
                raw = info.filename.replace('\\', '/')
                parts = [x for x in raw.split('/') if x not in ('', '.')]
                if not parts:
                    continue
                if any(x in ZIP_JUNK_DIRS for x in parts[:-1]) or parts[-1] in ZIP_JUNK_FILES or parts[-1].startswith('._'):
                    continue
                if '..' in parts or ((info.external_attr >> 16) & 0o170000) == 0o120000:   # traversal / symlink
                    skipped.append(raw); continue
                entries.append((parts, info))
            if not entries:
                raise FleetError('The ZIP file has no usable files.')
            # Strip wrapping folders: "MyBot-main/bot.py" -> "bot.py".
            while all(len(p) > 1 for p, _ in entries) and len({p[0] for p, _ in entries}) == 1:
                entries = [(p[1:], i) for p, i in entries]
            if len(entries) > ZIP_MAX_FILES:
                raise FleetError(f'The ZIP has too many files (max {ZIP_MAX_FILES}).')
            if sum(i.file_size for _, i in entries) > ZIP_MAX_TOTAL_BYTES:
                raise FleetError(f'The ZIP is too large when unpacked (max {ZIP_MAX_TOTAL_BYTES // 1048576} MB).')
            total = 0
            for parts, info in entries:
                rel = '/'.join(parts)
                try:
                    rel = self._safe_rel(rel)
                except FleetError:
                    skipped.append(rel); continue
                if not self._allowed_type(rel) or info.file_size > FILE_MAX_BYTES:
                    skipped.append(rel); continue
                with archive.open(info) as src:
                    content = src.read(info.file_size + 1)
                total += len(content)
                if len(content) != info.file_size or total > ZIP_MAX_TOTAL_BYTES:
                    raise FleetError('The ZIP file is damaged or its sizes are wrong.')
                try:
                    self._write_file(bot_id, rel, content)
                    saved.append(rel)
                except (FleetError, OSError):
                    skipped.append(rel)
        if not saved:
            raise FleetError('No supported files were found in the ZIP.')
        folder = self._bot_dir(bot_id)
        runtime = self._bot_row(bot_id).get('runtime')
        entry = self._entry(folder, runtime)
        found = self.runtime_of(self._entry(folder)) if not entry else None   # e.g. a Node bot uploaded as Python
        return {'saved': saved, 'skipped': skipped,
                'entry': entry.relative_to(folder).as_posix() if entry else None,
                'other_runtime': found if found and found != runtime else None}

    def file_path(self, owner_id: int, bot_id: str, rel: str) -> Path:
        """Absolute path of one customer file, for downloading it."""
        self.get_bot(owner_id, bot_id)
        path = self._path(bot_id, rel)
        if not path.is_file(): raise FleetError('File not found.')
        if path.stat().st_size > SEND_MAX_BYTES: raise FleetError('This file is bigger than 50 MB, Telegram cannot send it.')
        return path

    def export_zip(self, owner_id: int, bot_id: str) -> Path:
        """Pack every current file of the bot (keeping folders) into a temporary ZIP.
        Generated folders (installed packages, node_modules, caches), logs and secrets are left out.
        The caller deletes the returned file after sending it."""
        bot = self.get_bot(owner_id, bot_id)
        folder = self._bot_dir(bot_id)
        names = self.files(owner_id, bot_id)
        if not names: raise FleetError('This bot has no files yet.')
        fd, tmp = tempfile.mkstemp(prefix=f"{bot['username']}-", suffix='.zip'); os.close(fd)
        tmp = Path(tmp)
        try:
            with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
                for rel in names:
                    try: z.write(folder / rel, arcname=rel)
                    except OSError: pass     # file vanished while the bot was running
            if tmp.stat().st_size > SEND_MAX_BYTES:
                raise FleetError('The ZIP is bigger than 50 MB, Telegram cannot send it. Download single files instead.')
        except Exception:
            tmp.unlink(missing_ok=True); raise
        return tmp

    @staticmethod
    def runtime_of(path: Optional[Path]):
        if not path: return None
        return 'python' if path.suffix.lower() == '.py' else 'node'

    def main_file(self, owner_id: int, bot_id: str):
        bot = self.get_bot(owner_id, bot_id)
        folder = self._bot_dir(bot_id)
        entry = self._entry(folder, bot.get('runtime'))
        return entry.relative_to(folder).as_posix() if entry else None

    def _entry(self, folder: Path, runtime: Optional[str] = None):
        """Pick the script to run: package.json "main", a known name, a polling script, then anything runnable.
        With a runtime ('python' / 'node') only scripts of that language are considered."""
        suffixes = RUNTIME_SUFFIXES.get(runtime, RUNNABLE_SUFFIXES)
        pkg = folder / 'package.json'
        if pkg.is_file() and runtime != 'python':
            try:
                main = json.loads(pkg.read_text(encoding='utf-8', errors='replace')).get('main')
                if isinstance(main, str) and main.lower().endswith(('.js', '.mjs', '.cjs')):
                    target = (folder / self._safe_rel(main)).resolve()
                    if folder in target.parents and target.is_file():
                        return target
            except (ValueError, FleetError, OSError, AttributeError):
                pass
        top = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in suffixes),
                     key=lambda p: p.name.lower())
        by_name = {p.name.lower(): p for p in top}
        for name in ENTRY_NAMES:
            if name in by_name:
                return by_name[name]
        candidates = [p for p in top if p.name.lower() not in NOT_ENTRY]
        if len(candidates) == 1:
            return candidates[0]
        markers = ('polling', '__main__', 'run_until_disconnected', 'app.run(', '.launch(', 'client.run(')
        for p in candidates:
            try:
                text = p.read_text(encoding='utf-8', errors='replace')[:200000]
            except OSError:
                continue
            if any(m in text for m in markers):
                return p
        if candidates:
            return candidates[0]
        # Nothing at the top: look one or two folders down for a known main-file name.
        nested = []
        for root, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in HIDDEN_DIRS]
            depth = len(Path(root).relative_to(folder).parts)
            if depth == 0 or depth > 2:
                continue
            for n in names:
                if n.lower() in ENTRY_NAMES and n.lower().endswith(suffixes):
                    nested.append((depth, ENTRY_NAMES.index(n.lower()), Path(root) / n))
        return min(nested)[2] if nested else None

    def _snapshot_file(self, bot_id: str, filename: str, path: Path):
        """Keep a bounded, content-addressed version before replacing a file."""
        if not path.is_file():
            return
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with self._conn() as c:
            row = c.execute('SELECT COALESCE(MAX(version),0) AS v FROM bot_file_versions WHERE bot_id=? AND filename=?', (bot_id, filename)).fetchone()
            version = int(row['v']) + 1
        target_dir = self.backup_dir / bot_id / 'versions'
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f'{hashlib.sha256(filename.encode()).hexdigest()[:12]}-{version}.bak'
        shutil.copy2(path, target)
        with self._conn() as c:
            c.execute('INSERT INTO bot_file_versions(bot_id,filename,version,backup_path,sha256,created_at) VALUES(?,?,?,?,?,?)',
                      (bot_id, filename, version, str(target), digest, time.time()))
            rows = c.execute('SELECT version,backup_path FROM bot_file_versions WHERE bot_id=? AND filename=? ORDER BY version DESC', (bot_id, filename)).fetchall()
            for old in rows[self.backup_retention:]:
                try: Path(old['backup_path']).unlink(missing_ok=True)
                except OSError: pass
                c.execute('DELETE FROM bot_file_versions WHERE bot_id=? AND filename=? AND version=?', (bot_id, filename, old['version']))

    def file_versions(self, owner_id: int, bot_id: str, filename: str):
        self.get_bot(owner_id, bot_id); filename=self._safe_rel(filename)
        with self._conn() as c:
            rows=c.execute('SELECT version,sha256,created_at FROM bot_file_versions WHERE bot_id=? AND filename=? ORDER BY version DESC', (bot_id,filename)).fetchall()
        return [dict(r) for r in rows]

    def restore_file_version(self, owner_id: int, bot_id: str, filename: str, version: int):
        self._check_writable(owner_id, bot_id); filename=self._safe_rel(filename)
        with self._conn() as c:
            row=c.execute('SELECT backup_path FROM bot_file_versions WHERE bot_id=? AND filename=? AND version=?', (bot_id,filename,int(version))).fetchone()
        if not row or not Path(row['backup_path']).is_file(): raise FleetError('That file version is unavailable.')
        target=self._path(bot_id,filename); target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists(): self._snapshot_file(bot_id,filename,target)
        tmp=target.with_name(target.name+'.restoring'); shutil.copy2(row['backup_path'],tmp); os.replace(tmp,target)
        self._restart_if_running(owner_id,bot_id)
        return filename

    def delete_file(self, owner_id: int, bot_id: str, filename: str):
        self.get_bot(owner_id,bot_id); filename=self._safe_rel(filename)
        if filename in {'.token','bot.log'}: raise FleetError('This file cannot be deleted from the file manager.')
        folder=self._bot_dir(bot_id); path=self._path(bot_id,filename)
        if not path.is_file(): raise FleetError('File not found.')
        self._snapshot_file(bot_id,filename,path); path.unlink()
        parent=path.parent
        while parent!=folder and folder in parent.parents:   # tidy up folders left empty
            try:
                if any(x.name not in HIDDEN_DIRS for x in parent.iterdir()): break
                shutil.rmtree(parent)
            except OSError: break
            parent=parent.parent
        return self._restart_if_running(owner_id,bot_id)

    def _restart_if_running(self, owner_id: int, bot_id: str):
        """Restart a running bot so changes apply. Returns 'restarted', 'stopped' (no runnable file left) or None."""
        proc=self.processes.get(bot_id)
        if proc and proc.poll() is None:
            self.stop(owner_id,bot_id)
            try: self.start(owner_id,bot_id)
            except FleetError: return 'stopped'
            return 'restarted'
        return None

    def is_running(self, bot_id: str) -> bool:
        proc=self.processes.get(bot_id)
        return bool(proc and proc.poll() is None)

    def delete_bot(self, owner_id: int, bot_id: str, admin: bool = False):
        """Stop a bot for good and remove it with all its files, versions, backups and settings.

        After this the bot cannot run or be restored by the supervisor/restarts. The owner can
        add the same Telegram bot again later with /addbot, which starts from an empty folder.
        """
        bot=self.get_bot(owner_id,bot_id,admin=admin)
        if bot['disabled'] and not admin:
            raise FleetError('This bot was disabled by an administrator. Contact support to remove it.')
        with self._lock:
            self.stop(int(bot['owner_id']),bot_id,admin=True)
            if os.getenv('BOT_EXECUTION_MODE','docker').strip().lower()=='docker':
                try:
                    subprocess.run(['docker','rm','-f',f'hostbot-{bot_id}'],
                                   env={k: os.environ[k] for k in os.environ if k in ('PATH','HOME','DOCKER_HOST','DOCKER_CONTEXT','DOCKER_CERT_PATH','DOCKER_TLS_VERIFY','SYSTEMROOT')},
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15,check=False)
                except Exception: pass
            with self._conn() as c:
                for table in ('bot_environment','bot_file_versions','bot_backups','fleet_alerts'):
                    c.execute(f'DELETE FROM {table} WHERE bot_id=?',(bot_id,))
                c.execute('DELETE FROM hosted_bots WHERE id=?',(bot_id,))
            self._restart_history.pop(bot_id,None); self._restart_counts.pop(bot_id,None); self._last_backup.pop(bot_id,None)
        for path in (self.root/bot_id, self.backup_dir/bot_id):
            shutil.rmtree(path,ignore_errors=True)
        return bot

    def set_environment(self, owner_id: int, bot_id: str, name: str, value: str):
        self.get_bot(owner_id,bot_id)
        if not ENV_NAME_RE.fullmatch(name) or name in RESERVED_ENV:
            raise FleetError('Invalid or reserved environment variable name.')
        if len(value)>8192: raise FleetError('Environment value is too long (8 KB max).')
        if '\n' in value or '\r' in value: raise FleetError('Environment values cannot contain newline characters.')
        encrypted=self.fernet.encrypt(value.encode()).decode()
        with self._conn() as c:
            c.execute('INSERT INTO bot_environment(bot_id,name,value_enc,updated_at) VALUES(?,?,?,?) ON CONFLICT(bot_id,name) DO UPDATE SET value_enc=excluded.value_enc,updated_at=excluded.updated_at',
                      (bot_id,name,encrypted,time.time()))
        self._restart_if_running(owner_id,bot_id)

    def environment_names(self, owner_id: int, bot_id: str):
        self.get_bot(owner_id,bot_id)
        with self._conn() as c: rows=c.execute('SELECT name FROM bot_environment WHERE bot_id=? ORDER BY name',(bot_id,)).fetchall()
        return [r['name'] for r in rows]

    def delete_environment(self, owner_id: int, bot_id: str, name: str):
        self.get_bot(owner_id,bot_id)
        with self._conn() as c: c.execute('DELETE FROM bot_environment WHERE bot_id=? AND name=?',(bot_id,name))
        self._restart_if_running(owner_id,bot_id)

    def export_environment(self, owner_id: int, bot_id: str) -> str:
        """The customer's variables as .env text, so they can copy, edit and send it back."""
        self.get_bot(owner_id, bot_id)
        values = self._environment(bot_id)
        lines = ["# Environment for your bot.",
                 "# Edit the values, save, and send this file back to the bot.",
                 "# Lines starting with # are ignored. Delete a line to remove that variable.", ""]
        lines += [f"{k}={values[k]}" for k in sorted(values)]
        return "\n".join(lines) + "\n"

    def replace_environment(self, owner_id: int, bot_id: str, text: str) -> dict:
        """Replace ALL customer variables with the KEY=value lines in text (validated before anything is saved)."""
        self.get_bot(owner_id, bot_id)
        if len(text.encode('utf-8')) > 64 * 1024: raise FleetError('That file is too large (64 KB max).')
        new: dict[str, str] = {}
        for number, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith('#'): continue
            if line.startswith('export '): line = line[7:].lstrip()
            if '=' not in line: raise FleetError(f'Line {number} has no "=". Use KEY=value.')
            key, value = (part.strip() for part in line.split('=', 1))
            if not ENV_NAME_RE.fullmatch(key):
                raise FleetError(f'Line {number}: "{key}" is not a valid name. Use capitals, digits and _ (e.g. BOT_MODE).')
            if key in RESERVED_ENV: raise FleetError(f'Line {number}: {key} is reserved by the host.')
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'': value = value[1:-1]
            if len(value) > 8192: raise FleetError(f'Line {number}: value is too long (8 KB max).')
            if '\r' in value: raise FleetError(f'Line {number}: values cannot contain line breaks.')
            new[key] = value
        old = set(self.environment_names(owner_id, bot_id))
        now = time.time()
        with self._conn() as c:
            for key in old - set(new):
                c.execute('DELETE FROM bot_environment WHERE bot_id=? AND name=?', (bot_id, key))
            for key, value in new.items():
                c.execute('INSERT INTO bot_environment(bot_id,name,value_enc,updated_at) VALUES(?,?,?,?) '
                          'ON CONFLICT(bot_id,name) DO UPDATE SET value_enc=excluded.value_enc,updated_at=excluded.updated_at',
                          (bot_id, key, self.fernet.encrypt(value.encode()).decode(), now))
        self._restart_if_running(owner_id, bot_id)
        return {'saved': len(new), 'removed': len(old - set(new))}

    def _environment(self, bot_id: str):
        with self._conn() as c: rows=c.execute('SELECT name,value_enc FROM bot_environment WHERE bot_id=?',(bot_id,)).fetchall()
        return {r['name']:self.fernet.decrypt(r['value_enc'].encode()).decode() for r in rows}

    def create_backup(self, owner_id: int, bot_id: str) -> Path:
        self.get_bot(owner_id,bot_id)
        folder=self._bot_dir(bot_id)
        target_dir=self.backup_dir/bot_id; target_dir.mkdir(parents=True,exist_ok=True)
        target=target_dir/f'backup-{int(time.time())}.zip'
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
            for rel in self.files(owner_id,bot_id):
                z.write(folder/rel,arcname=rel)
            z.writestr('MANIFEST.json',json.dumps({'bot_id':bot_id,'created_at':time.time(),'files':self.files(owner_id,bot_id)},indent=2))
        with self._conn() as c: c.execute('INSERT INTO bot_backups(bot_id,path,size,created_at) VALUES(?,?,?,?)',(bot_id,str(target),target.stat().st_size,time.time()))
        rows=[]
        with self._conn() as c: rows=c.execute('SELECT id,path FROM bot_backups WHERE bot_id=? ORDER BY created_at DESC',(bot_id,)).fetchall()
        for old in rows[self.backup_retention:]:
            try: Path(old['path']).unlink(missing_ok=True)
            except OSError: pass
            with self._conn() as c: c.execute('DELETE FROM bot_backups WHERE id=?',(old['id'],))
        return target

    def backup_list(self, owner_id: int, bot_id: str):
        self.get_bot(owner_id,bot_id)
        with self._conn() as c: rows=c.execute('SELECT id,size,created_at FROM bot_backups WHERE bot_id=? ORDER BY created_at DESC',(bot_id,)).fetchall()
        return [dict(r) for r in rows]

    def resource_usage(self, owner_id: int, bot_id: str):
        bot=self.get_bot(owner_id,bot_id); proc=self.processes.get(bot_id)
        if not proc or proc.poll() is not None: return {'status':bot['status'],'cpu_percent':0.0,'memory_mb':0.0,'pid':None}
        try:
            import psutil
            p=psutil.Process(proc.pid)
            return {'status':'running','cpu_percent':p.cpu_percent(interval=0.05),'memory_mb':round(p.memory_info().rss/1048576,1),'pid':proc.pid}
        except Exception: return {'status':'running','cpu_percent':0.0,'memory_mb':0.0,'pid':proc.pid}

    def _resource_limits(self, runtime: str):
        """Best-effort limits for trusted-only subprocess mode.

        Do not apply RLIMIT_NPROC (shared by all service processes) or RLIMIT_CPU
        (cumulative CPU seconds kill long-running bots). Docker/cgroups enforce
        production CPU, memory and PID quotas per customer container.
        """
        if os.name == "nt":
            return None
        def apply():
            try:
                import resource
                if runtime == 'python':
                    memory = self.max_memory_mb * 1024 * 1024
                    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
                resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
                resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))
            except Exception:
                pass
        return apply

    def _spawn(self, bot_id: str, folder: Path, script: Path):
        mode = os.getenv('BOT_EXECUTION_MODE', 'docker').strip().lower()
        if mode == 'subprocess' and os.getenv('BOT_ALLOW_UNSAFE_SUBPROCESS', '').lower() != 'true':
            raise FleetError('Unsafe subprocess hosting is disabled. Configure a Docker-capable worker and BOT_EXECUTION_MODE=docker.')
        if mode not in ('docker', 'subprocess'):
            raise FleetError('BOT_EXECUTION_MODE must be docker or subprocess.')

        # Never inherit the host service environment. Only basic runtime variables,
        # the selected customer's own token, and their explicitly configured vars pass.
        env = {k: os.environ[k] for k in ('PATH', 'LANG', 'LC_ALL', 'TMPDIR', 'SYSTEMROOT', 'WINDIR') if k in os.environ}
        host_env = dict(env)
        # Docker client connection settings belong to the host process only.
        for key in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CERT_PATH', 'DOCKER_TLS_VERIFY', 'HOME'):
            if key in os.environ: host_env[key] = os.environ[key]
        token = self._token(bot_id)
        customer_env = self._environment(bot_id)
        env.update({'TELEGRAM_BOT_TOKEN': token, 'BOT_TOKEN': token, 'PYTHONUNBUFFERED': '1'})
        db_slot = self._bot_row(bot_id).get('db_slot')
        if db_slot and self.extra_env:
            try: env.update({k: str(v) for k, v in (self.extra_env(bot_id, db_slot) or {}).items()})
            except Exception: pass
        env.update(customer_env)     # the customer's own variables win
        runtime = 'python' if script.suffix.lower() == '.py' else 'node'
        rel_script = script.relative_to(folder).as_posix()
        req_file = folder / 'requirements.txt'
        if not req_file.is_file() and (script.parent / 'requirements.txt').is_file():
            req_file = script.parent / 'requirements.txt'
        req_rel = req_file.relative_to(folder).as_posix()
        pkg_dir_rel = (script.parent.relative_to(folder) / 'package.json').as_posix()
        if not (folder / pkg_dir_rel).is_file(): pkg_dir_rel = 'package.json'
        node_dir_rel = str(Path(pkg_dir_rel).parent)
        # Installs Node packages when package.json is new or changed, then runs the script. "$0" = script path.
        node_sh = ('cd "$1" && if [ -f package.json ] && { [ ! -f node_modules/.installed ] || [ package.json -nt node_modules/.installed ]; }; '
                   'then npm install --omit=dev --no-audit --no-fund && mkdir -p node_modules && touch node_modules/.installed; fi; cd "$2" && exec node "$0"')

        if mode == 'docker':
            image = (os.getenv('BOT_DOCKER_IMAGE_PYTHON') or os.getenv('BOT_DOCKER_IMAGE') or 'python:3.12-slim') if runtime == 'python' \
                else (os.getenv('BOT_DOCKER_IMAGE_NODE') or 'node:22-slim')
            if runtime == 'python':
                # Install requirements inside the isolated container, not on the host.
                bootstrap = ("import os,runpy,subprocess,sys; "
                    "req='/app/requirements.txt'; target='/tmp/customer-packages'; "
                    "os.makedirs(target,exist_ok=True); "
                    "subprocess.check_call([sys.executable,'-m','pip','install','--disable-pip-version-check','--no-cache-dir','--no-warn-script-location','--target',target,'-r',req]) if os.path.isfile(req) else None; "
                    "sys.path.insert(0,target); sys.path.insert(0,os.path.dirname(" + repr('/app/' + rel_script) + ")); sys.argv=[" + repr('/app/' + rel_script) + "]; runpy.run_path(" + repr('/app/' + rel_script) + ",run_name='__main__')")
                bootstrap = bootstrap.replace("req='/app/requirements.txt'", "req=" + repr('/app/' + req_rel))
                inner = ['python', '-u', '-c', bootstrap]
            else:
                env['npm_config_cache'] = '/tmp/.npm'
                inner = ['sh', '-c', node_sh, f'/app/{rel_script}', f'/app/{node_dir_rel}', '/app']
            env_file = self.backup_dir / bot_id / 'runtime.env'
            env_file.parent.mkdir(parents=True, exist_ok=True)
            env_file.write_text(''.join(f'{k}={v}\n' for k,v in env.items() if k not in ('PATH','LANG','LC_ALL','TMPDIR','SYSTEMROOT','WINDIR')), encoding='utf-8')
            try: os.chmod(env_file, 0o600)
            except OSError: pass
            try:
                subprocess.run(['docker', 'rm', '-f', f'hostbot-{bot_id}'], env=host_env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)
            except Exception:
                pass
            cmd = ['docker', 'run', '--rm', '--name', f'hostbot-{bot_id}',
                   '--memory', f'{self.max_memory_mb}m', '--cpus', os.getenv('BOT_CPU_QUOTA', '1.0'),
                   '--pids-limit', os.getenv('BOT_PIDS_LIMIT', '64'), '--read-only',
                   '--tmpfs', '/tmp:rw,nosuid,size=256m',
                   '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                   '--user', os.getenv('BOT_CONTAINER_USER', f'{os.getuid()}:{os.getgid()}' if hasattr(os, 'getuid') else '65534:65534'),
                   '--network', os.getenv('BOT_DOCKER_NETWORK', 'bridge'),
                   '--env-file', str(env_file),
                   '-v', f'{folder}:/app:rw', '-w', '/app', image, *inner]
        else:
            if runtime == 'python':
                # No Docker (e.g. Render): install the customer's requirements into a private
                # per-bot folder (inside the child process, so the host never blocks) and run the script.
                pkg_dir = str(folder / '.packages')
                bootstrap = ("import hashlib,os,runpy,subprocess,sys; "
                    "req=" + repr(str(req_file)) + "; target=" + repr(pkg_dir) + "; "
                    "os.makedirs(target,exist_ok=True); marker=os.path.join(target,'.req-hash'); "
                    "h=hashlib.sha256(open(req,'rb').read()).hexdigest() if os.path.isfile(req) else ''; "
                    "done=open(marker).read() if os.path.isfile(marker) else None; "
                    "(subprocess.check_call([sys.executable,'-m','pip','install','--disable-pip-version-check','--no-cache-dir','--no-warn-script-location','--target',target,'-r',req]), open(marker,'w').write(h)) if (h and h!=done) else None; "
                    "sys.path.insert(0,target); sys.path.insert(0," + repr(str(script.parent)) + "); sys.argv=[" + repr(str(script)) + "]; runpy.run_path(" + repr(str(script)) + ",run_name='__main__')")
                cmd = [sys.executable, '-u', '-c', bootstrap]
            else:
                env['npm_config_cache'] = str(folder / '.packages' / 'npm-cache')
                cmd = ['sh', '-c', node_sh, str(script), str(folder / node_dir_rel), str(folder)]

        log_path = folder / 'bot.log'
        if log_path.exists() and log_path.stat().st_size > 5 * 1024 * 1024:
            rotated = folder / 'bot.log.1'
            try:
                rotated.unlink(missing_ok=True); os.replace(log_path, rotated)
            except OSError: pass
        log = open(log_path, 'a', encoding='utf-8')
        kwargs = {'cwd': str(folder), 'env': host_env if mode == 'docker' else env, 'stdout': log, 'stderr': subprocess.STDOUT,
                  'start_new_session': (os.name != 'nt')}
        if os.name != 'nt' and mode == 'subprocess':
            kwargs['preexec_fn'] = self._resource_limits(runtime)
        if mode == 'subprocess': self._kill_pidfile(bot_id)   # never leave an old copy running beside the new one
        try:
            proc = subprocess.Popen(cmd, **kwargs)
            if mode == 'subprocess':
                try:
                    self._pid_file(bot_id).parent.mkdir(parents=True, exist_ok=True)
                    self._pid_file(bot_id).write_text(str(proc.pid), encoding='utf-8')
                except OSError as e:
                    log.warning(f'could not record pid for {bot_id}: {e}')
        except Exception:
            log.close()
            raise
        self.processes[bot_id] = proc
        self.logs[bot_id] = log
        with self._conn() as c:
            c.execute("UPDATE hosted_bots SET status='running', want_running=1 WHERE id=?", (bot_id,))
        return proc

    def start(self, owner_id: int, bot_id: str, admin=False):
        bot = self.get_bot(owner_id, bot_id, admin=admin)
        account = self.account(int(bot['owner_id']))
        if account['suspended'] and not admin: raise FleetError('Your hosting account is suspended.')
        if account.get('expires_at') and float(account['expires_at']) <= time.time() and not admin: raise FleetError('Your hosting plan has expired. Contact support to renew.')
        if bot['disabled']: raise FleetError('Bot disabled by administrator.')
        with self._lock:
            old = self.processes.get(bot_id)
            if old and old.poll() is None: return {'pid': old.pid, 'status': 'running'}
            folder = self._bot_dir(bot_id)
            runtime = bot.get('runtime')
            script = self._entry(folder, runtime)
            if not script:
                if runtime == 'python': raise FleetError('This is a Python bot: upload a .py file (e.g. bot.py) or a ZIP with one.')
                if runtime == 'node': raise FleetError('This is a Node.js bot: upload a .js file (e.g. index.js) or a ZIP with one.')
                raise FleetError('Upload a bot.py / bot.js file or a ZIP of your bot first.')
            proc = self._spawn(bot_id, folder, script)
            self._restart_counts[bot_id] = 0
            self._restart_history.pop(bot_id, None)
            return {'pid': proc.pid, 'status': 'running'}

    def _pid_file(self, bot_id: str) -> Path:
        return self.backup_dir / bot_id / 'bot.pid'

    def _docker_stop(self, bot_id: str):
        """Stop the container by name. Runs even when the 'docker run' wrapper has already exited."""
        env = {k: os.environ[k] for k in ('PATH','HOME','DOCKER_HOST','DOCKER_CONTEXT','DOCKER_CERT_PATH','DOCKER_TLS_VERIFY','SYSTEMROOT') if k in os.environ}
        for args in (['docker', 'stop', '--time', '5', f'hostbot-{bot_id}'], ['docker', 'rm', '-f', f'hostbot-{bot_id}']):
            try:
                subprocess.run(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)
            except Exception:
                pass

    def _kill_pidfile(self, bot_id: str):
        """Stop the process group recorded for this bot, if it is still alive (checked by its folder, so a reused PID is never touched)."""
        pid_file = self._pid_file(bot_id)
        try:
            pid = int(pid_file.read_text(encoding='utf-8').strip())
        except (OSError, ValueError):
            return
        folder = str(self._bot_dir(bot_id))
        try:
            proc = psutil.Process(pid)
            cmd = ' '.join(proc.cmdline())
            if folder in cmd or proc.cwd() == folder:
                victims = proc.children(recursive=True) + [proc]
                for v in victims:
                    try: v.terminate()
                    except psutil.Error: pass
                _, alive = psutil.wait_procs(victims, timeout=5)
                for v in alive:
                    try: v.kill()
                    except psutil.Error: pass
        except (psutil.Error, OSError):
            pass
        try: pid_file.unlink()
        except OSError: pass

    def stop(self, owner_id: int, bot_id: str, admin=False, intent=True):
        """intent=True: the owner or admin chose to stop it (clears want_running).
        intent=False: internal stop (restart, plan expiry, suspension): the bot stays wanted."""
        self.get_bot(owner_id, bot_id, admin=admin)
        with self._lock:
            mode = os.getenv('BOT_EXECUTION_MODE', 'docker').strip().lower()
            p = self.processes.get(bot_id)
            if mode == 'docker':
                self._docker_stop(bot_id)
            if p and p.poll() is None:
                try:
                    if os.name != 'nt': os.killpg(p.pid, signal.SIGTERM)
                    else: p.terminate()
                    p.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    try:
                        if os.name != 'nt': os.killpg(p.pid, signal.SIGKILL)
                        else: p.kill()
                    except Exception: pass
                    try: p.wait(timeout=3)
                    except Exception: pass
                except (ProcessLookupError, PermissionError):
                    pass
            self._kill_pidfile(bot_id)          # covers bots started before a host restart
            self.processes.pop(bot_id, None)
            log = self.logs.pop(bot_id, None)
            if log:
                try: log.close()
                except Exception: pass
            with self._conn() as c:
                c.execute("UPDATE hosted_bots SET status='stopped', want_running=CASE WHEN ?=1 THEN 0 ELSE want_running END WHERE id=?",
                          (1 if intent else 0, bot_id))
        return {'status':'stopped'}

    def _monitor(self):
        while not self._stop_event.wait(5):
            if self._retry and not self._stop_event.is_set():
                try: self._retry_due()
                except Exception as e: log.error(f'retry loop: {e}')
            to_restart = []
            with self._lock:
                for bot_id, proc in list(self.processes.items()):
                    if time.time() - self._last_backup.get(bot_id, 0) >= self.backup_interval:
                        try:
                            with self._conn() as c: row_owner=c.execute('SELECT owner_id FROM hosted_bots WHERE id=?',(bot_id,)).fetchone()
                            self._last_backup[bot_id]=time.time()
                            if row_owner: self.create_backup(int(row_owner['owner_id']),bot_id)
                        except Exception: self._last_backup[bot_id]=time.time()
                    rc = proc.poll()
                    self._tot_add[bot_id] = self._tot_add.get(bot_id, 0.0) + 5
                    if rc is None:
                        self._up_add[bot_id] = self._up_add.get(bot_id, 0.0) + 5
                        continue
                    self.processes.pop(bot_id, None)
                    log = self.logs.pop(bot_id, None)
                    if log:
                        try: log.close()
                        except Exception: pass
                    with self._conn() as c:
                        row = c.execute('SELECT owner_id,disabled FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
                        if not self._stop_event.is_set():   # a shutdown is not a crash: keep the state for the next boot
                            c.execute("UPDATE hosted_bots SET status='stopped' WHERE id=?", (bot_id,))
                    if not row or row['disabled'] or self._stop_event.is_set():
                        continue
                    now = time.time()
                    history = [t for t in self._restart_history.get(bot_id, []) if now-t < self.restart_window]
                    history.append(now); self._restart_history[bot_id] = history
                    if len(history) > self.max_restarts:
                        with self._conn() as c:
                            c.execute("UPDATE hosted_bots SET status='crashloop' WHERE id=?", (bot_id,))
                        continue
                    to_restart.append((bot_id, min(2 ** (len(history)-1), 30)))
            try:
                with self._conn() as c:   # bots that gave up (crash loop) count as down time
                    for r in c.execute("SELECT id FROM hosted_bots WHERE status='crashloop'").fetchall():
                        self._tot_add[r['id']] = self._tot_add.get(r['id'], 0.0) + 5
                if time.time() - self._last_flush >= 60:
                    self._last_flush = time.time(); self._flush_uptime()
                if time.time() - self._last_schedule_check >= 30:
                    self._last_schedule_check = time.time(); self._run_schedules()
            except Exception:
                pass
            for bot_id, delay in to_restart:
                if self._stop_event.wait(delay):
                    break
                with self._lock:
                    try:
                        if bot_id in self.processes:
                            continue
                        with self._conn() as c:
                            row = c.execute('SELECT disabled FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
                        if not row or row['disabled']:
                            continue
                        folder = self._bot_dir(bot_id)
                        script = self._entry(folder, self._bot_row(bot_id).get('runtime'))
                        if script:
                            self._spawn(bot_id, folder, script)
                    except Exception:
                        with self._conn() as c:
                            c.execute("UPDATE hosted_bots SET status='crashloop' WHERE id=?", (bot_id,))

    # ---------- restart, schedule, uptime, GitHub, plan summary ----------
    def restart(self, owner_id: int, bot_id: str, admin=False):
        self.get_bot(owner_id, bot_id, admin=admin)
        self.stop(owner_id, bot_id, admin=admin, intent=False)
        return self.start(owner_id, bot_id, admin=admin)

    def set_schedule(self, owner_id: int, bot_id: str, hour):
        """Daily auto-restart at a local hour (0-23, see HOST_TZ_OFFSET). None turns it off."""
        self._check_writable(owner_id, bot_id)
        if hour is not None and not (0 <= int(hour) <= 23): raise FleetError('Hour must be 0-23.')
        with self._conn() as c:
            c.execute('UPDATE hosted_bots SET restart_hour=? WHERE id=?', (None if hour is None else int(hour), bot_id))

    def set_github(self, owner_id: int, bot_id: str, url, branch):
        self._check_writable(owner_id, bot_id)
        with self._conn() as c:
            c.execute('UPDATE hosted_bots SET github_url=?, github_branch=? WHERE id=?', (url, branch, bot_id))

    def health_score(self, bot_id: str):
        """Health of one bot, 0-100: uptime 40 · stability 30 · status 20 · setup 10."""
        row = self._bot_row(bot_id)
        parts = {}
        up = self.uptime_percent(bot_id)
        parts['uptime'] = round(0.4 * (70 if up is None else up), 1)          # new bots: neutral 70%
        recent = [t for t in self._restart_history.get(bot_id, []) if time.time() - t < self.restart_window]
        parts['stability'] = max(0, 30 - 10 * len(recent))                    # each recent crash costs 10
        if self.is_running(bot_id): parts['status'] = 20
        elif row.get('want_running'): parts['status'] = 5                     # wanted but down
        else: parts['status'] = 15                                            # stopped on purpose
        parts['setup'] = 10 if self._entry(self._bot_dir(bot_id), row.get('runtime')) else 0
        return {'score': int(round(sum(parts.values()))), 'parts': parts}

    def uptime_percent(self, bot_id: str):
        """Share of hosted time the bot was alive (None until it has been tracked for a minute)."""
        with self._conn() as c:
            r = c.execute('SELECT up_seconds,tracked_seconds FROM hosted_bots WHERE id=?', (bot_id,)).fetchone()
        if not r: return None
        up = float(r['up_seconds']) + self._up_add.get(bot_id, 0.0)
        tot = float(r['tracked_seconds']) + self._tot_add.get(bot_id, 0.0)
        if tot < 60: return None
        return max(0.0, min(100.0, up / tot * 100.0))

    def storage_used(self, owner_id: int, bot_id: str) -> int:
        total = 0
        folder = self._bot_dir(bot_id)
        for rel in self.files(owner_id, bot_id):
            try: total += (folder / rel).stat().st_size
            except OSError: pass
        return total

    def plan_summary(self, owner_id: int):
        acc = self.account(owner_id)
        return {'plan': acc.get('plan_name') or 'free', 'expires_at': acc.get('expires_at'),
                'bots_used': len(self.list_bots(owner_id)), 'bot_limit': self.owner_limit(owner_id),
                'ram_mb': self.max_memory_mb, 'cpu': os.getenv('BOT_CPU_QUOTA', '1.0'),
                'storage_mb': self.storage_limit_mb}

    def _flush_uptime(self):
        if not (self._up_add or self._tot_add): return
        up, tot = self._up_add, self._tot_add
        self._up_add, self._tot_add = {}, {}
        try:
            with self._conn() as c:
                for bid in set(up) | set(tot):
                    c.execute('UPDATE hosted_bots SET up_seconds=up_seconds+?, tracked_seconds=tracked_seconds+? WHERE id=?',
                              (up.get(bid, 0.0), tot.get(bid, 0.0), bid))
        except Exception:
            for k, v in up.items(): self._up_add[k] = self._up_add.get(k, 0.0) + v
            for k, v in tot.items(): self._tot_add[k] = self._tot_add.get(k, 0.0) + v

    def _run_schedules(self):
        local_hour = (time.gmtime().tm_hour + self.tz_offset) % 24
        with self._conn() as c:
            rows = c.execute('SELECT id,owner_id,name,last_auto_restart FROM hosted_bots '
                             'WHERE restart_hour=? AND disabled=0', (local_hour,)).fetchall()
        for r in rows:
            if time.time() - float(r['last_auto_restart'] or 0) < 23 * 3600: continue
            if not self.is_running(r['id']): continue
            try:
                self.restart(int(r['owner_id']), r['id'])
                ok = True
            except Exception:
                ok = False
            with self._conn() as c:
                c.execute('UPDATE hosted_bots SET last_auto_restart=? WHERE id=?', (time.time(), r['id']))
            self.schedule_events.append({'owner_id': int(r['owner_id']), 'name': r['name'], 'ok': ok})

    def pop_schedule_events(self):
        events, self.schedule_events = self.schedule_events, []
        return events

    def restore_running(self):
        """Start again every bot the owner wants running. A failed start is retried in the background
        (see _retry_due) instead of marking the bot stopped, so nothing is lost on a redeploy."""
        with self._conn() as c:
            rows = c.execute("SELECT owner_id,id FROM hosted_bots WHERE want_running=1 AND disabled=0").fetchall()
        restored = 0
        now = time.time()
        for row in rows:
            try:
                self.start(int(row['owner_id']), row['id'])
                restored += 1
            except Exception as e:
                log.warning(f"Could not restore bot {row['id']} yet: {e}. Will retry.")
                self._retry[row['id']] = {'owner': int(row['owner_id']), 'due': now + 60, 'tries': 1, 'error': str(e)}
                with self._conn() as c:
                    c.execute("UPDATE hosted_bots SET status='error' WHERE id=?", (row['id'],))
        return restored

    def _retry_due(self):
        """Called by the monitor loop: retry bots whose restore failed (every minute, up to 20 tries)."""
        now = time.time()
        for bot_id, info in list(self._retry.items()):
            if now < info['due']:
                continue
            try:
                self.start(info['owner'], bot_id)
                self._retry.pop(bot_id, None)
                log.info(f"Bot {bot_id} restored after retry")
            except FleetError as e:
                if 'disabled' in str(e).lower() or 'suspended' in str(e).lower() or 'expired' in str(e).lower():
                    self._retry.pop(bot_id, None)     # plan/admin state: not a transient failure, stop retrying
                    continue
                info['tries'] += 1; info['error'] = str(e); info['due'] = now + 60
                if info['tries'] >= 20:
                    self._retry.pop(bot_id, None)
                    log.error(f"Bot {bot_id} could not be restored after 20 tries: {e}")
            except Exception as e:
                info['tries'] += 1; info['error'] = str(e); info['due'] = now + 60
                if info['tries'] >= 20: self._retry.pop(bot_id, None)

    def close(self):
        """Host shutdown (e.g. a Render redeploy): stop the processes but KEEP each bot marked 'running',
        so restore_running() starts them again when the host comes back."""
        self._stop_event.set()
        self._flush_uptime()
        mode = os.getenv('BOT_EXECUTION_MODE', 'docker').strip().lower()
        for bot_id, proc in list(self.processes.items()):
            try:
                if mode == 'docker': self._docker_stop(bot_id)
                if proc.poll() is None:
                    if os.name != 'nt': os.killpg(proc.pid, signal.SIGTERM)
                    else: proc.terminate()
                    try: proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        if os.name != 'nt': os.killpg(proc.pid, signal.SIGKILL)
                        else: proc.kill()
                self._kill_pidfile(bot_id)
            except Exception: pass
        self.processes.clear()

    def set_disabled(self, bot_id: str, disabled: bool):
        with self._conn() as c: c.execute('UPDATE hosted_bots SET disabled=? WHERE id=?', (int(disabled), bot_id))
        if disabled:
            with self._conn() as c: row=c.execute('SELECT owner_id FROM hosted_bots WHERE id=?',(bot_id,)).fetchone()
            if row: self.stop(int(row['owner_id']), bot_id, admin=True)

    def log_tail(self, owner_id: int, bot_id: str, lines=80, admin=False):
        self.get_bot(owner_id, bot_id, admin=admin)
        path=self._bot_dir(bot_id)/'bot.log'
        if not path.exists(): return ''
        return '\n'.join(path.read_text(errors='replace').splitlines()[-max(1,min(lines,300)):])
