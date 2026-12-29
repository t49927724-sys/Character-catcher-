import asyncio
from datetime import datetime
from html import escape
from itertools import groupby
import io
import json
import logging
import math
import os
import random
import re
import time

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultCachedMpeg4Gif,
    InlineQueryResultCachedPhoto,
    InlineQueryResultCachedVideo,
    InputMediaAnimation,
    InputMediaPhoto,
    InputMediaVideo,
    Update,
)
from telegram.ext import (
    Application,
    CallbackContext,
    CallbackQueryHandler,
    CommandHandler,
    InlineQueryHandler,
    MessageHandler,
    filters as tg_filters,
)


# ==========================================
# Bot Config (GitHub Secrets & Variables)
# ==========================================
def _require_env(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if not val:
        raise RuntimeError(f"Missing required environment variable/secret: {name}")
    return val


def _parse_admin_id() -> int:
    raw = _require_env("ADMIN_ID")
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"Invalid ADMIN_ID value: {raw}") from exc


BOT_TOKEN = _require_env("BOT_TOKEN")
ADMIN_ID = _parse_admin_id()
CARD_CHANNEL_ID = _require_env("CARD_CHANNEL_ID")
DATA_CHANNEL_ID = _require_env("DATA_CHANNEL_ID")

DATA_FILE = "bot_data.json"
RUN_STARTED_AT = time.time()
CHECKPOINT_SYNC_SECONDS = 5 * 3600
FINAL_FLUSH_SECONDS = 5 * 3600 + 50 * 60
SYNC_DELETE_OLD = True

STAR_NAME = "⭐ Sᴛᴀʀ"
VLT_NAME = "💠 Vʟᴛ"
CURRENCY_NAME = STAR_NAME
VLT_RATE = 50.55
VLT_SWAP_RATE = VLT_RATE
DEFAULT_SPAWN_FREQUENCY = 100
SPAWN_EXPIRE_SECONDS = 120

AUCTION_DURATION_SECONDS = 10 * 60  # 10 minutes
AUCTION_MIN_INCREMENT = 35
OWNER_DM_URL = "https://t.me/Tom_2k8"

CASINO_MIN_BET = 10
CASINO_MAX_BET = 1000
CASINO_COOLDOWN_SEC = 5


# ==========================================
# Typography, HTML Sanitizer & Safe Senders
# ==========================================
UI_DIVIDER = "━━━━━━━━━━━━━━"
_SMALL_CAPS = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ",
)
_ALLOWED_TG_TAGS_RE = re.compile(
    r"<(?!/?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|tg-spoiler|blockquote|a(?:\s+href=[\"'][^\"']*[\"'])?)\b)",
    flags=re.IGNORECASE,
)


def _sc(text: str) -> str:
    return str(text).translate(_SMALL_CAPS)


def _stylize_label(text: str) -> str:
    return str(text)


def _sanitize_tg_html(text: str) -> str:
    """Escape unsupported tags while preserving valid Telegram HTML tags."""
    return _ALLOWED_TG_TAGS_RE.sub("&lt;", str(text))


def _strip_tg_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", str(text))


def _ui_row(icon: str, label: str, value_html: str) -> str:
    return f"{icon} <b>{label}</b> · {_sanitize_tg_html(value_html)}"


def _ui_card(title_html: str, rows: list[str], footer_html: str = "") -> str:
    parts = [_sanitize_tg_html(title_html), UI_DIVIDER]
    if rows:
        parts.append("<blockquote>" + "\n".join(_sanitize_tg_html(r) for r in rows) + "</blockquote>")
    if footer_html:
        parts.append(_sanitize_tg_html(footer_html))
    return _sanitize_tg_html("\n".join(parts))


async def _safe_send_message(bot, chat_id, text: str, reply_markup=None, parse_mode: str | None = "HTML", reply_to_message_id: int | None = None):
    safe = _sanitize_tg_html(text) if parse_mode == "HTML" else text
    try:
        return await bot.send_message(
            chat_id=chat_id,
            text=safe,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
            reply_to_message_id=reply_to_message_id,
        )
    except Exception:
        return await bot.send_message(
            chat_id=chat_id,
            text=_strip_tg_tags(text),
            reply_markup=reply_markup,
            reply_to_message_id=reply_to_message_id,
        )


