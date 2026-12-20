"""Separate Telegram bot for operator-only review. No prospect delivery."""
import os
from .crm import review


def preview(db, store_id):
    row = db.execute("""SELECT s.name,d.message_text,
                    (SELECT MAX(id) FROM events WHERE store_id=s.id AND type='draft_created')
                    FROM stores s JOIN drafts d ON d.store_id=s.id
                    WHERE s.id=? AND s.status='drafted'""", (store_id,)).fetchone()
    if not row or row[2] is None:
        raise ValueError("No pending draft")
    name,message,revision = row
    return {"text":f"#{store_id} · {name}\n\n{message}\n\nYalnızca operatör onayı; müşteriye gönderilmez.",
            "reply_markup":{"inline_keyboard":[[
                {"text":"Onayla","callback_data":f"lead:a:{store_id}:{revision}"},
                {"text":"Reddet","callback_data":f"lead:r:{store_id}:{revision}"}
            ]]}}


def apply_callback(db, callback, admin_id):
    sender = callback.get("from",{}).get("id")
    chat = callback.get("message",{}).get("chat",{})
    if sender != admin_id or chat.get("id") != admin_id or chat.get("type") != "private":
        return "Yetkisiz"
    try:
        prefix,action,store_id,revision = callback.get("data","").split(":")
        if prefix != "lead" or action not in ("a","r"):
            raise ValueError
        review(db,int(store_id),"approve" if action=="a" else "reject",revision=int(revision))
    except (ValueError,TypeError):
        return "Geçersiz veya eski taslak"
    return "Kaydedildi; müşteriye mesaj gönderilmedi"


async def telegram(db, mode, store_id=None, allow_live=False):
    if not allow_live:
        raise ValueError("Telegram disabled; explicit --allow-live required")
    token = os.environ.get("LEAD_BOT_TOKEN","")
    admin_id = int(os.environ.get("LEAD_ADMIN_ID","0"))
    if not token or admin_id <= 0 or token == os.environ.get("BOT_TOKEN"):
        raise ValueError("Configure separate LEAD_BOT_TOKEN and positive LEAD_ADMIN_ID")
    from app.telegram import BotAPI
    bot = BotAPI(token)
    try:
        if mode=="notify":
            await bot("sendMessage",chat_id=admin_id,**preview(db,store_id))
            return 1
        db.execute("CREATE TABLE IF NOT EXISTS operator_state(key TEXT PRIMARY KEY,value INTEGER)")
        db.commit()
        row = db.execute("SELECT value FROM operator_state WHERE key='telegram_offset'").fetchone()
        updates = await bot("getUpdates",offset=row[0] if row else 0,timeout=0,
                            allowed_updates=["callback_query"])
        for item in updates:
            callback=item.get("callback_query")
            if callback:
                result=apply_callback(db,callback,admin_id)
                await bot("answerCallbackQuery",callback_query_id=callback["id"],text=result)
            with db:
                db.execute("INSERT INTO operator_state VALUES('telegram_offset',?) ON CONFLICT(key) DO UPDATE SET value=MAX(value,excluded.value)",
                           (item["update_id"]+1,))
        return len(updates)
    finally:
        await bot.close()
