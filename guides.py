"""In-bot guides: one for customers, one for admins. Each page is (emoji, short title, HTML text)."""

CUSTOMER_PAGES = [
    ("🚀", "Quick start",
     "<b>Three steps and your bot is live.</b>\n\n"
     "1️⃣ Tap ➕ <b>Add Bot</b> and paste the token from @BotFather.\n"
     "2️⃣ Choose <b>Python</b> or <b>Node.js</b> (and a database server if the host offers one).\n"
     "3️⃣ Send your main file (like <code>bot.py</code>) or a <b>.zip</b> of the whole bot, or link a GitHub repo.\n\n"
     "The bot starts by itself. Open 🤖 <b>My Bots</b> any time to see it, restart it or read its logs.\n\n"
     "💡 Stuck? Tap ❓ Help on any screen, or see 🆘 <b>Troubleshooting</b> in this guide."),
    ("➕", "Adding a bot",
     "<b>Where do I get a token?</b>\n"
     "Open @BotFather → /newbot (new bot) or /mybots → your bot → <b>API Token</b>.\n\n"
     "<b>What happens when I paste it?</b>\n"
     "• I check it with Telegram, then delete your message so it isn't left in the chat.\n"
     "• Your token is stored encrypted and is never shown again.\n"
     "• Your bot gets its own folder, log and settings.\n\n"
     "<b>Limits</b>\n"
     "Your plan decides how many bots you can add (see the plan line in 🤖 <b>My Bots</b>). "
     "To free a slot, delete a bot you no longer use.\n\n"
     "⚠️ If a token ever leaks, send /revoke to @BotFather and add the new token."),
    ("📤", "Uploading files",
     "<b>One file</b>\nSend it as a document. A <code>.py</code> / <code>.js</code> file becomes your main file and the bot is restarted.\n\n"
     "<b>A ZIP</b>\nSend a <code>.zip</code> of the whole bot. It is unpacked with all its folders. A single wrapping folder "
     "(like <code>MyBot-main/</code>) is removed, and clutter such as <code>__pycache__</code> or <code>node_modules</code> is skipped. "
     "The main file is found automatically (<code>bot.py</code>, <code>main.py</code>, <code>index.js</code> …).\n\n"
     "<b>Replacing</b>\nSame name = replaced. Old copies are kept as versions.\n\n"
     "<b>Size</b>\nTelegram lets me download up to 20 MB per file. For bigger projects use 🐙 <b>GitHub deploy</b>.\n\n"
     "<b>Packages</b>\nA <code>requirements.txt</code> (Python) or <code>package.json</code> (Node) is installed for you when the bot starts."),
    ("🐙", "GitHub deploy",
     "<b>Skip the ZIP: deploy straight from GitHub.</b>\n\n"
     "1️⃣ Open your bot → 🐙 <b>GitHub</b>.\n"
     "2️⃣ Send a public repo link, like <code>https://github.com/you/repo</code>\n"
     "   For a branch: <code>https://github.com/you/repo/tree/dev</code>\n"
     "3️⃣ I download it, find the main file and start the bot.\n\n"
     "<b>Updating</b>\nPush to GitHub, then tap 🔄 <b>Pull latest</b>. The bot restarts with the new code.\n\n"
     "<b>Good to know</b>\n"
     "• The repo must be <b>public</b> (private repos are not supported yet).\n"
     "• Files you delete from the repo are not deleted from the bot.\n"
     "• Never put your bot token in a public repo. Use 🔑 <b>Environment</b> instead."),
    ("▶️", "Start, Restart, Stop",
     "<b>On your bot's card</b>\n"
     "▶️ <b>Start</b>: runs the main file.\n"
     "🔁 <b>Restart</b>: stop and start again (use after changing settings).\n"
     "⏹ <b>Stop</b>: turns it off. It stays off until you start it.\n\n"
     "<b>Status colours</b>\n"
     "🟢 Running · 🔴 Stopped · 🟡 Crashing (it keeps failing and was paused) · ⛔ Disabled by the host\n\n"
     "<b>Automatic recovery</b>\n"
     "If your bot crashes, I restart it a few times. If it keeps crashing I pause it and send you a message. "
     "Open 📋 <b>Logs</b>, fix the error, upload the fix and tap ▶️ <b>Start</b>.\n\n"
     "After a host redeploy, bots that were running start again by themselves."),
    ("📋", "Logs and usage",
     "<b>📋 Logs</b>\nShows what your bot prints. The message updates by itself for about 2 minutes (🔴 live). "
     "Tap 🔄 <b>Refresh</b> to go live again, or ⏸ <b>Pause live</b>.\n\n"
     "<b>📊 Usage</b>\n"
     "🧠 RAM, ⚙️ CPU and 💽 Disk bars show how much of your limit you use.\n"
     "📈 <b>Uptime</b> is the share of time your bot was alive while hosted.\n\n"
     "<b>Tips</b>\n"
     "• Add <code>print()</code> / <code>console.log()</code> lines so you can see what is going on.\n"
     "• RAM near the limit? Your bot may be restarted. Load less data at once."),
    ("⏰", "Auto-restart",
     "<b>Restart your bot every day by itself.</b>\n\n"
     "Open your bot → ⚙️ <b>Settings</b> → ⏰ <b>Auto-restart</b> and pick an hour. "
     "The ✅ shows your choice. Pick 🚫 <b>Off</b> to stop it.\n\n"
     "• Only a bot that is running is restarted.\n"
     "• You get a message when it happens.\n"
     "• Times are the host's server time (shown on that screen).\n\n"
     "Useful for bots that slowly use more memory over time."),
    ("🔑", "Secrets (environment)",
     "<b>Keep passwords and API keys out of your code.</b>\n\n"
     "Set one:\n<code>/botenv BOT_ID KEY value</code>\n"
     "Remove one:\n<code>/botenvdel BOT_ID KEY</code>\n"
     "Your BOT_ID is shown in the commands on the 🔑 <b>Environment</b> screen.\n\n"
     "In your code read it like this:\n"
     "Python: <code>os.environ['KEY']</code>\n"
     "Node: <code>process.env.KEY</code>\n\n"
     "• Values are stored encrypted and never shown again, only the names.\n"
     "• The bot restarts when you change one.\n"
     "• Your bot's own token is already given as <code>BOT_TOKEN</code>."),
    ("🗄️", "Database",
     "<b>Your bot can have its own private database.</b>\n\n"
     "When you add a bot you pick a database server (MongoDB, MySQL or PostgreSQL). "
     "⚠️ This choice is final for that bot. If you choose none, you can still use your own database through 🔑 <b>Environment</b>.\n\n"
     "<b>Your bot receives automatically</b>\n"
     "<code>DATABASE_URL</code>, <code>DB_ENGINE</code> and the engine's own variables "
     "(<code>MONGO_URI</code>, <code>MYSQL_*</code> or <code>PG*</code>).\n\n"
     "Python: <code>os.environ['DATABASE_URL']</code>\nNode: <code>process.env.DATABASE_URL</code>\n\n"
     "Tap 🗄️ <b>My Database</b> in the main menu (or /mydb) for details. Deleting the bot also deletes its database."),
    ("📂", "Files and versions",
     "<b>📂 Files</b> lists every file, including folders. Tap a file to:\n"
     "⬇️ <b>Download</b> it · 🔄 <b>Replace</b> it (send the new file) · 🗑 <b>Delete</b> it (asks first).\n\n"
     "<b>Versions</b>\nEvery time a file is replaced or deleted, the old copy is kept.\n"
     "See them: <code>/botversions BOT_ID filename</code>\n"
     "Go back to one: <code>/botrestore BOT_ID filename VERSION</code>\n\n"
     "Made a mistake? Restore the old version, then 🔁 <b>Restart</b>."),
    ("💾", "Backups and downloads",
     "<b>💾 Backup</b> (Settings) makes a ZIP of your bot and sends it to you. Backups also run automatically every day.\n\n"
     "<b>⬇️ Download ZIP</b> sends all current files with their folders, plus a database export if you have one.\n\n"
     "<b>When your bot is deleted</b>\nYou get a final backup first.\n\n"
     "Not included: installed packages, caches, logs and your token.\n"
     "Telegram only sends files up to 50 MB."),
    ("🖥️", "Terminal",
     "<b>Run simple commands in your own folder.</b>\n\n"
     "<code>/term pip install requests</code>\n"
     "<code>/term npm install discord.js</code>\n"
     "<code>/term ls</code> · <code>/term cat .env</code> · <code>/term tail bot.log</code>\n"
     "<code>/term rm old.py</code> · <code>/term mv a.py b.py</code>\n\n"
     "• Allowed: pip, python, node, npm, ls, cat, head, tail, pwd, mkdir, rm, mv, cp.\n"
     "• Commands stop after 90 seconds.\n"
     "• No pipes or <code>&amp;&amp;</code>.\n"
     "• To keep a bot running, use ▶️ Start, not the terminal."),
    ("📜", "Command cheat sheet",
     "/start: main menu\n"
     "/addbot: add a bot\n"
     "/mybots: manage your bots\n"
     "/botenv · /botenvdel: secrets\n"
     "/botversions · /botrestore: file versions\n"
     "/term: terminal\n"
     "/backup: download a backup\n"
     "/mydb: database info\n"
     "/stats: your stats\n"
     "/cancel: stop what I'm waiting for\n"
     "/help: short help\n\n"
     "Most things are buttons, so you rarely need to type."),
    ("🆘", "Troubleshooting",
     "<b>Bot won't start</b>\nNo main file yet? Upload one. Wrong language? Settings → 🔤 <b>Language</b>.\n\n"
     "<b>Status shows 🟡 Crashing</b>\nOpen 📋 <b>Logs</b>, read the last lines, fix the error and upload the fix.\n\n"
     "<b>\"Module not found\"</b>\nAdd it to <code>requirements.txt</code> (or <code>package.json</code>) and 🔁 Restart.\n\n"
     "<b>Bot token rejected</b>\nCopy the full token again from @BotFather.\n\n"
     "<b>Bot doesn't answer</b>\nCheck 📋 Logs. Make sure your code reads <code>BOT_TOKEN</code> and that no other copy of the bot is running somewhere else.\n\n"
     "<b>File too big</b>\nPut it in a ZIP, or use 🐙 GitHub deploy.\n\n"
     "<b>Plan expired or account suspended</b>\nContact support from the main menu."),
    ("🗑", "Deleting a bot",
     "Settings → 🗑 <b>Delete bot</b>. I always ask you to confirm.\n\n"
     "When you confirm:\n"
     "• the bot stops right away and will not run again\n"
     "• you receive a final backup ZIP\n"
     "• its files, versions, backups, settings and database are removed\n\n"
     "You can add the same token again later with ➕ <b>Add Bot</b>, but it starts empty.\n"
     "A bot disabled by the host can't be deleted by you. Contact support."),
]