async def _safe_edit_text(query_or_msg, text: str, reply_markup=None, parse_mode: str | None = "HTML"):
    safe = _sanitize_tg_html(text) if parse_mode == "HTML" else text
    try:
        return await query_or_msg.edit_message_text(
            text=safe,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
    except Exception:
        return await query_or_msg.edit_message_text(
            text=_strip_tg_tags(text),
            reply_markup=reply_markup,
        )


async def _safe_edit_caption(query_or_msg, caption: str, reply_markup=None, parse_mode: str | None = "HTML"):
    safe = _sanitize_tg_html(caption) if parse_mode == "HTML" else caption
    try:
        return await query_or_msg.edit_message_caption(
            caption=safe,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
    except Exception:
        return await query_or_msg.edit_message_caption(
            caption=_strip_tg_tags(caption),
            reply_markup=reply_markup,
        )


HELP_TEXT = (
    "━━━━━━━━━━━━━━━\n"
    "✨ <b>ᴄᴏᴍᴍᴀɴᴅꜱ</b> ✨\n"
    "━━━━━━━━━━━━━━━\n\n"
    "✨ <b>ɢᴀᴍᴇ</b>\n"
    "▸ <code>/grab &lt;name&gt;</code> — ᴡᴀɪꜰᴜ ဖမ်းရန်\n"
    "▸ <code>/w</code> — ꜱᴘᴀᴡɴ ရဲ့ ɴᴀᴍᴇ ကြည့်ရန်\n\n"
    "⭐ <b>ᴇᴄᴏɴᴏᴍʏ &amp; ᴀᴜᴄᴛɪᴏɴ</b>\n"
    "▸ <code>/show</code> — ᴅᴍ မှာ ʀᴀʀɪᴛʏ / ᴇᴠᴇɴᴛ အလိုက် ကဒ်ကြည့်ရန်\n"
    "▸ <code>/buy &lt;ID&gt;</code> — 💠 ᴠʟᴛ ဖြင့် ကဒ်ဝယ်ရန်\n"
    "▸ <code>/sell &lt;ID&gt;</code> — ꜱᴄʀᴀᴘ (⭐) သို့မဟုတ် <code>/sell &lt;ID&gt; &lt;start_vlt&gt;</code> လေလံတင်ရန်\n"
    "▸ <code>/bid &lt;ID&gt; &lt;amount&gt;</code> — လေလံဆွဲရန်\n"
    "▸ <code>/balance</code> — လက်ကျန်ကြည့်ရန်\n"
    "▸ <code>/daily</code> — ᴅᴀɪʟʏ ʙᴏɴᴜꜱ ယူရန်\n"
    "▸ <code>/market</code> — ᴍᴀʀᴋᴇᴛ ᴍᴇɴᴜ\n"
    "▸ <code>/buyvlt</code> / <code>/sellvlt &lt;amount&gt;</code>\n"
    "▸ <code>/casino &lt;bet&gt;</code> — ကစားရန်\n"
    "▸ <code>/giftstar</code> / <code>/giftvlt &lt;amount&gt;</code>\n\n"
    "🧩 <b>ᴄᴏʟʟᴇᴄᴛɪᴏɴ</b>\n"
    "▸ <code>/harem</code> — သင့် ᴄᴏʟʟᴇᴄᴛɪᴏɴ\n"
    "▸ <code>/check &lt;ID&gt;</code> — ᴄᴀʀᴅ အသေးစိတ် &amp; Top 1-10 First Grabbers\n"
    "▸ <code>/find &lt;name&gt;</code> — ᴄᴀʀᴅ ရှာရန်\n"
    "▸ <code>/search &lt;name&gt;</code> — ɪɴʟɪɴᴇ ꜱᴇᴀʀᴄʜ\n"
    "▸ <code>/fav &lt;ID&gt;</code> — ꜰᴀᴠᴏʀɪᴛᴇ သတ်မှတ်ရန်\n"
    "▸ <code>/gift &lt;ID&gt;</code> — ကဒ်ပို့ရန်\n\n"
    "➕ <b>ɢʀᴏᴜᴘ</b>\n"
    "▸ <code>/changetime &lt;20-10000&gt;</code> — ꜱᴘᴀᴡɴ ꜰʀᴇQᴜᴇɴᴄʏ\n"
    "▸ <code>/gstop</code> — ᴛᴏᴘ 10\n"
    "▸ <code>/health</code> — ʙᴏᴛ ꜱᴛᴀᴛᴜꜱ\n\n"
    "🛠️ <b>ᴀᴅᴍɪɴ</b>\n"
    "▸ <code>/upload</code> — ᴄᴀʀᴅ တင်ရန် (ᴄᴜꜱᴛᴏᴍ ɪᴅ &amp; ᴠʟᴛ)\n"
    "▸ <code>/delete &lt;ID&gt;</code> — ᴄᴀʀᴅ ဖျက်ရန်\n"
    "▸ <code>/update &lt;ID&gt; &lt;field&gt; &lt;value&gt;</code>\n"
    "▸ <code>/syncdata</code> — ʙᴀᴄᴋᴜᴘ ꜱʏɴᴄ"
)


# ==========================================
# Logging & State Setup
# ==========================================
logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
    handlers=[logging.FileHandler("log.txt"), logging.StreamHandler()],
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
LOGGER = logging.getLogger(__name__)

storage_lock = asyncio.Lock()
channel_sync_lock = asyncio.Lock()
_bot_instance = None
_state_cache: dict | None = None
_last_channel_message_id: int | None = None
_checkpoint_done = False
_final_flush_done = False


def _default_data() -> dict:
    return {
        "seq": 0,
        "characters": {},
        "users": {},
        "groups": {},
        "group_users": {},
        "sudo_users": {},
        "sent_characters": {},
        "message_counts": {},
        "spawn_state": {},
        "auctions": {},
        "wishlists": {},
        "card_grab_history": {},
    }


def _normalize_data(raw: dict) -> dict:
    base = _default_data()
    if not isinstance(raw, dict):
        return base
    try:
        base["seq"] = max(0, int(raw.get("seq", 0) or 0))
    except (TypeError, ValueError):
        base["seq"] = 0
    for dict_key in (
        "characters", "users", "groups", "group_users", "sudo_users",
        "sent_characters", "message_counts", "spawn_state", "auctions",
        "wishlists", "card_grab_history",
    ):
        val = raw.get(dict_key)
        if isinstance(val, dict):
            base[dict_key] = val

    clean_users: dict[str, dict] = {}
    for uid, u_doc in base["users"].items():
        if not isinstance(u_doc, dict):
            continue
        u_copy = dict(u_doc)
        u_copy["id"] = u_copy.get("id", uid)
        raw_stars = u_doc.get("stars", u_doc.get("tokens", 0))
        try:
            u_copy["stars"] = int(raw_stars or 0)
        except (TypeError, ValueError):
            u_copy["stars"] = 0
        u_copy["tokens"] = u_copy["stars"]
        try:
            u_copy["vlt"] = int(u_doc.get("vlt", 0) or 0)
        except (TypeError, ValueError):
            u_copy["vlt"] = 0
        try:
            u_copy["daily_streak"] = max(0, int(u_doc.get("daily_streak", 0) or 0))
        except (TypeError, ValueError):
            u_copy["daily_streak"] = 0
        u_copy["last_daily_at"] = u_doc.get("last_daily_at")
        if not isinstance(u_copy.get("characters"), list):
            u_copy["characters"] = []
        if not isinstance(u_copy.get("favorites"), list):
            u_copy["favorites"] = []
        if u_copy.get("lang") not in ("my", "en"):
            u_copy["lang"] = "my"
        clean_users[str(uid)] = u_copy
    base["users"] = clean_users

    clean_sent: dict[str, list[str]] = {}
    for gid, ids in base["sent_characters"].items():
        if isinstance(ids, list):
            seen = []
            for x in ids:
                sx = str(x)
                if x is not None and sx not in seen:
                    seen.append(sx)
            clean_sent[str(gid)] = seen
    base["sent_characters"] = clean_sent

    clean_counts: dict[str, int] = {}
    for gid, cnt in base["message_counts"].items():
        try:
            clean_counts[str(gid)] = max(0, int(cnt or 0))
        except (TypeError, ValueError):
            clean_counts[str(gid)] = 0
    base["message_counts"] = clean_counts

    clean_spawn: dict[str, dict] = {}
    for gid, st in base["spawn_state"].items():
        if isinstance(st, dict):
            clean_spawn[str(gid)] = dict(st)
    base["spawn_state"] = clean_spawn

    clean_auctions: dict[str, dict] = {}
    for aid, auc in base["auctions"].items():
        if isinstance(auc, dict) and auc.get("card"):
            clean_auctions[str(aid)] = dict(auc)
    base["auctions"] = clean_auctions

    clean_wish: dict[str, list[int]] = {}
    for cid, uids in base["wishlists"].items():
        if isinstance(uids, list):
            clean_wish[str(cid)] = list(dict.fromkeys(int(u) for u in uids if str(u).isdigit()))
    base["wishlists"] = clean_wish

    clean_hist: dict[str, list[dict]] = {}
    for cid, entries in base["card_grab_history"].items():
        if isinstance(entries, list):
            valid = [dict(e) for e in entries if isinstance(e, dict) and str(e.get("user_id", "")).lstrip("-").isdigit()]
            valid.sort(key=lambda e: float(e.get("grabbed_at", 0) or 0))
            clean_hist[str(cid)] = valid[:50]
    base["card_grab_history"] = clean_hist

    max_cid = base["seq"]
    for cid_str in base["characters"].keys():
        if str(cid_str).isdigit():
            max_cid = max(max_cid, int(cid_str))
    base["seq"] = max_cid
    return base


def _read_local_file() -> dict | None:
    if not os.path.exists(DATA_FILE):
        return None
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        return _normalize_data(raw)
    except Exception as e:
        LOGGER.error(f"Failed to read local {DATA_FILE}: {e}")
        return None


def _write_local_file(data: dict) -> None:
    normalized = _normalize_data(data)
    tmp_file = f"{DATA_FILE}.tmp.{os.getpid()}"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(normalized, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_file, DATA_FILE)


async def _try_read_json_from_msg_id(bot, mid: int) -> dict | None:
    try:
        probe = await bot.forward_message(
            chat_id=DATA_CHANNEL_ID,
            from_chat_id=DATA_CHANNEL_ID,
            message_id=mid,
        )
        doc = probe.document
        file_name = (doc.file_name or "") if doc else ""
        try:
            await bot.delete_message(chat_id=DATA_CHANNEL_ID, message_id=probe.message_id)
        except Exception:
            pass
        if doc and (file_name == DATA_FILE or file_name.endswith(".json")):
            tg_file = await bot.get_file(doc.file_id)
            buf = io.BytesIO()
            await tg_file.download_to_memory(out=buf)
            buf.seek(0)
            parsed = json.loads(buf.read().decode("utf-8"))
            if isinstance(parsed, dict):
                return _normalize_data(parsed)
    except Exception:
        return None
    return None


async def _load_from_data_channel(bot) -> dict | None:
    global _last_channel_message_id
    if not DATA_CHANNEL_ID:
        return None
    if _last_channel_message_id:
        for mid in range(_last_channel_message_id, max(0, _last_channel_message_id - 15), -1):
            parsed = await _try_read_json_from_msg_id(bot, mid)
            if parsed is not None:
                _last_channel_message_id = mid
                return parsed
    try:
        latest_probe = await bot.send_message(chat_id=DATA_CHANNEL_ID, text="🔎 ʀᴇꜱᴛᴏʀɪɴɢ ʙᴏᴛ ʙᴀᴄᴋᴜᴘ...")
        anchor_id = latest_probe.message_id
        try:
            await bot.delete_message(chat_id=DATA_CHANNEL_ID, message_id=anchor_id)
        except Exception:
            pass
        for mid in range(anchor_id - 1, max(0, anchor_id - 60), -1):
            parsed = await _try_read_json_from_msg_id(bot, mid)
            if parsed is not None:
                _last_channel_message_id = mid
                return parsed
    except Exception as e:
        LOGGER.warning(f"Could not scan DATA_CHANNEL_ID backups: {e}")
    return None


def _merge_persistent_data(primary: dict, secondary: dict) -> dict:
    a = _normalize_data(primary)
    b = _normalize_data(secondary)
    merged = _default_data()
    merged["seq"] = max(a["seq"], b["seq"])
    merged["characters"] = {**b["characters"], **a["characters"]}
    merged["groups"] = {**b["groups"], **a["groups"]}
    merged["group_users"] = {**b["group_users"], **a["group_users"]}
    merged["sudo_users"] = {**b["sudo_users"], **a["sudo_users"]}
    for uid in set(a["users"].keys()) | set(b["users"].keys()):
        ua = a["users"].get(uid)
        ub = b["users"].get(uid)
        if ua and not ub:
            merged["users"][uid] = ua
        elif ub and not ua:
            merged["users"][uid] = ub
        else:
            if len(ua.get("characters", [])) >= len(ub.get("characters", [])):
                merged["users"][uid] = {**ub, **ua}
            else:
                merged["users"][uid] = {**ua, **ub}
    for gid in set(a["sent_characters"].keys()) | set(b["sent_characters"].keys()):
        comb = []
        for x in b["sent_characters"].get(gid, []) + a["sent_characters"].get(gid, []):
            sx = str(x)
            if sx not in comb:
                comb.append(sx)
        merged["sent_characters"][gid] = comb
    for gid in set(a["message_counts"].keys()) | set(b["message_counts"].keys()):
        merged["message_counts"][gid] = max(a["message_counts"].get(gid, 0), b["message_counts"].get(gid, 0))
    merged["spawn_state"] = {**b["spawn_state"], **a["spawn_state"]}
    merged["auctions"] = {**b["auctions"], **a["auctions"]}
    merged["wishlists"] = {**b["wishlists"], **a["wishlists"]}

    for cid in set(a["card_grab_history"].keys()) | set(b["card_grab_history"].keys()):
        seen_uid: dict[int, dict] = {}
        for e in (b["card_grab_history"].get(cid, []) + a["card_grab_history"].get(cid, [])):
            if not isinstance(e, dict):
                continue
            uid = int(e.get("user_id", 0))
            if uid not in seen_uid or float(e.get("grabbed_at", 0)) < float(seen_uid[uid].get("grabbed_at", 0)):
                seen_uid[uid] = e
        entries = sorted(seen_uid.values(), key=lambda x: float(x.get("grabbed_at", 0)))
        merged["card_grab_history"][cid] = entries[:50]

    return _normalize_data(merged)


async def init_storage(bot) -> None:
    global _bot_instance, _state_cache
    _bot_instance = bot
    async with storage_lock:
        local_data = _read_local_file()
        channel_data = await _load_from_data_channel(bot)
        if channel_data is not None and local_data is not None:
            _state_cache = _merge_persistent_data(channel_data, local_data)
        elif channel_data is not None:
            _state_cache = channel_data
        elif local_data is not None:
            _state_cache = local_data
        else:
            _state_cache = _default_data()
        await asyncio.to_thread(_write_local_file, _state_cache)


def get_data() -> dict:
    global _state_cache
    if _state_cache is None:
        _state_cache = _read_local_file() or _default_data()
    return _state_cache


def save_local_only(data: dict) -> None:
    global _state_cache
    normalized = _normalize_data(data)
    _state_cache = normalized
    _write_local_file(normalized)


async def _push_snapshot_to_channel(snapshot: dict, label: str) -> bool:
    global _last_channel_message_id
    if not _bot_instance or not DATA_CHANNEL_ID:
        return False
    normalized = _normalize_data(snapshot)
    payload = await asyncio.to_thread(
        lambda: json.dumps(normalized, ensure_ascii=False, indent=2).encode("utf-8")
    )
    bio = io.BytesIO(payload)
    bio.name = DATA_FILE
    async with channel_sync_lock:
        old_msg_id = _last_channel_message_id
        caption = _ui_card(
            f"🧩 <b>{escape(_sc(label))}</b>",
            [
                _ui_row("👤", "Users", f"<code>{len(normalized.get('users', {}))}</code>"),
                _ui_row("👥", "Groups", f"<code>{len(normalized.get('groups', {}))}</code>"),
                _ui_row("🃏", "Cards", f"<code>{len(normalized.get('characters', {}))}</code>"),
                _ui_row("🔨", "Auctions", f"<code>{len(normalized.get('auctions', {}))}</code>"),
                _ui_row("🔢", "Seq", f"<code>{normalized.get('seq', 0)}</code>"),
                _ui_row("🕒", "Synced", f"<code>{int(time.time())}</code>"),
            ],
        )
        try:
            sent = await _bot_instance.send_document(
                chat_id=DATA_CHANNEL_ID, document=bio, caption=caption, parse_mode="HTML"
            )
        except Exception:
            bio.seek(0)
            sent = await _bot_instance.send_document(
                chat_id=DATA_CHANNEL_ID, document=bio, caption=_strip_tg_tags(caption)
            )
        _last_channel_message_id = sent.message_id
        if SYNC_DELETE_OLD and old_msg_id and old_msg_id != sent.message_id:
            try:
                await _bot_instance.delete_message(chat_id=DATA_CHANNEL_ID, message_id=old_msg_id)
            except Exception as e:
                LOGGER.warning(f"Could not delete old backup msg {old_msg_id}: {e}")
    return True


async def flush_channel_now(label: str = "Bot Data Backup (Manual Sync)") -> bool:
    async with storage_lock:
        snapshot = await asyncio.to_thread(
            lambda: _normalize_data(json.loads(json.dumps(get_data(), ensure_ascii=False)))
        )
    await asyncio.to_thread(_write_local_file, snapshot)
    return await _push_snapshot_to_channel(snapshot, label=label)


async def _lifecycle_backup_worker() -> None:
    global _checkpoint_done, _final_flush_done
    try:
        while True:
            elapsed = time.time() - RUN_STARTED_AT
            if not _checkpoint_done and elapsed >= CHECKPOINT_SYNC_SECONDS:
                _checkpoint_done = True
                try:
                    await flush_channel_now("Bot Data Backup (5h Checkpoint)")
                except Exception as e:
                    LOGGER.warning(f"5h checkpoint backup failed: {e}")
            if not _final_flush_done and elapsed >= FINAL_FLUSH_SECONDS:
                _final_flush_done = True
                try:
                    await flush_channel_now("Bot Data Backup (Final Flush)")
                except Exception as e:
                    LOGGER.warning(f"Final flush failed: {e}")
                return
            await asyncio.sleep(60)
    except asyncio.CancelledError:
        pass


# ==========================================
# Rarities, Economy, Editions & Media Helpers
# ==========================================
CATEGORY_MAP = {
    "1": "Anime",
    "2": "Waifu",
    "3": "Husbando",
    "4": "Duo",
    "5": "Game",
    "6": "Custom",
}
RARITY_MAP = {
    1: "🟤 COMMON",
    2: "⚪ UNCOMMON",
    3: "🫐 RARE",
    4: "🌕 GOLDENMOON",
    5: "🐦‍🔥 INCREDIBLE",
    6: "⚜️ DIVINE",
    7: "🦚 CROSSVERSE",
    8: "🪞 SUPREME",
    9: "🎞 ULTRA",
}
RARITY_RANK_MAP = {
    "common": 1,
    "uncommon": 2,
    "rare": 3,
    "goldenmoon": 4,
    "incredible": 5,
    "divine": 6,
    "crossverse": 7,
    "supreme": 8,
    "ultra": 9,
}
RARITY_SPAWN_WEIGHTS = {
    1: 100,
    2: 90,
    3: 80,
    4: 70,
    5: 60,
    6: 50,
    7: 40,
    8: 30,
    9: 20,
}
RARITY_PRICE_MAP = {
    "common": 5,
    "uncommon": 10,
    "rare": 25,
    "goldenmoon": 100,
    "incredible": 250,
    "divine": 500,
    "crossverse": 1000,
    "supreme": 2000,
    "ultra": 3000,
}
RARITY_VLT_MAP = {
    "common": 1,
    "uncommon": 2,
    "rare": 3,
    "goldenmoon": 10,
    "incredible": 25,
    "divine": 50,
    "crossverse": 100,
    "supreme": 200,
    "ultra": 300,
}
EDITION_MODES = {"unlimited": "♾️ Uɴʟɪᴍɪᴛᴇᴅ", "limited": "🔒 Lɪᴍɪᴛᴇᴅ"}
OWNER_MODES = {"first_grab": "⚡ Fɪʀꜱᴛ Gʀᴀʙʙᴇʀ", "preset": "👤 Pʀᴇꜱᴇᴛ Oᴡɴᴇʀ", "none": "🚫 Nᴏɴᴇ"}
EVENT_MAPPING = {
    1: {"name": "Summer", "sign": "🏖"},
    2: {"name": "Kimono", "sign": "👘"},
    3: {"name": "Winter", "sign": "☃️"},
    4: {"name": "Valentine", "sign": "💞"},
    5: {"name": "School", "sign": "🎒"},
    6: {"name": "Halloween", "sign": "🎃"},
    7: {"name": "Game", "sign": "🎮"},
    8: {"name": "Tuxedo", "sign": "🎩"},
    9: {"name": "Duo", "sign": "👥"},
    10: {"name": "Maid", "sign": "🧹"},
    11: {"name": "Monsoon", "sign": "☔"},
    12: {"name": "Bunny", "sign": "🐰"},
    13: {"name": "Group", "sign": "🤝🏻"},
    14: {"name": "Saree", "sign": "🥻"},
    15: {"name": "Christmas", "sign": "🎄"},
    16: {"name": "Lord", "sign": "👑"},
    17: {"name": "Normal", "sign": "✨"},
}
SHOW_HEADER_TEXT = (
    "🖼️ <b>ဝယ်ချင်တဲ့ ကဒ်ရဲ့ ʀᴀʀɪᴛʏ သို့မဟုတ် ᴇᴠᴇɴᴛ ကိုရွေးပါ</b>\n"
    "ကြိုက်တဲ့ကဒ်တွေ့ရင် 💠 <b>ᴠʟᴛ</b> နဲ့ တန်းဝယ်နိုင်ပါတယ်\n"
    "(ɴᴏ.1 <b>ᴜʟᴛʀᴀ</b> &amp; ɴᴏ.2 <b>ꜱᴜᴘʀᴇᴍᴇ</b> မှလွဲ၍)။"
)
SHOW_RARITY_BUTTONS = [
    (9, "🎞 Nᴏ.1"),
    (8, "🪞 Nᴏ.2"),
    (7, "🦚 Nᴏ.3"),
    (6, "⚜️ Nᴏ.4"),
    (5, "🐦‍🔥 Nᴏ.5"),
    (4, "🌕 Nᴏ.6"),
    (3, "🫐 Nᴏ.7"),
    (2, "⚪ Nᴏ.8"),
    (1, "🟤 Nᴏ.9"),
]
SHOW_EVENTS = [
    "Anime", "Donghua", "Film", "Meme", "Cartoon", "Manga",
    "Game", "Live-Action", "Angel", "BURMESE Native", "Godlike Edition", "Limited Edition",
]


def _normalize_card_id(raw: str) -> str:
    return re.sub(r"\s+", "", str(raw or "").strip()).upper()


def _rarity_sort_key(character: dict) -> tuple[int, str]:
    raw = character.get("rarity")
    if isinstance(raw, int) and raw in RARITY_MAP:
        return (raw, RARITY_MAP[raw])
    s = str(raw or "").strip()
    if s.isdigit() and int(s) in RARITY_MAP:
        r = int(s)
        return (r, RARITY_MAP[r])
    low = s.lower()
    for key, rank in RARITY_RANK_MAP.items():
        if key in low:
            return (rank, RARITY_MAP[rank])
    return (99, s or RARITY_MAP[1])


def _is_ultra_or_supreme(character: dict) -> bool:
    return _rarity_sort_key(character)[0] in (8, 9)


def _rarity_spawn_weight(character: dict) -> float:
    return max(0.1, float(RARITY_SPAWN_WEIGHTS.get(_rarity_sort_key(character)[0], 20)))


def _card_media_kind(character: dict) -> str:
    kind = str(character.get("media_kind") or "photo").lower()
    return kind if kind in ("photo", "video", "animation") else "photo"


async def _send_card_media(bot, chat_id: int, character: dict, caption: str, reply_markup=None, parse_mode: str = "HTML"):
    kind = _card_media_kind(character)
    src = character.get("img_url")
    safe_cap = _sanitize_tg_html(caption) if parse_mode == "HTML" else caption
    try:
        if kind == "video":
            return await bot.send_video(chat_id=chat_id, video=src, caption=safe_cap, parse_mode=parse_mode, reply_markup=reply_markup, supports_streaming=True)
        if kind == "animation":
            return await bot.send_animation(chat_id=chat_id, animation=src, caption=safe_cap, parse_mode=parse_mode, reply_markup=reply_markup)
        return await bot.send_photo(chat_id=chat_id, photo=src, caption=safe_cap, parse_mode=parse_mode, reply_markup=reply_markup)
    except Exception:
        plain_cap = _strip_tg_tags(caption)
        if kind == "video":
            return await bot.send_video(chat_id=chat_id, video=src, caption=plain_cap, reply_markup=reply_markup, supports_streaming=True)
        if kind == "animation":
            return await bot.send_animation(chat_id=chat_id, animation=src, caption=plain_cap, reply_markup=reply_markup)
        return await bot.send_photo(chat_id=chat_id, photo=src, caption=plain_cap, reply_markup=reply_markup)


def get_card_price(character: dict) -> int:
    """Star reward when grabbing/scrapping a card."""
    rarity_str = str((character or {}).get("rarity") or "").lower()
    for key in ("ultra", "supreme", "crossverse", "divine", "incredible", "goldenmoon", "rare", "uncommon"):
        if key in rarity_str:
            return RARITY_PRICE_MAP[key]
    return RARITY_PRICE_MAP["common"]


def get_card_vlt_value(character: dict) -> int:
    """Card's VLT value (custom_vlt if set, else rarity default)."""
    if isinstance(character, dict):
        raw_custom = character.get("custom_vlt")
        if raw_custom is not None and str(raw_custom).isdigit() and int(raw_custom) > 0:
            return int(raw_custom)
    rarity_str = str((character or {}).get("rarity") or "").lower()
    for key in ("ultra", "supreme", "crossverse", "divine", "incredible", "goldenmoon", "rare", "uncommon"):
        if key in rarity_str:
            return RARITY_VLT_MAP[key]
    return RARITY_VLT_MAP["common"]


def _gallery_price_range(card: dict) -> tuple[int, int]:
    base = max(10, int(get_card_vlt_value(card) or 100))
    low = int(card.get("shop_min_vlt") or round(base * 0.8))
    high = int(card.get("shop_max_vlt") or max(low + AUCTION_MIN_INCREMENT, round(base * 1.5)))
    return low, high


def _grant_card_or_convert_vlt(u_doc: dict, card: dict) -> tuple[bool, int, int]:
    cid = str(card.get("id", ""))
    owned_ids = {str(c.get("id", "")) for c in u_doc.get("characters", []) if isinstance(c, dict)}
    if cid and cid in owned_ids:
        vlt_gain = get_card_vlt_value(card)
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + vlt_gain
        return True, vlt_gain, u_doc["vlt"]
    u_doc.setdefault("characters", []).append(card)
    return False, 0, int(u_doc.get("vlt", 0) or 0)


def _resolve_type_value(event_or_type) -> str:
    if isinstance(event_or_type, dict):
        name = str(event_or_type.get("name") or "").strip()
        sign = str(event_or_type.get("sign") or "").strip()
        return f"{name} {sign}".strip() or "Normal ✨"
    if isinstance(event_or_type, str) and event_or_type.strip():
        return event_or_type.strip()
    return "Normal ✨"


def _format_type_label(character: dict) -> str:
    if "type" in character and character["type"]:
        return _resolve_type_value(character["type"])
    return _resolve_type_value(character.get("event"))


def _normalize_owner_username(raw: str | None) -> str:
    val = str(raw or "").strip()
    val = val.removeprefix("https://t.me/").removeprefix("http://t.me/")
    return val.split("/", 1)[0].strip().lstrip("@").strip()


def _normalize_card_meta(character: dict) -> dict:
    c = dict(character)
    mode = str(c.get("edition_mode") or "unlimited").lower()
    c["edition_mode"] = mode if mode in EDITION_MODES else "unlimited"
    c["media_kind"] = _card_media_kind(c)
    try:
        c["edition_limit"] = max(0, int(c.get("edition_limit", 0) or 0))
    except (TypeError, ValueError):
        c["edition_limit"] = 0
    try:
        c["edition_claimed"] = max(0, int(c.get("edition_claimed", 0) or 0))
    except (TypeError, ValueError):
        c["edition_claimed"] = 0
    o_mode = str(c.get("owner_mode") or "none").lower()
    c["owner_mode"] = o_mode if o_mode in OWNER_MODES else "none"
    c["owner"] = str(c.get("owner") or "").strip()
    c["owner_username"] = _normalize_owner_username(c.get("owner_username") or c.get("owner"))
    c["owner_id"] = c.get("owner_id")
    return c


def _format_edition_label(character: dict) -> str:
    c = _normalize_card_meta(character)
    if c["edition_mode"] == "limited":
        if c["edition_limit"] == 0:
            owner_tag = f"@{c['owner_username']}" if c.get("owner_username") else (c.get("owner") or "Owner")
            return f"🔒 ʟɪᴍɪᴛᴇᴅ 0 · ᴏᴡɴᴇʀ: {owner_tag}"
        return f"🔒 ʟɪᴍɪᴛᴇᴅ ({c['edition_claimed']}/{c['edition_limit']})"
    return EDITION_MODES["unlimited"]


def _is_exclusive_limited_card(character: dict) -> bool:
    c = _normalize_card_meta(character)
    return c["edition_mode"] == "limited" and c["edition_limit"] == 0


def _owner_dm_url_for_card(character: dict) -> str:
    c = _normalize_card_meta(character)
    uname = _normalize_owner_username(c.get("owner_username") or c.get("owner"))
    if uname:
        return f"https://t.me/{uname}"
    return OWNER_DM_URL


def _is_card_available_for_spawn_or_buy(character: dict) -> bool:
    c = _normalize_card_meta(character)
    if c["edition_mode"] == "limited":
        if c["edition_limit"] == 0:
            return True
        return c["edition_claimed"] < c["edition_limit"]
    return True


def _count_user_card(user_doc: dict | None, cid: str) -> int:
    if not isinstance(user_doc, dict):
        return 0
    return sum(1 for c in user_doc.get("characters", []) if isinstance(c, dict) and str(c.get("id")) == str(cid))


def mention_html(user_id, name):
    return f'<a href="tg://user?id={user_id}">{escape(_stylize_label(str(name)))}</a>'


def _format_user_mention(user_id, name: str) -> str:
    safe_name = str(name or "Unknown")
    if user_id is not None and str(user_id).lstrip("-").isdigit():
        return mention_html(user_id, safe_name)
    return f"<b>{escape(_stylize_label(safe_name))}</b>"


def _format_owner_link(character: dict) -> str:
    c = _normalize_card_meta(character)
    if c.get("owner_mode") == "none":
        return ""
    uname = _normalize_owner_username(c.get("owner_username") or c.get("owner"))
    if uname:
        return f'<a href="https://t.me/{escape(uname)}">@{escape(_stylize_label(uname))}</a>'
    owner_id = c.get("owner_id")
    if owner_id is not None and str(owner_id).lstrip("-").isdigit():
        return mention_html(owner_id, str(c.get("owner") or owner_id))
    return ""


def _record_card_grab_history(data: dict, cid: str, user, chat_id: int, chat_title: str | None) -> None:
    history = data.setdefault("card_grab_history", {})
    entries = history.setdefault(str(cid), [])
    uid_int = int(user.id)
    if any(int(e.get("user_id", 0)) == uid_int for e in entries if isinstance(e, dict)):
        return
    entries.append({
        "user_id": uid_int,
        "name": user.first_name or user.username or str(uid_int),
        "chat_id": int(chat_id),
        "group_name": chat_title or str(chat_id),
        "grabbed_at": time.time(),
    })
    entries.sort(key=lambda e: float(e.get("grabbed_at", 0)))
    history[str(cid)] = entries[:50]


def _build_card_first_grabbers_section(data: dict, cid: str, limit: int = 10) -> str:
    entries = (data.get("card_grab_history") or {}).get(str(cid)) or []
    top = [e for e in entries if isinstance(e, dict)][:limit]
    if not top:
        return "🏆 <b>ꜰɪʀꜱᴛ ɢʀᴀʙʙᴇʀꜱ (ᴛᴏᴘ 1-10)</b>\n<blockquote>မှတ်တမ်းမရှိသေးပါ</blockquote>"
    lines = []
    for idx, e in enumerate(top, 1):
        uid = e.get("user_id")
        name = e.get("name") or str(uid)
        gp_name = escape(str(e.get("group_name") or e.get("chat_id") or "Group"))
        lines.append(f"<code>{idx:02d}.</code> {_format_user_mention(uid, name)} · <i>{gp_name}</i>")
    return "🏆 <b>ꜰɪʀꜱᴛ ɢʀᴀʙʙᴇʀꜱ (ᴛᴏᴘ 1-10)</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>"


def _build_channel_caption(character: dict) -> str:
    c = _normalize_card_meta(character)
    rows = [
        _ui_row("🫧", "Name", f"<code>{escape(_stylize_label(str(c.get('name', 'Unknown'))))}</code>"),
        _ui_row("🏖️", "Category", f"<code>{escape(_stylize_label(str(c.get('category') or c.get('anime') or 'Anime')))}</code>"),
        _ui_row("🐧", "ID", f"<code>{escape(str(c.get('id', '')))}</code>"),
        _ui_row("🏆", "Rarity", escape(_stylize_label(str(c.get("rarity") or "🟤 COMMON")))),
        _ui_row("🧬", "Type", escape(_stylize_label(_format_type_label(c)))),
        _ui_row("🎬", "Media", f"<code>{_sc(c['media_kind'])}</code>"),
        _ui_row("🎟️", "Edition", escape(_stylize_label(_format_edition_label(c)))),
        _ui_row("💠", "Value", f"<code>{get_card_vlt_value(c)}</code> {VLT_NAME}"),
        _ui_row("⭐", "Grab/Scrap", f"<code>{get_card_price(c)}</code> {STAR_NAME}"),
    ]
    owner_html = _format_owner_link(c)
    if owner_html:
        rows.append(_ui_row("👑", "Owner", owner_html))
    rows.append(_ui_row("📅", "Date", f"<code>{escape(str(c.get('date') or datetime.now().strftime('%Y-%m-%d')))}</code>"))
    return _ui_card("🃏 <b>ᴄᴀʀᴅ ɪɴꜰᴏ</b>", rows)


def _build_viewer_card_caption(character: dict, viewer_doc: dict | None, viewer_name: str, viewer_id=None, header: str = "") -> str:
    c = _normalize_card_meta(character)
    char_id = str(c.get("id", ""))
    owned_cnt = _count_user_card(viewer_doc, char_id)
    owner_display = f"{_format_user_mention(viewer_id, viewer_name)} <code>(x{owned_cnt})</code>" if owned_cnt > 0 else f"<code>{_sc('None')}</code>"
    rows = [
        _ui_row("🫧", "Name", f"<code>{escape(_stylize_label(str(c.get('name', 'Unknown'))))}</code>"),
        _ui_row("🏖️", "Category", f"<code>{escape(_stylize_label(str(c.get('category') or c.get('anime') or 'Anime')))}</code>"),
        _ui_row("🐧", "ID", f"<code>{escape(char_id)}</code>"),
        _ui_row("🏆", "Rarity", escape(_stylize_label(str(c.get("rarity") or "🟤 COMMON")))),
        _ui_row("🧬", "Type", escape(_stylize_label(_format_type_label(c)))),
        _ui_row("🎬", "Media", f"<code>{_sc(c['media_kind'])}</code>"),
        _ui_row("🎟️", "Edition", escape(_stylize_label(_format_edition_label(c)))),
        _ui_row("💠", "Value", f"<code>{get_card_vlt_value(c)}</code> {VLT_NAME}"),
        _ui_row("⭐", "Grab/Scrap", f"<code>{get_card_price(c)}</code> {STAR_NAME}"),
        _ui_row("🪷", "Owner", owner_display),
    ]
    return _ui_card(header or "✨ <b>ᴄᴀʀᴅ ᴅᴇᴛᴀɪʟꜱ</b>", rows)


async def _refresh_channel_card_meta(bot, character: dict, owner_name=None, owner_username=None, owner_id=None) -> None:
    if owner_name is not None:
        character["owner"] = (owner_name or "").strip()
    if owner_username is not None:
        character["owner_username"] = _normalize_owner_username(owner_username)
    if owner_id is not None:
        character["owner_id"] = owner_id
    msg_id = character.get("message_id")
    if msg_id and CARD_CHANNEL_ID:
        try:
            await _safe_edit_caption_by_id(bot, CARD_CHANNEL_ID, msg_id, _build_channel_caption(character))
        except Exception:
            pass


async def _safe_edit_caption_by_id(bot, chat_id, message_id: int, caption: str, reply_markup=None):
    safe = _sanitize_tg_html(caption)
    try:
        return await bot.edit_message_caption(chat_id=chat_id, message_id=message_id, caption=safe, parse_mode="HTML", reply_markup=reply_markup)
    except Exception:
        return await bot.edit_message_caption(chat_id=chat_id, message_id=message_id, caption=_strip_tg_tags(caption), reply_markup=reply_markup)


# ==========================================
# Per-Group Spawn, Grab, 120s Expire & /w
# ==========================================
locks: dict[str, asyncio.Lock] = {}
grab_locks: dict[int, asyncio.Lock] = {}
last_characters: dict[int, dict] = {}
first_correct_guesses: dict[int, int] = {}
spawn_timers: dict[int, dict] = {}
auction_timers: dict[str, asyncio.Task] = {}
spawn_seq = int(time.time() * 1000) % 1_000_000
last_user: dict[str, dict] = {}
warned_users: dict[int, float] = {}
pending_gifts = {}
pending_trades_map = {}
pending_uploads = {}
casino_cooldowns: dict[int, float] = {}


def _get_grab_lock(chat_id: int) -> asyncio.Lock:
    if chat_id not in grab_locks:
        grab_locks[chat_id] = asyncio.Lock()
    return grab_locks[chat_id]


def _cancel_spawn_timer(chat_id: int) -> None:
    entry = spawn_timers.pop(chat_id, None)
    if entry and entry.get("task") and not entry["task"].done():
        entry["task"].cancel()


def _get_active_spawn_for_chat(chat_id: int, data: dict) -> tuple[dict | None, bool]:
    now_ts = time.time()
    mem_char = last_characters.get(chat_id)
    if isinstance(mem_char, dict):
        exp = float(mem_char.get("_expires_at", 0) or 0)
        if exp > 0 and now_ts >= exp:
            return None, True
        return mem_char, chat_id in first_correct_guesses
    st = data.get("spawn_state", {}).get(str(chat_id))
    if isinstance(st, dict) and st.get("char_id"):
        exp = float(st.get("expires_at", 0) or 0)
        if exp > 0 and now_ts >= exp:
            return None, True
        char = data.get("characters", {}).get(str(st.get("char_id")))
        if isinstance(char, dict):
            merged = dict(char)
            merged["_spawn_id"] = st.get("spawn_id")
            merged["_message_id"] = st.get("message_id")
            merged["_expires_at"] = exp
            return merged, bool(st.get("grabbed", False))
    return None, False


async def _expire_spawn_worker(bot, chat_id: int, message_id: int, spawn_id: int) -> None:
    try:
        await asyncio.sleep(SPAWN_EXPIRE_SECONDS)
        async with _get_grab_lock(chat_id):
            entry = spawn_timers.get(chat_id)
            active_spawn = last_characters.get(chat_id)
            if not entry or entry.get("spawn_id") != spawn_id or not active_spawn or active_spawn.get("_spawn_id") != spawn_id:
                return
            if chat_id in first_correct_guesses:
                spawn_timers.pop(chat_id, None)
                return
            spawn_timers.pop(chat_id, None)
            last_characters.pop(chat_id, None)
            first_correct_guesses.pop(chat_id, None)
            async with storage_lock:
                data = get_data()
                st = data.get("spawn_state", {}).get(str(chat_id))
                if isinstance(st, dict) and st.get("spawn_id") == spawn_id:
                    data["spawn_state"].pop(str(chat_id), None)
                    save_local_only(data)
            try:
                await bot.delete_message(chat_id=chat_id, message_id=message_id)
            except Exception:
                pass
    except asyncio.CancelledError:
        pass


async def is_admin_or_sudo(user_id: int) -> bool:
    if int(user_id) == int(ADMIN_ID):
        return True
    async with storage_lock:
        return str(user_id) in get_data()["sudo_users"]


async def get_user_lang(user_id: int) -> str:
    async with storage_lock:
        lang = get_data()["users"].get(str(user_id), {}).get("lang", "my")
        return lang if lang in ("my", "en") else "my"


async def set_user_lang(user_id: int, lang: str) -> None:
    lang = "en" if lang == "en" else "my"
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(user_id), {"id": user_id, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": lang})
        u_doc["lang"] = lang
        save_local_only(data)


async def message_counter(update: Update, context: CallbackContext) -> None:
    if not update.message or not update.effective_chat or not update.effective_user or update.effective_user.is_bot:
        return
    user_id = update.effective_user.id
    pending_up = pending_uploads.get(user_id)
    if pending_up and update.message.text and not update.message.text.startswith("/") and pending_up.get("awaiting") in (
        "custom_id", "custom_vlt", "custom_category", "custom_type", "edition_limit", "preset_owner"
    ):
        if await is_admin_or_sudo(user_id):
            await _handle_custom_upload_text(update, context, pending_up)
            return

    chat_id_int = update.effective_chat.id
    chat_id = str(chat_id_int)
    lock = locks.setdefault(chat_id, asyncio.Lock())
    should_spawn = False
    async with lock:
        async with storage_lock:
            data = get_data()
            # Always 100 messages across every group
            message_frequency = DEFAULT_SPAWN_FREQUENCY
            if chat_id in last_user and last_user[chat_id]["user_id"] == user_id:
                last_user[chat_id]["count"] += 1
                if last_user[chat_id]["count"] >= 10:
                    if user_id in warned_users and time.time() - warned_users[user_id] < 600:
                        return
                    warned_users[user_id] = time.time()
                    await _safe_send_message(
                        context.bot,
                        chat_id_int,
                        _ui_card("⚠️ <b>ꜱᴘᴀᴍ ᴀʟᴇʀᴛ</b>", [_ui_row("👤", "User", _format_user_mention(user_id, update.effective_user.first_name)), _ui_row("⏳", "Mute", "<code>10 ᴍɪɴ</code>")]),
                        reply_to_message_id=update.message.message_id,
                    )
                    return
            else:
                last_user[chat_id] = {"user_id": user_id, "count": 1}

            counts = data.setdefault("message_counts", {})
            current_count = int(counts.get(chat_id, 0) or 0) + 1
            if current_count >= message_frequency:
                counts[chat_id] = 0
                should_spawn = True
            else:
                counts[chat_id] = current_count
            save_local_only(data)

    if should_spawn:
        await send_image(update, context)


async def send_image(update: Update, context: CallbackContext) -> None:
    global spawn_seq
    chat_id = update.effective_chat.id
    chat_id_str = str(chat_id)
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            all_characters = [
                c for c in data.get("characters", {}).values()
                if isinstance(c, dict) and c.get("img_url") and not _is_exclusive_limited_card(c) and _is_card_available_for_spawn_or_buy(c)
            ]
            if not all_characters:
                return
            valid_ids = {str(c.get("id")) for c in all_characters if c.get("id") is not None}
            sent_map = data.setdefault("sent_characters", {})
            sent_list = [str(cid) for cid in sent_map.get(chat_id_str, []) if str(cid) in valid_ids]
            available = [c for c in all_characters if str(c.get("id")) not in set(sent_list)]
            if not available:
                sent_list = [sent_list[-1]] if sent_list else []
                available = [c for c in all_characters if str(c.get("id")) not in set(sent_list)] or all_characters
            character = dict(random.choices(available, weights=[_rarity_spawn_weight(c) for c in available], k=1)[0])
            sent_list.append(str(character["id"]))
            sent_map[chat_id_str] = sent_list
            save_local_only(data)

        _cancel_spawn_timer(chat_id)
        spawn_seq += 1
        current_spawn_id = spawn_seq
        expires_at = time.time() + SPAWN_EXPIRE_SECONDS
        character["_spawn_id"] = current_spawn_id
        character["_expires_at"] = expires_at
        rarity_prefix = str(character.get("rarity") or "✨")[0]
        caption = (
            f"<b>{escape(rarity_prefix)} ᴀ ᴡᴀɪꜰᴜ ʜᴀꜱ ꜱᴘᴀᴡɴᴇᴅ !!</b>\n"
            f"<blockquote>\n⚡ <b>/w</b> နဲ့ ɴᴀᴍᴇ ဖော်ပါ\n⏳ <b>ᴇxᴘɪʀᴇꜱ</b> · <code>{SPAWN_EXPIRE_SECONDS}s</code>\n</blockquote>\n"
            "<i>အမြန်ဆုံး ဖမ်းယူလိုက်ပါ ✨</i>"
        )
        sent_msg = await _send_card_media(context.bot, chat_id, character, caption=caption, parse_mode="HTML")
        character["_message_id"] = sent_msg.message_id
        last_characters[chat_id] = character
        first_correct_guesses.pop(chat_id, None)
        async with storage_lock:
            data = get_data()
            data.setdefault("spawn_state", {})[chat_id_str] = {
                "spawn_id": current_spawn_id,
                "char_id": str(character["id"]),
                "message_id": sent_msg.message_id,
                "expires_at": expires_at,
                "grabbed": False,
            }
            save_local_only(data)
        spawn_timers[chat_id] = {
            "spawn_id": current_spawn_id,
            "message_id": sent_msg.message_id,
            "task": asyncio.create_task(_expire_spawn_worker(context.bot, chat_id, sent_msg.message_id, current_spawn_id)),
        }


async def guess(update: Update, context: CallbackContext) -> None:
    chat_id, chat_id_str, user = update.effective_chat.id, str(update.effective_chat.id), update.effective_user
    guess_text = " ".join(context.args).strip().lower() if context.args else ""
    if not guess_text:
        await _safe_send_message(context.bot, chat_id, "📋 <code>/grab &lt;character name&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    if "()" in guess_text or "&" in guess_text:
        await _safe_send_message(context.bot, chat_id, "❌ <b>ɪɴᴠᴀʟɪᴅ ᴄʜᴀʀᴀᴄᴛᴇʀꜱ</b>", reply_to_message_id=update.message.message_id)
        return
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            char, grabbed = _get_active_spawn_for_chat(chat_id, data)
            if not char:
                last_characters.pop(chat_id, None)
                data.get("spawn_state", {}).pop(chat_id_str, None)
                save_local_only(data)
                await _safe_send_message(context.bot, chat_id, "⏳ <b>ᴇxᴘɪʀᴇᴅ</b> · ဒီကဒ်က အချိန်ကုန်သွားပြီ။", reply_to_message_id=update.message.message_id)
                return
            if grabbed:
                await _safe_send_message(context.bot, chat_id, "🚫 <b>ᴀʟʀᴇᴀᴅʏ ɢʀᴀʙʙᴇᴅ</b> · သူများဖမ်းသွားပါပြီ ⚡", reply_to_message_id=update.message.message_id)
                return
            char_name_tokens = [t for t in re.split(r"\s+", str(char.get("name", "")).lower()) if t]
            guess_tokens = [t for t in re.split(r"\s+", guess_text) if t]
            if not ((sorted(char_name_tokens) == sorted(guess_tokens)) or (len(guess_tokens) == 1 and guess_text in char_name_tokens)):
                await _safe_send_message(context.bot, chat_id, "❌ <b>ᴡʀᴏɴɢ ɴᴀᴍᴇ</b> · နာမည်မှန်အောင် ပြန်ထည့်ပါ။", reply_to_message_id=update.message.message_id)
                return

            first_correct_guesses[chat_id] = user.id
            _cancel_spawn_timer(chat_id)
            reward_stars = get_card_price(char)
            clean_char = {k: v for k, v in char.items() if k not in ("_spawn_id", "_message_id", "_expires_at")}
            should_refresh, stored_char_snapshot = False, None

            u_doc = data["users"].setdefault(str(user.id), {
                "id": user.id, "first_name": user.first_name, "username": user.username,
                "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": "my"
            })
            u_doc["first_name"], u_doc["username"] = user.first_name, user.username
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward_stars
            u_doc["tokens"] = u_doc["stars"]
            new_stars = u_doc["stars"]
            is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, clean_char)

            stored_char = data["characters"].get(str(clean_char.get("id")))
            if isinstance(stored_char, dict):
                meta = _normalize_card_meta(stored_char)
                if meta["edition_mode"] == "limited":
                    stored_char["edition_claimed"] = meta["edition_claimed"] + 1
                    clean_char["edition_claimed"] = stored_char["edition_claimed"]
                    should_refresh = True
                if meta["owner_mode"] == "first_grab" and not meta["owner"] and not meta["owner_username"]:
                    stored_char["owner"], stored_char["owner_id"] = user.first_name, user.id
                    if user.username:
                        stored_char["owner_username"] = _normalize_owner_username(user.username)
                    should_refresh = True
                stored_char_snapshot = dict(stored_char)

            g_doc = data["groups"].setdefault(chat_id_str, {
                "group_id": chat_id, "group_name": update.effective_chat.title, "count": 0, "message_frequency": DEFAULT_SPAWN_FREQUENCY
            })
            g_doc["group_name"], g_doc["count"] = update.effective_chat.title, g_doc.get("count", 0) + 1
            st = data.setdefault("spawn_state", {}).get(chat_id_str)
            if isinstance(st, dict):
                st["grabbed"], st["grabbed_by"] = True, user.id

            # Record first grabber history for /check Top 1-10
            _record_card_grab_history(data, str(clean_char.get("id")), user, chat_id, update.effective_chat.title)
            save_local_only(data)

        if should_refresh and stored_char_snapshot:
            await _refresh_channel_card_meta(
                context.bot,
                stored_char_snapshot,
                stored_char_snapshot.get("owner"),
                stored_char_snapshot.get("owner_username"),
                stored_char_snapshot.get("owner_id"),
            )
        cid_str = str(clean_char["id"])
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🧩 ʜᴀʀᴇᴍ", switch_inline_query_current_chat=f"harem.{user.id}"), InlineKeyboardButton("🛒 /ꜱʜᴏᴡ", callback_data="show_menu:0")],
            [InlineKeyboardButton("🏆 ᴛᴏᴘ 10", callback_data="menu:top"), InlineKeyboardButton(f"🔥 ꜱᴄʀᴀᴘ (+{reward_stars} ⭐)", callback_data=f"sell_ask:{cid_str}:{user.id}")],
        ])
        status_line = f"♻️ <b>ᴅᴜᴘ → ᴠʟᴛ</b> · <code>+{vlt_gained}</code> {VLT_NAME} (<code>{new_vlt}</code>)" if is_dup else "✨ <b>ꜱᴛᴀᴛᴜꜱ</b> · ʜᴀʀᴇᴍ ထဲ ထည့်ပြီးပါပြီ"
        await _safe_send_message(
            context.bot,
            chat_id,
            _ui_card(
                f"🎊 <b>ɢʀᴀʙʙᴇᴅ!</b> {mention_html(user.id, user.first_name)}",
                [
                    _ui_row("🫧", "Name", f"<code>{escape(_stylize_label(str(clean_char['name'])))}</code>"),
                    _ui_row("🏆", "Rarity", escape(_stylize_label(str(clean_char.get("rarity") or "🟤 COMMON")))),
                    _ui_row("💠", "Value", f"<code>{get_card_vlt_value(clean_char)}</code> {VLT_NAME}"),
                    _ui_row("⭐", "Grab Reward", f"<code>+{reward_stars}</code> {STAR_NAME}"),
                    _ui_row("💳", "Star Bal", f"<code>{new_stars}</code> {STAR_NAME}"),
                ],
                footer_html=status_line,
            ),
            reply_markup=kb,
            reply_to_message_id=update.message.message_id,
        )


# ==========================================
# /show, Rarity Gallery & Live Auction (10m)
# ==========================================
def _build_show_keyboard(characters: dict) -> InlineKeyboardMarkup:
    cards = [c for c in characters.values() if isinstance(c, dict)]
    shared_cnt = sum(1 for c in cards if str(c.get("edition_mode") or "").lower() == "limited" or "shared" in str(c.get("category") or "").lower())
    rows = [[InlineKeyboardButton(f"♾️ ᴇᴛᴇʀɴᴀʟ · ꜱʜᴀʀᴇᴅ ᴀʀᴛ ({shared_cnt})", callback_data="show_shared:0:az")]]
    for i in range(0, len(SHOW_RARITY_BUTTONS), 3):
        rows.append([InlineKeyboardButton(label, callback_data=f"show_rar:{rank}:0:az") for rank, label in SHOW_RARITY_BUTTONS[i : i + 3]])
    for i in range(0, len(SHOW_EVENTS), 2):
        row = []
        for ev in SHOW_EVENTS[i : i + 2]:
            cnt = sum(1 for c in cards if ev.lower() in f"{c.get('category', '')} {c.get('type', '')}".lower())
            row.append(InlineKeyboardButton(f"{_sc(ev)} · {cnt}", callback_data=f"show_ev:{ev}:0:az"))
        rows.append(row)
    rows.append([InlineKeyboardButton("🔨 လေလံတင်ထားတဲ့ ကဒ်များ", callback_data="show_auc:0")])
    rows.append([InlineKeyboardButton("⭐ ɢʀᴀʙ/ꜱᴄʀᴀᴘ · 💠 ᴄᴀʀᴅ ᴠᴀʟᴜᴇ", callback_data="show_menu:0")])
    return InlineKeyboardMarkup(rows)


async def show_command(update: Update, context: CallbackContext) -> None:
    if update.effective_chat.type != "private":
        bot_uname = (context.bot.username or "").lstrip("@")
        url = f"https://t.me/{bot_uname}?start=show" if bot_uname else "https://t.me/"
        await _safe_send_message(
            context.bot,
            update.effective_chat.id,
            "📩 ʙᴏᴛ ᴅᴍ မှာ <code>/show</code> ကိုနှိပ်ပါ။",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📩 ᴏᴘᴇɴ ᴅᴍ", url=url)]]),
            reply_to_message_id=update.message.message_id,
        )
        return
    async with storage_lock:
        chars = get_data().get("characters", {})
    await _safe_send_message(context.bot, update.effective_chat.id, SHOW_HEADER_TEXT, reply_markup=_build_show_keyboard(chars), reply_to_message_id=update.message.message_id)


def _filter_gallery_cards(data: dict, scope: str, scope_val: str, sort_mode: str, user_id: int) -> list[dict]:
    cards = [c for c in data.get("characters", {}).values() if isinstance(c, dict)]
    if scope == "rar":
        rank = int(scope_val)
        filtered = [c for c in cards if _rarity_sort_key(c)[0] == rank]
    elif scope == "ev":
        needle = scope_val.lower()
        filtered = [c for c in cards if needle in f"{c.get('category', '')} {c.get('type', '')}".lower()]
    else:
        filtered = [c for c in cards if str(c.get("edition_mode") or "").lower() == "limited" or "shared" in str(c.get("category") or "").lower()]

    if sort_mode == "mine":
        owned_ids = {str(x.get("id")) for x in data.get("users", {}).get(str(user_id), {}).get("characters", []) if isinstance(x, dict)}
        filtered = [c for c in filtered if str(c.get("id")) in owned_ids]
    elif sort_mode == "new":
        filtered.sort(key=lambda c: int(c.get("id")) if str(c.get("id")).isdigit() else 0, reverse=True)
    elif sort_mode == "most":
        wish = data.get("wishlists", {})
        filtered.sort(key=lambda c: len(wish.get(str(c.get("id")), [])), reverse=True)
    else:
        filtered.sort(key=lambda c: str(c.get("name") or "").lower())
    return filtered


def _build_gallery_caption(card: dict, idx: int, total: int, sort_mode: str, love_cnt: int) -> str:
    c = _normalize_card_meta(card)
    cid = escape(str(c.get("id", "")))
    name = escape(_stylize_label(str(c.get("name", "Unknown"))))
    rarity = escape(_stylize_label(str(c.get("rarity", "🟤 COMMON"))))
    category = escape(_stylize_label(str(c.get("category") or c.get("anime") or "Anime")))
    caught = (
        f"<code>{c['edition_claimed']}/0 (Owner Lock)</code>"
        if c["edition_mode"] == "limited" and c["edition_limit"] == 0
        else (
            f"<code>{c['edition_claimed']}/{c['edition_limit']}</code>"
            if c["edition_mode"] == "limited" and c["edition_limit"] > 0
            else f"♾️ <code>{_sc('Infinite')}</code>"
        )
    )
    sort_label = {"az": "ᴀ-ᴢ", "new": "ɴᴇᴡ", "most": "ᴍᴏꜱᴛ", "mine": "ᴍɪɴᴇ"}.get(sort_mode, "ᴀ-ᴢ")
    header = f"🖼️ <b>ʀᴀʀɪᴛʏ ɢᴀʟʟᴇʀʏ — {idx + 1}/{total} · 📚 {sort_label}</b>"
    if _is_ultra_or_supreme(c) or _is_exclusive_limited_card(c):
        owner_html = _format_owner_link(c) or f"<code>{_sc('Owner')}</code>"
        card_box = (
            f"✨ <b>ɴᴀᴍᴇ:</b> <code>{name}</code>\n👑 <b>ɪᴅ:</b> <code>{cid}</code>\n"
            f"🏆 <b>{rarity}</b>\n✨ <b>ᴇᴠᴇɴᴛ:</b> {escape(_stylize_label(_format_type_label(c)))}\n"
            f"🫧 <b>ᴄᴀᴛᴇɢᴏʀʏ:</b> <code>{category}</code>\n📥 <b>ᴄᴀᴜɢʜᴛ:</b> {caught}\n"
            f"👑 <b>ᴏᴡɴᴇʀ:</b> {owner_html}\n"
            f"💖 <b>ᴡɪꜱʜʟɪꜱᴛᴇᴅ ʙʏ:</b> <code>{love_cnt}</code>"
        )
        if _is_exclusive_limited_card(c):
            note_box = (
                "🔒 <b>ʟɪᴍɪᴛᴇᴅ 0 ɴᴏᴛᴇ</b>\n"
                "ဒီကဒ်သည် <b>Limited 0</b> ဖြစ်သောကြောင့် ꜱᴘᴀᴡɴ မကျပါ၊ ʙᴏᴛ/လေလံ မှ ဝယ်မရပါ။\n"
                f"👑 ᴏᴡɴᴇʀ ({owner_html}) တစ်ယောက်တည်း ပိုင်ဆိုင်ပြီး ဝယ်ချင်ရင် ᴏᴡɴᴇʀ ဆီကပဲ ဝယ်ရပါမယ်။"
            )
        else:
            note_box = (
                "🏆 <b>ɴᴏᴛᴇ</b>\n"
                "💎 <b>ᴜʟᴛʀᴀ &amp; ꜱᴜᴘʀᴇᴍᴇ</b> သည် အမြင့်ဆုံး တန်ဖိုးကြီး ᴄᴀʀᴅ များဖြစ်သောကြောင့် ʙᴏᴛ တွင် 💠 <b>ᴠʟᴛ</b> နဲ့ ဝယ်ယူခြင်း ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ ဖြစ်ပါတယ်။\n"
                "🤝 ᴄᴏʟʟᴇᴄᴛᴏʀ အချင်းချင်း ʙᴜʏɪɴɢ, ꜱᴇʟʟɪɴɢ ᴀɴᴅ ᴛʀᴀᴅɪɴɢ လုပ်တာကို လက်ခံပါတယ်။\n"
                "👑 ᴏᴡɴᴇʀ ဆီကနေလည်း လိုချင်တဲ့ ᴄᴀʀᴅ ကို ဈေးသက်သာစွာ ဝယ်ယူနိုင်ပါတယ်။"
            )
        return _sanitize_tg_html(f"{header}\n<blockquote>{card_box}</blockquote>\n<blockquote>{note_box}</blockquote>")
    low, high = _gallery_price_range(c)
    card_box = (
        f"✨ <b>ɴᴀᴍᴇ:</b> <code>{name}</code>\n👑 <b>ɪᴅ:</b> <code>{cid}</code>\n"
        f"🏆 <b>{rarity}</b>\n🫧 <b>ᴄᴀᴛᴇɢᴏʀʏ:</b> <code>{category}</code>\n"
        f"📥 <b>ᴄᴀᴜɢʜᴛ:</b> {caught}\n💖 <b>ᴡɪꜱʜʟɪꜱᴛᴇᴅ ʙʏ:</b> <code>{love_cnt}</code>\n"
        f"💠 <b>ᴠʟᴛ ᴘʀɪᴄᴇ:</b> <code>{low} ~ {high}</code> 💠"
    )
    return _sanitize_tg_html(f"{header}\n<blockquote>{card_box}</blockquote>")


def _build_gallery_media(card: dict, caption: str):
    kind = _card_media_kind(card)
    src = card.get("img_url")
    safe_cap = _sanitize_tg_html(caption)
    if kind == "video":
        return InputMediaVideo(media=src, caption=safe_cap, parse_mode="HTML", supports_streaming=True)
    if kind == "animation":
        return InputMediaAnimation(media=src, caption=safe_cap, parse_mode="HTML")
    return InputMediaPhoto(media=src, caption=safe_cap, parse_mode="HTML")


async def _render_gallery(query, context: CallbackContext, scope: str, scope_val: str, page: int, sort_mode: str) -> None:
    uid = query.from_user.id
    async with storage_lock:
        data = get_data()
        cards = _filter_gallery_cards(data, scope, scope_val, sort_mode, uid)
        wish_map = data.get("wishlists", {})
    if not cards:
        await query.answer("ဒီနေရာမှာ ကဒ်မရှိသေးပါ။", show_alert=True)
        return
    page = max(0, min(page, len(cards) - 1))
    card = cards[page]
    cid = str(card.get("id"))
    love_list = wish_map.get(cid, [])
    love_cnt = len(love_list)
    heart = "❤️" if uid in love_list else "🤍"
    cap = _build_gallery_caption(card, page, len(cards), sort_mode, love_cnt)
    prev_page = (page - 1) % len(cards)
    next_page = (page + 1) % len(cards)
    rows = [
        [
            InlineKeyboardButton("⬅️ ᴘʀᴇᴠ", callback_data=f"gal:{scope}:{scope_val}:{prev_page}:{sort_mode}"),
            InlineKeyboardButton("ɴᴇxᴛ ➡️", callback_data=f"gal:{scope}:{scope_val}:{next_page}:{sort_mode}"),
        ],
        [InlineKeyboardButton(f"{heart} ʟᴏᴠᴇ · {love_cnt}", callback_data=f"wish:{cid}:{scope}:{scope_val}:{page}:{sort_mode}")],
        [
            InlineKeyboardButton("• ᴀ-ᴢ" if sort_mode == "az" else "ᴀ-ᴢ", callback_data=f"gal:{scope}:{scope_val}:0:az"),
            InlineKeyboardButton("• ɴᴇᴡ" if sort_mode == "new" else "ɴᴇᴡ", callback_data=f"gal:{scope}:{scope_val}:0:new"),
            InlineKeyboardButton("• ᴍᴏꜱᴛ" if sort_mode == "most" else "ᴍᴏꜱᴛ", callback_data=f"gal:{scope}:{scope_val}:0:most"),
            InlineKeyboardButton("• ᴍɪɴᴇ" if sort_mode == "mine" else "ᴍɪɴᴇ", callback_data=f"gal:{scope}:{scope_val}:0:mine"),
        ],
    ]
    if _is_ultra_or_supreme(card) or _is_exclusive_limited_card(card):
        rows.append([InlineKeyboardButton("💳 Owner ဆီက ဝယ်မယ်", url=_owner_dm_url_for_card(card))])
    else:
        low, high = _gallery_price_range(card)
        rows.append([InlineKeyboardButton(f"🔨 {low}~{high} 💠 လေလံ", callback_data=f"auc_open:{cid}")])
    rows.append([InlineKeyboardButton("🔢 ʀᴀʀɪᴛʏ / ᴇᴠᴇɴᴛ ʟɪꜱᴛ", callback_data="show_menu:0")])
    markup = InlineKeyboardMarkup(rows)
    await query.answer()
    media = _build_gallery_media(card, cap)
    try:
        await query.edit_message_media(media=media, reply_markup=markup)
    except Exception:
        try:
            await _safe_edit_caption(query, cap, reply_markup=markup)
        except Exception:
            await _send_card_media(context.bot, query.message.chat_id, card, caption=cap, parse_mode="HTML", reply_markup=markup)


def _format_auction_panel(auc: dict) -> str:
    card = auc["card"]
    cid = escape(str(card.get("id")))
    name = escape(_stylize_label(str(card.get("name"))))
    rarity = escape(_stylize_label(str(card.get("rarity"))))
    low = int(auc["start_price"])
    high = int(auc["buyout_price"])
    top_bid = auc.get("highest_bid")
    if top_bid:
        top_line = f"{_format_user_mention(top_bid['user_id'], top_bid['name'])} · <code>{top_bid['amount']}</code> 💠"
    else:
        top_line = "မရှိသေးပါ"
    rem = max(0, int(float(auc.get("ends_at", 0)) - time.time()))
    hrs, r = divmod(rem, 3600)
    mins = r // 60
    return _sanitize_tg_html(
        f"🔨 <b>လေလံ · {name} <code>{cid}</code> · {rarity}</b>\n"
        f"💠 တန်ဖိုး: <code>{low} ~ {high}</code> · တစ်ကြိမ်တင်ရင် အနည်းဆုံး <code>+{AUCTION_MIN_INCREMENT}</code>\n"
        f"🏆 အမြင့်ဆုံး: {top_line}\n"
        f"⌛ ပထမဆုံး လေလံတင်တဲ့အချိန်ကစပြီး <code>{hrs}h {mins}m</code> ကျန်ပါမယ်\n"
        f"⬆️ စတင်ဈေး: <code>{low}</code> 💠\n"
        f"⚡ <code>{high}</code> 💠 (အမြင့်ဆုံး) ပေးရင် ချက်ချင်းရပါမယ်\n"
        f"✍️ ကိုယ်ကြိုက်တဲ့ပမာဏ: <code>/bid {cid} [amount]</code>"
    )


def _auction_panel_keyboard(auc: dict) -> InlineKeyboardMarkup:
    cid = str(auc["card"].get("id"))
    next_bid = int(auc["highest_bid"]["amount"]) + AUCTION_MIN_INCREMENT if auc.get("highest_bid") else int(auc["start_price"])
    high = int(auc["buyout_price"])
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🔨 {next_bid} 💠 နဲ့ လေလံတင်မယ်", callback_data=f"auc_bid:{cid}:{next_bid}")],
        [
            InlineKeyboardButton(f"⚡ {high} 💠 ချက်ချင်းဝယ်", callback_data=f"auc_buyout:{cid}"),
            InlineKeyboardButton("🔄 ʀᴇꜰʀᴇꜱʜ", callback_data=f"auc_ref:{cid}"),
        ],
    ])


