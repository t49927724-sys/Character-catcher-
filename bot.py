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

STAR_NAME = "⭐ Star"
VLT_NAME = "💠 VLT"
CURRENCY_NAME = STAR_NAME
VLT_SWAP_RATE = 10
DEFAULT_SPAWN_FREQUENCY = 20
SPAWN_EXPIRE_SECONDS = 120

CASINO_MIN_BET = 10
CASINO_MAX_BET = 1000
CASINO_COOLDOWN_SEC = 5


# ==========================================
# Typography & Alignment Helpers (Group + PM)
# ==========================================
UI_DIVIDER = "━━━━━━━━━━━━━━"

_SMALL_CAPS = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ",
)


def _sc(text: str) -> str:
    return str(text).translate(_SMALL_CAPS)


def _ui_row(icon: str, label: str, value_html: str) -> str:
    return f"{icon} <b>{_sc(label)}</b> · {value_html}"


def _ui_card(title_html: str, rows: list[str], footer_html: str = "") -> str:
    parts = [title_html, UI_DIVIDER]
    if rows:
        parts.append("<blockquote>" + "\n".join(rows) + "</blockquote>")
    if footer_html:
        parts.append(footer_html)
    return "\n".join(parts)


HELP_TEXT = (
    "━━━━━━━━━━━━━━━\n"
    "✨ <b>𝐂𝐨𝐦𝐦𝐚𝐧𝐝𝐬</b> ✨\n"
    "━━━━━━━━━━━━━━━\n\n"
    "✨ <b>ɢᴀᴍᴇ</b>\n"
    "▸ <code>/grab &lt;name&gt;</code> — Waifu ဖမ်းရန်\n"
    "▸ <code>/w</code> — Spawn ရဲ့ name ကြည့်ရန်\n\n"
    "⭐ <b>ᴇᴄᴏɴᴏᴍʏ</b>\n"
    "▸ <code>/balance</code> — လက်ကျန်ကြည့်ရန်\n"
    "▸ <code>/daily</code> — Daily bonus ယူရန်\n"
    "▸ <code>/market</code> — Market menu\n"
    "▸ <code>/buyvlt</code> / <code>/sellvlt &lt;amount&gt;</code>\n"
    "▸ <code>/buy</code> / <code>/sell &lt;ID&gt;</code>\n"
    "▸ <code>/casino &lt;bet&gt;</code> — ကစားရန်\n"
    "▸ <code>/giftstar</code> / <code>/giftvlt &lt;amount&gt;</code>\n\n"
    "🧩 <b>ᴄᴏʟʟᴇᴄᴛɪᴏɴ</b>\n"
    "▸ <code>/harem</code> — သင့် collection\n"
    "▸ <code>/check &lt;ID&gt;</code> — Card အသေးစိတ်\n"
    "▸ <code>/find &lt;name&gt;</code> — Card ရှာရန်\n"
    "▸ <code>/search &lt;name&gt;</code> — Inline search\n"
    "▸ <code>/fav &lt;ID&gt;</code> — Favorite သတ်မှတ်ရန်\n"
    "▸ <code>/gift &lt;ID&gt;</code> — ကဒ်ဂေ့ရန်\n\n"
    "➕ <b>ɢʀᴏᴜᴘ</b>\n"
    "▸ <code>/changetime &lt;20-10000&gt;</code> — Spawn frequency\n"
    "▸ <code>/gstop</code> — Top 10\n"
    "▸ <code>/health</code> — Bot status\n\n"
    "🛠️ <b>ᴀᴅᴍɪɴ</b>\n"
    "▸ <code>/upload</code> — Card တင်ရန်\n"
    "▸ <code>/delete &lt;ID&gt;</code> — Card ဖျက်ရန်\n"
    "▸ <code>/update &lt;ID&gt; &lt;field&gt; &lt;value&gt;</code>\n"
    "▸ <code>/syncdata</code> — Backup sync"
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
        "characters",
        "users",
        "groups",
        "group_users",
        "sudo_users",
        "sent_characters",
        "message_counts",
        "spawn_state",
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
            await bot.delete_message(
                chat_id=DATA_CHANNEL_ID, message_id=probe.message_id
            )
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
        for mid in range(
            _last_channel_message_id, max(0, _last_channel_message_id - 15), -1
        ):
            parsed = await _try_read_json_from_msg_id(bot, mid)
            if parsed is not None:
                _last_channel_message_id = mid
                return parsed

    try:
        latest_probe = await bot.send_message(
            chat_id=DATA_CHANNEL_ID, text="🔎 Restoring bot backup..."
        )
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
        merged["message_counts"][gid] = max(
            a["message_counts"].get(gid, 0), b["message_counts"].get(gid, 0)
        )

    merged["spawn_state"] = {**b["spawn_state"], **a["spawn_state"]}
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
                _ui_row("🔢", "Seq", f"<code>{normalized.get('seq', 0)}</code>"),
                _ui_row("🕒", "Synced", f"<code>{int(time.time())}</code>"),
            ],
        )
        sent = await _bot_instance.send_document(
            chat_id=DATA_CHANNEL_ID,
            document=bio,
            caption=caption,
            parse_mode="HTML",
        )
        _last_channel_message_id = sent.message_id

        if SYNC_DELETE_OLD and old_msg_id and old_msg_id != sent.message_id:
            try:
                await _bot_instance.delete_message(
                    chat_id=DATA_CHANNEL_ID,
                    message_id=old_msg_id,
                )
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
    1: 100,  # 🟤 COMMON
    2: 90,   # ⚪ UNCOMMON
    3: 80,   # 🫐 RARE
    4: 70,   # 🌕 GOLDENMOON
    5: 60,   # 🐦‍🔥 INCREDIBLE
    6: 50,   # ⚜️ DIVINE
    7: 40,   # 🦚 CROSSVERSE
    8: 30,   # 🪞 SUPREME
    9: 20,   # 🎞 ULTRA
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

EDITION_MODES = {
    "unlimited": "♾️ Unlimited",
    "limited": "🔒 Limited",
}

OWNER_MODES = {
    "first_grab": "⚡ First Grabber",
    "preset": "👤 Preset Owner",
    "none": "🚫 None",
}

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


def _rarity_spawn_weight(character: dict) -> float:
    rank = _rarity_sort_key(character)[0]
    weight = RARITY_SPAWN_WEIGHTS.get(rank, 20)
    return max(0.1, float(weight))


def _card_media_kind(character: dict) -> str:
    kind = str(character.get("media_kind") or "photo").lower()
    return kind if kind in ("photo", "video", "animation") else "photo"


