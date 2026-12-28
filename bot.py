import asyncio
from collections import defaultdict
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
from telegram.constants import ChatType, ParseMode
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
# Emoji & Font System (Unified)
# ==========================================
class E:
    """Emoji constants"""

    NAME = "🌸"
    CATEGORY = "📚"
    ID = "🔖"
    RARITY = "🏆"
    TYPE = "🎭"
    MEDIA = "🎬"
    EDITION = "🎟️"
    PRICE = "💰"
    OWNER = "👑"
    DATE = "📅"

    STAR = "⭐"
    VLT = "💠"
    BALANCE = "💳"
    REWARD = "🎁"
    DAILY = "📆"
    MARKET = "🏪"
    CASINO = "🎰"
    GIFT = "🎁"
    TRADE = "🔄"

    GRAB = "⚡"
    BUY = "🛒"
    SELL = "🔥"
    DELETE = "🗑️"
    UPDATE = "✏️"
    UPLOAD = "📤"
    SYNC = "☁️"
    CONFIRM = "✅"
    CANCEL = "❌"
    BACK = "⬅️"
    NEXT = "➡️"
    SEARCH = "🔍"

    SUCCESS = "✅"
    ERROR = "❌"
    WARNING = "⚠️"
    INFO = "ℹ️"
    LOCK = "🔒"
    UNLOCK = "🔓"
    TIME = "⏳"
    DONE = "🎉"
    HEALTH = "💚"

    HOME = "🏠"
    HELP = "📖"
    ADMIN = "🛠️"
    COLLECTION = "🪼"
    TOP = "🏆"
    INLINE = "✨"
    GROUP = "➕"
    PRIVATE = "💬"
    CHANNEL = "📢"

    LINE = "━━━━━━━━━━━━━━━"
    LINE_SHORT = "─────────────"
    DOT = "•"
    ARROW = "→"
    BULLET = "▸"
    SPARKLE = "✨"
    SPARKLE2 = "🌟"
    HEART = "💖"
    PAGE = "📄"


class F:
    """Small Caps font"""

    NAME = "ɴᴀᴍᴇ"
    CATEGORY = "ᴄᴀᴛᴇɢᴏʀʏ"
    ID = "ɪᴅ"
    RARITY = "ʀᴀʀɪᴛʏ"
    TYPE = "ᴛʏᴘᴇ"
    MEDIA = "ᴍᴇᴅɪᴀ"
    EDITION = "ᴇᴅɪᴛɪᴏɴ"
    PRICE = "ᴘʀɪᴄᴇ"
    OWNER = "ᴏᴡɴᴇʀ"
    DATE = "ᴅᴀᴛᴇ"
    GRAB = "ɢʀᴀʙ"
    BALANCE = "ʙᴀʟᴀɴᴄᴇ"
    REWARD = "ʀᴇᴡᴀʀᴅ"
    EXPIRES = "ᴇxᴘɪʀᴇs"
    STREAK = "ꜱᴛʀᴇᴀᴋ"
    BET = "ʙᴇᴛ"
    PAYOUT = "ᴘᴀʏᴏᴜᴛ"
    DUPLICATE = "ᴅᴜᴘʟɪᴄᴀᴛᴇ"
    ADDED = "ᴀᴅᴅᴇᴅ"
    HAREM = "ʜᴀʀᴇᴍ"
    TOP10 = "ᴛᴏᴘ 10"
    SCRAP = "ꜱᴄʀᴀᴘ"
    COMMANDS = "ᴄᴏᴍᴍᴀɴᴅs"
    GAME = "ɢᴀᴍᴇ"
    ECONOMY = "ᴇᴄᴏɴᴏᴍʏ"
    COLLECTION = "ᴄᴏʟʟᴇᴄᴛɪᴏɴ"
    GROUP = "ɢʀᴏᴜᴘ"
    ADMIN = "ᴀᴅᴍɪɴ"
    BACK = "ʙᴀᴄᴋ"
    CONGRATS = "ᴄᴏɴɢʀᴀᴛᴜʟᴀᴛɪᴏɴs"
    SPAWNED = "ᴀ ᴡᴀɪꜰᴜ ʜᴀꜱ ꜱᴘᴀᴡɴᴇᴅ"
    EXPIRED = "ᴇxᴘɪʀᴇᴅ"
    ALREADY = "ᴀʟʀᴇᴀᴅʏ ɢʀᴀʙʙᴇᴅ"
    WRONG_NAME = "ᴡʀᴏɴɢ ɴᴀᴍᴇ"
    NOT_ENOUGH = "ɴᴏᴛ ᴇɴᴏᴜɢʜ"
    CANCELLED = "ᴄᴀɴᴄᴇʟʟᴇᴅ"
    PUBLISHED = "ᴘᴜʙʟɪꜱʜᴇᴅ"
    UPDATED = "ᴜᴘᴅᴀᴛᴇᴅ"
    DELETED = "ᴅᴇʟᴇᴛᴇᴅ"
    HEALTHY = "ʜᴇᴀʟᴛʜʏ"
    SEARCH_RESULTS = "ꜱᴇᴀʀᴄʜ ʀᴇꜱᴜʟᴛꜱ"
    COPIES = "ᴄᴏᴘɪᴇꜱ"


class FT:
    """Full-width bold font"""

    TOM = "𝐓ᴏᴍ"
    CONGRATS = "𝐂𝐨𝐧𝐠𝐫𝐚𝐭𝐮𝐥𝐚𝐭𝐢𝐨𝐧𝐬"
    COMMANDS = "𝐂𝐨𝐦𝐦𝐚𝐧𝐝𝐬"
    MARKET = "𝐌𝐚𝐫𝐤𝐞𝐭 & 𝐕𝐋𝐓 𝐌𝐞𝐧𝐮"
    BALANCE = "𝐁𝐚𝐥𝐚𝐧𝐜𝐞"
    DAILY = "𝐃𝐚𝐢𝐥𝐲 𝐁𝐨𝐧𝐮𝐬"
    CASINO = "𝐂𝐚𝐬𝐢𝐧𝐨"
    LEADERBOARD = "𝐓𝐨𝐩 𝟏𝟎"
    ADMIN = "𝐀𝐝𝐦𝐢𝐧 𝐏𝐚𝐧𝐞𝐥"
    STATS = "𝐁𝐨𝐭 𝐒𝐭𝐚𝐭𝐬"
    PUBLISHED = "𝐏𝐮𝐛𝐥𝐢𝐬𝐡𝐞𝐝"
    HEALTH = "𝐇𝐞𝐚𝐥𝐭𝐡 𝐂𝐡𝐞𝐜𝐤"
    ERROR = "𝐄𝐫𝐫𝐨𝐫"


class Msg:
    """Chat-Aware Message Builder"""

    @staticmethod
    def _is_private(chat_type: str) -> bool:
        return chat_type == ChatType.PRIVATE

    @classmethod
    def header(cls, title: str, chat_type: str = ChatType.PRIVATE) -> str:
        icon = E.SPARKLE if cls._is_private(chat_type) else E.BULLET
        return f"{E.LINE}\n{icon} <b>{title}</b> {icon}\n{E.LINE}"

    @classmethod
    def compact_header(cls, title: str) -> str:
        return f"{E.BULLET} <b>{title}</b>"

    @classmethod
    def divider(cls, short: bool = False) -> str:
        return E.LINE_SHORT if short else E.LINE

    @classmethod
    def card_line(cls, emoji: str, label: str, value: str, mono: bool = True) -> str:
        if mono:
            return f"{emoji} <b>{label} ·</b> <code>{escape(str(value))}</code>"
        return f"{emoji} <b>{label} ·</b> {escape(str(value))}"


