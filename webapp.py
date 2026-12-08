"""webapp.py - the Telegram Mini App panels (customer panel and admin panel).

Served by the host's own web server at /app. Two ways in:

* Telegram: the bot's "🖥 Open panel" button opens /app inside Telegram. Every request carries
  Telegram's signed login data (X-Init-Data). It is checked with the bot token, so it cannot be faked.
  Admin pages open only for the Telegram account ID that is an admin in the bot.
* Browser: an admin can sign in with ADMIN_PANEL_PASSWORD (set in the environment). Failed tries are
  limited, and the session cookie is HttpOnly, Secure and SameSite=Strict.

Customers only ever see and act on their own bots (the same owner checks the chat menus use).
"""
import asyncio
import hashlib
import hmac
import json
import secrets
import time
import urllib.parse
from pathlib import Path

from bot_fleet import FleetError

PAGE_FILE = Path(__file__).parent / 'webapp_page.html'
SESSION_TTL = 12 * 3600
INITDATA_MAX_AGE = 24 * 3600
LOGIN_WINDOW = 600
LOGIN_MAX_FAILS = 5
COOKIE = 'panel_session'


def verify_init_data(init_data: str, bot_token: str, now=None):
    """Return the Telegram user (dict) if the login data is genuine and recent, otherwise None."""
    if not init_data or not bot_token:
        return None
    params = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    received = params.pop('hash', None)
    if not received:
        return None
    check = "\n".join(f"{k}={params[k]}" for k in sorted(params))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    try:
        auth_date = int(params.get('auth_date', '0'))
    except ValueError:
        return None
    if (now if now is not None else time.time()) - auth_date > INITDATA_MAX_AGE:
        return None
    try:
        user = json.loads(params.get('user', ''))
    except ValueError:
        return None
    if not isinstance(user, dict) or 'id' not in user:
        return None
    return user


class PanelSessions:
    """Admin sign-in sessions made with the password, plus a limit on wrong passwords."""

    def __init__(self):
        self._sessions = {}     # token -> expiry
        self._fails = {}        # ip -> [timestamps]

    def create(self):
        token = secrets.token_urlsafe(32)
        self._sessions[token] = time.time() + SESSION_TTL
        now = time.time()
        for t in [t for t, exp in self._sessions.items() if exp < now]:
            self._sessions.pop(t, None)
        return token

    def valid(self, token):
        if not token:
            return False
        exp = self._sessions.get(token)
        if exp is None or exp < time.time():
            self._sessions.pop(token, None)
            return False
        return True

    def drop(self, token):
        self._sessions.pop(token, None)

    def locked(self, ip):
        now = time.time()
        recent = [t for t in self._fails.get(ip, []) if now - t < LOGIN_WINDOW]
        self._fails[ip] = recent
        return len(recent) >= LOGIN_MAX_FAILS

    def failed(self, ip):
        self._fails.setdefault(ip, []).append(time.time())


def password_matches(given: str, configured: str) -> bool:
    if not configured:
        return False
    a = hashlib.sha256(given.encode('utf-8')).digest()
    b = hashlib.sha256(configured.encode('utf-8')).digest()
    return hmac.compare_digest(a, b)


