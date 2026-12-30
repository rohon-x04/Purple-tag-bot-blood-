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

EMOJIS = "💜💚💙❤️🧡💛🌸⭐🔥🍀🎈🦋🌈🍓🐼".replace("\ufe0f", "")
ACTIVE_DAYS = 7
running = {}  # chat id -> current tagging task


def save(chat, user, off=None):
    if user.is_bot:
        return
    db.execute("INSERT INTO members(chat,user,seen) VALUES(?,?,?) "
               "ON CONFLICT(chat,user) DO UPDATE SET seen=excluded.seen",
               (chat, user.id, time.time()))
    if off is not None:
        db.execute("UPDATE members SET off=? WHERE chat=? AND user=?", (off, chat, user.id))
    db.commit()


async def is_admin(msg):
    if msg.sender_chat and msg.sender_chat.id == msg.chat_id:  # anonymous admin
        return True
    member = await msg.chat.get_member(msg.from_user.id)
    return member.status in ("administrator", "creator")


async def tag(msg, ids, size, text):
    for i in range(0, len(ids), size):
        mentions = " ".join(
            f'<a href="tg://user?id={u}">{random.choice(EMOJIS)}</a>' for u in ids[i:i + size])
        body = f"{html.escape(text)}\n{mentions}"
        while True:
            try:
                await msg.chat.send_message(body, parse_mode="HTML",
                                            message_thread_id=msg.message_thread_id if msg.is_topic_message else None)
                break
            except RetryAfter as e:
                wait = e.retry_after
                await asyncio.sleep(getattr(wait, "total_seconds", lambda: wait)() + 1)
            except TelegramError as e:
                print("Send failed:", e)
                return
        await asyncio.sleep(3)  # stay under group rate limits


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat, user = msg.chat_id, msg.from_user
    for new in msg.new_chat_members or []:
        save(chat, new)
    if msg.left_chat_member:
        db.execute("DELETE FROM members WHERE chat=? AND user=?", (chat, msg.left_chat_member.id))
        db.commit()
        return
    if user:
        save(chat, user)

    parts = (msg.text or "").split(maxsplit=1)
    if not parts:
        return
    cmd, _, target = parts[0].lower().partition("@")
    if parts[0].lower() == "@all":
        cmd = "/all"
    elif target and target != context.bot.username.lower():
        return
    text = parts[1][:500] if len(parts) > 1 else "📣 Hey!"

    if cmd in ("/unreg", "/reg") and user:
        save(chat, user, off=int(cmd == "/unreg"))
        await msg.reply_text("You won't be tagged now." if cmd == "/unreg" else "You're back on the list 💜")
        return
    if cmd not in ("/all", "/tag", "/tagone", "/stop"):
        return
    if not await is_admin(msg):
        await msg.reply_text("Only admins can use this.")
        return
    task = running.get(chat)
    if cmd == "/stop":
        if task and not task.done():
            task.cancel()
            await msg.reply_text("Stopped ✋")
        return
    if task and not task.done():
        await msg.reply_text("Already tagging. Use /stop first.")
        return

    since = time.time() - ACTIVE_DAYS * 86400 if cmd == "/tag" else 0
    ids = [r[0] for r in db.execute(
        "SELECT user FROM members WHERE chat=? AND off=0 AND seen>=?", (chat, since))]
    size = 1 if cmd == "/tagone" else 5  # Telegram notifies only a few mentions per message
    running[chat] = context.application.create_task(tag(msg, ids, size, text))


def main():
    app = Application.builder().token(os.environ["BOT_TOKEN"]).concurrent_updates(True).build()
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.UpdateType.MESSAGE, on_message))
    app.run_polling()


if __name__ == "__main__":
    main()