async def _send_card_media(
    bot,
    chat_id: int,
    character: dict,
    caption: str,
    reply_markup=None,
    parse_mode: str = "HTML",
):
    kind = _card_media_kind(character)
    src = character.get("img_url")
    if kind == "video":
        return await bot.send_video(
            chat_id=chat_id,
            video=src,
            caption=caption,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
            supports_streaming=True,
        )
    if kind == "animation":
        return await bot.send_animation(
            chat_id=chat_id,
            animation=src,
            caption=caption,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
    return await bot.send_photo(
        chat_id=chat_id,
        photo=src,
        caption=caption,
        parse_mode=parse_mode,
        reply_markup=reply_markup,
    )


def get_card_price(character: dict) -> int:
    rarity_str = str(character.get("rarity") or "").lower()
    for key in (
        "ultra",
        "supreme",
        "crossverse",
        "divine",
        "incredible",
        "goldenmoon",
        "rare",
        "uncommon",
    ):
        if key in rarity_str:
            return RARITY_PRICE_MAP[key]
    return RARITY_PRICE_MAP["common"]


def get_card_vlt_value(character: dict) -> int:
    rarity_str = str(character.get("rarity") or "").lower()
    for key in (
        "ultra",
        "supreme",
        "crossverse",
        "divine",
        "incredible",
        "goldenmoon",
        "rare",
        "uncommon",
    ):
        if key in rarity_str:
            return RARITY_VLT_MAP[key]
    return RARITY_VLT_MAP["common"]


def _grant_card_or_convert_vlt(u_doc: dict, card: dict) -> tuple[bool, int, int]:
    cid = str(card.get("id", ""))
    owned_ids = {
        str(c.get("id", ""))
        for c in u_doc.get("characters", [])
        if isinstance(c, dict)
    }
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
        if name and sign:
            return f"{name} {sign}"
        return name or sign or "Normal ✨"
    if isinstance(event_or_type, str) and event_or_type.strip():
        return event_or_type.strip()
    return "Normal ✨"


def _format_type_label(character: dict) -> str:
    if "type" in character and character["type"]:
        return _resolve_type_value(character["type"])
    return _resolve_type_value(character.get("event"))


def _normalize_owner_username(raw: str | None) -> str:
    val = str(raw or "").strip()
    if val.startswith("https://t.me/"):
        val = val.removeprefix("https://t.me/")
    elif val.startswith("http://t.me/"):
        val = val.removeprefix("http://t.me/")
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
    c["owner_username"] = _normalize_owner_username(
        c.get("owner_username") or c.get("owner")
    )
    c["owner_id"] = c.get("owner_id")
    return c


def _format_edition_label(character: dict) -> str:
    c = _normalize_card_meta(character)
    if c["edition_mode"] == "limited":
        limit = c["edition_limit"]
        claimed = c["edition_claimed"]
        return f"🔒 Limited ({claimed}/{limit})" if limit > 0 else f"🔒 Limited ({claimed})"
    return EDITION_MODES["unlimited"]


def _is_card_available_for_spawn_or_buy(character: dict) -> bool:
    c = _normalize_card_meta(character)
    if c["edition_mode"] == "limited":
        return c["edition_limit"] > 0 and c["edition_claimed"] < c["edition_limit"]
    return True


def _count_user_card(user_doc: dict | None, cid: str) -> int:
    if not isinstance(user_doc, dict):
        return 0
    return sum(
        1
        for c in user_doc.get("characters", [])
        if isinstance(c, dict) and str(c.get("id")) == str(cid)
    )


def mention_html(user_id, name):
    return f'<a href="tg://user?id={user_id}">{escape(str(name))}</a>'


def _format_user_mention(user_id, name: str) -> str:
    safe_name = str(name or "Unknown")
    if user_id is not None and str(user_id).lstrip("-").isdigit():
        return mention_html(user_id, safe_name)
    return f"<b>{escape(safe_name)}</b>"


def _format_owner_link(character: dict) -> str:
    c = _normalize_card_meta(character)
    if c.get("owner_mode") == "none":
        return ""
    uname = _normalize_owner_username(c.get("owner_username") or c.get("owner"))
    if uname:
        return f'<a href="https://t.me/{escape(uname)}">@{escape(uname)}</a>'
    owner_id = c.get("owner_id")
    owner_name = str(c.get("owner") or "").strip()
    if owner_id is not None and str(owner_id).lstrip("-").isdigit():
        return mention_html(owner_id, owner_name or str(owner_id))
    return ""


def _build_channel_caption(character: dict) -> str:
    c = _normalize_card_meta(character)
    rows = [
        _ui_row("🫧", "Name", f"<code>{escape(str(c.get('name', 'Unknown')))}</code>"),
        _ui_row("🏖️", "Category", f"<code>{escape(str(c.get('category') or c.get('anime') or 'Anime'))}</code>"),
        _ui_row("🐧", "ID", f"<code>{escape(str(c.get('id', '')))}</code>"),
        _ui_row("🏆", "Rarity", escape(str(c.get("rarity") or "🟤 COMMON"))),
        _ui_row("🧬", "Type", escape(_format_type_label(c))),
        _ui_row("🎬", "Media", f"<code>{escape(c['media_kind'])}</code>"),
        _ui_row("🎟️", "Edition", escape(_format_edition_label(c))),
        _ui_row("💰", "Price", f"<code>{get_card_price(c)}</code> {STAR_NAME}"),
    ]
    owner_html = _format_owner_link(c)
    if owner_html:
        rows.append(_ui_row("👑", "Owner", owner_html))
    rows.append(
        _ui_row("📅", "Date", f"<code>{escape(str(c.get('date') or datetime.now().strftime('%Y-%m-%d')))}</code>")
    )
    return _ui_card("🃏 <b>ᴄᴀʀᴅ ɪɴꜰᴏ</b>", rows)


def _build_viewer_card_caption(
    character: dict,
    viewer_doc: dict | None,
    viewer_name: str,
    viewer_id: int | str | None = None,
    header: str = "",
) -> str:
    c = _normalize_card_meta(character)
    char_id = str(c.get("id", ""))
    owned_cnt = _count_user_card(viewer_doc, char_id)
    owner_display = (
        f"{_format_user_mention(viewer_id, viewer_name)} <code>(x{owned_cnt})</code>"
        if owned_cnt > 0
        else "<code>None</code>"
    )
    rows = [
        _ui_row("🫧", "Name", f"<code>{escape(str(c.get('name', 'Unknown')))}</code>"),
        _ui_row("🏖️", "Category", f"<code>{escape(str(c.get('category') or c.get('anime') or 'Anime'))}</code>"),
        _ui_row("🐧", "ID", f"<code>{escape(char_id)}</code>"),
        _ui_row("🏆", "Rarity", escape(str(c.get("rarity") or "🟤 COMMON"))),
        _ui_row("🧬", "Type", escape(_format_type_label(c))),
        _ui_row("🎬", "Media", f"<code>{escape(c['media_kind'])}</code>"),
        _ui_row("🎟️", "Edition", escape(_format_edition_label(c))),
        _ui_row("💰", "Price", f"<code>{get_card_price(c)}</code> {STAR_NAME}"),
        _ui_row("🪷", "Owner", owner_display),
    ]
    title = header or "✨ <b>ᴄᴀʀᴅ ᴅᴇᴛᴀɪʟꜱ</b>"
    return _ui_card(title, rows)


async def _refresh_channel_card_meta(
    bot,
    character: dict,
    owner_name: str | None = None,
    owner_username: str | None = None,
    owner_id: int | str | None = None,
) -> None:
    if owner_name is not None:
        character["owner"] = (owner_name or "").strip()
    if owner_username is not None:
        character["owner_username"] = _normalize_owner_username(owner_username)
    if owner_id is not None:
        character["owner_id"] = owner_id
    msg_id = character.get("message_id")
    if msg_id and CARD_CHANNEL_ID:
        try:
            await bot.edit_message_caption(
                chat_id=CARD_CHANNEL_ID,
                message_id=msg_id,
                caption=_build_channel_caption(character),
                parse_mode="HTML",
            )
        except Exception:
            pass


# ==========================================
# Per-Group Spawn, Grab, 120s Expire & /w
# ==========================================
locks: dict[str, asyncio.Lock] = {}
grab_locks: dict[int, asyncio.Lock] = {}
last_characters: dict[int, dict] = {}
first_correct_guesses: dict[int, int] = {}
spawn_timers: dict[int, dict] = {}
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
    if entry:
        task = entry.get("task")
        if task and not task.done():
            task.cancel()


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


async def _expire_spawn_worker(
    bot, chat_id: int, message_id: int, spawn_id: int
) -> None:
    try:
        await asyncio.sleep(SPAWN_EXPIRE_SECONDS)
        async with _get_grab_lock(chat_id):
            entry = spawn_timers.get(chat_id)
            active_spawn = last_characters.get(chat_id)
            if not entry or entry.get("spawn_id") != spawn_id:
                return
            if not active_spawn or active_spawn.get("_spawn_id") != spawn_id:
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
        u_doc = data["users"].setdefault(
            str(user_id),
            {"id": user_id, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": lang},
        )
        u_doc["lang"] = lang
        save_local_only(data)


async def message_counter(update: Update, context: CallbackContext) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return
    if update.effective_user.is_bot:
        return

    user_id = update.effective_user.id
    pending_up = pending_uploads.get(user_id)
    if (
        pending_up
        and update.message.text
        and not update.message.text.startswith("/")
        and pending_up.get("awaiting")
        in ("custom_category", "custom_type", "edition_limit", "preset_owner")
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
            group_info = data["groups"].get(chat_id, {})
            raw_freq = group_info.get("message_frequency", DEFAULT_SPAWN_FREQUENCY)
            message_frequency = (
                raw_freq
                if isinstance(raw_freq, int) and raw_freq > 0
                else DEFAULT_SPAWN_FREQUENCY
            )

            if chat_id in last_user and last_user[chat_id]["user_id"] == user_id:
                last_user[chat_id]["count"] += 1
                if last_user[chat_id]["count"] >= 10:
                    if user_id in warned_users and time.time() - warned_users[user_id] < 600:
                        return
                    spam_msg = _ui_card(
                        "⚠️ <b>ꜱᴘᴀᴍ ᴀʟᴇʀᴛ</b>",
                        [
                            _ui_row("👤", "User", _format_user_mention(user_id, update.effective_user.first_name)),
                            _ui_row("⏳", "Mute", "<code>10 min</code> (မက်ဆေ့ချ်များ ခဏရပ်ထားပါမည်)"),
                        ],
                    )
                    await update.message.reply_text(spam_msg, parse_mode="HTML")
                    warned_users[user_id] = time.time()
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
                c
                for c in data.get("characters", {}).values()
                if isinstance(c, dict)
                and c.get("img_url")
                and _is_card_available_for_spawn_or_buy(c)
            ]
            if not all_characters:
                return

            valid_ids = {str(c.get("id")) for c in all_characters if c.get("id") is not None}
            sent_map = data.setdefault("sent_characters", {})
            sent_list = [str(cid) for cid in sent_map.get(chat_id_str, []) if str(cid) in valid_ids]
            sent_set = set(sent_list)
            available = [c for c in all_characters if str(c.get("id")) not in sent_set]
            if not available:
                prev_last = sent_list[-1] if sent_list else None
                sent_list = [prev_last] if prev_last else []
                available = [
                    c for c in all_characters if str(c.get("id")) not in set(sent_list)
                ] or all_characters

            weights = [_rarity_spawn_weight(c) for c in available]
            character = dict(random.choices(available, weights=weights, k=1)[0])
            char_id_str = str(character["id"])
            sent_list.append(char_id_str)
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
            "<blockquote>\n"
            "⚡ <b>Cᴏᴍᴍᴀɴᴅ</b> · <code>/grab\u00a0&lt;name&gt;</code>\n"
            f"⏳ <b>Exᴘɪʀᴇꜱ</b> · <code>{SPAWN_EXPIRE_SECONDS}s</code>\n"
            "</blockquote>\n"
            "<i>အမြန်ဆုံး ဖမ်းယူလိုက်ပါ ✨</i>"
        )
        sent_msg = await _send_card_media(
            context.bot, chat_id, character, caption=caption, parse_mode="HTML"
        )

        character["_message_id"] = sent_msg.message_id
        last_characters[chat_id] = character
        first_correct_guesses.pop(chat_id, None)

        async with storage_lock:
            data = get_data()
            data.setdefault("spawn_state", {})[chat_id_str] = {
                "spawn_id": current_spawn_id,
                "char_id": char_id_str,
                "message_id": sent_msg.message_id,
                "expires_at": expires_at,
                "grabbed": False,
            }
            save_local_only(data)

        task = asyncio.create_task(
            _expire_spawn_worker(context.bot, chat_id, sent_msg.message_id, current_spawn_id)
        )
        spawn_timers[chat_id] = {
            "spawn_id": current_spawn_id,
            "message_id": sent_msg.message_id,
            "task": task,
        }


async def guess(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    chat_id_str = str(chat_id)
    user = update.effective_user
    user_id = user.id

    guess_text = " ".join(context.args).strip().lower() if context.args else ""
    if not guess_text:
        await update.message.reply_text("📋 <code>/grab &lt;character name&gt;</code>", parse_mode="HTML")
        return
    if "()" in guess_text or "&" in guess_text:
        await update.message.reply_text("❌ <b>ɪɴᴠᴀʟɪᴅ ᴄʜᴀʀᴀᴄᴛᴇʀꜱ</b> · အသုံးပြုခွင့်မရှိပါ။", parse_mode="HTML")
        return

    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            char, grabbed = _get_active_spawn_for_chat(chat_id, data)
            if not char:
                last_characters.pop(chat_id, None)
                data.get("spawn_state", {}).pop(chat_id_str, None)
                save_local_only(data)
                await update.message.reply_text("⏳ <b>ᴇxᴘɪʀᴇᴅ</b> · ဒီကဒ်က အချိန်ကုန်သွားပြီ။", parse_mode="HTML")
                return
            if grabbed:
                await update.message.reply_text(
                    "🚫 <b>ᴀʟʀᴇᴀᴅʏ ɢʀᴀʙʙᴇᴅ</b> · သူများဖမ်းသွားပါပြီ ⚡",
                    parse_mode="HTML",
                )
                return

        char_name_tokens = [t for t in re.split(r"\s+", str(char.get("name", "")).lower()) if t]
        guess_tokens = [t for t in re.split(r"\s+", guess_text) if t]
        is_match = (sorted(char_name_tokens) == sorted(guess_tokens)) or (
            len(guess_tokens) == 1 and guess_text in char_name_tokens
        )
        if not is_match:
            await update.message.reply_text("❌ <b>ᴡʀᴏɴɢ ɴᴀᴍᴇ</b> · နာမည်မှန်အောင် ပြန်ထည့်ပါ။", parse_mode="HTML")
            return

        first_correct_guesses[chat_id] = user_id
        _cancel_spawn_timer(chat_id)

    reward_stars = get_card_price(char)
    clean_char = {
        k: v for k, v in char.items() if k not in ("_spawn_id", "_message_id", "_expires_at")
    }

    should_refresh_channel = False
    stored_char_snapshot = None
    async with storage_lock:
        data = get_data()
        uid_key = str(user_id)
        u_doc = data["users"].setdefault(
            uid_key,
            {
                "id": user_id,
                "first_name": user.first_name,
                "username": user.username,
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "characters": [],
                "favorites": [],
                "lang": "my",
            },
        )
        u_doc["first_name"] = user.first_name
        u_doc["username"] = user.username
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
                should_refresh_channel = True
            if meta["owner_mode"] == "first_grab" and not meta["owner"] and not meta["owner_username"]:
                stored_char["owner"] = user.first_name
                stored_char["owner_id"] = user_id
                if user.username:
                    stored_char["owner_username"] = _normalize_owner_username(user.username)
                clean_char["owner"] = stored_char["owner"]
                clean_char["owner_id"] = stored_char["owner_id"]
                clean_char["owner_username"] = stored_char.get("owner_username", "")
                should_refresh_channel = True
            stored_char_snapshot = dict(stored_char)

        g_doc = data["groups"].setdefault(
            chat_id_str,
            {
                "group_id": chat_id,
                "group_name": update.effective_chat.title,
                "count": 0,
                "message_frequency": DEFAULT_SPAWN_FREQUENCY,
            },
        )
        g_doc["group_name"] = update.effective_chat.title
        g_doc["count"] = g_doc.get("count", 0) + 1

        st = data.setdefault("spawn_state", {}).get(chat_id_str)
        if isinstance(st, dict):
            st["grabbed"] = True
            st["grabbed_by"] = user_id
        save_local_only(data)

    if should_refresh_channel and stored_char_snapshot:
        await _refresh_channel_card_meta(
            context.bot,
            stored_char_snapshot,
            owner_name=stored_char_snapshot.get("owner"),
            owner_username=stored_char_snapshot.get("owner_username"),
            owner_id=stored_char_snapshot.get("owner_id"),
        )

    cid_str = str(clean_char["id"])
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🧩 ʜᴀʀᴇᴍ", switch_inline_query_current_chat=f"harem.{user_id}"),
                InlineKeyboardButton("🏆 Top 10", callback_data="menu:top"),
            ],
            [InlineKeyboardButton(f"🔥 Sell (+{reward_stars} ⭐)", callback_data=f"sell_ask:{cid_str}:{user_id}")],
        ]
    )
    status_line = (
        f"♻️ <b>ᴅᴜᴘ → ᴠʟᴛ</b> · <code>+{vlt_gained}</code> {VLT_NAME} (<code>{new_vlt}</code>)"
        if is_dup
        else "✨ <b>ꜱᴛᴀᴛᴜꜱ</b> · harem ထဲ ထည့်ပြီးပါပြီ"
    )
    grab_text = _ui_card(
        f"🎊 <b>ɢʀᴀʙʙᴇᴅ!</b> {mention_html(user_id, user.first_name)}",
        [
            _ui_row("🫧", "Name", f"<code>{escape(str(clean_char['name']))}</code>"),
            _ui_row("🏖️", "Category", f"<code>{escape(str(clean_char.get('category') or clean_char.get('anime') or 'Anime'))}</code>"),
            _ui_row("🏆", "Rarity", escape(str(clean_char.get("rarity") or "🟤 COMMON"))),
            _ui_row("🧬", "Type", escape(_format_type_label(clean_char))),
            _ui_row("🎬", "Media", f"<code>{escape(_card_media_kind(clean_char))}</code>"),
            _ui_row("💰", "Reward", f"<code>+{reward_stars}</code> {STAR_NAME}"),
            _ui_row("💳", "Balance", f"<code>{new_stars}</code> {STAR_NAME}"),
        ],
        footer_html=status_line,
    )
    await update.message.reply_text(grab_text, parse_mode="HTML", reply_markup=keyboard)