async def _settle_auction(bot, aid: str, reason: str = "Ended") -> None:
    task = auction_timers.pop(str(aid), None)
    if task and not task.done() and task is not asyncio.current_task():
        task.cancel()
    async with storage_lock:
        data = get_data()
        auc = data.setdefault("auctions", {}).pop(str(aid), None)
        if not auc:
            return
        card = auc["card"]
        seller_id = auc.get("seller_id")
        top_bid = auc.get("highest_bid")
        outcome = "📭 ʙɪᴅ မရှိသဖြင့် လေလံပိတ်သိမ်းပါသည်။"
        if seller_id is not None:
            seller_doc = data["users"].setdefault(str(seller_id), {"id": seller_id, "first_name": auc.get("seller_name", "Seller"), "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        else:
            seller_doc = None
        if top_bid:
            winner_id, amount = int(top_bid["user_id"]), int(top_bid["amount"])
            winner_doc = data["users"].setdefault(str(winner_id), {"id": winner_id, "first_name": top_bid.get("name", "Winner"), "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
            if int(winner_doc.get("vlt", 0) or 0) >= amount:
                winner_doc["vlt"] = int(winner_doc.get("vlt", 0) or 0) - amount
                if seller_doc is not None:
                    seller_doc["vlt"] = int(seller_doc.get("vlt", 0) or 0) + amount
                _grant_card_or_convert_vlt(winner_doc, card)
                outcome = f"🏆 ᴡɪɴɴᴇʀ: {_format_user_mention(winner_id, top_bid.get('name', 'Winner'))} (<code>{amount}</code> 💠)"
            elif seller_doc is not None:
                seller_doc.setdefault("characters", []).append(card)
                outcome = "⚠️ ᴡɪɴɴᴇʀ ᴠʟᴛ မလုံလောက်သဖြင့် ᴄᴀʀᴅ ကို ꜱᴇʟʟᴇʀ ဆီ ပြန်အပ်ပါသည်။"
        elif seller_doc is not None:
            seller_doc.setdefault("characters", []).append(card)
            outcome = "📭 ʙɪᴅ မရှိသဖြင့် ᴄᴀʀᴅ ကို ꜱᴇʟʟᴇʀ ဆီ ပြန်အပ်ပါသည်။"
        save_local_only(data)
    chat_id = auc.get("chat_id")
    if chat_id:
        try:
            await _safe_send_message(bot, chat_id, _ui_card(f"🔨 <b>ᴀᴜᴄᴛɪᴏɴ {escape(_sc(reason.upper()))}</b>", [_ui_row("🫧", "Card", f"<code>{escape(_stylize_label(str(card.get('name'))))}</code>")], footer_html=outcome))
        except Exception:
            pass


async def _auction_timer_worker(bot, aid: str, duration: int) -> None:
    try:
        await asyncio.sleep(max(1, duration))
        await _settle_auction(bot, aid, reason="Finished")
    except asyncio.CancelledError:
        pass


async def show_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    parts = q.data.split(":")
    kind = parts[0]
    if kind == "show_menu":
        async with storage_lock:
            chars = get_data().get("characters", {})
        await q.answer()
        await _safe_send_message(context.bot, q.message.chat_id, SHOW_HEADER_TEXT, reply_markup=_build_show_keyboard(chars))
    elif kind == "show_rar":
        await _render_gallery(q, context, "rar", parts[1], int(parts[2]), parts[3] if len(parts) > 3 else "az")
    elif kind == "show_ev":
        await _render_gallery(q, context, "ev", parts[1], int(parts[2]), parts[3] if len(parts) > 3 else "az")
    elif kind == "show_shared":
        await _render_gallery(q, context, "shared", "1", int(parts[1]), parts[2] if len(parts) > 2 else "az")
    elif kind == "gal":
        await _render_gallery(q, context, parts[1], parts[2], int(parts[3]), parts[4])
    elif kind == "wish":
        cid, scope, scope_val, page, sort_mode = parts[1], parts[2], parts[3], int(parts[4]), parts[5]
        uid = q.from_user.id
        async with storage_lock:
            data = get_data()
            wl = data.setdefault("wishlists", {}).setdefault(cid, [])
            if uid in wl:
                wl.remove(uid)
            else:
                wl.append(uid)
            save_local_only(data)
        await _render_gallery(q, context, scope, scope_val, page, sort_mode)
    elif kind == "show_auc":
        async with storage_lock:
            auctions = list(get_data().get("auctions", {}).values())
        if not auctions:
            await q.answer("Active လေလံမရှိပါ။", show_alert=True)
            return
        await q.answer()
        rows = [f"<code>{escape(str(a['card']['id']))}</code> · <b>{escape(_stylize_label(str(a['card']['name'])))}</b> · <code>{a['current_price']}</code> 💠" for a in auctions[:10]]
        await _safe_send_message(context.bot, q.message.chat_id, _ui_card("🔨 <b>ᴀᴄᴛɪᴠᴇ ᴀᴜᴄᴛɪᴏɴꜱ</b>", rows))
    elif kind == "auc_open":
        cid = parts[1]
        async with storage_lock:
            data = get_data()
            auc = data.get("auctions", {}).get(cid)
            if not auc:
                card = data.get("characters", {}).get(cid)
                if not card or _is_ultra_or_supreme(card) or _is_exclusive_limited_card(card):
                    await q.answer("လေလံမရနိုင်ပါ။", show_alert=True)
                    return
                low, high = _gallery_price_range(card)
                auc = {
                    "card_id": cid, "card": card, "seller_id": None, "seller_name": "Shop",
                    "start_price": low, "buyout_price": high, "current_price": low,
                    "highest_bid": None, "chat_id": q.message.chat_id, "panel_message_id": None,
                    "ends_at": time.time() + AUCTION_DURATION_SECONDS,
                }
                data.setdefault("auctions", {})[cid] = auc
                save_local_only(data)
                created = True
            else:
                created = False
        await q.answer()
        panel = await _send_card_media(context.bot, q.message.chat_id, auc["card"], caption=_format_auction_panel(auc), parse_mode="HTML", reply_markup=_auction_panel_keyboard(auc))
        if created:
            async with storage_lock:
                if cid in get_data().get("auctions", {}):
                    get_data()["auctions"][cid]["panel_message_id"] = panel.message_id
                    save_local_only(get_data())
            auction_timers[cid] = asyncio.create_task(_auction_timer_worker(context.bot, cid, AUCTION_DURATION_SECONDS))
    elif kind == "auc_ref":
        cid = parts[1]
        async with storage_lock:
            auc = get_data().get("auctions", {}).get(cid)
        if not auc:
            await q.answer("လေလံပြီးဆုံးသွားပါပြီ။", show_alert=True)
            return
        await q.answer("ʀᴇꜰʀᴇꜱʜᴇᴅ!")
        try:
            await _safe_edit_caption(q, _format_auction_panel(auc), reply_markup=_auction_panel_keyboard(auc))
        except Exception:
            pass
    elif kind == "auc_bid":
        cid, amount = parts[1], int(parts[2])
        await _process_bid(q.from_user, cid, amount, q, context)
    elif kind == "auc_buyout":
        cid = parts[1]
        await _process_buyout(q.from_user, cid, q, context)


async def _process_bid(user, cid: str, amount: int, reply_obj, context: CallbackContext) -> None:
    async with storage_lock:
        data = get_data()
        auc = data.get("auctions", {}).get(cid)
        if not auc or float(auc.get("ends_at", 0)) <= time.time():
            msg = "❌ ဒီ ɪᴅ အတွက် ᴀᴄᴛɪᴠᴇ လေလံမရှိပါ။"
            if hasattr(reply_obj, "answer"):
                await reply_obj.answer(msg, show_alert=True)
            else:
                await _safe_send_message(context.bot, reply_obj.chat_id, msg, reply_to_message_id=reply_obj.message_id)
            return
        if auc.get("seller_id") is not None and int(auc["seller_id"]) == int(user.id):
            msg = "❌ ကိုယ့်လေလံကို ကိုယ် ʙɪᴅ တင်လို့မရပါ။"
            if hasattr(reply_obj, "answer"):
                await reply_obj.answer(msg, show_alert=True)
            else:
                await _safe_send_message(context.bot, reply_obj.chat_id, msg, reply_to_message_id=reply_obj.message_id)
            return
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "first_name": user.first_name, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if int(u_doc.get("vlt", 0) or 0) < amount:
            msg = f"❌ 💠 ᴠʟᴛ မလုံလောက်ပါ ({u_doc.get('vlt', 0)}/{amount})"
            if hasattr(reply_obj, "answer"):
                await reply_obj.answer(msg, show_alert=True)
            else:
                await _safe_send_message(context.bot, reply_obj.chat_id, msg, reply_to_message_id=reply_obj.message_id)
            return
        min_req = int(auc["highest_bid"]["amount"]) + AUCTION_MIN_INCREMENT if auc.get("highest_bid") else int(auc["start_price"])
        if amount < min_req:
            msg = f"❌ အနည်းဆုံး {min_req} 💠 ထည့်ရပါမယ်။"
            if hasattr(reply_obj, "answer"):
                await reply_obj.answer(msg, show_alert=True)
            else:
                await _safe_send_message(context.bot, reply_obj.chat_id, msg, reply_to_message_id=reply_obj.message_id)
            return
        auc["highest_bid"] = {"user_id": user.id, "name": user.first_name, "amount": amount, "at": int(time.time())}
        auc["current_price"] = amount
        save_local_only(data)
    cap, kb = _format_auction_panel(auc), _auction_panel_keyboard(auc)
    if hasattr(reply_obj, "edit_message_caption"):
        await reply_obj.answer(f"✅ ʙɪᴅ {amount} 💠")
        try:
            await _safe_edit_caption(reply_obj, cap, reply_markup=kb)
        except Exception:
            pass
    else:
        await _safe_send_message(context.bot, reply_obj.chat_id, f"✅ ʙɪᴅ တင်ပြီးပါပြီ · <code>{amount}</code> 💠 ᴏɴ <code>{escape(cid)}</code>", reply_to_message_id=reply_obj.message_id)


async def _process_buyout(user, cid: str, query, context: CallbackContext) -> None:
    async with storage_lock:
        data = get_data()
        auc = data.get("auctions", {}).get(cid)
        if not auc:
            await query.answer("လေလံပြီးသွားပါပြီ။", show_alert=True)
            return
        high = int(auc["buyout_price"])
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "first_name": user.first_name, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if int(u_doc.get("vlt", 0) or 0) < high:
            await query.answer(f"💠 ᴠʟᴛ မလုံလောက်ပါ ({u_doc.get('vlt', 0)}/{high})", show_alert=True)
            return
        auc["highest_bid"] = {"user_id": user.id, "name": user.first_name, "amount": high, "at": int(time.time())}
        save_local_only(data)
    await query.answer(f"⚡ ဝယ်ယူပြီးပါပြီ ({high} 💠)!", show_alert=True)
    await _settle_auction(context.bot, cid, reason="Sold (Buyout)")


async def bid_command(update: Update, context: CallbackContext) -> None:
    if not context.args or len(context.args) < 2 or not context.args[1].isdigit():
        await _safe_send_message(context.bot, update.effective_chat.id, "📋 <code>/bid &lt;ID&gt; &lt;amount&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    await _process_bid(update.effective_user, _normalize_card_id(context.args[0]), int(context.args[1]), update.message, context)


# ==========================================
# Economy Commands (/balance & /market updated)
# ==========================================
async def balance_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        u_doc = get_data()["users"].get(str(user.id), {})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        vlt = int(u_doc.get("vlt", 0) or 0)
    display_name = escape(user.first_name or "Tom")
    text = (
        f"💳 ʙᴀʟᴀɴᴄᴇ · <b>{display_name}</b>\n"
        f"{UI_DIVIDER}\n"
        f"⭐ ꜱᴛᴀʀ · <code>{stars}</code>\n"
        f"💠 ᴠʟᴛ · <code>{vlt}</code>\n"
        f"💱 လက်ရှိစျေးနှုန်း: <code>1💠 = {VLT_RATE}</code>"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🛒 /ꜱʜᴏᴡ", callback_data="show_menu:0"), InlineKeyboardButton("🔨 ᴀᴜᴄᴛɪᴏɴꜱ", callback_data="show_auc:0")],
    ])
    await _safe_send_message(context.bot, update.effective_chat.id, text, reply_markup=kb, reply_to_message_id=update.message.message_id)


async def daily_command(update: Update, context: CallbackContext) -> None:
    user, now_ts, day_seconds = update.effective_user, time.time(), 86400
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(user.id), {
            "id": user.id, "first_name": user.first_name, "stars": 0, "tokens": 0,
            "vlt": 0, "daily_streak": 0, "last_daily_at": None, "characters": [], "favorites": [], "lang": "my"
        })
        last_ts = u_doc.get("last_daily_at")
        if last_ts is not None and (now_ts - float(last_ts)) < day_seconds:
            rem = int(day_seconds - (now_ts - float(last_ts)))
            hrs, rem = divmod(rem, 3600)
            await _safe_send_message(context.bot, update.effective_chat.id, f"⏳ <b>ᴄᴏᴏʟᴅᴏᴡɴ</b> · နောက်ထပ် <code>{hrs}h {rem // 60}m</code> ကြာမှ ပြန်ယူပါ။", reply_to_message_id=update.message.message_id)
            return
        streak = (int(u_doc.get("daily_streak", 0) or 0) + 1) if (last_ts is not None and (now_ts - float(last_ts)) <= day_seconds * 2) else 1
        reward = 50 + min(streak - 1, 7) * 15
        u_doc["daily_streak"], u_doc["last_daily_at"] = streak, now_ts
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward
        u_doc["tokens"] = u_doc["stars"]
        new_stars = u_doc["stars"]
        save_local_only(data)
    await _safe_send_message(
        context.bot,
        update.effective_chat.id,
        _ui_card("🎁 <b>ᴅᴀɪʟʏ ʙᴏɴᴜꜱ</b>", [_ui_row("🔥", "Streak", f"<code>{streak} ᴅᴀʏ(ꜱ)</code>"), _ui_row("💰", "Reward", f"<code>+{reward}</code> {STAR_NAME}"), _ui_row("💳", "Balance", f"<code>{new_stars}</code> {STAR_NAME}")]),
        reply_to_message_id=update.message.message_id,
    )


async def market_command(update: Update, context: CallbackContext) -> None:
    text = (
        "🏪 ᴍᴀʀᴋᴇᴛ & ᴠʟᴛ\n"
        f"{UI_DIVIDER}\n"
        f"💱 Rate · <code>1💠 = {VLT_RATE}</code> {STAR_NAME}\n"
        "🛒 Shop ကဒ်ဝယ်ရန် <code>/show</code>\n"
        "🔨 Auction ကဒ်ရောင်းရန် <code>/sell</code>"
    )
    await _safe_send_message(
        context.bot,
        update.effective_chat.id,
        text,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🛒 /ꜱʜᴏᴡ", callback_data="show_menu:0"), InlineKeyboardButton("🔨 ᴀᴜᴄᴛɪᴏɴꜱ", callback_data="show_auc:0")]]),
        reply_to_message_id=update.message.message_id,
    )


async def buy_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await _safe_send_message(context.bot, update.effective_chat.id, "📋 <code>/buyvlt &lt;amount&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    vlt_amt = int(context.args[0])
    star_cost = int(math.ceil(vlt_amt * VLT_RATE))
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(update.effective_user.id), {"id": update.effective_user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < star_cost:
            await _safe_send_message(context.bot, update.effective_chat.id, f"❌ {STAR_NAME} မလုံလောက်ပါ <code>({stars}/{star_cost})</code>", reply_to_message_id=update.message.message_id)
            return
        u_doc["stars"] = stars - star_cost
        u_doc["tokens"] = u_doc["stars"]
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + vlt_amt
        save_local_only(data)
    await _safe_send_message(context.bot, update.effective_chat.id, f"✅ <code>-{star_cost}</code> {STAR_NAME} → <code>+{vlt_amt}</code> {VLT_NAME}", reply_to_message_id=update.message.message_id)


async def sell_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await _safe_send_message(context.bot, update.effective_chat.id, "📋 <code>/sellvlt &lt;amount&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    vlt_amt = int(context.args[0])
    star_gain = int(math.floor(vlt_amt * VLT_RATE))
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(update.effective_user.id), {"id": update.effective_user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        vlt = int(u_doc.get("vlt", 0) or 0)
        if vlt < vlt_amt:
            await _safe_send_message(context.bot, update.effective_chat.id, f"❌ {VLT_NAME} မလုံလောက်ပါ <code>({vlt}/{vlt_amt})</code>", reply_to_message_id=update.message.message_id)
            return
        u_doc["vlt"] = vlt - vlt_amt
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + star_gain
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await _safe_send_message(context.bot, update.effective_chat.id, f"✅ <code>-{vlt_amt}</code> {VLT_NAME} → <code>+{star_gain}</code> {STAR_NAME}", reply_to_message_id=update.message.message_id)


async def _gift_currency(update: Update, context: CallbackContext, currency: str) -> None:
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1 or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await _safe_send_message(context.bot, msg.chat_id, "📋 ʀᴇᴘʟʏ ᴛᴏ ᴜꜱᴇʀ ᴡɪᴛʜ <code>&lt;amount&gt;</code>", reply_to_message_id=msg.message_id)
        return
    sender, receiver, amount = msg.from_user, msg.reply_to_message.from_user, int(context.args[0])
    if sender.id == receiver.id:
        await _safe_send_message(context.bot, msg.chat_id, "❌ ကိုယ့်ကိုယ်ကိုယ် လွှဲလို့မရပါ။", parse_mode=None, reply_to_message_id=msg.message_id)
        return
    label = STAR_NAME if currency == "stars" else VLT_NAME
    async with storage_lock:
        data = get_data()
        s_doc = data["users"].setdefault(str(sender.id), {"id": sender.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        s_bal = int(s_doc.get("stars", s_doc.get("tokens", 0)) or 0) if currency == "stars" else int(s_doc.get("vlt", 0) or 0)
        if s_bal < amount:
            await _safe_send_message(context.bot, msg.chat_id, f"❌ {label} မလုံလောက်ပါ။", parse_mode=None, reply_to_message_id=msg.message_id)
            return
        r_doc = data["users"].setdefault(str(receiver.id), {"id": receiver.id, "first_name": receiver.first_name, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if currency == "stars":
            s_doc["stars"] = s_bal - amount
            s_doc["tokens"] = s_doc["stars"]
            r_doc["stars"] = int(r_doc.get("stars", r_doc.get("tokens", 0)) or 0) + amount
            r_doc["tokens"] = r_doc["stars"]
        else:
            s_doc["vlt"] = s_bal - amount
            r_doc["vlt"] = int(r_doc.get("vlt", 0) or 0) + amount
        save_local_only(data)
    await _safe_send_message(
        context.bot,
        msg.chat_id,
        _ui_card("💸 <b>ɢɪꜰᴛ ꜱᴇɴᴛ</b>", [_ui_row("📤", "From", _format_user_mention(sender.id, sender.first_name)), _ui_row("📥", "To", _format_user_mention(receiver.id, receiver.first_name)), _ui_row("💎", "Amount", f"<code>{amount}</code> {label}")]),
        reply_to_message_id=msg.message_id,
    )


async def gift_star_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "stars")


async def gift_vlt_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "vlt")


async def casino_command(update: Update, context: CallbackContext) -> None:
    msg, user = update.message, update.effective_user
    if not context.args or not context.args[0].isdigit():
        await _safe_send_message(context.bot, msg.chat_id, f"🎰 <code>/casino &lt;amount&gt;</code> ({CASINO_MIN_BET}-{CASINO_MAX_BET})", reply_to_message_id=msg.message_id)
        return
    if time.time() - casino_cooldowns.get(user.id, 0.0) < CASINO_COOLDOWN_SEC:
        await _safe_send_message(context.bot, msg.chat_id, "⏳ ခဏစောင့်ပါ။", parse_mode=None, reply_to_message_id=msg.message_id)
        return
    bet = int(context.args[0])
    if bet < CASINO_MIN_BET or bet > CASINO_MAX_BET:
        await _safe_send_message(context.bot, msg.chat_id, "❌ ʙᴇᴛ ʀᴀɴɢᴇ မမှန်ပါ။", parse_mode=None, reply_to_message_id=msg.message_id)
        return
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < bet:
            await _safe_send_message(context.bot, msg.chat_id, f"❌ {STAR_NAME} မလုံလောက်ပါ။", parse_mode=None, reply_to_message_id=msg.message_id)
            return
        u_doc["stars"] = stars - bet
        u_doc["tokens"] = u_doc["stars"]
        casino_cooldowns[user.id] = time.time()
        save_local_only(data)
    dice_msg = await msg.reply_dice(emoji="🎰")
    val = dice_msg.dice.value if dice_msg.dice else 0
    two_match = {2, 3, 4, 5, 6, 17, 33, 49, 16, 21, 23, 24, 27, 32, 38, 42, 44, 48, 54, 59, 60, 61, 62, 63}
    mult = 5.0 if val == 64 else (3.0 if val in (1, 22, 43) else (1.5 if val in two_match else 0.0))
    payout = int(bet * mult)
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if payout > 0:
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + payout
            u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
        new_stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
    await asyncio.sleep(2.0)
    await _safe_send_message(
        context.bot,
        msg.chat_id,
        _ui_card("🎰 <b>ᴄᴀꜱɪɴᴏ ʀᴇꜱᴜʟᴛ</b>", [_ui_row("🎲", "Bet", f"<code>{bet}</code> {STAR_NAME}"), _ui_row("🏆", "Payout", f"<code>{payout}</code> {STAR_NAME}"), _ui_row("💳", "Balance", f"<code>{new_stars}</code> {STAR_NAME}")]),
        reply_to_message_id=msg.message_id,
    )


async def buy_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await _safe_send_message(context.bot, update.effective_chat.id, "📋 <code>/buy &lt;ID&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    cid, user = _normalize_card_id(context.args[0]), update.effective_user
    should_refresh, card_snapshot = False, None
    async with storage_lock:
        data = get_data()
        card = data.get("characters", {}).get(cid) or data.get("characters", {}).get(context.args[0].strip())
        if not isinstance(card, dict):
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ ᴄᴀʀᴅ ɪᴅ မတွေ့ပါ။", parse_mode=None, reply_to_message_id=update.message.message_id)
            return
        if _is_ultra_or_supreme(card) or _is_exclusive_limited_card(card):
            owner_html = _format_owner_link(card) or f"<code>{_sc('Owner')}</code>"
            msg_txt = (
                "🔒 <b>ʟɪᴍɪᴛᴇᴅ 0</b> ကဒ်ဖြစ်သောကြောင့် <code>/buy</code> နဲ့ ဝယ်လို့မရပါ။ ᴏᴡɴᴇʀ (" + owner_html + ") ဆီကပဲ ဝယ်ရပါမယ်။"
                if _is_exclusive_limited_card(card)
                else "🚫 <b>ᴜʟᴛʀᴀ &amp; ꜱᴜᴘʀᴇᴍᴇ</b> ကို <code>/buy</code> နဲ့ ဝယ်လို့မရပါ။ ᴏᴡɴᴇʀ ᴅᴍ (သို့) ᴄᴏʟʟᴇᴄᴛᴏʀ အချင်းချင်းဆီက ဝယ်ပါ။"
            )
            await _safe_send_message(context.bot, update.effective_chat.id, msg_txt, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💳 Owner ဆီက ဝယ်မယ်", url=_owner_dm_url_for_card(card))]]), reply_to_message_id=update.message.message_id)
            return
        if not _is_card_available_for_spawn_or_buy(card):
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ ʟɪᴍɪᴛᴇᴅ ကဒ် ပြည့်သွားပါပြီ။", parse_mode=None, reply_to_message_id=update.message.message_id)
            return
        price_vlt = get_card_vlt_value(card)
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "first_name": user.first_name, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if int(u_doc.get("vlt", 0) or 0) < price_vlt:
            await _safe_send_message(context.bot, update.effective_chat.id, f"❌ {VLT_NAME} မလုံလောက်ပါ <code>({u_doc.get('vlt', 0)}/{price_vlt})</code>", reply_to_message_id=update.message.message_id)
            return
        won_card = dict(card)
        if _normalize_card_meta(card)["edition_mode"] == "limited":
            card["edition_claimed"] = int(card.get("edition_claimed", 0) or 0) + 1
            won_card["edition_claimed"] = card["edition_claimed"]
            should_refresh, card_snapshot = True, dict(card)
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) - price_vlt
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, won_card)
        save_local_only(data)
    if should_refresh and card_snapshot:
        await _refresh_channel_card_meta(context.bot, card_snapshot)
    status_line = f"♻️ ᴅᴜᴘ → <code>+{vlt_gained}</code> {VLT_NAME} (<code>{new_vlt}</code>)" if is_dup else "✅ ᴠᴀᴜʟᴛ ထဲ ထည့်ပြီးပါပြီ"
    await _send_card_media(
        context.bot,
        update.effective_chat.id,
        card,
        caption=_ui_card("🛒 <b>ᴘᴜʀᴄʜᴀꜱᴇᴅ</b>", [_ui_row("🫧", "Name", f"<code>{escape(_stylize_label(str(card['name'])))}</code>"), _ui_row("💎", "Cost", f"<code>-{price_vlt}</code> {VLT_NAME}")], footer_html=status_line),
        parse_mode="HTML",
    )


async def sell_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await _safe_send_message(context.bot, update.effective_chat.id, "📋 <code>/sell &lt;ID&gt;</code> (ꜱᴄʀᴀᴘ) သို့မဟုတ် <code>/sell &lt;ID&gt; &lt;start_vlt&gt;</code> (လေလံ)", reply_to_message_id=update.message.message_id)
        return
    raw_cid = context.args[0].strip()
    cid = _normalize_card_id(raw_cid)
    user = update.effective_user
    if len(context.args) >= 2:
        if not context.args[1].isdigit() or int(context.args[1]) <= 0:
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ စတင်စျေးကို ဂဏန်းထည့်ပါ (ဥပမာ <code>/sell T092 100</code>)။", reply_to_message_id=update.message.message_id)
            return
        start_price = int(context.args[1])
        async with storage_lock:
            data = get_data()
            if cid in data.setdefault("auctions", {}) or raw_cid in data.get("auctions", {}):
                await _safe_send_message(context.bot, update.effective_chat.id, "❌ ဒီ ᴄᴀʀᴅ ɪᴅ က လေလံတင်ပြီးသား ဖြစ်နေပါတယ်။", parse_mode=None, reply_to_message_id=update.message.message_id)
                return
            chars = data["users"].get(str(user.id), {}).get("characters", [])
            idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and _normalize_card_id(str(c.get("id"))) in (cid, _normalize_card_id(raw_cid))), None)
            if idx is None:
                await _safe_send_message(context.bot, update.effective_chat.id, "❌ ᴠᴀᴜʟᴛ ထဲမှာ မရှိပါ။", parse_mode=None, reply_to_message_id=update.message.message_id)
                return
            target = chars[idx]
            if _rarity_sort_key(target)[0] < 4:
                await _safe_send_message(context.bot, update.effective_chat.id, "❌ <b>ɢᴏʟᴅᴇɴᴍᴏᴏɴ</b> နဲ့အထက် ᴄᴀʀᴅ တွေကိုသာ လေလံတင်ရောင်းနိုင်ပါတယ်။", reply_to_message_id=update.message.message_id)
                return
            if _is_ultra_or_supreme(target) or _is_exclusive_limited_card(target):
                await _safe_send_message(context.bot, update.effective_chat.id, "🚫 <b>ᴜʟᴛʀᴀ / ꜱᴜᴘʀᴇᴍᴇ / ʟɪᴍɪᴛᴇᴅ 0</b> ကို လေလံမတင်ရပါ။", reply_to_message_id=update.message.message_id)
                return
            chars.pop(idx)
            buyout_price = max(start_price + AUCTION_MIN_INCREMENT, int(round(start_price * 1.875)))
            auc_doc = {
                "card_id": cid, "card": target, "seller_id": user.id, "seller_name": user.first_name,
                "start_price": start_price, "buyout_price": buyout_price, "current_price": start_price,
                "highest_bid": None, "chat_id": update.effective_chat.id, "panel_message_id": None,
                "ends_at": time.time() + AUCTION_DURATION_SECONDS,
            }
            data["auctions"][cid] = auc_doc
            save_local_only(data)
        panel_msg = await _send_card_media(context.bot, update.effective_chat.id, target, caption=_format_auction_panel(auc_doc), parse_mode="HTML", reply_markup=_auction_panel_keyboard(auc_doc))
        async with storage_lock:
            if cid in get_data().get("auctions", {}):
                get_data()["auctions"][cid]["panel_message_id"] = panel_msg.message_id
                save_local_only(get_data())
        old_task = auction_timers.get(cid)
        if old_task and not old_task.done():
            old_task.cancel()
        auction_timers[cid] = asyncio.create_task(_auction_timer_worker(context.bot, cid, AUCTION_DURATION_SECONDS))
        return

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(user.id))
        chars = (u_doc or {}).get("characters", [])
        idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and _normalize_card_id(str(c.get("id"))) in (cid, _normalize_card_id(raw_cid))), None)
        if idx is None:
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ ᴠᴀᴜʟᴛ ထဲမှာ မရှိပါ။", parse_mode=None, reply_to_message_id=update.message.message_id)
            return
        target = chars.pop(idx)
        scrap_stars = get_card_price(target)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + scrap_stars
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await _safe_send_message(context.bot, update.effective_chat.id, f"🔥 ꜱᴄʀᴀᴘᴘᴇᴅ <code>{escape(_stylize_label(str(target.get('name', 'Unknown'))))}</code> · <code>+{scrap_stars}</code> {STAR_NAME}", reply_to_message_id=update.message.message_id)


async def sell_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    action, cid, owner_id = query.data.split(":")
    owner_id = int(owner_id)
    if query.from_user.id != owner_id:
        await query.answer("ᴏᴡɴᴇʀ ပဲ ရောင်းလို့ရပါမယ်!", show_alert=True)
        return
    if action == "sell_cancel":
        await query.answer("ᴄᴀɴᴄᴇʟʟᴇᴅ")
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🪼 ʜᴀʀᴇᴍ", switch_inline_query_current_chat=f"harem.{owner_id}")]]))
        return
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(owner_id))
        chars_list = (u_doc or {}).get("characters", [])
        idx = next((i for i, c in enumerate(chars_list) if isinstance(c, dict) and str(c.get("id")) == str(cid)), None)
        if idx is None:
            await query.answer("မတွေ့တော့ပါ။", show_alert=True)
            return
        target = chars_list[idx]
        sell_price = get_card_price(target)
        if action == "sell_ask":
            await query.answer()
            await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"✅ ᴄᴏɴꜰɪʀᴍ (+{sell_price} ⭐)", callback_data=f"sell_ok:{cid}:{owner_id}")],
                [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data=f"sell_cancel:{cid}:{owner_id}")],
            ]))
            return
        chars_list.pop(idx)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + sell_price
        u_doc["tokens"] = u_doc["stars"]
        new_bal = u_doc["stars"]
        save_local_only(data)
    await query.answer(f"+{sell_price} ⭐", show_alert=True)
    await _safe_edit_text(query, f"🔥 ꜱᴄʀᴀᴘᴘᴇᴅ <code>{escape(_stylize_label(str(target.get('name'))))}</code> · <code>+{sell_price}</code> ⭐ | ʙᴀʟ: <code>{new_bal}</code>")