ADMIN_PAGES = [
    ("👑", "Admin overview",
     "<b>What each button does</b>\n\n"
     "🤖 <b>Fleet Bots</b>: every customer bot, with Stop / Disable / Enable.\n"
     "🗄️ <b>DB Servers</b>: the database pool and how many customers use each server.\n"
     "👥 <b>Total Users</b>: how many people use the bot.\n"
     "⏱️ <b>Bot Uptime</b>: how long the host has been running.\n"
     "📝 <b>Logs</b>: system log info.\n"
     "📖 <b>Admin Commands</b>: the typed commands.\n\n"
     "Things that need a value (a user ID, a number of days) are typed as commands. "
     "Everything else is a button.\n\n"
     "Only IDs set as <code>OWNER_ID</code>, <code>ADMIN_ID</code> or added with /addadmin see this panel."),
    ("🤖", "Managing customer bots",
     "<b>Fleet Bots → tap a bot</b> to see its ID, owner and status.\n\n"
     "⏹ <b>Stop</b>: stops it now. The customer can start it again.\n"
     "🚫 <b>Disable</b>: stops it and blocks it. The customer can't start or delete it until you ✅ <b>Enable</b> it.\n"
     "✅ <b>Enable</b>: lets the customer use it again.\n\n"
     "<b>Typed version</b>\n"
     "<code>/fleetadmin</code> lists bots\n"
     "<code>/fleetadmin stop BOT_ID</code>\n"
     "<code>/fleetadmin disable BOT_ID</code>\n"
     "<code>/fleetadmin enable BOT_ID</code>\n\n"
     "Use Disable for abuse (spam, scams, phishing). Use Stop for a quick pause."),
    ("💳", "Plans and accounts",
     "<b>Give a customer a plan</b>\n"
     "<code>/fleetadmin plan USER_ID COUNT DAYS</code>\n"
     "Example: <code>/fleetadmin plan 123456789 3 30</code> = 3 bots for 30 days.\n\n"
     "<b>Change only the bot limit</b>\n"
     "<code>/fleetadmin limit USER_ID COUNT</code>\n\n"
     "<b>Suspend / reactivate an account</b>\n"
     "<code>/fleetadmin suspend USER_ID</code>: stops all their bots and blocks new ones.\n"
     "<code>/fleetadmin activate USER_ID</code>\n\n"
     "• When a plan expires, the customer can't start bots until you renew it.\n"
     "• The default limit for everyone is <code>MAX_BOTS_PER_USER</code> (5).\n"
     "• Payments are not automatic yet: you receive payment, then run the plan command."),
    ("🗄️", "Database servers",
     "<b>Give customers private databases.</b>\n\n"
     "Add up to 20 free servers in Render → Environment as <code>CUSTOMER_DB_1</code>, <code>CUSTOMER_DB_2</code> … "
     "(MongoDB, MySQL or PostgreSQL, in any mix). Also set <code>DB_SECRET</code> to a long random text and never change it.\n\n"
     "<b>🗄️ DB Servers</b> (or /dbstats) shows each server and its customers.\n\n"
     "• Customers pick a server when they add a bot; the choice is final.\n"
     "• <code>DB_MAX_PER_SERVER</code> caps customers per server (0 = no cap). Full servers show ⛔.\n"
     "• MySQL/PostgreSQL: each bot gets its own database and login. "
     "MongoDB Atlas free: bots get the cluster login, so only use it for customers you trust.\n"
     "• Never reuse <code>MONGO_URI</code> (your host data) as a customer server."),
    ("🚫", "Users and moderation",
     "<code>/ban USER_ID [REASON]</code>: blocks someone from the bot.\n"
     "<code>/unban USER_ID</code>\n"
     "<code>/addadmin USER_ID</code>: makes someone an admin.\n"
     "<code>/removeadmin USER_ID</code>\n"
     "<code>/addpremium USER_ID DAYS</code>: old-style premium for a number of days. "
     "For hosting plans use <code>/fleetadmin plan</code> instead.\n\n"
     "<b>Finding a user's ID</b>\nBot IDs are in 🤖 Fleet Bots. A customer's Telegram ID is the Owner number shown on their bot.\n\n"
     "<b>Abuse routine</b>\n"
     "1️⃣ 🚫 Disable the bot.\n"
     "2️⃣ <code>/fleetadmin suspend USER_ID</code> if the account is the problem.\n"
     "3️⃣ <code>/ban USER_ID reason</code> for repeat offenders."),
    ("📢", "Broadcast",
     "<code>/broadcast Your message here</code>\n\n"
     "Sends your message to every user of the bot.\n\n"
     "• Keep it short and clear: maintenance times, new features, price changes.\n"
     "• Test it on a short message first.\n"
     "• Users who blocked the bot simply don't receive it.\n\n"
     "Tip: also post announcements in your updates channel (<code>UPDATE_CHANNEL</code>). "
     "It shows as an 📢 <b>Updates</b> button in everyone's menu."),
    ("📝", "Monitoring",
     "<b>In Telegram</b>\n"
     "👥 <b>Total Users</b>: users and running scripts.\n"
     "⏱️ <b>Bot Uptime</b>: time since the last start. A redeploy resets it.\n"
     "📝 <b>Logs</b>: log info.\n\n"
     "<b>Web panel</b>\n"
     "Open <code>https://your-service.onrender.com/admin</code>. It asks for the password you set as <code>ADMIN_PASSWORD</code>. "
     "You can see the running bots and stop them, search a file or user ID, ban or unban users, "
     "give or remove premium days, and send a message to all users.\n\n"
     "⚠️ If <code>ADMIN_PASSWORD</code> is empty, the web panel is open to anyone. Always set it.\n\n"
     "<b>Health check</b>\nRender uses <code>/health</code> to know the service is alive."),
    ("⚙️", "Render settings",
     "<b>Required</b>\n"
     "<code>BOT_TOKEN</code> host bot token · <code>OWNER_ID</code> · <code>ADMIN_ID</code> · "
     "<code>FLEET_SECRET</code> (32+ random characters, never change it: it protects customer tokens)\n\n"
     "<b>Storage</b>\n<code>MONGO_URI</code>, <code>MONGO_DB_NAME</code>: without them everything is lost on redeploy.\n\n"
     "<b>Limits</b>\n"
     "<code>MAX_BOTS_PER_USER</code> · <code>BOT_MEMORY_MB</code> (RAM) · <code>BOT_CPU_QUOTA</code> · "
     "<code>BOT_STORAGE_MB</code> (shown to customers) · <code>HOST_TZ_OFFSET</code> (hours from UTC for the auto-restart clock)\n\n"
     "<b>Look</b>\n<code>UPDATE_CHANNEL</code> (updates button) · <code>YOUR_USERNAME</code> (support button) · <code>ADMIN_PASSWORD</code>\n\n"
     "<b>Run mode</b>\n<code>BOT_EXECUTION_MODE</code>: <code>subprocess</code> on Render, <code>docker</code> on a VPS."),
    ("🛡️", "Safety checklist",
     "✅ Set <code>ADMIN_PASSWORD</code>, <code>FLEET_SECRET</code> and <code>DB_SECRET</code>.\n"
     "✅ Connect <code>MONGO_URI</code> so data survives redeploys.\n"
     "✅ Never commit tokens or <code>.env</code> to GitHub. If one leaked, /revoke it in @BotFather.\n"
     "✅ Watch 🤖 Fleet Bots for bots that keep crashing or use lots of resources.\n"
     "✅ Disable abusers (spam, scams, phishing) quickly.\n\n"
     "⚠️ <b>Important</b>\nOn Render, customer bots run on the same machine as your host bot (subprocess mode). "
     "A customer's script could try to read the host's secrets. Only host people you trust, "
     "or move to a Docker-capable server (<code>BOT_EXECUTION_MODE=docker</code>) before opening to the public."),
    ("🆘", "Admin troubleshooting",
     "<b>Customers lost files after a redeploy</b>\nMONGO_URI is missing or unreachable. Check Render logs and set it.\n\n"
     "<b>Customer can't start a bot</b>\nPlan expired, account suspended, or bot disabled. Check with /fleetadmin and fix.\n\n"
     "<b>Customer tokens stopped working after a change</b>\n<code>FLEET_SECRET</code> was changed. Put the old value back.\n\n"
     "<b>No database step for customers</b>\nNo <code>CUSTOMER_DB_*</code> set, or all servers are offline or full. See 🗄️ DB Servers.\n\n"
     "<b>A bot keeps crashing</b>\nThe customer gets a message after a few tries. If it spams the host, 🚫 Disable it.\n\n"
     "<b>Auto-restart at the wrong time</b>\nSet <code>HOST_TZ_OFFSET</code> to your hours from UTC."),
]
