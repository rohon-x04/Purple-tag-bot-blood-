"""Purple Tag - Telegram group tag bot.
Install:  pip install "python-telegram-bot>=21"
Run:      BOT_TOKEN=123:abc python purple_tag_bot.py
"""
import asyncio, html, os, random, sqlite3, time

from telegram import Update
from telegram.error import RetryAfter, TelegramError
from telegram.ext import Application, ContextTypes, MessageHandler, filters

db = sqlite3.connect("purple_tag.db")
db.execute("CREATE TABLE IF NOT EXISTS members(chat INT, user INT, seen REAL, "
           "off INT DEFAULT 0, PRIMARY KEY(chat, user))")
for col in ("name TEXT", "username TEXT", "joined REAL DEFAULT 0", "msgs INT DEFAULT 0", "afk TEXT"):
    try:
        db.execute(f"ALTER TABLE members ADD COLUMN {col}")
    except sqlite3.OperationalError:
        pass  # column already exists
db.execute("CREATE TABLE IF NOT EXISTS settings(chat INT PRIMARY KEY, emojis TEXT, "
           "size INT DEFAULT 5, delay INT DEFAULT 3, welcome INT DEFAULT 0)")

EMOJIS = "💜 💚 💙 🧡 💛 🌸 ⭐ 🔥 🍀 🎈 🦋 🌈 🍓 🐼"
COLOURS = "❤️ 🧡 💛 💚 💙 💜 🖤 🤍"
running, paused = {}, set()

HELP = """💜 Purple Tag
Everyone: /help /ping /count /top /afk /admins /reg /unreg
Admins:
/all /tag /tagone /tagnew /taginactive
/nametag /colortag /gmtag /gntag /vctag
/pause /resume /stop /status
/setemoji /setsize /setdelay /welcome on|off"""

# command: (default text, SQL condition, age in seconds, style)
TAGS = {
    "all": ("📣 Hey!", "1", 0, ""),
    "tag": ("📣 Hey!", "seen>=?", 7 * 86400, ""),
    "tagone": ("📣 Hey!", "1", 0, "one"),
    "tagnew": ("🎉 Welcome, newcomers!", "joined>=?", 86400, ""),
    "taginactive": ("👀 We miss you!", "seen<?", 7 * 86400, ""),
    "nametag": ("📣 Hey!", "1", 0, "name"),
    "colortag": ("🎨 Hey!", "1", 0, "colour"),
    "gmtag": ("☀️ Good morning!", "1", 0, ""),
    "gntag": ("🌙 Good night!", "1", 0, ""),
    "vctag": ("🎙 Join the voice chat!", "1", 0, ""),
}


def run(sql, *args):
    rows = db.execute(sql, args).fetchall()
    db.commit()
    return rows


def save(chat, user, joined=False):
    if user.is_bot:
        return
    now = time.time()
    run("INSERT OR IGNORE INTO members(chat,user,seen) VALUES(?,?,?)", chat, user.id, now)
    run("UPDATE members SET seen=?, name=?, username=? WHERE chat=? AND user=?",
        now, user.first_name, (user.username or "").lower(), chat, user.id)
    if joined:
        run("UPDATE members SET joined=? WHERE chat=? AND user=?", now, chat, user.id)


def settings(chat):
    run("INSERT OR IGNORE INTO settings(chat) VALUES(?)", chat)
    return run("SELECT emojis,size,delay,welcome FROM settings WHERE chat=?", chat)[0]


def link(user, label):
    return f'<a href="tg://user?id={user}">{html.escape(label)}</a>'


async def send(msg, body):
    while True:
        try:
            return await msg.chat.send_message(
                body, parse_mode="HTML",
                message_thread_id=msg.message_thread_id if msg.is_topic_message else None)
        except RetryAfter as e:
            wait = e.retry_after
            await asyncio.sleep(getattr(wait, "total_seconds", lambda: wait)() + 1)


async def is_admin(msg):
    if msg.sender_chat and msg.sender_chat.id == msg.chat_id:  # anonymous admin
        return True
    member = await msg.chat.get_member(msg.from_user.id)
    return member.status in ("administrator", "creator")