# ==========================================
# Spawn Reveal, Start Menu, Vault & Inline
# ==========================================
async def reveal_character_name(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            character, grabbed = _get_active_spawn_for_chat(chat_id, get_data())
    if not character:
        await _safe_send_message(context.bot, chat_id, "❌ <b>ɴᴏ ꜱᴘᴀᴡɴ</b> · လက်ရှိ ကျနေတဲ့ ကဒ်မရှိပါ။", reply_to_message_id=update.message.message_id)
        return
    if grabbed:
        await _safe_send_message(context.bot, chat_id, "🚫 <b>ɢʀᴀʙʙᴇᴅ</b> · ဒီကဒ်ကို ဖမ်းပြီးပါပြီ။", reply_to_message_id=update.message.message_id)
        return
    safe_name = escape(_stylize_label(str(character["name"])))
    await _safe_send_message(
        context.bot,
        chat_id,
        _ui_card("🫧 <b>ʀᴇᴠᴇᴀʟ</b>", [_ui_row("🏷️", "Name", f"<code>{safe_name}</code>"), _ui_row("📋", "Grab", f"<code>/grab {escape(str(character['name']))}</code>")]),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚡ ɢʀᴀʙ ɴᴏᴡ", switch_inline_query_current_chat="")]]),
        reply_to_message_id=update.message.message_id,
    )


START_TEXT_MY = _ui_card("✨ <b>ᴛᴏᴍ ᴄᴀʀᴅ ʙᴏᴛ</b>", [_ui_row("⚡", "Spawn", "<code>100 ᴍꜱɢꜱ</code> တိုင်း ကဒ်ကျမယ်"), _ui_row("🎬", "Media", "<code>ᴘʜᴏᴛᴏ / ᴠɪᴅᴇᴏ / ɢɪꜰ</code>"), _ui_row("💎", "Economy", f"{STAR_NAME} &amp; {VLT_NAME}")], footer_html="<i>ᴄʜᴀʀᴀᴄᴛᴇʀ များကိုဖမ်းပီးစုဆောင်းပါ</i>")
START_TEXT_EN = _ui_card("✨ <b>ᴛᴏᴍ ᴄᴀʀᴅ ʙᴏᴛ</b>", [_ui_row("⚡", "Spawn", "ᴇᴠᴇʀʏ <code>100 ᴍꜱɢꜱ</code>"), _ui_row("🎬", "Media", "<code>ᴘʜᴏᴛᴏ / ᴠɪᴅᴇᴏ / ɢɪꜰ</code>"), _ui_row("💎", "Economy", f"{STAR_NAME} &amp; {VLT_NAME}")], footer_html="<i>ᴀʟɪɢɴᴇᴅ ʟᴀʏᴏᴜᴛ ꜰᴏʀ ɢʀᴏᴜᴘ &amp; ᴘʀɪᴠᴀᴛᴇ ᴄʜᴀᴛꜱ</i>")


def _start_text_and_keyboard(lang: str, is_privileged: bool, bot_username: str | None):
    group_url = f"https://t.me/{(bot_username or '').lstrip('@')}?startgroup=true" if bot_username else "https://t.me/"
    text = START_TEXT_EN if lang == "en" else START_TEXT_MY
    lang_btn = InlineKeyboardButton("🇲🇲 ᴍʏ", callback_data="lang:my") if lang == "en" else InlineKeyboardButton("🇬🇧 ᴇɴ", callback_data="lang:en")
    rows = [[InlineKeyboardButton("➕ ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ", url=group_url), InlineKeyboardButton("📖 ʜᴇʟᴘ", callback_data="menu:help")], [lang_btn, InlineKeyboardButton("🧩 ᴄᴏʟʟᴇᴄᴛɪᴏɴ", callback_data="menu:harem")]]
    if is_privileged:
        rows.append([InlineKeyboardButton("🛠 ᴀᴅᴍɪɴ", callback_data="menu:admin"), InlineKeyboardButton("☁️ ꜱʏɴᴄ", callback_data="menu:sync")])
    return text, InlineKeyboardMarkup(rows)


async def start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "first_name": user.first_name, "username": user.username, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": "my"})
        u_doc["first_name"], u_doc["username"] = user.first_name, user.username
        save_local_only(data)
    if context.args and context.args[0].lower() == "show" and update.effective_chat.type == "private":
        await show_command(update, context)
        return
    text, kb = _start_text_and_keyboard(await get_user_lang(user.id), await is_admin_or_sudo(user.id), context.bot.username)
    await _safe_send_message(context.bot, update.effective_chat.id, text, reply_markup=kb, reply_to_message_id=update.message.message_id)


async def help_command(update: Update, context: CallbackContext) -> None:
    msg = update.message or (update.callback_query.message if update.callback_query else None)
    if msg:
        await _safe_send_message(context.bot, msg.chat_id, HELP_TEXT, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="menu:home")]]))