def register(app, ctx: dict):
    """Attach the panel routes to the aiohttp application.

    ctx keys: fleet, bot_token, is_admin(uid), admin_password, website_health(), user_count(),
    banned_count(), save_now() (async, optional).
    """
    from aiohttp import web

    fleet = ctx['fleet']
    token = ctx['bot_token']
    is_admin_id = ctx['is_admin']
    admin_password = ctx.get('admin_password') or ''
    sessions = PanelSessions()
    page_html = PAGE_FILE.read_bytes()

    def who(request):
        user = verify_init_data(request.headers.get('X-Init-Data', ''), token)
        if user:
            uid = int(user['id'])
            return {'uid': uid, 'admin': bool(is_admin_id(uid)), 'via': 'telegram',
                    'name': user.get('first_name', '')}
        if sessions.valid(request.cookies.get(COOKIE)):
            return {'uid': None, 'admin': True, 'via': 'password', 'name': 'Admin'}
        return None

    def error(status, message):
        return web.json_response({'error': message}, status=status)

    def csrf_ok(request):
        return request.headers.get('X-Requested-With', '') == 'panel'

    def owner_for(w, bid):
        """Owner of a bot, and whether the caller may act as admin on it."""
        row = fleet.bot_record(bid)
        if w['uid'] is not None:
            return w['uid'], False
        if not row:
            raise FleetError('Bot not found.')
        return int(row['owner_id']), True          # password admin acts on any bot

    def bot_view(owner, bid, row):
        checklist = _checklist(owner, bid, row)
        try:
            health = fleet.health_score(bid)['score']
        except Exception:
            health = None
        return {
            'id': bid,
            'name': row.get('name') or '',
            'username': row.get('username') or '',
            'running': bool(fleet.is_running(bid)),
            'wanted': bool(row.get('want_running')),
            'disabled': bool(row.get('disabled')),
            'status': row.get('status') or 'stopped',
            'health': health,
            'checklist': checklist,
            'ready': all(item['ok'] for item in checklist if item['required']),
        }

    def _checklist(owner, bid, row):
        runtime = row.get('runtime')
        files = fleet.files(owner, bid)
        main = fleet.main_file(owner, bid)
        deps = 'package.json' if runtime == 'node' else 'requirements.txt'
        has_deps = any(f.replace('\\', '/').split('/')[-1] == deps for f in files)
        env_count = len(fleet.environment_names(owner, bid))
        return [
            {'label': 'Language', 'ok': bool(runtime), 'required': True,
             'detail': runtime or 'choose in Settings → Language'},
            {'label': 'Main file', 'ok': bool(main), 'required': True,
             'detail': main or 'upload bot.py, index.js or a ZIP'},
            {'label': 'Dependencies', 'ok': has_deps, 'required': False,
             'detail': deps if has_deps else f'add {deps} if the bot needs packages'},
            {'label': 'Database', 'ok': bool(row.get('db_slot')), 'required': False,
             'detail': 'ready' if row.get('db_slot') else 'optional'},
            {'label': 'Variables', 'ok': env_count > 0, 'required': False,
             'detail': f'{env_count} set' if env_count else 'optional'},
        ]

    # ---------------------------------------------------------------- page and session
    async def page(request):
        return web.Response(body=page_html, content_type='text/html', charset='utf-8',
                            headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})

    async def session(request):
        w = who(request)
        if not w:
            return web.json_response({'signed_in': False, 'admin_password_set': bool(admin_password)})
        return web.json_response({'signed_in': True, 'uid': w['uid'], 'admin': w['admin'],
                                  'via': w['via'], 'name': w['name']})

    async def login(request):
        if not csrf_ok(request):
            return error(400, 'Bad request.')
        ip = request.remote or 'unknown'
        if sessions.locked(ip):
            return error(429, 'Too many wrong passwords. Wait 10 minutes and try again.')
        if not admin_password:
            return error(403, 'Password sign-in is not set up. Open the panel from the bot in Telegram.')
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not password_matches(str(body.get('password', '')), admin_password):
            sessions.failed(ip)
            return error(401, 'Wrong password.')
        tok = sessions.create()
        resp = web.json_response({'ok': True})
        resp.set_cookie(COOKIE, tok, max_age=SESSION_TTL, httponly=True, secure=True,
                        samesite='Strict', path='/app')
        return resp

    async def logout(request):
        if not csrf_ok(request):
            return error(400, 'Bad request.')
        sessions.drop(request.cookies.get(COOKIE))
        resp = web.json_response({'ok': True})
        resp.del_cookie(COOKIE, path='/app')
        return resp

    # ---------------------------------------------------------------- customer panel
    async def my_bots(request):
        w = who(request)
        if not w:
            return error(401, 'Sign in to see your bots.')
        if w['uid'] is None:
            return web.json_response({'bots': [], 'note': 'Open the panel from Telegram to see your own bots.'})
        rows = fleet.list_bots(w['uid'])
        bots = []
        for b in rows:
            bots.append(bot_view(w['uid'], b['id'], fleet.bot_record(b['id']) or b))
        return web.json_response({'bots': bots})

    async def bot_action(request):
        if not csrf_ok(request):
            return error(400, 'Bad request.')
        w = who(request)
        if not w:
            return error(401, 'Sign in first.')
        bid = request.match_info['bid']
        action = request.match_info['action']
        if action not in ('start', 'stop', 'restart'):
            return error(404, 'Unknown action.')
        try:
            owner, as_admin = owner_for(w, bid)
            fn = getattr(fleet, action)
            await asyncio.to_thread(fn, owner, bid, as_admin)
        except FleetError as e:
            return error(400, str(e))
        except Exception:
            return error(500, 'The action did not go through. Try again.')
        if ctx.get('save_now'):
            await ctx['save_now']()
        return web.json_response({'ok': True})

    async def bot_logs(request):
        w = who(request)
        if not w:
            return error(401, 'Sign in first.')
        bid = request.match_info['bid']
        try:
            owner, as_admin = owner_for(w, bid)
            text = fleet.log_tail(owner, bid, lines=120, admin=as_admin)
        except FleetError as e:
            return error(404, str(e))
        return web.json_response({'logs': text or 'No output yet.'})

    # ---------------------------------------------------------------- admin panel
    async def admin_overview(request):
        w = who(request)
        if not w or not w['admin']:
            return error(403, 'Admin access only.')
        rows = fleet.all_bots()
        bots = []
        for r in rows:
            try:
                health = fleet.health_score(r['id'])['score']
            except Exception:
                health = 0
            bots.append({'id': r['id'], 'name': r['name'], 'username': r['username'], 'owner': r['owner_id'],
                         'running': bool(fleet.is_running(r['id'])), 'status': r['status'], 'health': health})
        bots.sort(key=lambda b: b['health'])
        website = await asyncio.to_thread(ctx['website_health'])
        return web.json_response({
            'website': website,
            'bots': bots,
            'users': ctx['user_count'](),
            'banned': ctx['banned_count'](),
            'crashing': sum(1 for b in bots if b['status'] == 'crashloop'),
        })

    app.router.add_get('/app', page)
    app.router.add_get('/app/', page)
    app.router.add_get('/app/api/session', session)
    app.router.add_post('/app/api/login', login)
    app.router.add_post('/app/api/logout', logout)
    app.router.add_get('/app/api/bots', my_bots)
    app.router.add_post('/app/api/bot/{bid}/{action}', bot_action)
    app.router.add_get('/app/api/bot/{bid}/logs', bot_logs)
    app.router.add_get('/app/api/admin/overview', admin_overview)
    return sessions