# ==========================================
# Economy Commands
# ==========================================
async def balance_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        u_doc = get_data()["users"].get(str(user.id), {})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        vlt = int(u_doc.get("vlt", 0) or 0)
    text = _ui_card(
        f"💳 <b>ʙᴀʟᴀɴᴄᴇ</b> · {mention_html(user.id, user.first_name)}",
        [
            _ui_row("⭐", "Star", f"<code>{stars}</code>"),
            _ui_row("💠", "VLT", f"<code>{vlt}</code>"),
        ],
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def daily_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    now_ts = time.time()
    day_seconds = 86400
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            str(user.id),
            {"id": user.id, "first_name": user.first_name, "username": user.username, "stars": 0, "tokens": 0, "vlt": 0, "daily_streak": 0, "last_daily_at": None, "characters": [], "favorites": [], "lang": "my"},
        )
        last_ts = u_doc.get("last_daily_at")
        if last_ts is not None and (now_ts - float(last_ts)) < day_seconds:
            rem = int(day_seconds - (now_ts - float(last_ts)))
            hrs, rem = divmod(rem, 3600)
            await update.message.reply_text(
                f"⏳ <b>ᴄᴏᴏʟᴅᴏᴡɴ</b> · နောက်ထပ် <code>{hrs}h {rem // 60}m</code> ကြာမှ ပြန်ယူပါ။",
                parse_mode="HTML",
            )
            return
        streak = (int(u_doc.get("daily_streak", 0) or 0) + 1) if (last_ts is not None and (now_ts - float(last_ts)) <= day_seconds * 2) else 1
        reward = 50 + min(streak - 1, 7) * 15
        u_doc["daily_streak"] = streak
        u_doc["last_daily_at"] = now_ts
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward
        u_doc["tokens"] = u_doc["stars"]
        new_stars = u_doc["stars"]
        save_local_only(data)
    text = _ui_card(
        "🎁 <b>ᴅᴀɪʟʏ ʙᴏɴᴜꜱ</b>",
        [
            _ui_row("🔥", "Streak", f"<code>{streak} day(s)</code>"),
            _ui_row("💰", "Reward", f"<code>+{reward}</code> {STAR_NAME}"),
            _ui_row("💳", "Balance", f"<code>{new_stars}</code> {STAR_NAME}"),
        ],
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def market_command(update: Update, context: CallbackContext) -> None:
    text = _ui_card(
        "🏪 <b>ᴍᴀʀᴋᴇᴛ &amp; ᴠʟᴛ</b>",
        [
            _ui_row("🔄", "Rate", f"<code>{VLT_SWAP_RATE}</code> {STAR_NAME} = <code>1</code> {VLT_NAME}"),
            _ui_row("📥", "Swap", "<code>/buyvlt &lt;amt&gt;</code> · <code>/sellvlt &lt;amt&gt;</code>"),
            _ui_row("🛒", "Cards", "<code>/buy &lt;ID&gt;</code> · <code>/sell &lt;ID&gt;</code>"),
        ],
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def buy_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await update.message.reply_text("📋 <code>/buyvlt &lt;amount&gt;</code>", parse_mode="HTML")
        return
    vlt_amt = int(context.args[0])
    star_cost = vlt_amt * VLT_SWAP_RATE
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(update.effective_user.id), {"id": update.effective_user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < star_cost:
            await update.message.reply_text(f"❌ {STAR_NAME} မလုံလောက်ပါ <code>({stars}/{star_cost})</code>", parse_mode="HTML")
            return
        u_doc["stars"] = stars - star_cost
        u_doc["tokens"] = u_doc["stars"]
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + vlt_amt
        save_local_only(data)
    await update.message.reply_text(f"✅ <code>-{star_cost}</code> {STAR_NAME} → <code>+{vlt_amt}</code> {VLT_NAME}", parse_mode="HTML")


async def sell_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await update.message.reply_text("📋 <code>/sellvlt &lt;amount&gt;</code>", parse_mode="HTML")
        return
    vlt_amt = int(context.args[0])
    star_gain = vlt_amt * VLT_SWAP_RATE
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(update.effective_user.id), {"id": update.effective_user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        vlt = int(u_doc.get("vlt", 0) or 0)
        if vlt < vlt_amt:
            await update.message.reply_text(f"❌ {VLT_NAME} မလုံလောက်ပါ <code>({vlt}/{vlt_amt})</code>", parse_mode="HTML")
            return
        u_doc["vlt"] = vlt - vlt_amt
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + star_gain
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await update.message.reply_text(f"✅ <code>-{vlt_amt}</code> {VLT_NAME} → <code>+{star_gain}</code> {STAR_NAME}", parse_mode="HTML")


async def _gift_currency(update: Update, context: CallbackContext, currency: str) -> None:
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1 or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await msg.reply_text("📋 Reply to user with <code>&lt;amount&gt;</code>", parse_mode="HTML")
        return
    sender, receiver = msg.from_user, msg.reply_to_message.from_user
    if sender.id == receiver.id:
        await msg.reply_text("❌ ကိုယ့်ကိုယ်ကိုယ် လွှဲလို့မရပါ။")
        return
    amount = int(context.args[0])
    label = STAR_NAME if currency == "stars" else VLT_NAME
    async with storage_lock:
        data = get_data()
        s_doc = data["users"].setdefault(str(sender.id), {"id": sender.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        s_bal = int(s_doc.get("stars", s_doc.get("tokens", 0)) or 0) if currency == "stars" else int(s_doc.get("vlt", 0) or 0)
        if s_bal < amount:
            await msg.reply_text(f"❌ {label} မလုံလောက်ပါ။")
            return
        r_doc = data["users"].setdefault(str(receiver.id), {"id": receiver.id, "first_name": receiver.first_name, "username": receiver.username, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if currency == "stars":
            s_doc["stars"] = s_bal - amount
            s_doc["tokens"] = s_doc["stars"]
            r_doc["stars"] = int(r_doc.get("stars", r_doc.get("tokens", 0)) or 0) + amount
            r_doc["tokens"] = r_doc["stars"]
        else:
            s_doc["vlt"] = s_bal - amount
            r_doc["vlt"] = int(r_doc.get("vlt", 0) or 0) + amount
        save_local_only(data)
    text = _ui_card(
        "💸 <b>ɢɪꜰᴛ ꜱᴇɴᴛ</b>",
        [
            _ui_row("📤", "From", _format_user_mention(sender.id, sender.first_name)),
            _ui_row("📥", "To", _format_user_mention(receiver.id, receiver.first_name)),
            _ui_row("💎", "Amount", f"<code>{amount}</code> {label}"),
        ],
    )
    await msg.reply_text(text, parse_mode="HTML")


async def gift_star_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "stars")


async def gift_vlt_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "vlt")


async def casino_command(update: Update, context: CallbackContext) -> None:
    msg, user = update.message, update.effective_user
    uid, uid_key = user.id, str(user.id)
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(f"🎰 <code>/casino &lt;amount&gt;</code> ({CASINO_MIN_BET}-{CASINO_MAX_BET})", parse_mode="HTML")
        return
    now_ts = time.time()
    if now_ts - casino_cooldowns.get(uid, 0.0) < CASINO_COOLDOWN_SEC:
        await msg.reply_text("⏳ ခဏစောင့်ပါ။")
        return
    bet = int(context.args[0])
    if bet < CASINO_MIN_BET or bet > CASINO_MAX_BET:
        await msg.reply_text("❌ Bet range မမှန်ပါ။")
        return
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(uid_key, {"id": uid, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < bet:
            await msg.reply_text(f"❌ {STAR_NAME} မလုံလောက်ပါ။")
            return
        u_doc["stars"] = stars - bet
        u_doc["tokens"] = u_doc["stars"]
        casino_cooldowns[uid] = now_ts
        save_local_only(data)

    dice_msg = await msg.reply_dice(emoji="🎰")
    val = dice_msg.dice.value if dice_msg.dice else 0
    two_match = {2, 3, 4, 5, 6, 17, 33, 49, 16, 21, 23, 24, 27, 32, 38, 42, 44, 48, 54, 59, 60, 61, 62, 63}
    mult = 5.0 if val == 64 else (3.0 if val in (1, 22, 43) else (1.5 if val in two_match else 0.0))
    payout = int(bet * mult)
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(uid_key, {"id": uid, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        if payout > 0:
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + payout
            u_doc["tokens"] = u_doc["stars"]
            save_local_only(data)
        new_stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
    await asyncio.sleep(2.0)
    text = _ui_card(
        "🎰 <b>ᴄᴀꜱɪɴᴏ ʀᴇꜱᴜʟᴛ</b>",
        [
            _ui_row("🎲", "Bet", f"<code>{bet}</code> {STAR_NAME}"),
            _ui_row("🏆", "Payout", f"<code>{payout}</code> {STAR_NAME}"),
            _ui_row("💳", "Balance", f"<code>{new_stars}</code> {STAR_NAME}"),
        ],
    )
    await msg.reply_text(text, parse_mode="HTML")


async def buy_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text("📋 <code>/buy &lt;ID&gt;</code>", parse_mode="HTML")
        return
    cid = context.args[0].strip()
    user, uid_key = update.effective_user, str(update.effective_user.id)
    should_refresh, card_snapshot = False, None
    async with storage_lock:
        data = get_data()
        card = data.get("characters", {}).get(cid)
        if not isinstance(card, dict):
            await update.message.reply_text("❌ Card ID မတွေ့ပါ။")
            return
        rarity_low = str(card.get("rarity") or "").lower()
        if "ultra" in rarity_low or "supreme" in rarity_low:
            await update.message.reply_text("❌ ULTRA နဲ့ SUPREME ဝယ်မရပါ။")
            return
        if not _is_card_available_for_spawn_or_buy(card):
            await update.message.reply_text("❌ Limited ကဒ် ပြည့်သွားပါပြီ။")
            return
        price = get_card_price(card)
        u_doc = data["users"].setdefault(uid_key, {"id": user.id, "first_name": user.first_name, "username": user.username, "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < price:
            await update.message.reply_text(f"❌ {STAR_NAME} မလုံလောက်ပါ <code>({stars}/{price})</code>", parse_mode="HTML")
            return
        won_card = dict(card)
        if _normalize_card_meta(card)["edition_mode"] == "limited":
            card["edition_claimed"] = int(card.get("edition_claimed", 0) or 0) + 1
            won_card["edition_claimed"] = card["edition_claimed"]
            should_refresh, card_snapshot = True, dict(card)
        u_doc["stars"] = stars - price
        u_doc["tokens"] = u_doc["stars"]
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, won_card)
        save_local_only(data)
    if should_refresh and card_snapshot:
        await _refresh_channel_card_meta(context.bot, card_snapshot)
    status_line = f"♻️ Dup → <code>+{vlt_gained}</code> {VLT_NAME} (<code>{new_vlt}</code>)" if is_dup else "✅ Vault ထဲ ထည့်ပြီးပါပြီ"
    cap = _ui_card(
        "🛒 <b>ᴘᴜʀᴄʜᴀꜱᴇᴅ</b>",
        [
            _ui_row("🫧", "Name", f"<code>{escape(str(card['name']))}</code>"),
            _ui_row("💰", "Cost", f"<code>-{price}</code> {STAR_NAME}"),
        ],
        footer_html=status_line,
    )
    await _send_card_media(context.bot, update.effective_chat.id, card, caption=cap, parse_mode="HTML")


async def sell_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text("📋 <code>/sell &lt;ID&gt;</code>", parse_mode="HTML")
        return
    cid, uid_key = context.args[0].strip(), str(update.effective_user.id)
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(uid_key)
        chars = (u_doc or {}).get("characters", [])
        idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and str(c.get("id")) == cid), None)
        if idx is None:
            await update.message.reply_text("❌ Vault ထဲမှာ မရှိပါ။")
            return
        target = chars.pop(idx)
        scrap_stars = get_card_price(target)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + scrap_stars
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await update.message.reply_text(f"🔥 Scrapped <code>{escape(str(target.get('name', 'Unknown')))}</code> · <code>+{scrap_stars}</code> {STAR_NAME}", parse_mode="HTML")


async def sell_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    action, cid, owner_id = query.data.split(":")
    owner_id = int(owner_id)
    if query.from_user.id != owner_id:
        await query.answer("Owner ပဲ ရောင်းလို့ရပါမယ်!", show_alert=True)
        return
    if action == "sell_cancel":
        await query.answer("Cancelled")
        await query.edit_message_reply_markup(
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🪼 ʜᴀʀᴇᴍ", switch_inline_query_current_chat=f"harem.{owner_id}")]])
        )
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
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(f"✅ Confirm (+{sell_price} ⭐)", callback_data=f"sell_ok:{cid}:{owner_id}")],
                    [InlineKeyboardButton("❌ Cancel", callback_data=f"sell_cancel:{cid}:{owner_id}")],
                ])
            )
            return
        chars_list.pop(idx)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + sell_price
        u_doc["tokens"] = u_doc["stars"]
        new_bal = u_doc["stars"]
        save_local_only(data)
    await query.answer(f"+{sell_price} ⭐", show_alert=True)
    await query.edit_message_text(
        f"🔥 Scrapped <code>{escape(str(target.get('name')))}</code> · <code>+{sell_price}</code> ⭐ | Bal: <code>{new_bal}</code>",
        parse_mode="HTML",
    )


# ==========================================
# Spawn Reveal, Start Menu, Vault & Inline
# ==========================================
async def reveal_character_name(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            character, grabbed = _get_active_spawn_for_chat(chat_id, get_data())
    if not character:
        await update.message.reply_text("❌ <b>ɴᴏ ꜱᴘᴀᴡɴ</b> · လက်ရှိ ကျနေတဲ့ ကဒ်မရှိပါ။", parse_mode="HTML")
        return
    if grabbed:
        await update.message.reply_text("🚫 <b>ɢʀᴀʙʙᴇᴅ</b> · ဒီကဒ်ကို ဖမ်းပြီးပါပြီ။", parse_mode="HTML")
        return
    safe_name = escape(str(character["name"]))
    text = _ui_card(
        "🫧 <b>ʀᴇᴠᴇᴀʟ</b>",
        [
            _ui_row("🏷️", "Name", f"<code>{safe_name}</code>"),
            _ui_row("📋", "Grab", f"<code>/grab {safe_name}</code>"),
        ],
    )
    await update.message.reply_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚡ Grab Now", switch_inline_query_current_chat="")]]),
    )


START_TEXT_MY = _ui_card(
    "✨ <b>𝐓ᴏᴍ ᴄᴀʀᴅ ʙᴏᴛ</b>",
    [
        _ui_row("⚡", "Spawn", "<code>100 msgs</code> တိုင်း ကဒ်ကျမယ်"),
        _ui_row("🎬", "Media", "<code>Photo / Video / GIF</code>"),
        _ui_row("💎", "Economy", f"{STAR_NAME} &amp; {VLT_NAME}"),
    ],
    footer_html="<i>characterများကိုဖမ်းပီးစုဆောင်းပါ</i>",
)
START_TEXT_EN = _ui_card(
    "✨ <b>𝐓ᴏᴍ ᴄᴀʀᴅ ʙᴏᴛ</b>",
    [
        _ui_row("⚡", "Spawn", "Every <code>20 msgs</code>"),
        _ui_row("🎬", "Media", "<code>Photo / Video / GIF</code>"),
        _ui_row("💎", "Economy", f"{STAR_NAME} &amp; {VLT_NAME}"),
    ],
    footer_html="<i>Aligned layout for Group &amp; Private chats</i>",
)


def _start_text_and_keyboard(lang: str, is_privileged: bool, bot_username: str | None):
    group_url = f"https://t.me/{(bot_username or '').lstrip('@')}?startgroup=true" if bot_username else "https://t.me/"
    text = START_TEXT_EN if lang == "en" else START_TEXT_MY
    lang_btn = InlineKeyboardButton("🇲🇲 MY", callback_data="lang:my") if lang == "en" else InlineKeyboardButton("🇬🇧 EN", callback_data="lang:en")
    rows = [
        [InlineKeyboardButton("➕ Add to Group", url=group_url), InlineKeyboardButton("📖 Help", callback_data="menu:help")],
        [lang_btn, InlineKeyboardButton("🧩 Collection", callback_data="menu:harem")],
    ]
    if is_privileged:
        rows.append([InlineKeyboardButton("🛠 Admin", callback_data="menu:admin"), InlineKeyboardButton("☁️ Sync", callback_data="menu:sync")])
    return text, InlineKeyboardMarkup(rows)


async def start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(user.id), {"id": user.id, "first_name": user.first_name, "username": user.username, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": "my"})
        u_doc["first_name"], u_doc["username"] = user.first_name, user.username
        save_local_only(data)
    lang = await get_user_lang(user.id)
    text, kb = _start_text_and_keyboard(lang, await is_admin_or_sudo(user.id), context.bot.username)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def help_command(update: Update, context: CallbackContext) -> None:
    msg = update.message or (update.callback_query.message if update.callback_query else None)
    if msg:
        await msg.reply_text(
            HELP_TEXT,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]]),
        )


async def lang_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    new_lang = query.data.split(":", 1)[1]
    await set_user_lang(query.from_user.id, new_lang)
    await query.answer()
    text, kb = _start_text_and_keyboard(new_lang, await is_admin_or_sudo(query.from_user.id), context.bot.username)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)


async def menu_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    action = query.data.split(":", 1)[1]
    user = query.from_user
    if action == "home":
        await query.answer()
        text, kb = _start_text_and_keyboard(await get_user_lang(user.id), await is_admin_or_sudo(user.id), context.bot.username)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
    elif action == "help":
        await query.answer()
        await help_command(update, context)
    elif action == "top":
        await query.answer()
        async with storage_lock:
            users = list(get_data()["users"].values())
        ranked = sorted(users, key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
        rows = [
            f"<code>{i:02d}</code> {_format_user_mention(u.get('id'), u.get('first_name') or 'Unknown')} · <code>{len(u.get('characters', []))}</code>"
            for i, u in enumerate(ranked, 1)
        ]
        text = _ui_card("🏆 <b>ᴛᴏᴘ 10</b>", rows)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]]))
    elif action == "harem":
        await query.answer()
        await harem(update, context, page=0, edit=False)
    elif action == "admin":
        if not await is_admin_or_sudo(user.id):
            await query.answer("Admin only!", show_alert=True)
            return
        await query.answer()
        async with storage_lock:
            d = get_data()
        text = _ui_card(
            "🛠️ <b>ᴀᴅᴍɪɴ ꜱᴛᴀᴛꜱ</b>",
            [
                _ui_row("👤", "Users", f"<code>{len(d['users'])}</code>"),
                _ui_row("👥", "Groups", f"<code>{len(d['groups'])}</code>"),
                _ui_row("🃏", "Cards", f"<code>{len(d['characters'])}</code>"),
            ],
        )
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]]))
    elif action == "sync":
        if int(user.id) != int(ADMIN_ID):
            await query.answer("Main Admin only!", show_alert=True)
            return
        ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
        await query.answer("✅ Synced!" if ok else "⚠️ Local only.", show_alert=True)