async def lang_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    new_lang = q.data.split(":", 1)[1]
    await set_user_lang(q.from_user.id, new_lang)
    await q.answer()
    text, kb = _start_text_and_keyboard(new_lang, await is_admin_or_sudo(q.from_user.id), context.bot.username)
    await _safe_edit_text(q, text, reply_markup=kb)


async def menu_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    action, user = q.data.split(":", 1)[1], q.from_user
    if action == "home":
        await q.answer()
        text, kb = _start_text_and_keyboard(await get_user_lang(user.id), await is_admin_or_sudo(user.id), context.bot.username)
        await _safe_edit_text(q, text, reply_markup=kb)
    elif action == "help":
        await q.answer()
        await help_command(update, context)
    elif action == "top":
        await q.answer()
        async with storage_lock:
            ranked = sorted(list(get_data()["users"].values()), key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
        rows = [f"<code>{i:02d}</code> {_format_user_mention(u.get('id'), u.get('first_name') or 'Unknown')} · <code>{len(u.get('characters', []))}</code>" for i, u in enumerate(ranked, 1)]
        await _safe_edit_text(q, _ui_card("🏆 <b>ᴛᴏᴘ 10</b>", rows), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="menu:home")]]))
    elif action == "harem":
        await q.answer()
        await harem(update, context, page=0, edit=False)
    elif action == "admin":
        if not await is_admin_or_sudo(user.id):
            await q.answer("ᴀᴅᴍɪɴ ᴏɴʟʏ!", show_alert=True)
            return
        await q.answer()
        async with storage_lock:
            d = get_data()
        await _safe_edit_text(
            q,
            _ui_card("🛠️ <b>ᴀᴅᴍɪɴ ꜱᴛᴀᴛꜱ</b>", [_ui_row("👤", "Users", f"<code>{len(d['users'])}</code>"), _ui_row("👥", "Groups", f"<code>{len(d['groups'])}</code>"), _ui_row("🃏", "Cards", f"<code>{len(d['characters'])}</code>"), _ui_row("🔨", "Auctions", f"<code>{len(d.get('auctions', {}))}</code>")]),
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ ʙᴀᴄᴋ", callback_data="menu:home")]]),
        )
    elif action == "sync":
        if int(user.id) != int(ADMIN_ID):
            await q.answer("ᴍᴀɪɴ ᴀᴅᴍɪɴ ᴏɴʟʏ!", show_alert=True)
            return
        ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
        await q.answer("✅ ꜱʏɴᴄᴇᴅ!" if ok else "⚠️ ʟᴏᴄᴀʟ ᴏɴʟʏ.", show_alert=True)