# ==========================================
# Bot Config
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

STAR_NAME = f"{E.STAR} Star"
VLT_NAME = f"{E.VLT} VLT"
CURRENCY_NAME = STAR_NAME
VLT_SWAP_RATE = 10
DEFAULT_SPAWN_FREQUENCY = 20
SPAWN_EXPIRE_SECONDS = 120

CASINO_MIN_BET = 10
CASINO_MAX_BET = 1000
CASINO_COOLDOWN_SEC = 5

UPLOAD_TTL = 600
GIFT_TTL = 300
TRADE_TTL = 300

SPAWN_COOLDOWN_SEC = 3
SPAWN_DUPLICATE_WINDOW = 5
CLEANUP_INTERVAL = 300


# ==========================================
# Logging
# ==========================================
logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
    handlers=[logging.FileHandler("log.txt"), logging.StreamHandler()],
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
LOGGER = logging.getLogger(__name__)


def _log(level: str, msg: str, **ctx) -> None:
    ctx_str = " ".join(f"{k}={v}" for k, v in ctx.items())
    getattr(LOGGER, level)(f"{msg} [{ctx_str}]" if ctx_str else msg)


# ==========================================
# Global State & Storage (Legacy Channel Restore)
# ==========================================
storage_lock = asyncio.Lock()
channel_sync_lock = asyncio.Lock()
_bot_instance = None
_state_cache: dict | None = None
_last_channel_message_id: int | None = None
_checkpoint_done = False
_final_flush_done = False
_restore_failed_channel = False
_cleanup_task: asyncio.Task | None = None

_card_cache: dict[str, dict] = {}
_card_cache_dirty = True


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
        "private_spawn_state": {},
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
        "private_spawn_state",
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

    for spawn_key in ("spawn_state", "private_spawn_state"):
        clean_spawn: dict[str, dict] = {}
        for gid, st in base[spawn_key].items():
            if isinstance(st, dict):
                clean_spawn[str(gid)] = dict(st)
        base[spawn_key] = clean_spawn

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
    """Legacy restore: only probe backward from known _last_channel_message_id (no send_message scan)."""
    global _last_channel_message_id
    if not DATA_CHANNEL_ID or not _last_channel_message_id:
        return None

    for mid in range(
        _last_channel_message_id, max(0, _last_channel_message_id - 15), -1
    ):
        parsed = await _try_read_json_from_msg_id(bot, mid)
        if parsed is not None:
            _last_channel_message_id = mid
            return parsed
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

    for spawn_key in ("spawn_state", "private_spawn_state"):
        merged[spawn_key] = {**b[spawn_key], **a[spawn_key]}
    return _normalize_data(merged)


async def init_storage(bot) -> None:
    global _bot_instance, _state_cache, _card_cache_dirty, _restore_failed_channel
    _bot_instance = bot
    async with storage_lock:
        local_data = _read_local_file()
        channel_data = await _load_from_data_channel(bot)

        if channel_data is not None and local_data is not None:
            _state_cache = _merge_persistent_data(channel_data, local_data)
            _restore_failed_channel = False
        elif channel_data is not None:
            _state_cache = channel_data
            _restore_failed_channel = False
        elif local_data is not None:
            _state_cache = local_data
            _restore_failed_channel = True
            LOGGER.warning("Channel restore failed; using local bot_data.json only.")
        else:
            _state_cache = _default_data()
            _restore_failed_channel = True
            LOGGER.warning("Channel restore failed and no local bot_data.json found.")

        _card_cache_dirty = True
        await asyncio.to_thread(_write_local_file, _state_cache)


def get_data() -> dict:
    global _state_cache
    if _state_cache is None:
        _state_cache = _read_local_file() or _default_data()
    return _state_cache


def save_local_only(data: dict) -> None:
    global _state_cache, _card_cache_dirty
    normalized = _normalize_data(data)
    _state_cache = normalized
    _card_cache_dirty = True
    _write_local_file(normalized)


def _get_card_cached(cid: str) -> dict | None:
    global _card_cache, _card_cache_dirty
    if _card_cache_dirty:
        _card_cache = {str(k): v for k, v in get_data().get("characters", {}).items()}
        _card_cache_dirty = False
    return _card_cache.get(str(cid))


async def _auto_cleanup_worker() -> None:
    try:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            _cleanup_expired_pending()
            _log("info", "Auto cleanup done")
    except asyncio.CancelledError:
        pass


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
        sent = await _bot_instance.send_document(
            chat_id=DATA_CHANNEL_ID,
            document=bio,
            caption=(
                f"📦 <b>{label}</b>\n"
                f"{E.BULLET} Users: <code>{len(normalized.get('users', {}))}</code>\n"
                f"{E.BULLET} Groups: <code>{len(normalized.get('groups', {}))}</code>\n"
                f"{E.BULLET} Cards: <code>{len(normalized.get('characters', {}))}</code>\n"
                f"{E.BULLET} Seq: <code>{normalized.get('seq', 0)}</code>\n"
                f"{E.BULLET} Updated: <code>{int(time.time())}</code>"
            ),
            parse_mode=ParseMode.HTML,
        )
        _last_channel_message_id = sent.message_id

        if SYNC_DELETE_OLD and old_msg_id and old_msg_id != sent.message_id:
            try:
                await _bot_instance.delete_message(chat_id=DATA_CHANNEL_ID, message_id=old_msg_id)
            except Exception as e:
                LOGGER.warning(f"Could not delete old backup msg {old_msg_id}: {e}")
    return True


async def flush_channel_now(label: str = "Bot Data Backup (Manual Sync)", force: bool = False) -> bool:
    async with storage_lock:
        snapshot = await asyncio.to_thread(
            lambda: _normalize_data(json.loads(json.dumps(get_data(), ensure_ascii=False)))
        )
        if (
            not force
            and _restore_failed_channel
            and not snapshot.get("users")
            and not snapshot.get("characters")
        ):
            LOGGER.warning("Skipped channel sync because restore failed and snapshot is empty.")
            return False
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
# Rarities, Economy & Card Helpers
# ==========================================
CATEGORY_MAP = {
    "1": "Anime", "2": "Waifu", "3": "Husbando",
    "4": "Duo", "5": "Game", "6": "Custom",
}

RARITY_MAP = {
    1: "🌱 COMMON",
    2: "🍀 UNCOMMON",
    3: "💎 RARE",
    4: "🌙 GOLDENMOON",
    5: "🔥 INCREDIBLE",
    6: "⚜️ DIVINE",
    7: "🌌 CROSSVERSE",
    8: "👑 SUPREME",
    9: "🌟 ULTRA",
}