async def fav(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    cid = context.args[0]
    async with storage_lock:
        u_doc = get_data()["users"].get(str(update.effective_user.id))
    character = next((c for c in (u_doc or {}).get("characters", []) if c.get("id") == cid), None)
    if not character:
        return
    await _send_card_media(
        context.bot,
        update.effective_chat.id,
        character,
        caption=_ui_card("💖 <b>ꜰᴀᴠᴏʀɪᴛᴇ</b>", [_ui_row("🫧", "Name", f"<code>{escape(character['name'])}</code>")]),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Yes", callback_data=f"yes_{cid}"), InlineKeyboardButton("No", callback_data=f"no_{cid}")]]),
    )


async def handle_yes(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    await query.answer()
    cid = query.data.split("_")[1]
    async with storage_lock:
        data = get_data()
        data["users"].setdefault(str(query.from_user.id), {"id": query.from_user.id})["favorites"] = [cid]
        save_local_only(data)
    await query.edit_message_caption(caption="💖 Marked as favorite!")


async def handle_no(update: Update, context: CallbackContext) -> None:
    await update.callback_query.answer("Cancelled")
    await update.callback_query.edit_message_caption(caption="❌ Cancelled.")


async def change_time(update: Update, context: CallbackContext) -> None:
    user, chat = update.effective_user, update.effective_chat
    member = await chat.get_member(user.id)
    if member.status not in ("administrator", "creator") and int(user.id) != int(ADMIN_ID):
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("📋 <code>/changetime &lt;20-10000&gt;</code>", parse_mode="HTML")
        return
    freq = int(context.args[0])
    if freq < 20 or freq > 10000:
        await update.message.reply_text("❌ <code>20</code> မှ <code>10000</code> အတွင်းထည့်ပါ။", parse_mode="HTML")
        return
    async with storage_lock:
        data = get_data()
        data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})["message_frequency"] = freq
        save_local_only(data)
    await update.message.reply_text(f"✅ Spawn frequency → <code>{freq}</code> msgs", parse_mode="HTML")