async def fav(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    cid = _normalize_card_id(context.args[0])
    async with storage_lock:
        u_doc = get_data()["users"].get(str(update.effective_user.id))
        character = next((c for c in (u_doc or {}).get("characters", []) if _normalize_card_id(str(c.get("id"))) == cid), None)
    if not character:
        return
    await _send_card_media(
        context.bot,
        update.effective_chat.id,
        character,
        caption=_ui_card("💖 <b>ꜰᴀᴠᴏʀɪᴛᴇ</b>", [_ui_row("🫧", "Name", f"<code>{escape(_stylize_label(character['name']))}</code>")]),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ʏᴇꜱ", callback_data=f"yes_{cid}"), InlineKeyboardButton("ɴᴏ", callback_data=f"no_{cid}")]]),
    )


async def handle_yes(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    await q.answer()
    cid = q.data.split("_")[1]
    async with storage_lock:
        data = get_data()
        data["users"].setdefault(str(q.from_user.id), {"id": q.from_user.id})["favorites"] = [cid]
        save_local_only(data)
    await _safe_edit_caption(q, "💖 ᴍᴀʀᴋᴇᴅ ᴀꜱ ꜰᴀᴠᴏʀɪᴛᴇ!")


async def handle_no(update: Update, context: CallbackContext) -> None:
    await update.callback_query.answer("ᴄᴀɴᴄᴇʟʟᴇᴅ")
    await _safe_edit_caption(update.callback_query, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.")


async def change_time(update: Update, context: CallbackContext) -> None:
    user, chat = update.effective_user, update.effective_chat
    if (await chat.get_member(user.id)).status not in ("administrator", "creator") and int(user.id) != int(ADMIN_ID):
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await _safe_send_message(context.bot, chat.id, "📋 <code>/changetime &lt;20-10000&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    freq = int(context.args[0])
    if freq < 20 or freq > 10000:
        await _safe_send_message(context.bot, chat.id, "❌ <code>20</code> မှ <code>10000</code> အတွင်းထည့်ပါ။", reply_to_message_id=update.message.message_id)
        return
    async with storage_lock:
        data = get_data()
        data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})["message_frequency"] = freq
        save_local_only(data)
    await _safe_send_message(context.bot, chat.id, f"✅ ꜱᴘᴀᴡɴ ꜰʀᴇQᴜᴇɴᴄʏ → <code>{freq}</code> ᴍꜱɢꜱ (Global default is 100)", reply_to_message_id=update.message.message_id)


async def change_time_sudo(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 1 or not context.args[0].isdigit():
        return
    freq, chat = int(context.args[0]), update.effective_chat
    async with storage_lock:
        data = get_data()
        data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})["message_frequency"] = freq
        save_local_only(data)
    await _safe_send_message(context.bot, chat.id, f"✅ ꜱᴘᴀᴡɴ ꜰʀᴇQᴜᴇɴᴄʏ → <code>{freq}</code> ᴍꜱɢꜱ (Global default is 100)", reply_to_message_id=update.message.message_id)


async def broadcast(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    rep = update.message.reply_to_message
    async with storage_lock:
        d = get_data()
        targets = {cid for cid in ([g.get("group_id") for g in d["groups"].values()] + [u.get("id") for u in d["users"].values()]) if cid is not None}
    failed = 0
    for cid in targets:
        try:
            await context.bot.forward_message(chat_id=cid, from_chat_id=rep.chat_id, message_id=rep.message_id)
        except Exception:
            failed += 1
    await _safe_send_message(context.bot, update.effective_chat.id, f"📣 ʙʀᴏᴀᴅᴄᴀꜱᴛ ᴅᴏɴᴇ · ꜰᴀɪʟᴇᴅ: <code>{failed}</code>", reply_to_message_id=update.message.message_id)


async def sync_channel_command(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
    await _safe_send_message(context.bot, update.effective_chat.id, "✅ ꜱʏɴᴄᴇᴅ." if ok else "⚠️ ʟᴏᴄᴀʟ ᴏɴʟʏ.", parse_mode=None, reply_to_message_id=update.message.message_id)


async def check_character(update: Update, context: CallbackContext) -> None:
    if len(context.args) != 1:
        return
    raw_cid = context.args[0].strip()
    cid = _normalize_card_id(raw_cid)
    async with storage_lock:
        d = get_data()
        character = d["characters"].get(cid) or d["characters"].get(raw_cid)
        viewer_doc = d["users"].get(str(update.effective_user.id))
        if not character:
            return
        real_cid = str(character.get("id"))
        owned_cnt = _count_user_card(viewer_doc, real_cid)
        base_caption = _build_viewer_card_caption(character, viewer_doc, update.effective_user.first_name, viewer_id=update.effective_user.id)
        grabbers_section = _build_card_first_grabbers_section(d, real_cid, limit=10)
    full_caption = f"{base_caption}\n{grabbers_section}"
    await _send_card_media(
        context.bot,
        update.effective_chat.id,
        character,
        caption=full_caption,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ʏᴏᴜʀ ᴄᴏᴘɪᴇꜱ", callback_data=f"slaves_{real_cid}_{owned_cnt}")]]),
    )


async def handle_callback_query(update: Update, context: CallbackContext) -> None:
    parts = update.callback_query.data.split("_")
    if parts[0] == "slaves" and len(parts) >= 3:
        await update.callback_query.answer(f"🪷 ʏᴏᴜʀ ᴄᴏᴘɪᴇꜱ: {parts[2]}x", show_alert=True)


async def find_char_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    q = " ".join(context.args).replace("-", " ").lower()
    async with storage_lock:
        d = get_data()
        viewer_doc = d["users"].get(str(update.effective_user.id))
        found = [c for c in d["characters"].values() if q in c.get("name", "").lower() or q == str(c.get("id", "")).lower()]
    if not found:
        await _safe_send_message(context.bot, update.effective_chat.id, "❌ ɴᴏ ᴄʜᴀʀᴀᴄᴛᴇʀ ꜰᴏᴜɴᴅ.", parse_mode=None, reply_to_message_id=update.message.message_id)
        return
    rows = [f"<code>{escape(str(c['id']))}</code> · <b>{escape(_stylize_label(c['name']))}</b> <code>({_sc(_card_media_kind(c))} x{_count_user_card(viewer_doc, str(c['id']))})</code>" for c in found[:10]]
    await _safe_send_message(context.bot, update.effective_chat.id, _ui_card("🔎 <b>ꜱᴇᴀʀᴄʜ</b>", rows), reply_to_message_id=update.message.message_id)


async def search_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await _safe_send_message(context.bot, update.effective_chat.id, "📋 <code>/search &lt;name&gt;</code>", reply_to_message_id=update.message.message_id)
        return
    query = " ".join(context.args).strip()
    bot_uname = (context.bot.username or "").lstrip("@")
    await _safe_send_message(
        context.bot,
        update.effective_chat.id,
        f"🔎 <b>ꜱᴇᴀʀᴄʜ</b> · <code>{escape(_stylize_label(query))}</code>\n▸ ɪɴʟɪɴᴇ: <code>@{bot_uname} {escape(query)}</code>\n▸ ᴠᴀᴜʟᴛ: <code>/find {escape(query)}</code>",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔎 ꜱᴇᴀʀᴄʜ ᴄᴀʀᴅꜱ", switch_inline_query_current_chat=query)]]),
        reply_to_message_id=update.message.message_id,
    )


async def health_command(update: Update, context: CallbackContext) -> None:
    hrs, rem = divmod(max(0, int(time.time() - RUN_STARTED_AT)), 3600)
    mins, secs = divmod(rem, 60)
    async with storage_lock:
        data = get_data()
    await _safe_send_message(
        context.bot,
        update.effective_chat.id,
        _ui_card("🩺 <b>ʜᴇᴀʟᴛʜ</b>", [_ui_row("🟢", "Status", "<code>ᴏɴʟɪɴᴇ</code>"), _ui_row("⏱️", "Uptime", f"<code>{hrs}h {mins}m {secs}s</code>"), _ui_row("👤", "Users", f"<code>{len(data.get('users', {}))}</code>"), _ui_row("👥", "Groups", f"<code>{len(data.get('groups', {}))}</code>"), _ui_row("🃏", "Cards", f"<code>{len(data.get('characters', {}))}</code>")]),
        reply_to_message_id=update.message.message_id,
    )


async def handle_gift_command(update: Update, context: CallbackContext):
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1:
        return
    sender_id, receiver = msg.from_user.id, msg.reply_to_message.from_user
    if sender_id == receiver.id:
        return
    cid = _normalize_card_id(context.args[0])
    async with storage_lock:
        s_doc = get_data()["users"].get(str(sender_id))
        char = next((c for c in (s_doc or {}).get("characters", []) if isinstance(c, dict) and _normalize_card_id(str(c.get("id"))) == cid), None)
    if not char:
        return
    pending_gifts[sender_id] = {"character": char, "receiver_id": receiver.id, "receiver_first_name": receiver.first_name}
    await _safe_send_message(
        context.bot,
        msg.chat_id,
        _ui_card("🎁 <b>ɢɪꜰᴛ ᴄᴏɴꜰɪʀᴍ</b>", [_ui_row("🫧", "Card", f"<code>{escape(_stylize_label(char['name']))}</code>"), _ui_row("📥", "To", _format_user_mention(receiver.id, receiver.first_name))]),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ᴄᴏɴꜰɪʀᴍ ✅", callback_data="confirm_gift"), InlineKeyboardButton("ᴄᴀɴᴄᴇʟ ❌", callback_data="cancel_gift")]]),
        reply_to_message_id=msg.message_id,
    )


async def gift_callback_query(update: Update, context: CallbackContext):
    q = update.callback_query
    gift = pending_gifts.pop(q.from_user.id, None)
    if not gift:
        await q.answer("ᴇxᴘɪʀᴇᴅ", show_alert=True)
        return
    if q.data == "confirm_gift":
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(str(q.from_user.id), {"id": q.from_user.id, "characters": []})
            r_doc = data["users"].setdefault(str(gift["receiver_id"]), {"id": gift["receiver_id"], "first_name": gift["receiver_first_name"], "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
            if gift["character"] in s_doc.get("characters", []):
                s_doc["characters"].remove(gift["character"])
                r_doc.setdefault("characters", []).append(gift["character"])
            save_local_only(data)
        await _safe_edit_text(q, "🎁 <b>ɢɪꜰᴛ ꜱᴇɴᴛ!</b>")
    else:
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)


async def handle_trade_command(update: Update, context: CallbackContext):
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 2:
        return
    sender_id, receiver_id = msg.from_user.id, msg.reply_to_message.from_user.id
    s_cid, r_cid = _normalize_card_id(context.args[0]), _normalize_card_id(context.args[1])
    pending_trades_map[(sender_id, receiver_id)] = {"sender_character_id": s_cid, "receiver_character_id": r_cid}
    await _safe_send_message(
        context.bot,
        msg.chat_id,
        _ui_card("🔄 <b>ᴛʀᴀᴅᴇ ʀᴇQᴜᴇꜱᴛ</b>", [_ui_row("👤", "Target", _format_user_mention(receiver_id, msg.reply_to_message.from_user.first_name)), _ui_row("🃏", "IDs", f"<code>{escape(s_cid)}</code> ⇄ <code>{escape(r_cid)}</code>")]),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ᴄᴏɴꜰɪʀᴍ ✅", callback_data="confirm_trade"), InlineKeyboardButton("ᴄᴀɴᴄᴇʟ ❌", callback_data="cancel_trade")]]),
        reply_to_message_id=msg.message_id,
    )


async def trade_callback_query(update: Update, context: CallbackContext):
    q = update.callback_query
    match_key = next((k for k in pending_trades_map if k[1] == q.from_user.id), None)
    if not match_key:
        await q.answer("ɴᴏᴛ ꜰᴏʀ ʏᴏᴜ!", show_alert=True)
        return
    trade = pending_trades_map.pop(match_key)
    if q.data == "confirm_trade":
        async with storage_lock:
            data = get_data()
            s_doc, r_doc = data["users"].get(str(match_key[0])), data["users"].get(str(q.from_user.id))
            s_char = next((c for c in (s_doc or {}).get("characters", []) if _normalize_card_id(str(c.get("id"))) == trade["sender_character_id"]), None)
            r_char = next((c for c in (r_doc or {}).get("characters", []) if _normalize_card_id(str(c.get("id"))) == trade["receiver_character_id"]), None)
            if s_char and r_char:
                s_doc["characters"].remove(s_char)
                r_doc["characters"].remove(r_char)
                s_doc["characters"].append(r_char)
                r_doc["characters"].append(s_char)
                save_local_only(data)
        await _safe_edit_text(q, "🔄 <b>ᴛʀᴀᴅᴇ ᴄᴏᴍᴘʟᴇᴛᴇᴅ!</b>")
    else:
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)


async def give_character_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id) or not update.message.reply_to_message or len(context.args) != 1:
        return
    receiver = update.message.reply_to_message.from_user
    cid = _normalize_card_id(context.args[0])
    async with storage_lock:
        data = get_data()
        character = data["characters"].get(cid) or data["characters"].get(context.args[0].strip())
        if not character:
            return
        u_doc = data["users"].setdefault(str(receiver.id), {"id": receiver.id, "first_name": receiver.first_name, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": "my"})
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, character)
        save_local_only(data)
    status_line = f"♻️ ᴅᴜᴘ → <code>+{vlt_gained}</code> {VLT_NAME} (<code>{new_vlt}</code>)" if is_dup else "✅ ᴀᴅᴅᴇᴅ"
    await _send_card_media(
        context.bot,
        update.effective_chat.id,
        character,
        caption=_ui_card("🍀 <b>ɢɪᴠᴇɴ</b>", [_ui_row("👤", "To", _format_user_mention(receiver.id, receiver.first_name)), _ui_row("🫧", "Card", f"<code>{escape(_stylize_label(character['name']))}</code>")], footer_html=status_line),
        parse_mode="HTML",
    )


async def add_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    t = update.message.reply_to_message.from_user
    async with storage_lock:
        data = get_data()
        data["sudo_users"][str(t.id)] = {"id": t.id, "username": t.username or t.first_name}
        save_local_only(data)
    await _safe_send_message(context.bot, update.effective_chat.id, "✅ ᴀᴅᴅᴇᴅ ꜱᴜᴅᴏ.", parse_mode=None, reply_to_message_id=update.message.message_id)


async def remove_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    async with storage_lock:
        data = get_data()
        data["sudo_users"].pop(str(update.message.reply_to_message.from_user.id), None)
        save_local_only(data)
    await _safe_send_message(context.bot, update.effective_chat.id, "✅ ʀᴇᴍᴏᴠᴇᴅ ꜱᴜᴅᴏ.", parse_mode=None, reply_to_message_id=update.message.message_id)


async def sudo_list_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    async with storage_lock:
        rows = [f"<code>{u.get('id')}</code>" for u in get_data()["sudo_users"].values()] or [f"<code>{_sc('Empty')}</code>"]
    await _safe_send_message(context.bot, update.effective_chat.id, _ui_card("🛡️ <b>ꜱᴜᴅᴏ ʟɪꜱᴛ</b>", rows), reply_to_message_id=update.message.message_id)


async def transfer(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 2:
        return
    context.user_data["transfer"] = {"sender_id": int(context.args[0]), "receiver_id": int(context.args[1])}
    await _safe_send_message(
        context.bot,
        update.effective_chat.id,
        "ᴄᴏɴꜰɪʀᴍ ᴛʀᴀɴꜱꜰᴇʀ?",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ ʏᴇꜱ", callback_data="confirm_transfer"), InlineKeyboardButton("❌ ɴᴏ", callback_data="cancel_transfer")]]),
        reply_to_message_id=update.message.message_id,
    )


async def transfer_confirm(update: Update, context: CallbackContext):
    q = update.callback_query
    await q.answer()
    t_data = context.user_data.get("transfer")
    if q.data == "confirm_transfer" and t_data:
        added = dups = vlt_sum = 0
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(str(t_data["sender_id"]), {"id": t_data["sender_id"], "characters": []})
            r_doc = data["users"].setdefault(str(t_data["receiver_id"]), {"id": t_data["receiver_id"], "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
            for card in list(s_doc.get("characters", [])):
                if isinstance(card, dict):
                    is_dup, gained, _ = _grant_card_or_convert_vlt(r_doc, card)
                    if is_dup:
                        dups += 1
                        vlt_sum += gained
                    else:
                        added += 1
            s_doc["characters"] = []
            save_local_only(data)
        await _safe_edit_text(q, f"✅ ᴀᴅᴅᴇᴅ: <code>{added}</code> | ᴅᴜᴘ→ᴠʟᴛ: <code>{dups}</code> (<code>+{vlt_sum}</code>)")
    else:
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)


async def harem(update: Update, context: CallbackContext, page=0, edit=False) -> None:
    target_user = update.effective_user
    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(target_user.id))
        all_chars_map = data.get("characters", {})
    if not user or not user.get("characters"):
        msg = update.message or (update.callback_query.message if update.callback_query else None)
        if msg:
            await _safe_send_message(context.bot, msg.chat_id, "🧩 <b>ʜᴀʀᴇᴍ</b> · ကဒ်မရှိသေးပါ။")
        return
    raw_characters = [c for c in user.get("characters", []) if isinstance(c, dict)]
    characters = [{**c, **(all_chars_map.get(str(c.get("id", ""))) or {})} for c in raw_characters]
    unique_chars = sorted({str(c.get("id")): c for c in characters}.values(), key=lambda x: (_rarity_sort_key(x)[0], str(x.get("id") or "")))
    counts = {}
    for c in characters:
        counts[str(c.get("id"))] = counts.get(str(c.get("id")), 0) + 1
    per_page = 10
    total_pages = max(1, math.ceil(len(unique_chars) / per_page))
    page = 0 if page < 0 or page >= total_pages else page
    page_items = unique_chars[page * per_page : (page + 1) * per_page]
    sections = []
    for _, grp in groupby(page_items, key=lambda x: _rarity_sort_key(x)[0]):
        grp_list = list(grp)
        rank = _rarity_sort_key(grp_list[0])[0]
        cat_lines = [f"<b>{escape(_stylize_label(RARITY_MAP.get(rank, _rarity_sort_key(grp_list[0])[1])))}</b>"]
        for c in grp_list:
            cid = str(c.get("id"))
            cat_lines.append(f"<code>{escape(cid)}</code> · <b>{escape(_stylize_label(str(c.get('name'))))}</b> <code>(x{counts.get(cid, 1)})</code>")
        sections.append("\n".join(cat_lines))
    msg_text = _ui_card(f"🧩 <b>ʜᴀʀᴇᴍ</b> · {_format_user_mention(target_user.id, target_user.first_name)}", [_ui_row("📄", "Page", f"<code>{page + 1}/{total_pages}</code>"), _ui_row("🃏", "Total", f"<code>{len(characters)}</code>")], footer_html="\n\n".join(sections))
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("< ᴘʀᴇᴠ", callback_data=f"harem:{page - 1}:{target_user.id}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("ɴᴇxᴛ >", callback_data=f"harem:{page + 1}:{target_user.id}"))
    kb = InlineKeyboardMarkup(([nav] if nav else []) + [[InlineKeyboardButton("🛒 /ꜱʜᴏᴡ", callback_data="show_menu:0"), InlineKeyboardButton("💎 ɪɴʟɪɴᴇ", switch_inline_query_current_chat=f"harem.{target_user.id}")]])
    target_msg = update.message or (update.callback_query.message if update.callback_query else None)
    if target_msg:
        if edit:
            await _safe_edit_caption(target_msg, msg_text, reply_markup=kb)
        else:
            await _send_card_media(context.bot, target_msg.chat_id, characters[0], caption=msg_text, reply_markup=kb, parse_mode="HTML")


async def harem_callback(update: Update, context: CallbackContext) -> None:
    _, page, user_id = update.callback_query.data.split(":")
    if update.callback_query.from_user.id != int(user_id):
        await update.callback_query.answer("ɴᴏᴛ ʏᴏᴜʀ ᴠᴀᴜʟᴛ!", show_alert=True)
        return
    await update.callback_query.answer()
    await harem(update, context, int(page), edit=True)


async def leaderboard(update: Update, context: CallbackContext) -> None:
    async with storage_lock:
        ranked = sorted(list(get_data()["users"].values()), key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
    rows = [f"<code>{i:02d}</code> {_format_user_mention(u.get('id'), u.get('first_name') or 'Unknown')} · <code>{len(u.get('characters', []))}</code>" for i, u in enumerate(ranked, 1)]
    await _safe_send_message(context.bot, update.effective_chat.id, _ui_card("🏆 <b>ᴛᴏᴘ 10</b>", rows), reply_to_message_id=update.message.message_id)


async def stats(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    async with storage_lock:
        d = get_data()
    await _safe_send_message(context.bot, update.effective_chat.id, _ui_card("📊 <b>ꜱᴛᴀᴛꜱ</b>", [_ui_row("👤", "Users", f"<code>{len(d['users'])}</code>"), _ui_row("👥", "Groups", f"<code>{len(d['groups'])}</code>"), _ui_row("🃏", "Cards", f"<code>{len(d['characters'])}</code>")]), reply_to_message_id=update.message.message_id)


async def ping(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    t0 = time.time()
    m = await _safe_send_message(context.bot, update.effective_chat.id, "🏓 <b>ᴘɪɴɢ...</b>", reply_to_message_id=update.message.message_id)
    await _safe_edit_text(m, f"🏓 <b>ᴘᴏɴɢ</b> · <code>{round((time.time() - t0) * 1000, 2)}ᴍꜱ</code>")


async def inlinequery(update: Update, context: CallbackContext) -> None:
    query = (update.inline_query.query or "").strip()
    offset = int(update.inline_query.offset) if update.inline_query.offset else 0
    viewer = update.inline_query.from_user
    async with storage_lock:
        data = get_data()
        if query.startswith(("harem.", "collection.")):
            uid_str = query.split(" ", 1)[0].split(".", 1)[1]
            target_doc = data["users"].get(uid_str) if uid_str.isdigit() else None
            target_uid, target_name = (target_doc or {}).get("id") or viewer.id, str((target_doc or {}).get("first_name") or viewer.first_name or uid_str)
            chars = list({str(v["id"]): v for v in (target_doc or {}).get("characters", [])}.values())
        else:
            target_doc, target_uid, target_name = data["users"].get(str(viewer.id)), viewer.id, viewer.first_name or str(viewer.id)
            chars = list(data["characters"].values())
    page_chars = chars[offset : offset + 50]
    results = []
    for idx, c in enumerate(page_chars):
        if not c.get("img_url"):
            continue
        cap = _sanitize_tg_html(_build_viewer_card_caption(c, target_doc, target_name, viewer_id=target_uid))
        rid, kind = f"{c['id']}_{offset}_{idx}", _card_media_kind(c)
        if kind == "video":
            results.append(InlineQueryResultCachedVideo(id=rid, video_file_id=c["img_url"], title=str(c.get("name", "Card")), caption=cap, parse_mode="HTML"))
        elif kind == "animation":
            results.append(InlineQueryResultCachedMpeg4Gif(id=rid, mpeg4_file_id=c["img_url"], caption=cap, parse_mode="HTML"))
        else:
            results.append(InlineQueryResultCachedPhoto(id=rid, photo_file_id=c["img_url"], caption=cap, parse_mode="HTML"))
    await update.inline_query.answer(results, next_offset=str(offset + len(page_chars)), cache_time=5)


# ==========================================
# Upload Wizard (Photo + Video + GIF + ID + VLT)
# ==========================================
WRONG_FORMAT_TEXT = "📋 ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴘʜᴏᴛᴏ / ᴠɪᴅᴇᴏ / ɢɪꜰ ᴡɪᴛʜ: <code>/upload &lt;Name&gt;</code>"


def _category_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏖️ ᴀɴɪᴍᴇ", callback_data="up_cat:1"), InlineKeyboardButton("🌸 ᴡᴀɪꜰᴜ", callback_data="up_cat:2")],
        [InlineKeyboardButton("⚡ ʜᴜꜱʙᴀɴᴅᴏ", callback_data="up_cat:3"), InlineKeyboardButton("👥 ᴅᴜᴏ", callback_data="up_cat:4")],
        [InlineKeyboardButton("🎮 ɢᴀᴍᴇ", callback_data="up_cat:5"), InlineKeyboardButton("✨ ᴄᴜꜱᴛᴏᴍ", callback_data="up_cat:6")],
        [InlineKeyboardButton("✍️ ᴄᴜꜱᴛᴏᴍ ᴄᴀᴛᴇɢᴏʀʏ", callback_data="up_cat:custom_text")],
        [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_cat:cancel")],
    ])


def _rarity_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("1 (🟤 5⭐)", callback_data="up_rar:1"), InlineKeyboardButton("2 (⚪ 10⭐)", callback_data="up_rar:2"), InlineKeyboardButton("3 (🫐 25⭐)", callback_data="up_rar:3")],
        [InlineKeyboardButton("4 (🌕 100⭐)", callback_data="up_rar:4"), InlineKeyboardButton("5 (🐦‍🔥 250⭐)", callback_data="up_rar:5"), InlineKeyboardButton("6 (⚜️ 500⭐)", callback_data="up_rar:6")],
        [InlineKeyboardButton("7 (🦚 1000⭐)", callback_data="up_rar:7"), InlineKeyboardButton("8 (🪞 2000⭐)", callback_data="up_rar:8"), InlineKeyboardButton("9 (🎞 3000⭐)", callback_data="up_rar:9")],
        [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_rar:cancel")],
    ])


def _type_picker_keyboard() -> InlineKeyboardMarkup:
    rows, ordered = [], [17] + list(range(1, 17))
    for i in range(0, len(ordered), 3):
        rows.append([InlineKeyboardButton(f"{EVENT_MAPPING[k]['sign']} {_sc(EVENT_MAPPING[k]['name'])}", callback_data=f"up_type:{k}") for k in ordered[i : i + 3]])
    rows.append([InlineKeyboardButton("✍️ ᴄᴜꜱᴛᴏᴍ ᴛʏᴘᴇ", callback_data="up_type:custom_text")])
    rows.append([InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_type:cancel")])
    return InlineKeyboardMarkup(rows)


def _id_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔢 ᴀᴜᴛᴏ ɪᴅ (01, 02...)", callback_data="up_id:auto")],
        [InlineKeyboardButton("✍️ ᴄᴜꜱᴛᴏᴍ ɪᴅ (ᴇ.ɢ. T092)", callback_data="up_id:custom")],
        [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_id:cancel")],
    ])


def _vlt_picker_keyboard(default_vlt: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"💠 ᴅᴇꜰᴀᴜʟᴛ ({default_vlt} ᴠʟᴛ)", callback_data="up_vlt:default")],
        [InlineKeyboardButton("50 💠", callback_data="up_vlt:50"), InlineKeyboardButton("100 💠", callback_data="up_vlt:100"), InlineKeyboardButton("250 💠", callback_data="up_vlt:250")],
        [InlineKeyboardButton("500 💠", callback_data="up_vlt:500"), InlineKeyboardButton("✍️ ᴄᴜꜱᴛᴏᴍ ᴠʟᴛ", callback_data="up_vlt:custom")],
        [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_vlt:cancel")],
    ])


def _edition_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("♾️ ᴜɴʟɪᴍɪᴛᴇᴅ", callback_data="up_ed:unlimited"), InlineKeyboardButton("🔒 ʟɪᴍɪᴛᴇᴅ", callback_data="up_ed:limited")],
        [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_ed:cancel")],
    ])


def _owner_mode_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ ꜰɪʀꜱᴛ ɢʀᴀʙʙᴇʀ", callback_data="up_own:first_grab")],
        [InlineKeyboardButton("👤 ᴘʀᴇꜱᴇᴛ ᴏᴡɴᴇʀ (@username)", callback_data="up_own:preset")],
        [InlineKeyboardButton("🚫 ɴᴏɴᴇ", callback_data="up_own:none")],
        [InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="up_own:cancel")],
    ])