RARITY_PRICE_MAP = {
    "common": 5, "uncommon": 10, "rare": 25, "goldenmoon": 100,
    "incredible": 250, "divine": 500, "crossverse": 1000,
    "supreme": 2000, "ultra": 3000,
}

RARITY_VLT_MAP = {
    "common": 1, "uncommon": 2, "rare": 3, "goldenmoon": 10,
    "incredible": 25, "divine": 50, "crossverse": 100,
    "supreme": 200, "ultra": 300,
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
    1: {"name": "Summer", "sign": "🏖️"},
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

ERROR_TEMPLATES = {
    "expired": f"{E.TIME} <b>𝐄𝐱𝐩𝐢𝐫𝐞𝐝</b>\nဒီကဒ်က အချိန်ကုန်သွားပြီ (သို့) မရှိတော့ပါ။",
    "already_grabbed": f"{E.LOCK} <b>𝐀𝐥𝐫𝐞𝐚𝐝𝐲 𝐆𝐫𝐚𝐛𝐛𝐞𝐝</b>\nဒီ waifu ကို တခြားသူက ဖမ်းသွားပြီ။",
    "wrong_name": f"{E.ERROR} <b>𝐖𝐫𝐨𝐧𝐠 𝐍𝐚𝐦𝐞</b>\nနာမည် မှန်အောင် ရိုက်ပါ။",
    "not_enough_star": f"{E.ERROR} <b>𝐍𝐨𝐭 𝐄𝐧𝐨𝐮𝐠𝐡 𝐒𝐭𝐚𝐫</b>\nလက်ကျန်: <code>{{balance}}</code> {E.STAR}\nလိုအပ်: <code>{{required}}</code> {E.STAR}",
    "not_enough_vlt": f"{E.ERROR} <b>𝐍𝐨𝐭 𝐄𝐧𝐨𝐮𝐠𝐡 𝐕𝐋𝐓</b>\nလက်ကျန်: <code>{{balance}}</code> {E.VLT}\nလိုအပ်: <code>{{required}}</code> {E.VLT}",
    "card_not_found": f"{E.ERROR} <b>𝐂𝐚𝐫𝐝 𝐍𝐨𝐭 𝐅𝐨𝐮𝐧𝐝</b>\nဒီ ID နဲ့ card မတွေ့ပါ။",
    "self_action": f"{E.WARNING} <b>𝐒𝐞𝐥𝐟 𝐀𝐜𝐭𝐢𝐨𝐧</b>\nကိုယ့်ကိုယ်ကိုယ် လုပ်လို့မရပါ။",
    "cooldown": f"{E.TIME} <b>𝐂𝐨𝐨𝐥𝐝𝐨𝐰𝐧</b>\nခဏစောင့်ပါ။ <code>{{seconds}}s</code> ကြာမှ ပြန်စမ်းပါ။",
}


def _err(key: str, **kwargs) -> str:
    tpl = ERROR_TEMPLATES.get(key, f"{E.ERROR} Error")
    return tpl.format(**kwargs) if kwargs else tpl


def _card_media_kind(character: dict) -> str:
    kind = str(character.get("media_kind") or "photo").lower()
    return kind if kind in ("photo", "video", "animation") else "photo"


async def _send_card_media(bot, chat_id: int, character: dict, caption: str, reply_markup=None, parse_mode: str = ParseMode.HTML):
    kind = _card_media_kind(character)
    src = character.get("img_url")
    if kind == "video":
        return await bot.send_video(chat_id=chat_id, video=src, caption=caption, parse_mode=parse_mode, reply_markup=reply_markup, supports_streaming=True)
    if kind == "animation":
        return await bot.send_animation(chat_id=chat_id, animation=src, caption=caption, parse_mode=parse_mode, reply_markup=reply_markup)
    return await bot.send_photo(chat_id=chat_id, photo=src, caption=caption, parse_mode=parse_mode, reply_markup=reply_markup)


def get_card_price(character: dict) -> int:
    rarity_str = str(character.get("rarity") or "").lower()
    for key in ("ultra", "supreme", "crossverse", "divine", "incredible", "goldenmoon", "rare", "uncommon"):
        if key in rarity_str:
            return RARITY_PRICE_MAP[key]
    return RARITY_PRICE_MAP["common"]


def get_card_vlt_value(character: dict) -> int:
    rarity_str = str(character.get("rarity") or "").lower()
    for key in ("ultra", "supreme", "crossverse", "divine", "incredible", "goldenmoon", "rare", "uncommon"):
        if key in rarity_str:
            return RARITY_VLT_MAP[key]
    return RARITY_VLT_MAP["common"]


def _grant_card_or_convert_vlt(u_doc: dict, card: dict) -> tuple[bool, int, int]:
    cid = str(card.get("id", "") or "").strip()
    if not cid:
        u_doc.setdefault("characters", []).append(card)
        return False, 0, int(u_doc.get("vlt", 0) or 0)
    owned_ids = {str(c.get("id", "") or "").strip() for c in u_doc.get("characters", [])}
    if cid in owned_ids:
        vlt_gain = get_card_vlt_value(card)
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + vlt_gain
        return True, vlt_gain, u_doc["vlt"]
    u_doc.setdefault("characters", []).append(card)
    return False, 0, int(u_doc.get("vlt", 0) or 0)


def _ensure_user(data: dict, user) -> dict:
    uid = str(user.id)
    u_doc = data["users"].get(uid)
    if u_doc is None:
        u_doc = {
            "id": user.id,
            "first_name": getattr(user, "first_name", "") or "",
            "username": getattr(user, "username", "") or "",
            "stars": 0, "tokens": 0, "vlt": 0,
            "daily_streak": 0, "last_daily_at": None,
            "characters": [], "favorites": [], "lang": "my",
        }
        data["users"][uid] = u_doc
    else:
        u_doc.setdefault("first_name", getattr(user, "first_name", "") or "")
        u_doc.setdefault("username", getattr(user, "username", "") or "")
    return u_doc


def _resolve_type_value(event_or_type) -> str:
    if isinstance(event_or_type, dict):
        name = str(event_or_type.get("name") or "").strip()
        sign = str(event_or_type.get("sign") or "").strip()
        return f"{name} {sign}".strip() if (name and sign) else (name or sign or "Normal ✨")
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
    c["owner_username"] = _normalize_owner_username(c.get("owner_username") or c.get("owner"))
    c["owner_id"] = c.get("owner_id")
    return c


def _format_edition_label(character: dict) -> str:
    c = _normalize_card_meta(character)
    if c["edition_mode"] == "limited":
        limit, claimed = c["edition_limit"], c["edition_claimed"]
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
    return sum(1 for c in user_doc.get("characters", []) if isinstance(c, dict) and str(c.get("id")) == str(cid))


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


def _build_card_lines(character: dict, owner_display: str = "") -> list[str]:
    c = _normalize_card_meta(character)
    lines = [
        Msg.divider(),
        Msg.card_line(E.NAME, F.NAME, c.get("name", "Unknown")),
        Msg.card_line(E.CATEGORY, F.CATEGORY, c.get("category") or c.get("anime") or "Anime"),
        Msg.card_line(E.ID, F.ID, c.get("id", "")),
        Msg.card_line(E.RARITY, F.RARITY, c.get("rarity") or "🌱 COMMON", mono=False),
        Msg.card_line(E.TYPE, F.TYPE, _format_type_label(c), mono=False),
        Msg.card_line(E.MEDIA, F.MEDIA, c["media_kind"]),
        Msg.card_line(E.EDITION, F.EDITION, _format_edition_label(c), mono=False),
        Msg.card_line(E.PRICE, F.PRICE, f"{get_card_price(c)} {E.STAR} Star", mono=False),
    ]
    if owner_display:
        lines.append(f"{E.OWNER} <b>{F.OWNER} ·</b> {owner_display}")
    lines.append(Msg.card_line(E.DATE, F.DATE, c.get("date") or datetime.now().strftime("%Y-%m-%d")))
    lines.append(Msg.divider())
    return lines


def _build_channel_caption(character: dict) -> str:
    return "\n".join(_build_card_lines(character, _format_owner_link(character)))


def _build_viewer_card_caption(character, viewer_doc, viewer_name, viewer_id=None, header=""):
    c = _normalize_card_meta(character)
    owned_cnt = _count_user_card(viewer_doc, str(c.get("id", "")))
    owner_display = f"{_format_user_mention(viewer_id, viewer_name)} (x{owned_cnt})" if owned_cnt > 0 else "None"
    prefix = f"{header}\n\n" if header else ""
    return prefix + "\n".join(_build_card_lines(character, owner_display))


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
            await bot.edit_message_caption(
                chat_id=CARD_CHANNEL_ID, message_id=msg_id,
                caption=_build_channel_caption(character), parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass


# ==========================================
# Per-Chat Spawn, Grab, Expire
# ==========================================
locks: dict[str, asyncio.Lock] = {}
grab_locks: dict[int, asyncio.Lock] = {}
last_characters: dict[int, dict] = {}
first_correct_guesses: dict[int, int] = {}
spawn_timers: dict[int, dict] = {}
spawn_seq = int(time.time() * 1000) % 1_000_000
last_user: dict[str, dict] = {}
warned_users: dict[int, float] = {}
pending_gifts: dict[int, dict] = {}
_pending_gift_ts: dict[int, float] = {}
pending_trades_map: dict[tuple, dict] = {}
_pending_trade_ts: dict[tuple, float] = {}
pending_uploads: dict[int, dict] = {}
_pending_upload_ts: dict[int, float] = {}
casino_cooldowns: dict[int, float] = {}
user_spawn_cooldowns: dict[int, float] = {}
recent_spawns: dict[int, list[str]] = defaultdict(list)


def _cleanup_expired_pending() -> None:
    now = time.time()
    for uid in [k for k, ts in _pending_upload_ts.items() if now - ts > UPLOAD_TTL]:
        pending_uploads.pop(uid, None)
        _pending_upload_ts.pop(uid, None)
    for uid in [k for k, ts in _pending_gift_ts.items() if now - ts > GIFT_TTL]:
        pending_gifts.pop(uid, None)
        _pending_gift_ts.pop(uid, None)
    for key in [k for k, ts in _pending_trade_ts.items() if now - ts > TRADE_TTL]:
        pending_trades_map.pop(key, None)
        _pending_trade_ts.pop(key, None)


def _get_grab_lock(chat_id: int) -> asyncio.Lock:
    return grab_locks.setdefault(chat_id, asyncio.Lock())


def _cancel_spawn_timer(chat_id: int) -> None:
    entry = spawn_timers.pop(chat_id, None)
    if entry and entry.get("task") and not entry["task"].done():
        entry["task"].cancel()


def _get_spawn_state_key(chat_type: str) -> str:
    return "private_spawn_state" if chat_type == ChatType.PRIVATE else "spawn_state"


def _get_active_spawn_for_chat(chat_id: int, data: dict, chat_type: str = ChatType.GROUP) -> tuple[dict | None, bool]:
    now_ts = time.time()
    mem_char = last_characters.get(chat_id)
    if isinstance(mem_char, dict):
        exp = float(mem_char.get("_expires_at", 0) or 0)
        if exp > 0 and now_ts >= exp:
            return None, True
        return mem_char, chat_id in first_correct_guesses

    st = data.get(_get_spawn_state_key(chat_type), {}).get(str(chat_id))
    if isinstance(st, dict) and st.get("char_id"):
        exp = float(st.get("expires_at", 0) or 0)
        if exp > 0 and now_ts >= exp:
            return None, True
        char = _get_card_cached(str(st.get("char_id")))
        if isinstance(char, dict):
            merged = dict(char)
            merged["_spawn_id"] = st.get("spawn_id")
            merged["_message_id"] = st.get("message_id")
            merged["_expires_at"] = exp
            return merged, bool(st.get("grabbed", False))
    return None, False


async def _expire_spawn_worker(bot, chat_id: int, message_id: int, spawn_id: int, chat_type: str = ChatType.GROUP) -> None:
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
                state_key = _get_spawn_state_key(chat_type)
                if (data.get(state_key, {}).get(str(chat_id)) or {}).get("spawn_id") == spawn_id:
                    data[state_key].pop(str(chat_id), None)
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
    if pending_up and update.message.text and not update.message.text.startswith("/"):
        if pending_up.get("awaiting") in ("custom_category", "custom_type", "edition_limit", "preset_owner"):
            if await is_admin_or_sudo(user_id):
                await _handle_custom_upload_text(update, context, pending_up)
                return

    chat_id_int = update.effective_chat.id
    chat_id = str(chat_id_int)
    should_spawn = should_warn = False
    async with locks.setdefault(chat_id, asyncio.Lock()):
        async with storage_lock:
            data = get_data()
            raw_freq = data["groups"].get(chat_id, {}).get("message_frequency", DEFAULT_SPAWN_FREQUENCY)
            freq = raw_freq if isinstance(raw_freq, int) and raw_freq > 0 else DEFAULT_SPAWN_FREQUENCY
            if chat_id in last_user and last_user[chat_id]["user_id"] == user_id:
                last_user[chat_id]["count"] += 1
                if last_user[chat_id]["count"] >= 10:
                    if user_id in warned_users and time.time() - warned_users[user_id] < 600:
                        return
                    should_warn = True
                    warned_users[user_id] = time.time()
                    return
            else:
                last_user[chat_id] = {"user_id": user_id, "count": 1}
            counts = data.setdefault("message_counts", {})
            cnt = int(counts.get(chat_id, 0) or 0) + 1
            if cnt >= freq:
                counts[chat_id] = 0
                should_spawn = True
            else:
                counts[chat_id] = cnt
            save_local_only(data)
    if should_warn:
        await update.message.reply_text(f"{E.WARNING} <b>𝐃𝐨𝐧'𝐭 𝐒𝐩𝐚𝐦</b> {update.effective_user.first_name}...", parse_mode=ParseMode.HTML)
        return
    if should_spawn:
        await send_image(update, context)


async def send_image(update: Update, context: CallbackContext) -> None:
    global spawn_seq
    chat_id = update.effective_chat.id
    chat_id_str = str(chat_id)
    chat_type = update.effective_chat.type
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            all_chars = [c for c in data.get("characters", {}).values() if isinstance(c, dict) and c.get("img_url") and _is_card_available_for_spawn_or_buy(c)]
            if not all_chars:
                return
            recent_set = set(recent_spawns.get(chat_id, [])[-SPAWN_DUPLICATE_WINDOW:])
            valid_ids = {str(c.get("id")) for c in all_chars if c.get("id") is not None}
            sent_list = [str(cid) for cid in data.setdefault("sent_characters", {}).get(chat_id_str, []) if str(cid) in valid_ids]
            available = [c for c in all_chars if str(c.get("id")) not in set(sent_list) and str(c.get("id")) not in recent_set]
            if not available:
                prev_last = sent_list[-1] if sent_list else None
                sent_list = [prev_last] if prev_last else []
                available = [c for c in all_chars if str(c.get("id")) not in set(sent_list) and str(c.get("id")) not in recent_set] or all_chars
            character = dict(random.choice(available))
            char_id_str = str(character["id"])
            sent_list.append(char_id_str)
            data["sent_characters"][chat_id_str] = sent_list
            save_local_only(data)

        _cancel_spawn_timer(chat_id)
        spawn_seq += 1
        current_spawn_id = spawn_seq
        expires_at = time.time() + SPAWN_EXPIRE_SECONDS
        character["_spawn_id"] = current_spawn_id
        character["_expires_at"] = expires_at
        caption = (
            f"{Msg.header(FT.TOM, chat_type)}\n\n{E.SPARKLE} <b>{F.SPAWNED}!</b>\n{E.GRAB} <code>/grab &lt;name&gt;</code>\n{E.TIME} <i>{SPAWN_EXPIRE_SECONDS}s</i>"
            if chat_type == ChatType.PRIVATE
            else f"{Msg.compact_header(F.SPAWNED)}\n{E.GRAB} <code>/grab &lt;name&gt;</code>\n{E.TIME} <i>{SPAWN_EXPIRE_SECONDS}s</i>"
        )
        sent_msg = await _send_card_media(context.bot, chat_id, character, caption=caption, parse_mode=ParseMode.HTML)
        character["_message_id"] = sent_msg.message_id
        last_characters[chat_id] = character
        first_correct_guesses.pop(chat_id, None)
        recent_spawns[chat_id].append(char_id_str)
        recent_spawns[chat_id] = recent_spawns[chat_id][-SPAWN_DUPLICATE_WINDOW * 2:]
        async with storage_lock:
            data = get_data()
            data.setdefault(_get_spawn_state_key(chat_type), {})[chat_id_str] = {
                "spawn_id": current_spawn_id, "char_id": char_id_str,
                "message_id": sent_msg.message_id, "expires_at": expires_at, "grabbed": False,
            }
            save_local_only(data)
        task = asyncio.create_task(_expire_spawn_worker(context.bot, chat_id, sent_msg.message_id, current_spawn_id, chat_type))
        spawn_timers[chat_id] = {"spawn_id": current_spawn_id, "message_id": sent_msg.message_id, "task": task}


async def guess(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    chat_id_str = str(chat_id)
    chat_type = update.effective_chat.type
    user = update.effective_user
    user_id = user.id
    guess_text = " ".join(context.args).strip().lower() if context.args else ""
    if not guess_text:
        await update.message.reply_text(f"{E.INFO} <code>/grab &lt;character name&gt;</code>", parse_mode=ParseMode.HTML)
        return
    if "()" in guess_text or "&" in guess_text:
        await update.message.reply_text(f"{E.ERROR} Invalid input.", parse_mode=ParseMode.HTML)
        return
    now_ts = time.time()
    if now_ts - user_spawn_cooldowns.get(user_id, 0) < SPAWN_COOLDOWN_SEC:
        await update.message.reply_text(_err("cooldown", seconds=int(SPAWN_COOLDOWN_SEC - (now_ts - user_spawn_cooldowns[user_id]))), parse_mode=ParseMode.HTML)
        return

    expired_flag = None
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            char, grabbed = _get_active_spawn_for_chat(chat_id, data, chat_type)
            if not char:
                last_characters.pop(chat_id, None)
                data.get(_get_spawn_state_key(chat_type), {}).pop(chat_id_str, None)
                save_local_only(data)
                expired_flag = "expired"
            elif grabbed:
                expired_flag = "already_grabbed"
        if expired_flag:
            await update.message.reply_text(_err(expired_flag), parse_mode=ParseMode.HTML)
            return
        char_tokens = [t for t in re.split(r"\s+", str(char.get("name", "")).lower()) if t]
        guess_tokens = [t for t in re.split(r"\s+", guess_text) if t]
        if not ((sorted(char_tokens) == sorted(guess_tokens)) or (len(guess_tokens) == 1 and guess_text in char_tokens)):
            await update.message.reply_text(_err("wrong_name"), parse_mode=ParseMode.HTML)
            return
        first_correct_guesses[chat_id] = user_id
        _cancel_spawn_timer(chat_id)
        user_spawn_cooldowns[user_id] = now_ts

    reward_stars = get_card_price(char)
    clean_char = {k: v for k, v in char.items() if k not in ("_spawn_id", "_message_id", "_expires_at")}
    should_refresh = False
    stored_snapshot = None
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward_stars
        u_doc["tokens"] = u_doc["stars"]
        new_stars = u_doc["stars"]
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, clean_char)
        stored = data["characters"].get(str(clean_char.get("id")))
        if isinstance(stored, dict):
            meta = _normalize_card_meta(stored)
            if meta["edition_mode"] == "limited":
                stored["edition_claimed"] = meta["edition_claimed"] + 1
                clean_char["edition_claimed"] = stored["edition_claimed"]
                should_refresh = True
            if meta["owner_mode"] == "first_grab" and not meta["owner"] and not meta["owner_username"]:
                stored["owner"] = user.first_name
                stored["owner_id"] = user_id
                if user.username:
                    stored["owner_username"] = _normalize_owner_username(user.username)
                clean_char.update({k: stored.get(k, "") for k in ("owner", "owner_id", "owner_username")})
                should_refresh = True
            stored_snapshot = dict(stored)
        if chat_type != ChatType.PRIVATE:
            g_doc = data["groups"].setdefault(chat_id_str, {"group_id": chat_id, "group_name": update.effective_chat.title, "count": 0, "message_frequency": DEFAULT_SPAWN_FREQUENCY})
            g_doc["group_name"] = update.effective_chat.title
            g_doc["count"] = g_doc.get("count", 0) + 1
        st = data.setdefault(_get_spawn_state_key(chat_type), {}).get(chat_id_str)
        if isinstance(st, dict):
            st["grabbed"] = True
            st["grabbed_by"] = user_id
        save_local_only(data)

    if should_refresh and stored_snapshot:
        await _refresh_channel_card_meta(context.bot, stored_snapshot, stored_snapshot.get("owner"), stored_snapshot.get("owner_username"), stored_snapshot.get("owner_id"))

    cid_str = str(clean_char["id"])
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{E.COLLECTION} {F.HAREM}", switch_inline_query_current_chat=f"harem.{user_id}"), InlineKeyboardButton(f"{E.TOP} {F.TOP10}", callback_data="menu:top")],
        [InlineKeyboardButton(f"{E.SELL} {F.SCRAP} (+{reward_stars} {E.STAR})", callback_data=f"sell_ask:{cid_str}:{user_id}")],
    ])
    status_line = f"{E.REWARD} <b>{F.DUPLICATE} ·</b> <code>+{vlt_gained}</code> {VLT_NAME} (Bal: <code>{new_vlt}</code>)" if is_dup else f"{E.SUCCESS} <b>{F.ADDED}</b>"
    await update.message.reply_text(
        f"{Msg.compact_header(F.CONGRATS)}\n{E.DONE} {mention_html(user_id, user.first_name)}\n\n"
        f"{Msg.card_line(E.NAME, F.NAME, clean_char['name'])}\n"
        f"{Msg.card_line(E.RARITY, F.RARITY, clean_char.get('rarity') or '🌱 COMMON', mono=False)}\n"
        f"{Msg.card_line(E.REWARD, F.REWARD, f'+{reward_stars} {E.STAR}', mono=False)}\n"
        f"{Msg.card_line(E.BALANCE, F.BALANCE, f'{new_stars} {E.STAR}', mono=False)}\n\n{status_line}",
        parse_mode=ParseMode.HTML, reply_markup=kb,
    )