async def change_time_sudo(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 1 or not context.args[0].isdigit():
        return
    freq = int(context.args[0])
    chat = update.effective_chat
    async with storage_lock:
        data = get_data()
        data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})["message_frequency"] = freq
        save_local_only(data)
    await update.message.reply_text(f"✅ Spawn frequency → <code>{freq}</code> msgs", parse_mode="HTML")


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
    await update.message.reply_text(f"📣 Broadcast done · Failed: <code>{failed}</code>", parse_mode="HTML")


async def sync_channel_command(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
    await update.message.reply_text("✅ Synced." if ok else "⚠️ Local only.")


async def check_character(update: Update, context: CallbackContext) -> None:
    if len(context.args) != 1:
        return
    cid = context.args[0]
    async with storage_lock:
        d = get_data()
        character = d["characters"].get(cid)
        viewer_doc = d["users"].get(str(update.effective_user.id))
    if not character:
        return
    owned_cnt = _count_user_card(viewer_doc, cid)
    await _send_card_media(
        context.bot,
        update.effective_chat.id,
        character,
        caption=_build_viewer_card_caption(character, viewer_doc, update.effective_user.first_name, viewer_id=update.effective_user.id),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Your Copies", callback_data=f"slaves_{cid}_{owned_cnt}")]]),
    )


async def handle_callback_query(update: Update, context: CallbackContext) -> None:
    parts = update.callback_query.data.split("_")
    if parts[0] == "slaves" and len(parts) >= 3:
        await update.callback_query.answer(f"🪷 Your Copies: {parts[2]}x", show_alert=True)


async def find_char_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    q = " ".join(context.args).replace("-", " ").lower()
    async with storage_lock:
        d = get_data()
        viewer_doc = d["users"].get(str(update.effective_user.id))
        found = [c for c in d["characters"].values() if q in c.get("name", "").lower()]
    if not found:
        await update.message.reply_text("❌ No character found.")
        return
    rows = [
        f"<code>{escape(str(c['id']))}</code> · <b>{escape(c['name'])}</b> <code>({_card_media_kind(c)} x{_count_user_card(viewer_doc, str(c['id']))})</code>"
        for c in found[:10]
    ]
    await update.message.reply_text(_ui_card("🔎 <b>ꜱᴇᴀʀᴄʜ</b>", rows), parse_mode="HTML")


async def search_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text("📋 <code>/search &lt;name&gt;</code>", parse_mode="HTML")
        return
    query = " ".join(context.args).strip()
    bot_username = (context.bot.username or "").lstrip("@")
    inline_hint = f"@{bot_username} {escape(query)}" if bot_username else escape(query)
    await update.message.reply_text(
        f"🔎 <b>ꜱᴇᴀʀᴄʜ</b> · <code>{escape(query)}</code>\n"
        f"▸ Inline: <code>{inline_hint}</code>\n"
        f"▸ Vault search: <code>/find {escape(query)}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("🔎 Search Cards", switch_inline_query_current_chat=query)]]
        ),
    )