async def _publish_character_card(context: CallbackContext, reply_target, pending: dict, owner_mode: str = "none", owner_name: str = "", owner_username: str = "", owner_id=None) -> None:
    rarity = RARITY_MAP[pending["rarity_num"]]
    tv = pending["type_value"]
    event = EVENT_MAPPING.get(tv, EVENT_MAPPING[17]) if isinstance(tv, int) else {"name": _resolve_type_value(tv), "sign": ""}
    type_label = _resolve_type_value(event)
    media_kind = _card_media_kind(pending)
    edition_mode = pending["edition_mode"] if pending["edition_mode"] in EDITION_MODES else "unlimited"
    clean_limit = max(0, int(pending.get("edition_limit", 0) or 0)) if edition_mode == "limited" else 0
    clean_uname = _normalize_owner_username(owner_username or owner_name)
    clean_owner = "" if owner_mode == "none" else (f"@{clean_uname}" if clean_uname else (owner_name or "").strip())
    custom_id = _normalize_card_id(pending.get("custom_id") or "")
    async with storage_lock:
        data = get_data()
        if custom_id:
            if custom_id in data["characters"]:
                await _safe_send_message(context.bot, reply_target.chat_id, f"❌ ID <code>{escape(custom_id)}</code> ရှိပြီးသား ဖြစ်နေပါတယ်။")
                return
            char_id = custom_id
        else:
            data["seq"] = data.get("seq", 0) + 1
            char_id = str(data["seq"]).zfill(2)
    raw_vlt = pending.get("custom_vlt")
    custom_vlt = int(raw_vlt) if (raw_vlt is not None and int(raw_vlt) > 0) else None
    draft = {
        "id": char_id, "name": pending["name"], "anime": pending["category"], "category": pending["category"],
        "rarity": rarity, "event": event, "type": type_label, "media_kind": media_kind,
        "edition_mode": edition_mode, "edition_limit": clean_limit, "edition_claimed": 0, "custom_vlt": custom_vlt,
        "owner_mode": owner_mode, "owner": clean_owner, "owner_username": "" if owner_mode == "none" else clean_uname,
        "owner_id": None if owner_mode == "none" else owner_id, "date": datetime.now().strftime("%Y-%m-%d"),
    }
    caption, file_id = _sanitize_tg_html(_build_channel_caption(draft)), pending["file_id"]
    if media_kind == "video":
        sent_msg = await context.bot.send_video(chat_id=CARD_CHANNEL_ID, video=file_id, caption=caption, parse_mode="HTML", supports_streaming=True)
        stored_id = sent_msg.video.file_id if sent_msg.video else file_id
    elif media_kind == "animation":
        sent_msg = await context.bot.send_animation(chat_id=CARD_CHANNEL_ID, animation=file_id, caption=caption, parse_mode="HTML")
        stored_id = sent_msg.animation.file_id if sent_msg.animation else file_id
    else:
        sent_msg = await context.bot.send_photo(chat_id=CARD_CHANNEL_ID, photo=file_id, caption=caption, parse_mode="HTML")
        stored_id = sent_msg.photo[-1].file_id if sent_msg.photo else file_id
    character = {**draft, "img_url": stored_id, "message_id": sent_msg.message_id}
    async with storage_lock:
        data = get_data()
        data["characters"][char_id] = character
        if edition_mode == "limited" and clean_limit == 0 and clean_uname:
            target_uid = None
            for uid_k, u_val in data.get("users", {}).items():
                if isinstance(u_val, dict) and _normalize_owner_username(u_val.get("username")) == clean_uname:
                    target_uid = uid_k
                    break
            if target_uid is not None:
                u_doc = data["users"][target_uid]
                _grant_card_or_convert_vlt(u_doc, character)
                character["owner_id"] = u_doc.get("id", target_uid)
                data["characters"][char_id] = character
        save_local_only(data)
    await _safe_send_message(
        context.bot,
        reply_target.chat_id,
        _ui_card(
            "✅ <b>ᴜᴘʟᴏᴀᴅᴇᴅ</b>",
            [
                _ui_row("🐧", "ID", f"<code>{escape(char_id)}</code>"),
                _ui_row("🫧", "Name", f"<code>{escape(_stylize_label(character['name']))}</code>"),
                _ui_row("💠", "VLT Value", f"<code>{get_card_vlt_value(character)}</code>"),
                _ui_row("⭐", "Grab/Scrap", f"<code>{get_card_price(character)}</code>"),
                _ui_row("🎟️", "Edition", escape(_stylize_label(_format_edition_label(character)))),
            ],
        ),
    )