# ==========================================
# Economy, Start, Help, Harem, Upload & Build
# ==========================================
async def balance_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        u_doc = get_data()["users"].get(str(user.id), {})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        vlt = int(u_doc.get("vlt", 0) or 0)
    await update.message.reply_text(f"{Msg.header(FT.BALANCE, update.effective_chat.type)}\n\n{E.STAR} <code>{stars}</code>\n{E.VLT} <code>{vlt}</code>", parse_mode=ParseMode.HTML)


async def daily_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    now_ts = time.time()
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
        last_ts = u_doc.get("last_daily_at")
        if last_ts is not None and (now_ts - float(last_ts)) < 86400:
            rem = int(86400 - (now_ts - float(last_ts)))
            await update.message.reply_text(f"{E.TIME} <b>{rem // 3600}h {(rem % 3600) // 60}m</b>", parse_mode=ParseMode.HTML)
            return
        streak = (int(u_doc.get("daily_streak", 0) or 0) + 1) if (last_ts is not None and (now_ts - float(last_ts)) <= 172800) else 1
        reward = 50 + min(streak - 1, 7) * 15
        u_doc.update({"daily_streak": streak, "last_daily_at": now_ts})
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward
        u_doc["tokens"] = u_doc["stars"]
        new_stars = u_doc["stars"]
        save_local_only(data)
    await update.message.reply_text(f"{Msg.header(FT.DAILY)}\n\n{E.REWARD} <code>+{reward}</code> {STAR_NAME}\n{E.BALANCE} <code>{new_stars}</code>", parse_mode=ParseMode.HTML)