async def health_command(update: Update, context: CallbackContext) -> None:
    uptime_sec = max(0, int(time.time() - RUN_STARTED_AT))
    hrs, rem = divmod(uptime_sec, 3600)
    mins, secs = divmod(rem, 60)
    async with storage_lock:
        data = get_data()
        users_cnt = len(data.get("users", {}))
        groups_cnt = len(data.get("groups", {}))
        cards_cnt = len(data.get("characters", {}))
    text = _ui_card(
        "🩺 <b>ʜᴇᴀʟᴛʜ</b>",
        [
            _ui_row("🟢", "Status", "<code>ONLINE</code>"),
            _ui_row("⏱️", "Uptime", f"<code>{hrs}h {mins}m {secs}s</code>"),
            _ui_row("👤", "Users", f"<code>{users_cnt}</code>"),
            _ui_row("👥", "Groups", f"<code>{groups_cnt}</code>"),
            _ui_row("🃏", "Cards", f"<code>{cards_cnt}</code>"),
        ],
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def handle_gift_command(update: Update, context: CallbackContext):
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1:
        return
    sender_id, receiver = msg.from_user.id, msg.reply_to_message.from_user
    if sender_id == receiver.id:
        return
    async with storage_lock:
        s_doc = get_data()["users"].get(str(sender_id))
    char = next((c for c in (s_doc or {}).get("characters", []) if isinstance(c, dict) and c.get("id") == context.args[0]), None)
    if not char:
        return
    pending_gifts[sender_id] = {"character": char, "receiver_id": receiver.id, "receiver_username": receiver.username, "receiver_first_name": receiver.first_name}
    text = _ui_card(
        "🎁 <b>ɢɪꜰᴛ ᴄᴏɴꜰɪʀᴍ</b>",
        [
            _ui_row("🫧", "Card", f"<code>{escape(char['name'])}</code>"),
            _ui_row("📥", "To", _format_user_mention(receiver.id, receiver.first_name)),
        ],
    )
    await msg.reply_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Confirm ✅", callback_data="confirm_gift"), InlineKeyboardButton("Cancel ❌", callback_data="cancel_gift")]]),
    )