async def _handle_custom_upload_text(update: Update, context: CallbackContext, pending: dict) -> None:
    raw_val, step = update.message.text.strip(), pending.get("awaiting")
    if not raw_val:
        return
    if step == "custom_id":
        clean_id = _normalize_card_id(raw_val)
        if not clean_id:
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ ID မမှန်ပါ (ဥပမာ <code>T092</code>)။", reply_to_message_id=update.message.message_id)
            return
        async with storage_lock:
            exists = clean_id in get_data().get("characters", {})
        if exists:
            await _safe_send_message(context.bot, update.effective_chat.id, f"❌ <code>{escape(clean_id)}</code> ရှိပြီးသားပါ။ တခြား ID ပို့ပါ။", reply_to_message_id=update.message.message_id)
            return
        pending["custom_id"], pending["awaiting"] = clean_id, None
        default_vlt = RARITY_VLT_MAP.get(RARITY_MAP[pending["rarity_num"]].split()[-1].lower(), 10)
        await _safe_send_message(context.bot, update.effective_chat.id, f"💠 <b>{escape(clean_id)}</b> အတွက် <b>ᴠʟᴛ</b> တန်ကြေးရွေးပါ:", reply_markup=_vlt_picker_keyboard(default_vlt), reply_to_message_id=update.message.message_id)
    elif step == "custom_vlt":
        if not raw_val.isdigit() or int(raw_val) <= 0:
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ <code>1</code> ထက်ကြီးတဲ့ VLT ဂဏန်းထည့်ပါ။", reply_to_message_id=update.message.message_id)
            return
        pending["custom_vlt"], pending["awaiting"] = int(raw_val), None
        await _safe_send_message(context.bot, update.effective_chat.id, "🎟️ ᴄʜᴏᴏꜱᴇ <b>ᴇᴅɪᴛɪᴏɴ</b>:", reply_markup=_edition_picker_keyboard(), reply_to_message_id=update.message.message_id)
    elif step == "custom_category":
        pending["category"], pending["awaiting"] = raw_val.replace("-", " ").title(), None
        await _safe_send_message(context.bot, update.effective_chat.id, "🏆 ᴄʜᴏᴏꜱᴇ <b>ʀᴀʀɪᴛʏ</b>:", reply_markup=_rarity_picker_keyboard(), reply_to_message_id=update.message.message_id)
    elif step == "custom_type":
        pending["type_value"], pending["awaiting"] = raw_val.replace("-", " ").strip(), None
        await _safe_send_message(context.bot, update.effective_chat.id, "🔢 ᴄʜᴏᴏꜱᴇ <b>ᴄᴀʀᴅ ɪᴅ</b> (ᴇ.ɢ. <code>T092</code>):", reply_markup=_id_picker_keyboard(), reply_to_message_id=update.message.message_id)
    elif step == "edition_limit":
        if not raw_val.isdigit() or int(raw_val) < 0:
            await _safe_send_message(context.bot, update.effective_chat.id, "❌ <code>0</code> သို့မဟုတ် <code>0</code> ထက်ကြီးတဲ့ ဂဏန်းထည့်ပါ။", reply_to_message_id=update.message.message_id)
            return
        pending["edition_limit"], pending["awaiting"] = int(raw_val), None
        await _safe_send_message(context.bot, update.effective_chat.id, "👑 ᴄʜᴏᴏꜱᴇ <b>ᴏᴡɴᴇʀ</b> ᴍᴏᴅᴇ:", reply_markup=_owner_mode_picker_keyboard(), reply_to_message_id=update.message.message_id)
    elif step == "preset_owner":
        owner_uname = _normalize_owner_username(raw_val)
        if not owner_uname:
            return
        pending_uploads.pop(update.effective_user.id, None)
        status_msg = await _safe_send_message(context.bot, update.effective_chat.id, f"⏳ ᴜᴘʟᴏᴀᴅɪɴɢ <b>{escape(_stylize_label(pending['name']))}</b>...", reply_to_message_id=update.message.message_id)
        await _publish_character_card(context, status_msg, pending, owner_mode="preset", owner_name=f"@{owner_uname}", owner_username=owner_uname)


async def upload(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        await _safe_send_message(context.bot, update.effective_chat.id, "🔒 ᴀꜱᴋ ᴍʏ ᴀᴅᴍɪɴ...", parse_mode=None, reply_to_message_id=update.message.message_id)
        return
    args, replied = context.args or [], update.message.reply_to_message
    media_kind = file_id = None
    if replied:
        if replied.photo:
            media_kind, file_id = "photo", replied.photo[-1].file_id
        elif replied.video:
            media_kind, file_id = "video", replied.video.file_id
        elif replied.animation:
            media_kind, file_id = "animation", replied.animation.file_id
    if file_id and len(args) >= 1:
        name = " ".join(args).replace("-", " ").strip().title() or "Unknown"
        pending_uploads[update.effective_user.id] = {
            "media_kind": media_kind, "file_id": file_id, "name": name, "category": "Anime",
            "rarity_num": 1, "type_value": 17, "custom_id": None, "custom_vlt": None,
            "edition_mode": "unlimited", "edition_limit": 0, "awaiting": None,
        }
        await _safe_send_message(context.bot, update.effective_chat.id, f"🫧 <b>{escape(_stylize_label(name))}</b> <code>({_sc(media_kind)})</code>\n🏖️ ᴄʜᴏᴏꜱᴇ <b>ᴄᴀᴛᴇɢᴏʀʏ</b>:", reply_markup=_category_picker_keyboard(), reply_to_message_id=update.message.message_id)
        return
    await _safe_send_message(context.bot, update.effective_chat.id, WRONG_FORMAT_TEXT, reply_to_message_id=update.message.message_id)


async def upload_category_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "custom_text":
        p["awaiting"] = "custom_category"
        await _safe_edit_text(q, "✍️ ꜱᴇɴᴅ <b>ᴄᴀᴛᴇɢᴏʀʏ</b>:")
        return
    p["category"] = CATEGORY_MAP.get(choice, "Anime")
    await _safe_edit_text(q, "🏆 ᴄʜᴏᴏꜱᴇ <b>ʀᴀʀɪᴛʏ</b>:", reply_markup=_rarity_picker_keyboard())


async def upload_rarity_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    p["rarity_num"] = int(choice)
    await _safe_edit_text(q, "🧬 ᴄʜᴏᴏꜱᴇ <b>ᴛʏᴘᴇ</b>:", reply_markup=_type_picker_keyboard())


async def upload_type_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "custom_text":
        p["awaiting"] = "custom_type"
        await _safe_edit_text(q, "✍️ ꜱᴇɴᴅ <b>ᴛʏᴘᴇ</b>:")
        return
    p["type_value"] = int(choice)
    await _safe_edit_text(q, "🔢 ᴄʜᴏᴏꜱᴇ <b>ᴄᴀʀᴅ ɪᴅ</b> (ᴇ.ɢ. <code>T092</code>):", reply_markup=_id_picker_keyboard())


async def upload_id_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "custom":
        p["awaiting"] = "custom_id"
        await _safe_edit_text(q, "✍️ ကဒ်နံပါတ် ပို့ပေးပါ (ဥပမာ <code>T092</code>):")
        return
    p["custom_id"] = None
    default_vlt = RARITY_VLT_MAP.get(RARITY_MAP[p["rarity_num"]].split()[-1].lower(), 10)
    await _safe_edit_text(q, "💠 ကဒ်ရဲ့ <b>ᴠʟᴛ</b> တန်ကြေးရွေးပါ:", reply_markup=_vlt_picker_keyboard(default_vlt))


async def upload_vlt_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "custom":
        p["awaiting"] = "custom_vlt"
        await _safe_edit_text(q, "✍️ <b>ᴠʟᴛ</b> တန်ကြေး ဂဏန်းပို့ပေးပါ (ဥပမာ <code>350</code>):")
        return
    p["custom_vlt"] = None if choice == "default" else int(choice)
    await _safe_edit_text(q, "🎟️ ᴄʜᴏᴏꜱᴇ <b>ᴇᴅɪᴛɪᴏɴ</b>:", reply_markup=_edition_picker_keyboard())


async def upload_edition_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "limited":
        p["edition_mode"], p["awaiting"] = "limited", "edition_limit"
        await _safe_edit_text(q, "🔒 ʟɪᴍɪᴛᴇᴅ အရေအတွက် ပို့ပေးပါ (<code>0</code> = အကန့်အသတ်မရှိ / ဥပမာ <code>5</code>):")
        return
    p["edition_mode"], p["edition_limit"] = "unlimited", 0
    await _safe_edit_text(q, "👑 ᴄʜᴏᴏꜱᴇ <b>ᴏᴡɴᴇʀ</b> ᴍᴏᴅᴇ:", reply_markup=_owner_mode_picker_keyboard())


async def upload_owner_callback(update: Update, context: CallbackContext) -> None:
    q, choice = update.callback_query, update.callback_query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await _safe_edit_text(q, "❌ ᴄᴀɴᴄᴇʟʟᴇᴅ.", parse_mode=None)
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "preset":
        p["awaiting"] = "preset_owner"
        await _safe_edit_text(q, "✍️ ᴏᴡɴᴇʀ <code>@username</code> ပို့ပေးပါ:")
        return
    pending_uploads.pop(q.from_user.id, None)
    status_msg = await _safe_edit_text(q, f"⏳ ᴜᴘʟᴏᴀᴅɪɴɢ <b>{escape(_stylize_label(p['name']))}</b>...")
    await _publish_character_card(context, status_msg, p, owner_mode=choice)


async def delete(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) != 1:
        return
    raw_cid = context.args[0].strip()
    cid = _normalize_card_id(raw_cid)
    async with storage_lock:
        data = get_data()
        char = data["characters"].pop(cid, None) or data["characters"].pop(raw_cid, None)
        if char:
            save_local_only(data)
    await _safe_send_message(context.bot, update.effective_chat.id, "🗑️ ᴅᴇʟᴇᴛᴇᴅ!" if char else "❌ ɴᴏᴛ ꜰᴏᴜɴᴅ.", parse_mode=None, reply_to_message_id=update.message.message_id)


async def update_character(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) < 3:
        return
    raw_cid = context.args[0].strip()
    cid = _normalize_card_id(raw_cid)
    field, raw_val = context.args[1].lower(), " ".join(context.args[2:])
    async with storage_lock:
        data = get_data()
        char = data["characters"].get(cid) or data["characters"].get(raw_cid)
        if not char:
            return
        if field in ("name", "category", "anime"):
            val = raw_val.replace("-", " ").title()
            char["name" if field == "name" else "category"] = val
            if field != "name":
                char["anime"] = val
        elif field == "rarity" and raw_val.isdigit() and int(raw_val) in RARITY_MAP:
            char["rarity"] = RARITY_MAP[int(raw_val)]
        elif field in ("vlt", "value") and raw_val.isdigit() and int(raw_val) > 0:
            char["custom_vlt"] = int(raw_val)
        elif field == "limit" and raw_val.isdigit() and int(raw_val) >= 0:
            char["edition_mode"], char["edition_limit"] = "limited", int(raw_val)
            char.setdefault("edition_claimed", 0)
        elif field == "edition" and raw_val.lower() in EDITION_MODES:
            char["edition_mode"] = raw_val.lower()
        save_local_only(data)
    if char.get("message_id"):
        try:
            await _safe_edit_caption_by_id(context.bot, CARD_CHANNEL_ID, char["message_id"], _build_channel_caption(char))
        except Exception:
            pass
    await _safe_send_message(context.bot, update.effective_chat.id, "✅ ᴜᴘᴅᴀᴛᴇᴅ!", parse_mode=None, reply_to_message_id=update.message.message_id)


def build_application() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start, block=False))
    app.add_handler(CommandHandler("help", help_command, block=False))
    app.add_handler(CallbackQueryHandler(lang_callback, pattern="^lang:", block=False))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern="^menu:", block=False))
    app.add_handler(CommandHandler("show", show_command, block=False))
    app.add_handler(CallbackQueryHandler(show_callback, pattern="^(show_|gal:|wish:|auc_)", block=False))
    app.add_handler(CommandHandler("bid", bid_command, block=False))
    app.add_handler(CommandHandler("grab", guess, block=False))
    app.add_handler(CommandHandler("balance", balance_command, block=False))
    app.add_handler(CommandHandler("daily", daily_command, block=False))
    app.add_handler(CommandHandler("market", market_command, block=False))
    app.add_handler(CommandHandler("buyvlt", buy_vlt_command, block=False))
    app.add_handler(CommandHandler("sellvlt", sell_vlt_command, block=False))
    app.add_handler(CommandHandler("buy", buy_command, block=False))
    app.add_handler(CommandHandler("sell", sell_command, block=False))
    app.add_handler(CommandHandler("giftstar", gift_star_command, block=False))
    app.add_handler(CommandHandler("giftvlt", gift_vlt_command, block=False))
    app.add_handler(CommandHandler("casino", casino_command, block=False))
    app.add_handler(CallbackQueryHandler(sell_callback, pattern="^sell_", block=False))
    app.add_handler(CommandHandler("w", reveal_character_name, block=False))
    app.add_handler(CommandHandler("fav", fav))
    app.add_handler(CallbackQueryHandler(handle_yes, pattern="^yes_"))
    app.add_handler(CallbackQueryHandler(handle_no, pattern="^no_"))
    app.add_handler(CommandHandler("changetime", change_time, block=False))
    app.add_handler(CommandHandler("ctime", change_time_sudo, block=False))
    app.add_handler(CommandHandler("broadcast", broadcast, block=False))
    app.add_handler(CommandHandler("syncdata", sync_channel_command, block=False))
    app.add_handler(CommandHandler("check", check_character, block=False))
    app.add_handler(CallbackQueryHandler(handle_callback_query, pattern="^slaves_", block=False))
    app.add_handler(CommandHandler("find", find_char_command, block=False))
    app.add_handler(CommandHandler("search", search_command, block=False))
    app.add_handler(CommandHandler("health", health_command, block=False))
    app.add_handler(CommandHandler("gift", handle_gift_command))
    app.add_handler(CallbackQueryHandler(gift_callback_query, pattern="^confirm_gift$|^cancel_gift$", block=False))
    app.add_handler(CommandHandler("trade", handle_trade_command, block=False))
    app.add_handler(CallbackQueryHandler(trade_callback_query, pattern="^confirm_trade$|^cancel_trade$", block=False))
    app.add_handler(CommandHandler("give", give_character_command))
    app.add_handler(CommandHandler("addsudo", add_sudo_command))
    app.add_handler(CommandHandler("sudoremove", remove_sudo_command))
    app.add_handler(CommandHandler("sudolist", sudo_list_command))
    app.add_handler(CommandHandler("transfer", transfer))
    app.add_handler(CallbackQueryHandler(transfer_confirm, pattern="^confirm_transfer$|^cancel_transfer$"))
    app.add_handler(CommandHandler(["myslave", "slaves", "harem"], harem, block=False))
    app.add_handler(CallbackQueryHandler(harem_callback, pattern="^harem:", block=False))
    app.add_handler(CommandHandler("gstop", leaderboard, block=False))
    app.add_handler(CommandHandler("stats", stats, block=False))
    app.add_handler(CommandHandler("ping", ping))
    app.add_handler(InlineQueryHandler(inlinequery, block=False))
    app.add_handler(CommandHandler("upload", upload, block=False))
    app.add_handler(CallbackQueryHandler(upload_category_callback, pattern="^up_cat:", block=False))
    app.add_handler(CallbackQueryHandler(upload_rarity_callback, pattern="^up_rar:", block=False))
    app.add_handler(CallbackQueryHandler(upload_type_callback, pattern="^up_type:", block=False))
    app.add_handler(CallbackQueryHandler(upload_id_callback, pattern="^up_id:", block=False))
    app.add_handler(CallbackQueryHandler(upload_vlt_callback, pattern="^up_vlt:", block=False))
    app.add_handler(CallbackQueryHandler(upload_edition_callback, pattern="^up_ed:", block=False))
    app.add_handler(CallbackQueryHandler(upload_owner_callback, pattern="^up_own:", block=False))
    app.add_handler(CommandHandler("delete", delete, block=False))
    app.add_handler(CommandHandler("update", update_character, block=False))
    app.add_handler(MessageHandler(tg_filters.ALL, message_counter, block=False))
    return app


async def _resume_persisted_auctions(bot) -> None:
    async with storage_lock:
        auctions = dict(get_data().get("auctions", {}))
    now_ts = time.time()
    for cid, auc in auctions.items():
        rem = float(auc.get("ends_at", 0)) - now_ts
        if rem <= 0:
            await _settle_auction(bot, cid, reason="Finished")
        else:
            auction_timers[str(cid)] = asyncio.create_task(_auction_timer_worker(bot, str(cid), int(rem)))


async def run_bot() -> None:
    tg_app = build_application()
    await tg_app.initialize()
    await init_storage(tg_app.bot)
    await _resume_persisted_auctions(tg_app.bot)
    await tg_app.start()
    await tg_app.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    backup_task = asyncio.create_task(_lifecycle_backup_worker())
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        backup_task.cancel()
        for task in list(auction_timers.values()):
            if task and not task.done():
                task.cancel()
        auction_timers.clear()
        for entry in list(spawn_timers.values()):
            if entry.get("task") and not entry["task"].done():
                entry["task"].cancel()
        spawn_timers.clear()
        try:
            await flush_channel_now("Bot Data Backup (Shutdown Flush)")
        except Exception:
            pass
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()


def main() -> None:
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