async def market_command(update: Update, context: CallbackContext) -> None:
    await update.message.reply_text(f"{Msg.header(FT.MARKET)}\n\n<code>{VLT_SWAP_RATE}</code> {E.STAR} = <code>1</code> {E.VLT}", parse_mode=ParseMode.HTML)


async def buy_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        return
    amt = int(context.args[0])
    cost = amt * VLT_SWAP_RATE
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, update.effective_user)
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < cost:
            await update.message.reply_text(_err("not_enough_star", balance=stars, required=cost), parse_mode=ParseMode.HTML)
            return
        u_doc["stars"] = stars - cost
        u_doc["tokens"] = u_doc["stars"]
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + amt
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} <code>-{cost}</code> {E.STAR} → <code>+{amt}</code> {E.VLT}", parse_mode=ParseMode.HTML)


async def sell_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        return
    amt = int(context.args[0])
    gain = amt * VLT_SWAP_RATE
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, update.effective_user)
        vlt = int(u_doc.get("vlt", 0) or 0)
        if vlt < amt:
            await update.message.reply_text(_err("not_enough_vlt", balance=vlt, required=amt), parse_mode=ParseMode.HTML)
            return
        u_doc["vlt"] = vlt - amt
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + gain
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} <code>-{amt}</code> {E.VLT} → <code>+{gain}</code> {E.STAR}", parse_mode=ParseMode.HTML)