async def gift_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    sender_id = query.from_user.id
    gift = pending_gifts.pop(sender_id, None)
    if not gift:
        await query.answer("Expired", show_alert=True)
        return
    if query.data == "confirm_gift":
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(str(sender_id), {"id": sender_id, "characters": []})
            r_doc = data["users"].setdefault(str(gift["receiver_id"]), {"id": gift["receiver_id"], "first_name": gift["receiver_first_name"], "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
            if gift["character"] in s_doc.get("characters", []):
                s_doc["characters"].remove(gift["character"])
            r_doc.setdefault("characters", []).append(gift["character"])
            save_local_only(data)
        await query.message.edit_text("🎁 <b>ɢɪꜰᴛ ꜱᴇɴᴛ!</b>", parse_mode="HTML")
    else:
        await query.message.edit_text("❌ Cancelled.")


async def handle_trade_command(update: Update, context: CallbackContext):
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 2:
        return
    sender_id, receiver_id = msg.from_user.id, msg.reply_to_message.from_user.id
    pending_trades_map[(sender_id, receiver_id)] = {"sender_character_id": context.args[0], "receiver_character_id": context.args[1]}
    text = _ui_card(
        "🔄 <b>ᴛʀᴀᴅᴇ ʀᴇQᴜᴇꜱᴛ</b>",
        [
            _ui_row("👤", "Target", _format_user_mention(receiver_id, msg.reply_to_message.from_user.first_name)),
            _ui_row("🃏", "IDs", f"<code>{escape(context.args[0])}</code> ⇄ <code>{escape(context.args[1])}</code>"),
        ],
    )
    await msg.reply_html(
        text,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Confirm ✅", callback_data="confirm_trade"), InlineKeyboardButton("Cancel ❌", callback_data="cancel_trade")]]),
    )


async def trade_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    receiver_id = query.from_user.id
    match_key = next((k for k in pending_trades_map if k[1] == receiver_id), None)
    if not match_key:
        await query.answer("Not for you!", show_alert=True)
        return
    trade = pending_trades_map.pop(match_key)
    if query.data == "confirm_trade":
        sender_id = match_key[0]
        async with storage_lock:
            data = get_data()
            s_doc, r_doc = data["users"].get(str(sender_id)), data["users"].get(str(receiver_id))
            s_char = next((c for c in (s_doc or {}).get("characters", []) if c.get("id") == trade["sender_character_id"]), None)
            r_char = next((c for c in (r_doc or {}).get("characters", []) if c.get("id") == trade["receiver_character_id"]), None)
            if s_char and r_char:
                s_doc["characters"].remove(s_char)
                r_doc["characters"].remove(r_char)
                s_doc["characters"].append(r_char)
                r_doc["characters"].append(s_char)
                save_local_only(data)
        await query.message.edit_text("🔄 <b>ᴛʀᴀᴅᴇ ᴄᴏᴍᴘʟᴇᴛᴇᴅ!</b>", parse_mode="HTML")
    else:
        await query.message.edit_text("❌ Cancelled.")


async def give_character_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id) or not update.message.reply_to_message or len(context.args) != 1:
        return
    receiver = update.message.reply_to_message.from_user
    async with storage_lock:
        data = get_data()
        character = data["characters"].get(context.args[0])
        if not character:
            return
        u_doc = data["users"].setdefault(str(receiver.id), {"id": receiver.id, "first_name": receiver.first_name, "username": receiver.username, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": "my"})
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, character)
        save_local_only(data)
    status_line = f"♻️ Dup → <code>+{vlt_gained}</code> {VLT_NAME} (<code>{new_vlt}</code>)" if is_dup else "✅ Added"
    cap = _ui_card(
        "🍀 <b>ɢɪᴠᴇɴ</b>",
        [
            _ui_row("👤", "To", _format_user_mention(receiver.id, receiver.first_name)),
            _ui_row("🫧", "Card", f"<code>{escape(character['name'])}</code>"),
        ],
        footer_html=status_line,
    )
    await _send_card_media(context.bot, update.effective_chat.id, character, caption=cap, parse_mode="HTML")


async def add_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    t = update.message.reply_to_message.from_user
    async with storage_lock:
        data = get_data()
        data["sudo_users"][str(t.id)] = {"id": t.id, "username": t.username or t.first_name}
        save_local_only(data)
    await update.message.reply_text("✅ Added sudo.")


async def remove_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    async with storage_lock:
        data = get_data()
        data["sudo_users"].pop(str(update.message.reply_to_message.from_user.id), None)
        save_local_only(data)
    await update.message.reply_text("✅ Removed sudo.")


async def sudo_list_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    async with storage_lock:
        users = list(get_data()["sudo_users"].values())
    rows = [f"<code>{u.get('id')}</code>" for u in users] or ["<code>Empty</code>"]
    await update.message.reply_text(_ui_card("🛡️ <b>ꜱᴜᴅᴏ ʟɪꜱᴛ</b>", rows), parse_mode="HTML")


async def transfer(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 2:
        return
    context.user_data["transfer"] = {"sender_id": int(context.args[0]), "receiver_id": int(context.args[1])}
    await update.message.reply_text("Confirm transfer?", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Yes", callback_data="confirm_transfer"), InlineKeyboardButton("❌ No", callback_data="cancel_transfer")]]))


async def transfer_confirm(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    t_data = context.user_data.get("transfer")
    if query.data == "confirm_transfer" and t_data:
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
        await query.edit_message_text(f"✅ Added: <code>{added}</code> | Dup→VLT: <code>{dups}</code> (<code>+{vlt_sum}</code>)", parse_mode="HTML")
    else:
        await query.edit_message_text("❌ Cancelled.")


async def harem(update: Update, context: CallbackContext, page=0, edit=False) -> None:
    target_user = update.effective_user
    user_id = target_user.id
    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(user_id))
        all_chars_map = data.get("characters", {})
    if not user or not user.get("characters"):
        msg = update.message or (update.callback_query.message if update.callback_query else None)
        if msg:
            await msg.reply_text("🧩 <b>ʜᴀʀᴇᴍ</b> · ကဒ်မရှိသေးပါ။", parse_mode="HTML")
        return

    raw_characters = [c for c in user.get("characters", []) if isinstance(c, dict)]
    characters = [{**c, **(all_chars_map.get(str(c.get("id", ""))) or {})} for c in raw_characters]
    unique_chars = sorted(
        {str(c.get("id")): c for c in characters}.values(),
        key=lambda x: (_rarity_sort_key(x)[0], str(x.get("id") or "")),
    )
    counts = {}
    for c in characters:
        cid = str(c.get("id"))
        counts[cid] = counts.get(cid, 0) + 1

    per_page = 10
    total_pages = max(1, math.ceil(len(unique_chars) / per_page))
    page = 0 if page < 0 or page >= total_pages else page
    page_items = unique_chars[page * per_page : (page + 1) * per_page]

    sections = []
    for _, grp in groupby(page_items, key=lambda x: _rarity_sort_key(x)[0]):
        grp_list = list(grp)
        rank = _rarity_sort_key(grp_list[0])[0]
        rarity_label = RARITY_MAP.get(rank, _rarity_sort_key(grp_list[0])[1])
        cat_lines = [f"<b>{escape(rarity_label)}</b>"]
        for c in grp_list:
            cid = str(c.get("id"))
            cat_lines.append(
                f"<code>{escape(cid.zfill(2))}</code> · <b>{escape(str(c.get('name')))}</b> <code>(x{counts.get(cid, 1)})</code>"
            )
        sections.append("\n".join(cat_lines))

    msg_text = _ui_card(
        f"🧩 <b>ʜᴀʀᴇᴍ</b> · {_format_user_mention(user_id, target_user.first_name)}",
        [
            _ui_row("📄", "Page", f"<code>{page + 1}/{total_pages}</code>"),
            _ui_row("🃏", "Total", f"<code>{len(characters)}</code>"),
        ],
        footer_html="\n\n".join(sections),
    )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("< Prev", callback_data=f"harem:{page - 1}:{user_id}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next >", callback_data=f"harem:{page + 1}:{user_id}"))
    kb = InlineKeyboardMarkup(
        ([nav] if nav else [])
        + [[InlineKeyboardButton("🧩 Collection", switch_inline_query_current_chat=f"harem.{user_id}")]]
    )
    target_msg = update.message or (update.callback_query.message if update.callback_query else None)
    if target_msg:
        if edit:
            await target_msg.edit_caption(caption=msg_text, reply_markup=kb, parse_mode="HTML")
        else:
            await _send_card_media(
                context.bot,
                target_msg.chat_id,
                characters[0],
                caption=msg_text,
                reply_markup=kb,
                parse_mode="HTML",
            )


async def harem_callback(update: Update, context: CallbackContext) -> None:
    _, page, user_id = update.callback_query.data.split(":")
    if update.callback_query.from_user.id != int(user_id):
        await update.callback_query.answer("Not your vault!", show_alert=True)
        return
    await update.callback_query.answer()
    await harem(update, context, int(page), edit=True)


async def leaderboard(update: Update, context: CallbackContext) -> None:
    async with storage_lock:
        users = list(get_data()["users"].values())
    ranked = sorted(users, key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
    rows = [
        f"<code>{i:02d}</code> {_format_user_mention(u.get('id'), u.get('first_name') or 'Unknown')} · <code>{len(u.get('characters', []))}</code>"
        for i, u in enumerate(ranked, 1)
    ]
    await update.message.reply_text(_ui_card("🏆 <b>ᴛᴏᴘ 10</b>", rows), parse_mode="HTML")


async def stats(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    async with storage_lock:
        d = get_data()
    text = _ui_card(
        "📊 <b>ꜱᴛᴀᴛꜱ</b>",
        [
            _ui_row("👤", "Users", f"<code>{len(d['users'])}</code>"),
            _ui_row("👥", "Groups", f"<code>{len(d['groups'])}</code>"),
            _ui_row("🃏", "Cards", f"<code>{len(d['characters'])}</code>"),
        ],
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def ping(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    t0 = time.time()
    m = await update.message.reply_text("🏓 <b>ᴘɪɴɢ...</b>", parse_mode="HTML")
    await m.edit_text(f"🏓 <b>ᴘᴏɴɢ</b> · <code>{round((time.time() - t0) * 1000, 2)}ms</code>", parse_mode="HTML")


async def inlinequery(update: Update, context: CallbackContext) -> None:
    query = (update.inline_query.query or "").strip()
    offset = int(update.inline_query.offset) if update.inline_query.offset else 0
    viewer = update.inline_query.from_user
    async with storage_lock:
        data = get_data()
    if query.startswith(("harem.", "collection.")):
        uid_str = query.split(" ", 1)[0].split(".", 1)[1]
        target_doc = data["users"].get(uid_str) if uid_str.isdigit() else None
        target_uid = (target_doc or {}).get("id") or viewer.id
        target_name = str((target_doc or {}).get("first_name") or viewer.first_name or uid_str)
        chars = list({str(v["id"]): v for v in (target_doc or {}).get("characters", [])}.values())
    else:
        target_doc = data["users"].get(str(viewer.id))
        target_uid = viewer.id
        target_name = viewer.first_name or str(viewer.id)
        chars = list(data["characters"].values())
    page_chars = chars[offset : offset + 50]
    results = []
    for idx, c in enumerate(page_chars):
        if not c.get("img_url"):
            continue
        cap = _build_viewer_card_caption(c, target_doc, target_name, viewer_id=target_uid)
        rid = f"{c['id']}_{offset}_{idx}"
        kind = _card_media_kind(c)
        if kind == "video":
            results.append(InlineQueryResultCachedVideo(id=rid, video_file_id=c["img_url"], title=str(c.get("name", "Card")), caption=cap, parse_mode="HTML"))
        elif kind == "animation":
            results.append(InlineQueryResultCachedMpeg4Gif(id=rid, mpeg4_file_id=c["img_url"], caption=cap, parse_mode="HTML"))
        else:
            results.append(InlineQueryResultCachedPhoto(id=rid, photo_file_id=c["img_url"], caption=cap, parse_mode="HTML"))
    await update.inline_query.answer(results, next_offset=str(offset + len(page_chars)), cache_time=5)


# ==========================================
# Upload Wizard (Photo + Video + GIF)
# ==========================================
WRONG_FORMAT_TEXT = "📋 Reply to a photo / video / GIF with: <code>/upload &lt;Name&gt;</code>"


def _category_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏖️ Anime", callback_data="up_cat:1"), InlineKeyboardButton("🌸 Waifu", callback_data="up_cat:2")],
        [InlineKeyboardButton("⚡ Husbando", callback_data="up_cat:3"), InlineKeyboardButton("👥 Duo", callback_data="up_cat:4")],
        [InlineKeyboardButton("🎮 Game", callback_data="up_cat:5"), InlineKeyboardButton("✨ Custom", callback_data="up_cat:6")],
        [InlineKeyboardButton("✍️ Custom Category", callback_data="up_cat:custom_text")],
        [InlineKeyboardButton("❌ Cancel", callback_data="up_cat:cancel")],
    ])


def _rarity_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("1 (🟤 5⭐)", callback_data="up_rar:1"), InlineKeyboardButton("2 (⚪ 10⭐)", callback_data="up_rar:2"), InlineKeyboardButton("3 (🫐 25⭐)", callback_data="up_rar:3")],
        [InlineKeyboardButton("4 (🌕 100⭐)", callback_data="up_rar:4"), InlineKeyboardButton("5 (🐦‍🔥 250⭐)", callback_data="up_rar:5"), InlineKeyboardButton("6 (⚜️ 500⭐)", callback_data="up_rar:6")],
        [InlineKeyboardButton("7 (🦚 1000⭐)", callback_data="up_rar:7"), InlineKeyboardButton("8 (🪞 2000⭐)", callback_data="up_rar:8"), InlineKeyboardButton("9 (🎞 3000⭐)", callback_data="up_rar:9")],
        [InlineKeyboardButton("❌ Cancel", callback_data="up_rar:cancel")],
    ])


def _type_picker_keyboard() -> InlineKeyboardMarkup:
    rows = []
    ordered_keys = [17] + list(range(1, 17))
    for i in range(0, len(ordered_keys), 3):
        rows.append([InlineKeyboardButton(f"{EVENT_MAPPING[k]['sign']} {EVENT_MAPPING[k]['name']}", callback_data=f"up_type:{k}") for k in ordered_keys[i : i + 3]])
    rows.append([InlineKeyboardButton("✍️ Custom Type", callback_data="up_type:custom_text")])
    rows.append([InlineKeyboardButton("❌ Cancel", callback_data="up_type:cancel")])
    return InlineKeyboardMarkup(rows)


def _edition_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("♾️ Unlimited", callback_data="up_ed:unlimited"), InlineKeyboardButton("🔒 Limited", callback_data="up_ed:limited")],
        [InlineKeyboardButton("❌ Cancel", callback_data="up_ed:cancel")],
    ])


def _owner_mode_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ First Grabber", callback_data="up_own:first_grab")],
        [InlineKeyboardButton("👤 Preset Owner (@username)", callback_data="up_own:preset")],
        [InlineKeyboardButton("🚫 None", callback_data="up_own:none")],
        [InlineKeyboardButton("❌ Cancel", callback_data="up_own:cancel")],
    ])