async def tag(msg, rows, text, style):
    chat = msg.chat_id
    emojis, size, delay, _ = settings(chat)
    pool = (COLOURS if style == "colour" else emojis or EMOJIS).split()
    size = 1 if style == "one" else size
    try:
        for i in range(0, len(rows), size):
            while chat in paused:
                await asyncio.sleep(1)
            group = rows[i:i + size]
            # skip anyone who used /unreg after tagging started
            off = {r[0] for r in run("SELECT user FROM members WHERE chat=? AND off=1", chat)}
            mentions = " ".join(
                link(u, (name or "friend") if style == "name" else random.choice(pool))
                for u, name in group if u not in off)
            if mentions:
                await send(msg, f"{html.escape(text)}\n{mentions}")
                await asyncio.sleep(delay)
    except TelegramError as e:
        print("Tagging failed:", e)


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat, user = msg.chat_id, msg.from_user
    for new in msg.new_chat_members or []:
        save(chat, new, joined=True)
        if not new.is_bot and settings(chat)[3]:
            await send(msg, f"💜 Welcome, {link(new.id, new.first_name)}!")
    if msg.left_chat_member:
        run("DELETE FROM members WHERE chat=? AND user=?", chat, msg.left_chat_member.id)
        return
    if user:
        save(chat, user)

    parts = (msg.text or "").split(maxsplit=1)
    if not parts:
        return
    word, _, target = parts[0].lower().partition("@")
    if parts[0].lower() == "@all":
        cmd = "all"
    elif word.startswith("/") and target in ("", context.bot.username.lower()):
        cmd = word[1:]
    else:
        cmd = ""
    arg = parts[1].strip()[:500] if len(parts) > 1 else ""

    if user and not user.is_bot and cmd != "afk":
        if run("SELECT 1 FROM members WHERE chat=? AND user=? AND afk IS NOT NULL", chat, user.id):
            run("UPDATE members SET afk=NULL WHERE chat=? AND user=?", chat, user.id)
            await msg.reply_text("Welcome back 💜")
        run("UPDATE members SET msgs=msgs+1 WHERE chat=? AND user=?", chat, user.id)

    # tell people when someone they reply to or @mention is away
    replied = msg.reply_to_message.from_user if msg.reply_to_message else None
    names = {w[1:].strip(".,!?").lower() for w in msg.text.split() if w.startswith("@")}
    for uid, name, uname, afk in run(
            "SELECT user,name,username,afk FROM members WHERE chat=? AND afk IS NOT NULL", chat):
        if (replied and replied.id == uid) or uname in names:
            await msg.reply_text(f"{name} is away: {afk}")

    if not cmd:
        return
    if cmd == "help":
        await msg.reply_text(HELP)
    elif cmd == "ping":
        start = time.monotonic()
        reply = await msg.reply_text("Pong…")
        await reply.edit_text(f"Pong! {int((time.monotonic() - start) * 1000)} ms")
    elif cmd == "count":
        total, off = run("SELECT COUNT(*), COALESCE(SUM(off),0) FROM members WHERE chat=?", chat)[0]
        await msg.reply_text(f"Known members: {total}\nOpted out: {off}")
    elif cmd == "top":
        rows = run("SELECT name,msgs FROM members WHERE chat=? ORDER BY msgs DESC LIMIT 10", chat)
        await msg.reply_text("🏆 Most active\n" + "\n".join(
            f"{i}. {n} - {m}" for i, (n, m) in enumerate(rows, 1)))
    elif cmd == "afk" and user and not user.is_bot:
        run("UPDATE members SET afk=? WHERE chat=? AND user=?", arg[:100] or "AFK", chat, user.id)
        await msg.reply_text("You're marked away 💤")
    elif cmd in ("reg", "unreg") and user and not user.is_bot:
        run("UPDATE members SET off=? WHERE chat=? AND user=?", int(cmd == "unreg"), chat, user.id)
        await msg.reply_text("You won't be tagged now." if cmd == "unreg" else "You're back on the list 💜")
    elif cmd == "admins":
        if time.time() - context.chat_data.get("admins_at", 0) < 60:
            await msg.reply_text("Please wait a minute before calling admins again.")
            return
        context.chat_data["admins_at"] = time.time()
        admins = [a.user for a in await msg.chat.get_administrators() if not a.user.is_bot]
        for i in range(0, len(admins), 5):
            await send(msg, "🚨 Admins needed\n" + " ".join(
                link(a.id, a.first_name) for a in admins[i:i + 5]))
    elif cmd in TAGS or cmd in ("stop", "pause", "resume", "status", "setemoji",
                                "setsize", "setdelay", "welcome"):
        if not await is_admin(msg):
            await msg.reply_text("Only admins can use this.")
            return
        await admin_command(msg, context, cmd, arg)


async def admin_command(msg, context, cmd, arg):
    chat = msg.chat_id
    task = running.get(chat)
    busy = bool(task and not task.done())
    settings(chat)
    if cmd in TAGS:
        if busy:
            await msg.reply_text("Already tagging. Use /stop first.")
            return
        text, where, age, style = TAGS[cmd]
        values = [chat] + ([time.time() - age] if age else [])
        rows = run(f"SELECT user,name FROM members WHERE chat=? AND off=0 AND {where}", *values)
        if not rows:
            await msg.reply_text("Nobody to tag yet.")
            return
        paused.discard(chat)
        running[chat] = context.application.create_task(tag(msg, rows, arg or text, style))
    elif cmd in ("stop", "pause", "resume"):
        if not busy:
            await msg.reply_text("Nothing is running.")
            return
        if cmd == "stop":
            task.cancel()
        (paused.add if cmd == "pause" else paused.discard)(chat)
        await msg.reply_text({"stop": "Stopped ✋", "pause": "Paused ⏸", "resume": "Resumed ▶️"}[cmd])
    elif cmd == "status":
        emojis, size, delay, welcome = settings(chat)
        state = "paused" if busy and chat in paused else "tagging" if busy else "idle"
        await msg.reply_text(f"State: {state}\nBatch: {size}\nDelay: {delay}s\n"
                             f"Welcome: {'on' if welcome else 'off'}\nEmojis: {emojis or EMOJIS}")
    elif cmd == "setemoji":
        run("UPDATE settings SET emojis=? WHERE chat=?", " ".join(arg.split()[:20])[:100] or None, chat)
        await msg.reply_text("Emojis saved." if arg else "Emojis reset.")
    elif cmd in ("setsize", "setdelay"):
        low, high, col = (1, 5, "size") if cmd == "setsize" else (2, 30, "delay")
        if not (arg.isdecimal() and low <= int(arg) <= high):
            await msg.reply_text(f"Use /{cmd} with a number from {low} to {high}.")
            return
        run(f"UPDATE settings SET {col}=? WHERE chat=?", int(arg), chat)
        await msg.reply_text("Saved ✅")
    elif cmd == "welcome":
        if arg.lower() not in ("on", "off"):
            await msg.reply_text("Use /welcome on or /welcome off")
            return
        run("UPDATE settings SET welcome=? WHERE chat=?", int(arg.lower() == "on"), chat)
        await msg.reply_text("Saved ✅")


def main():
    app = Application.builder().token(os.environ["BOT_TOKEN"]).concurrent_updates(True).build()
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.UpdateType.MESSAGE, on_message))
    app.run_polling()


if __name__ == "__main__":
    main()
