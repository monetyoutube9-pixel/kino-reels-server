import os, httpx
from telethon import TelegramClient
from telethon.tl.types import DocumentAttributeVideo

_CLIENT = None

async def get_telethon():
    global _CLIENT
    api_id, api_hash, bot_token = os.getenv("TG_API_ID", "").strip(), os.getenv("TG_API_HASH", "").strip(), os.getenv("BOT_TOKEN", "").strip()
    if not (api_id and api_hash and bot_token): return None
    if _CLIENT is None:
        _CLIENT = TelegramClient("/app/data/bot_session", int(api_id), api_hash)
        await _CLIENT.start(bot_token=bot_token)
    elif not _CLIENT.is_connected():
        await _CLIENT.connect()
    return _CLIENT

async def send_reel_to_telegram(chat_id: int, video_path: str, cover_path: str, caption: str, dur: int, w: int, h: int) -> tuple[bool, str]:
    size, bot_token = os.path.getsize(video_path), os.getenv("BOT_TOKEN", "").strip()
    if size <= 48 * 1024 * 1024 and bot_token:
        try:
            async with httpx.AsyncClient(timeout=180.0) as c:
                with open(video_path, "rb") as vf:
                    files = {"video": (os.path.basename(video_path), vf, "video/mp4")}
                    tf = open(cover_path, "rb") if os.path.exists(cover_path) else None
                    if tf: files["thumbnail"] = ("cover.jpg", tf, "image/jpeg")
                    try:
                        r = await c.post(f"https://api.telegram.org/bot{bot_token}/sendVideo",
                            data={"chat_id": str(chat_id), "caption": caption[:1000], "duration": str(int(dur)), "width": str(w), "height": str(h), "supports_streaming": "true"},
                            files=files)
                        if r.json().get("ok"): return True, "Bot API"
                    finally:
                        if tf: tf.close()
        except Exception: pass
    client = await get_telethon()
    if not client: return False, "TG_API_ID / TG_API_HASH sozlanmagan"
    try:
        await client.send_file(int(chat_id), video_path, caption=caption[:1000], thumb=cover_path if os.path.exists(cover_path) else None,
                               supports_streaming=True, attributes=[DocumentAttributeVideo(duration=int(dur), w=w, h=h, supports_streaming=True)])
        return True, "MTProto 2GB"
    except Exception as e:
        return False, str(e)[:200]