async def _publish_character_card(
    context: CallbackContext,
    reply_target,
    pending: dict,
    owner_mode: str = "none",
    owner_name: str = "",
    owner_username: str = "",
    owner_id=None,
) -> None:
    rarity = RARITY_MAP[pending["rarity_num"]]
    type_value = pending["type_value"]
    if isinstance(type_value, int):
        event = EVENT_MAPPING.get(type_value, EVENT_MAPPING[17])
        type_label = _resolve_type_value(event)
    else:
        type_label = _resolve_type_value(type_value)
        event = {"name": type_label, "sign": ""}

    media_kind = _card_media_kind(pending)
    edition_mode = pending["edition_mode"] if pending["edition_mode"] in EDITION_MODES else "unlimited"
    clean_limit = max(0, int(pending.get("edition_limit", 0) or 0)) if edition_mode == "limited" else 0
    clean_uname = _normalize_owner_username(owner_username or owner_name)
    clean_owner = f"@{clean_uname}" if clean_uname else (owner_name or "").strip()
    if owner_mode == "none":
        clean_owner = clean_uname = ""
        owner_id = None

    async with storage_lock:
        data = get_data()
        data["seq"] = data.get("seq", 0) + 1
        char_id = str(data["seq"]).zfill(2)

    draft = {
        "id": char_id,
        "name": pending["name"],
        "anime": pending["category"],
        "category": pending["category"],
        "rarity": rarity,
        "event": event,
        "type": type_label,
        "media_kind": media_kind,
        "edition_mode": edition_mode,
        "edition_limit": clean_limit,
        "edition_claimed": 0,
        "owner_mode": owner_mode,
        "owner": clean_owner,
        "owner_username": clean_uname,
        "owner_id": owner_id,
        "date": datetime.now().strftime("%Y-%m-%d"),
    }
    caption = _build_channel_caption(draft)
    file_id = pending["file_id"]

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
        save_local_only(data)

    done_text = _ui_card(
        "✅ <b>ᴜᴘʟᴏᴀᴅᴇᴅ</b>",
        [
            _ui_row("🐧", "ID", f"<code>{char_id}</code>"),
            _ui_row("🫧", "Name", f"<code>{escape(character['name'])}</code>"),
            _ui_row("🎬", "Media", f"<code>{media_kind}</code>"),
            _ui_row("🎟️", "Edition", escape(_format_edition_label(character))),
        ],
    )
    await reply_target.reply_text(done_text, parse_mode="HTML")


async def _handle_custom_upload_text(update: Update, context: CallbackContext, pending: dict) -> None:
    user_id = update.effective_user.id
    raw_val = update.message.text.strip()
    if not raw_val:
        return
    step = pending.get("awaiting")
    if step == "custom_category":
        pending["category"] = raw_val.replace("-", " ").title()
        pending["awaiting"] = None
        await update.message.reply_text("🏆 Choose <b>Rarity</b>:", parse_mode="HTML", reply_markup=_rarity_picker_keyboard())
    elif step == "custom_type":
        pending["type_value"] = raw_val.replace("-", " ").strip()
        pending["awaiting"] = None
        await update.message.reply_text("🎟️ Choose <b>Edition</b>:", parse_mode="HTML", reply_markup=_edition_picker_keyboard())
    elif step == "edition_limit":
        if not raw_val.isdigit() or int(raw_val) <= 0:
            await update.message.reply_text("❌ <code>1</code> ထက်ကြီးတဲ့ ဂဏန်းထည့်ပါ။", parse_mode="HTML")
            return
        pending["edition_limit"] = int(raw_val)
        pending["awaiting"] = None
        await update.message.reply_text("👑 Choose <b>Owner</b> mode:", parse_mode="HTML", reply_markup=_owner_mode_picker_keyboard())
    elif step == "preset_owner":
        owner_uname = _normalize_owner_username(raw_val)
        if not owner_uname:
            await update.message.reply_text("❌ Username ထည့်ပါ။")
            return
        pending_uploads.pop(user_id, None)
        status_msg = await update.message.reply_text(f"⏳ Uploading <b>{escape(pending['name'])}</b>...", parse_mode="HTML")
        await _publish_character_card(context, status_msg, pending, owner_mode="preset", owner_name=f"@{owner_uname}", owner_username=owner_uname)


async def upload(update: Update, context: CallbackContext) -> None:
    user_id = update.effective_user.id
    if not await is_admin_or_sudo(user_id):
        await update.message.reply_text("🔒 Ask My Admin...")
        return
    args = context.args or []
    replied = update.message.reply_to_message
    media_kind = file_id = None
    if replied:
        if replied.photo:
            media_kind, file_id = "photo", replied.photo[-1].file_id
        elif replied.video:
            media_kind, file_id = "video", replied.video.file_id
        elif replied.animation:
            media_kind, file_id = "animation", replied.animation.file_id

    if file_id and len(args) >= 1:
        character_name = " ".join(args).replace("-", " ").strip().title() or "Unknown"
        pending_uploads[user_id] = {
            "media_kind": media_kind,
            "file_id": file_id,
            "name": character_name,
            "category": "Anime",
            "rarity_num": 1,
            "type_value": 17,
            "edition_mode": "unlimited",
            "edition_limit": 0,
            "awaiting": None,
        }
        await update.message.reply_text(
            f"🫧 <b>{escape(character_name)}</b> <code>({media_kind})</code>\n🏖️ Choose <b>Category</b>:",
            parse_mode="HTML",
            reply_markup=_category_picker_keyboard(),
        )
        return
    await update.message.reply_text(WRONG_FORMAT_TEXT, parse_mode="HTML")


async def upload_category_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    choice = q.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await q.edit_message_text("❌ Cancelled.")
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "custom_text":
        p["awaiting"] = "custom_category"
        await q.edit_message_text("✍️ Send <b>Category</b>:", parse_mode="HTML")
        return
    p["category"] = CATEGORY_MAP.get(choice, "Anime")
    await q.edit_message_text("🏆 Choose <b>Rarity</b>:", parse_mode="HTML", reply_markup=_rarity_picker_keyboard())


async def upload_rarity_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    choice = q.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await q.edit_message_text("❌ Cancelled.")
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    p["rarity_num"] = int(choice)
    await q.edit_message_text("🧬 Choose <b>Type</b>:", parse_mode="HTML", reply_markup=_type_picker_keyboard())


async def upload_type_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    choice = q.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await q.edit_message_text("❌ Cancelled.")
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "custom_text":
        p["awaiting"] = "custom_type"
        await q.edit_message_text("✍️ Send <b>Type</b>:", parse_mode="HTML")
        return
    p["type_value"] = int(choice)
    await q.edit_message_text("🎟️ Choose <b>Edition</b>:", parse_mode="HTML", reply_markup=_edition_picker_keyboard())


async def upload_edition_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    choice = q.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await q.edit_message_text("❌ Cancelled.")
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "limited":
        p["edition_mode"] = "limited"
        p["awaiting"] = "edition_limit"
        await q.edit_message_text("🔒 Limited အရေအတွက် ပို့ပေးပါ (ဥပမာ <code>5</code>):", parse_mode="HTML")
        return
    p["edition_mode"] = "unlimited"
    p["edition_limit"] = 0
    await q.edit_message_text("👑 Choose <b>Owner</b> mode:", parse_mode="HTML", reply_markup=_owner_mode_picker_keyboard())


async def upload_owner_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    choice = q.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        await q.edit_message_text("❌ Cancelled.")
        return
    p = pending_uploads.get(q.from_user.id)
    if not p:
        return
    if choice == "preset":
        p["awaiting"] = "preset_owner"
        await q.edit_message_text("✍️ Owner <code>@username</code> ပို့ပေးပါ:", parse_mode="HTML")
        return
    pending_uploads.pop(q.from_user.id, None)
    status_msg = await q.edit_message_text(f"⏳ Uploading <b>{escape(p['name'])}</b>...", parse_mode="HTML")
    await _publish_character_card(context, status_msg, p, owner_mode=choice)


async def delete(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) != 1:
        return
    async with storage_lock:
        data = get_data()
        char = data["characters"].pop(context.args[0], None)
        if char:
            save_local_only(data)
    await update.message.reply_text("🗑️ Deleted!" if char else "❌ Not found.")


async def update_character(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) < 3:
        return
    cid, field = context.args[0], context.args[1].lower()
    raw_val = " ".join(context.args[2:])
    async with storage_lock:
        data = get_data()
        char = data["characters"].get(cid)
        if not char:
            return
        if field in ("name", "category", "anime"):
            val = raw_val.replace("-", " ").title()
            char["name" if field == "name" else "category"] = val
            if field != "name":
                char["anime"] = val
        elif field == "rarity" and raw_val.isdigit() and int(raw_val) in RARITY_MAP:
            char["rarity"] = RARITY_MAP[int(raw_val)]
        elif field == "limit" and raw_val.isdigit() and int(raw_val) > 0:
            char["edition_mode"] = "limited"
            char["edition_limit"] = int(raw_val)
            char.setdefault("edition_claimed", 0)
        elif field == "edition" and raw_val.lower() in EDITION_MODES:
            char["edition_mode"] = raw_val.lower()
        save_local_only(data)
    if char.get("message_id"):
        try:
            await context.bot.edit_message_caption(chat_id=CARD_CHANNEL_ID, message_id=char["message_id"], caption=_build_channel_caption(char), parse_mode="HTML")
        except Exception:
            pass
    await update.message.reply_text("✅ Updated!")


def build_application() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start, block=False))
    app.add_handler(CommandHandler("help", help_command, block=False))
    app.add_handler(CallbackQueryHandler(lang_callback, pattern="^lang:", block=False))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern="^menu:", block=False))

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
    app.add_handler(CallbackQueryHandler(upload_edition_callback, pattern="^up_ed:", block=False))
    app.add_handler(CallbackQueryHandler(upload_owner_callback, pattern="^up_own:", block=False))
    app.add_handler(CommandHandler("delete", delete, block=False))
    app.add_handler(CommandHandler("update", update_character, block=False))

    app.add_handler(MessageHandler(tg_filters.ALL, message_counter, block=False))
    return app


async def run_bot() -> None:
    tg_app = build_application()
    await tg_app.initialize()
    await init_storage(tg_app.bot)
    await tg_app.start()
    await tg_app.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    backup_task = asyncio.create_task(_lifecycle_backup_worker())
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        backup_task.cancel()
        for entry in list(spawn_timers.values()):
            task = entry.get("task")
            if task and not task.done():
                task.cancel()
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