async def _gift_currency(update: Update, context: CallbackContext, currency: str) -> None:
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1 or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        return
    sender, receiver = msg.from_user, msg.reply_to_message.from_user
    if sender.id == receiver.id:
        await msg.reply_text(_err("self_action"), parse_mode=ParseMode.HTML)
        return
    amount = int(context.args[0])
    async with storage_lock:
        data = get_data()
        s_doc = _ensure_user(data, sender)
        r_doc = _ensure_user(data, receiver)
        if currency == "stars":
            bal = int(s_doc.get("stars", s_doc.get("tokens", 0)) or 0)
            if bal < amount:
                return
            s_doc["stars"] = bal - amount
            s_doc["tokens"] = s_doc["stars"]
            r_doc["stars"] = int(r_doc.get("stars", r_doc.get("tokens", 0)) or 0) + amount
            r_doc["tokens"] = r_doc["stars"]
        else:
            bal = int(s_doc.get("vlt", 0) or 0)
            if bal < amount:
                return
            s_doc["vlt"] = bal - amount
            r_doc["vlt"] = int(r_doc.get("vlt", 0) or 0) + amount
        save_local_only(data)
    await msg.reply_text(f"{E.GIFT} <code>{amount}</code> {STAR_NAME if currency == 'stars' else VLT_NAME}", parse_mode=ParseMode.HTML)


async def gift_star_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "stars")


async def gift_vlt_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "vlt")


async def casino_command(update: Update, context: CallbackContext) -> None:
    msg, user = update.message, update.effective_user
    if not context.args or not context.args[0].isdigit():
        return
    bet = int(context.args[0])
    if not (CASINO_MIN_BET <= bet <= CASINO_MAX_BET):
        return
    if time.time() - casino_cooldowns.get(user.id, 0.0) < CASINO_COOLDOWN_SEC:
        return
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < bet:
            return
        u_doc["stars"] = stars - bet
        u_doc["tokens"] = u_doc["stars"]
        casino_cooldowns[user.id] = time.time()
        save_local_only(data)
    dice_msg = await msg.reply_dice(emoji="🎰")
    val = dice_msg.dice.value if dice_msg.dice else 0
    mult = 5.0 if val == 64 else (3.0 if val in (1, 22, 43) else (1.5 if val % 7 == 0 else 0.0))
    payout = int(bet * mult)
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
        if payout > 0:
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + payout
            u_doc["tokens"] = u_doc["stars"]
            save_local_only(data)
        new_stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
    await asyncio.sleep(2.0)
    await msg.reply_text(f"{Msg.header(FT.CASINO)}\n{E.BET} <code>{bet}</code> → <code>{payout}</code> | {E.BALANCE} <code>{new_stars}</code>", parse_mode=ParseMode.HTML)


async def buy_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    cid = context.args[0].strip()
    user = update.effective_user
    should_refresh, snapshot = False, None
    async with storage_lock:
        data = get_data()
        card = data.get("characters", {}).get(cid)
        if not isinstance(card, dict) or not _is_card_available_for_spawn_or_buy(card):
            return
        rarity_low = str(card.get("rarity") or "").lower()
        if "ultra" in rarity_low or "supreme" in rarity_low:
            return
        price = get_card_price(card)
        u_doc = _ensure_user(data, user)
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < price:
            return
        won = dict(card)
        if _normalize_card_meta(card)["edition_mode"] == "limited":
            card["edition_claimed"] = int(card.get("edition_claimed", 0) or 0) + 1
            won["edition_claimed"] = card["edition_claimed"]
            should_refresh, snapshot = True, dict(card)
        u_doc["stars"] = stars - price
        u_doc["tokens"] = u_doc["stars"]
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, won)
        save_local_only(data)
    if should_refresh and snapshot:
        await _refresh_channel_card_meta(context.bot, snapshot)
    status = f"{E.REWARD} +{vlt_gained} {VLT_NAME} (Bal: {new_vlt})" if is_dup else f"{E.SUCCESS} Added"
    await _send_card_media(context.bot, update.effective_chat.id, card, caption=f"{E.BUY} <code>{escape(str(card['name']))}</code> (-{price} {E.STAR})\n{status}", parse_mode=ParseMode.HTML)


async def sell_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    cid = context.args[0].strip()
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(update.effective_user.id))
        chars = (u_doc or {}).get("characters", [])
        idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and str(c.get("id")) == cid), None)
        if idx is None:
            return
        target = chars.pop(idx)
        price = get_card_price(target)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + price
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await update.message.reply_text(f"{E.SELL} <code>{escape(str(target.get('name')))}</code> (+{price} {E.STAR})", parse_mode=ParseMode.HTML)


async def sell_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    if len(parts) < 3:
        return
    action, cid, owner_id = parts[0].replace("sell_", ""), parts[1], int(parts[2])
    if query.from_user.id != owner_id:
        await query.answer("Owner only!", show_alert=True)
        return
    if action == "cancel":
        await query.answer("Cancelled")
        return
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(owner_id))
        chars = (u_doc or {}).get("characters", [])
        idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and str(c.get("id")) == cid), None)
        if idx is None:
            return
        target = chars[idx]
        price = get_card_price(target)
        if action == "ask":
            await query.answer()
            await query.edit_message_reply_markup(InlineKeyboardMarkup([
                [InlineKeyboardButton(f"{E.CONFIRM} (+{price} {E.STAR})", callback_data=f"sell_ok:{cid}:{owner_id}")],
                [InlineKeyboardButton(f"{E.CANCEL}", callback_data=f"sell_cancel:{cid}:{owner_id}")],
            ]))
            return
        chars.pop(idx)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + price
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)
    await query.answer(f"+{price} {E.STAR}", show_alert=True)


async def reveal_character_name(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            char, grabbed = _get_active_spawn_for_chat(chat_id, get_data(), update.effective_chat.type)
    if not char:
        await update.message.reply_text(_err("expired"), parse_mode=ParseMode.HTML)
        return
    if grabbed:
        await update.message.reply_text(_err("already_grabbed"), parse_mode=ParseMode.HTML)
        return
    await update.message.reply_text(f"{E.SPARKLE} <code>{escape(str(char['name']))}</code>", parse_mode=ParseMode.HTML)


def _start_text_and_keyboard(lang: str, is_priv: bool, bot_username: str | None):
    url = f"https://t.me/{(bot_username or '').lstrip('@')}?startgroup=true" if bot_username else "https://t.me/"
    text = f"{Msg.header(FT.TOM)}\n\n{'Cards every 20 msgs' if lang == 'en' else '20 messages တိုင်း ကဒ်ကျမယ်'}"
    lang_btn = InlineKeyboardButton("🇲🇲 MY", callback_data="lang:my") if lang == "en" else InlineKeyboardButton("🇬🇧 EN", callback_data="lang:en")
    rows = [
        [InlineKeyboardButton(f"{E.GROUP} Group", url=url), InlineKeyboardButton(f"{E.HELP} Help", callback_data="menu:help")],
        [lang_btn, InlineKeyboardButton(f"{E.COLLECTION} Vault", callback_data="menu:harem")],
    ]
    if is_priv:
        rows.append([InlineKeyboardButton(f"{E.ADMIN}", callback_data="menu:admin"), InlineKeyboardButton(f"{E.SYNC}", callback_data="menu:sync")])
    return text, InlineKeyboardMarkup(rows)


async def start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        data = get_data()
        _ensure_user(data, user)
        save_local_only(data)
    text, kb = _start_text_and_keyboard(await get_user_lang(user.id), await is_admin_or_sudo(user.id), context.bot.username)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def help_command(update: Update, context: CallbackContext) -> None:
    await update.message.reply_text(f"{Msg.header(FT.COMMANDS)}\n/grab, /w, /balance, /daily, /market, /buyvlt, /sellvlt, /buy, /sell, /casino, /harem, /upload, /syncdata", parse_mode=ParseMode.HTML)


async def lang_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    await set_user_lang(q.from_user.id, q.data.split(":", 1)[1])
    await q.answer()
    text, kb = _start_text_and_keyboard(await get_user_lang(q.from_user.id), await is_admin_or_sudo(q.from_user.id), context.bot.username)
    await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def menu_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    action = q.data.split(":", 1)[1]
    if action == "sync":
        if int(q.from_user.id) != int(ADMIN_ID):
            await q.answer("Admin only!", show_alert=True)
            return
        ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
        await q.answer(f"{E.SUCCESS} Synced!" if ok else f"{E.WARNING} Skipped (empty/restore failed).", show_alert=True)
    elif action == "harem":
        await q.answer()
        await harem(update, context, page=0, edit=False)
    elif action == "top":
        await q.answer()
        await leaderboard(update, context)
    elif action == "help":
        await q.answer()
        await help_command(update, context)
    elif action == "admin":
        async with storage_lock:
            d = get_data()
        await q.answer(f"Users:{len(d['users'])} Groups:{len(d['groups'])} Cards:{len(d['characters'])}", show_alert=True)


async def sync_channel_command(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    force = bool(context.args and context.args[0].lower() == "force")
    ok = await flush_channel_now("Bot Data Backup (Manual Sync)", force=force)
    await update.message.reply_text(f"{E.SUCCESS} Synced." if ok else f"{E.WARNING} Skipped (use /syncdata force if intentional).", parse_mode=ParseMode.HTML)


async def harem(update: Update, context: CallbackContext, page=0, edit=False) -> None:
    target_user = update.effective_user
    user_id = target_user.id
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(user_id))
        all_chars = data.get("characters", {})
    if not u_doc or not u_doc.get("characters"):
        return
    raw_chars = [c for c in u_doc["characters"] if isinstance(c, dict)]
    chars = [{**c, **(all_chars.get(str(c.get("id", ""))) or {})} for c in raw_chars]
    unique = sorted(
        {str(c.get("id")): c for c in chars}.values(),
        key=lambda x: (str(x.get("category") or "Anime"), str(x.get("id") or "")),
    )
    counts = {}
    for c in chars:
        cid = str(c.get("id"))
        counts[cid] = counts.get(cid, 0) + 1
    per_page = 10
    total_pages = max(1, math.ceil(len(unique) / per_page))
    page = 0 if page < 0 or page >= total_pages else page
    items = unique[page * per_page : (page + 1) * per_page]
    text = (
        f"{Msg.header(F.HAREM)}\n"
        f"{_format_user_mention(user_id, target_user.first_name)} "
        f"<code>({page + 1}/{total_pages} • {len(chars)})</code>\n"
    )
    for cat, grp in groupby(items, key=lambda x: str(x.get("category") or "Anime")):
        text += f"\n<b>{escape(cat)}</b>\n" + "\n".join(
            f"{E.BULLET} <code>{escape(str(c.get('id')))}</code> • {escape(str(c.get('name')))} (x{counts.get(str(c.get('id')), 1)})"
            for c in grp
        )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(f"{E.BACK} Prev", callback_data=f"harem:{page - 1}:{user_id}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(f"Next {E.NEXT}", callback_data=f"harem:{page + 1}:{user_id}"))
    kb = InlineKeyboardMarkup(
        ([nav] if nav else [])
        + [[InlineKeyboardButton(f"{E.COLLECTION} Inline Vault", switch_inline_query_current_chat=f"harem.{user_id}")]]
    )
    msg = update.message or (update.callback_query.message if update.callback_query else None)
    if msg:
        if edit:
            await msg.edit_caption(caption=text, reply_markup=kb, parse_mode=ParseMode.HTML)
        else:
            await _send_card_media(context.bot, msg.chat_id, chars[0], caption=text, reply_markup=kb, parse_mode=ParseMode.HTML)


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
    lines = [f"{i}. {_format_user_mention(u.get('id'), u.get('first_name') or 'Unknown')} — <b>{len(u.get('characters', []))}</b>" for i, u in enumerate(ranked, 1)]
    msg = update.message or (update.callback_query.message if update.callback_query else None)
    if msg:
        await msg.reply_text(f"{Msg.header(FT.LEADERBOARD)}\n" + "\n".join(lines), parse_mode=ParseMode.HTML)


async def inlinequery(update: Update, context: CallbackContext) -> None:
    query = (update.inline_query.query or "").strip()
    offset = int(update.inline_query.offset) if update.inline_query.offset else 0
    viewer = update.inline_query.from_user
    async with storage_lock:
        data = get_data()
    if query.startswith(("harem.", "collection.")):
        uid_str = query.split(" ", 1)[0].split(".", 1)[1]
        target_doc = data["users"].get(uid_str) if uid_str.isdigit() else None
        chars = list({str(v["id"]): v for v in (target_doc or {}).get("characters", [])}.values())
    else:
        target_doc = data["users"].get(str(viewer.id))
        chars = [c for c in data["characters"].values() if not query or query.lower() in str(c.get("name", "")).lower()]
    page_chars = chars[offset : offset + 50]
    results = []
    for idx, c in enumerate(page_chars):
        if not c.get("img_url"):
            continue
        cap = _build_viewer_card_caption(c, target_doc, viewer.first_name or str(viewer.id), viewer.id)
        rid = f"{c['id']}_{offset}_{idx}"
        kind = _card_media_kind(c)
        if kind == "video":
            results.append(InlineQueryResultCachedVideo(id=rid, video_file_id=c["img_url"], title=str(c.get("name", "Card")), caption=cap, parse_mode=ParseMode.HTML))
        elif kind == "animation":
            results.append(InlineQueryResultCachedMpeg4Gif(id=rid, mpeg4_file_id=c["img_url"], caption=cap, parse_mode=ParseMode.HTML))
        else:
            results.append(InlineQueryResultCachedPhoto(id=rid, photo_file_id=c["img_url"], caption=cap, parse_mode=ParseMode.HTML))
    await update.inline_query.answer(results, next_offset=str(offset + len(page_chars)), cache_time=5)


async def _handle_custom_upload_text(update: Update, context: CallbackContext, pending: dict) -> None:
    step = pending.get("awaiting")
    val = update.message.text.strip()
    if step == "custom_category":
        pending["category"], pending["awaiting"] = val.title(), None
        await update.message.reply_text("Rarity 1-9 callback use or /upload.")
    elif step == "edition_limit" and val.isdigit() and int(val) > 0:
        pending["edition_limit"], pending["awaiting"] = int(val), None


async def upload(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    replied = update.message.reply_to_message
    if not replied or not context.args:
        return
    media_kind = file_id = None
    if replied.photo:
        media_kind, file_id = "photo", replied.photo[-1].file_id
    elif replied.video:
        media_kind, file_id = "video", replied.video.file_id
    elif replied.animation:
        media_kind, file_id = "animation", replied.animation.file_id
    if not file_id:
        return
    name = " ".join(context.args).replace("-", " ").strip().title()
    async with storage_lock:
        data = get_data()
        data["seq"] = data.get("seq", 0) + 1
        cid = str(data["seq"]).zfill(2)
    draft = {
        "id": cid, "name": name, "category": "Anime", "anime": "Anime",
        "rarity": RARITY_MAP[1], "type": "Normal ✨", "media_kind": media_kind,
        "edition_mode": "unlimited", "owner_mode": "none", "date": datetime.now().strftime("%Y-%m-%d"),
    }
    sent = await _send_card_media(context.bot, CARD_CHANNEL_ID, {**draft, "img_url": file_id}, caption=_build_channel_caption(draft))
    stored_id = sent.photo[-1].file_id if sent.photo else (sent.video.file_id if sent.video else (sent.animation.file_id if sent.animation else file_id))
    async with storage_lock:
        data = get_data()
        data["characters"][cid] = {**draft, "img_url": stored_id, "message_id": sent.message_id}
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} ID <code>{cid}</code>", parse_mode=ParseMode.HTML)


def build_application() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()
    for cmd, fn in [
        ("start", start), ("help", help_command), ("grab", guess), ("w", reveal_character_name),
        ("balance", balance_command), ("daily", daily_command), ("market", market_command),
        ("buyvlt", buy_vlt_command), ("sellvlt", sell_vlt_command), ("buy", buy_command),
        ("sell", sell_command), ("giftstar", gift_star_command), ("giftvlt", gift_vlt_command),
        ("casino", casino_command), ("syncdata", sync_channel_command), ("harem", harem),
        ("gstop", leaderboard), ("upload", upload),
    ]:
        app.add_handler(CommandHandler(cmd, fn, block=False))
    app.add_handler(CallbackQueryHandler(lang_callback, pattern=r"^lang:", block=False))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern=r"^menu:", block=False))
    app.add_handler(CallbackQueryHandler(sell_callback, pattern=r"^sell_", block=False))
    app.add_handler(CallbackQueryHandler(harem_callback, pattern=r"^harem:", block=False))
    app.add_handler(InlineQueryHandler(inlinequery, block=False))
    app.add_handler(MessageHandler(tg_filters.ALL, message_counter, block=False))
    return app


async def run_bot() -> None:
    global _cleanup_task
    tg_app = build_application()
    await tg_app.initialize()
    await init_storage(tg_app.bot)
    await tg_app.start()
    await tg_app.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    backup_task = asyncio.create_task(_lifecycle_backup_worker())
    _cleanup_task = asyncio.create_task(_auto_cleanup_worker())
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        backup_task.cancel()
        if _cleanup_task:
            _cleanup_task.cancel()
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
