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
    Chat,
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
    CallbackData,
    CallbackQueryHandler,
    CommandHandler,
    InlineQueryHandler,
    MessageHandler,
    filters as tg_filters,
)


# ==========================================
# 🎨 Emoji & Font System (Unified)
# ==========================================
class E:
    """Emoji constants — နေရာတိုင်းမှာ ဒီကနေပဲသုံးပါ"""

    # Card fields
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

    # Economy
    STAR = "⭐"
    VLT = "💠"
    BALANCE = "💳"
    REWARD = "🎁"
    DAILY = "📆"
    MARKET = "🏪"
    CASINO = "🎰"
    GIFT = "🎁"
    TRADE = "🔄"

    # Actions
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

    # Status
    SUCCESS = "✅"
    ERROR = "❌"
    WARNING = "⚠️"
    INFO = "ℹ️"
    LOCK = "🔒"
    UNLOCK = "🔓"
    TIME = "⏳"
    DONE = "🎉"
    HEALTH = "💚"

    # Navigation
    HOME = "🏠"
    HELP = "📖"
    ADMIN = "🛠️"
    COLLECTION = "🪼"
    TOP = "🏆"
    INLINE = "✨"
    GROUP = "➕"
    PRIVATE = "💬"
    CHANNEL = "📢"

    # Decorative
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
    """Small Caps font — English labels အတွက်"""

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
    PRIVATE_MODE = "ᴘʀɪᴠᴀᴛᴇ ᴍᴏᴅᴇ"
    GROUP_MODE = "ɢʀᴏᴜᴘ ᴍᴏᴅᴇ"
    COPY = "ᴄᴏᴘʏ"
    COPIES = "ᴄᴏᴘɪᴇꜱ"
    NO_COPY = "ɴᴏ ᴄᴏᴘʏ"


class FT:
    """Full-width bold font — headers အတွက်"""

    TOM = "𝐓ᴏᴍ"
    TITLE = "𝐓𝐢𝐭𝐥𝐞"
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


class CB:
    """CallbackData — type-safe callback parsing"""

    SELL = CallbackData("sell", "action", "cid", "owner_id")
    HAREM = CallbackData("harem", "page", "user_id")
    MENU = CallbackData("menu", "action")
    LANG = CallbackData("lang", "code")
    UPLOAD = CallbackData("up", "step", "choice")
    CHECK = CallbackData("check", "cid")
    GIFT = CallbackData("gift", "action")
    TRADE = CallbackData("trade", "action")
    TRANSFER = CallbackData("transfer", "action")
    FAV = CallbackData("fav", "action", "cid")


# ==========================================
# 🧠 Chat-Aware Message Builder
# ==========================================
class Msg:
    """Group / Private / Channel တွေအတွက် ညီညာတဲ့ message builder"""

    @staticmethod
    def _is_private(chat_type: str) -> bool:
        return chat_type == ChatType.PRIVATE

    @staticmethod
    def _is_group(chat_type: str) -> bool:
        return chat_type in (ChatType.GROUP, ChatType.SUPERGROUP)

    @staticmethod
    def _is_channel(chat_type: str) -> bool:
        return chat_type == ChatType.CHANNEL

    @classmethod
    def header(cls, title: str, chat_type: str = ChatType.PRIVATE) -> str:
        """Header — Private မှာ emoji ပိုပြမယ်၊ Group မှာ compact"""
        icon = E.SPARKLE if cls._is_private(chat_type) else E.BULLET
        return f"{E.LINE}\n{icon} <b>{title}</b> {icon}\n{E.LINE}"

    @classmethod
    def compact_header(cls, title: str) -> str:
        """Compact header — Group မှာ space သက်သာ"""
        return f"{E.BULLET} <b>{title}</b>"

    @classmethod
    def divider(cls, short: bool = False) -> str:
        return E.LINE_SHORT if short else E.LINE

    @classmethod
    def card_line(cls, emoji: str, label: str, value: str, mono: bool = True) -> str:
        """Card info line — group/private အတူတူ"""
        if mono:
            return f"{emoji} <b>{label} ·</b> <code>{escape(str(value))}</code>"
        return f"{emoji} <b>{label} ·</b> {escape(str(value))}"

    @classmethod
    def bullet_line(cls, text: str, emoji: str = E.BULLET) -> str:
        return f"{emoji} {text}"

    @classmethod
    def kv_line(cls, key: str, value: str, mono: bool = True) -> str:
        if mono:
            return f"{E.BULLET} <b>{key} ·</b> <code>{escape(str(value))}</code>"
        return f"{E.BULLET} <b>{key} ·</b> {escape(str(value))}"

    @classmethod
    def footer(cls, text: str = "") -> str:
        if text:
            return f"\n{E.LINE}\n{text}"
        return f"\n{E.LINE}"

    @classmethod
    def mode_hint(cls, chat_type: str) -> str:
        """Group / Private mode hint"""
        if cls._is_private(chat_type):
            return f"{E.PRIVATE} <i>{F.PRIVATE_MODE}</i>"
        if cls._is_group(chat_type):
            return f"{E.GROUP} <i>{F.GROUP_MODE}</i>"
        return ""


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

# Spawn anti-duplicate
SPAWN_COOLDOWN_SEC = 3
SPAWN_DUPLICATE_WINDOW = 5  # last N spawns မှာ card ထပ်မကျစေ

# Auto cleanup
CLEANUP_INTERVAL = 300  # 5 မိနစ်တစ်ခါ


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
    """Structured logging helper"""
    ctx_str = " ".join(f"{k}={v}" for k, v in ctx.items())
    getattr(LOGGER, level)(f"{msg} [{ctx_str}]" if ctx_str else msg)


# ==========================================
# Global State
# ==========================================
storage_lock = asyncio.Lock()
channel_sync_lock = asyncio.Lock()
_bot_instance = None
_state_cache: dict | None = None
_last_channel_message_id: int | None = None
_checkpoint_done = False
_final_flush_done = False
_save_pending = False
_save_task: asyncio.Task | None = None
_cleanup_task: asyncio.Task | None = None

# Card registry cache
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
        "private_spawn_state": {},  # Private chat spawn state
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
        "characters", "users", "groups", "group_users",
        "sudo_users", "sent_characters", "message_counts",
        "spawn_state", "private_spawn_state",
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
        probe = await bot.copy_message(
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
        latest_probe = await bot.send_message(chat_id=DATA_CHANNEL_ID, text="🔎 Restoring bot backup...")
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

    for spawn_key in ("spawn_state", "private_spawn_state"):
        merged[spawn_key] = {**b[spawn_key], **a[spawn_key]}
    return _normalize_data(merged)


async def init_storage(bot) -> None:
    global _bot_instance, _state_cache, _card_cache_dirty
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
        _card_cache_dirty = True
        await asyncio.to_thread(_write_local_file, _state_cache)


def get_data() -> dict:
    global _state_cache
    if _state_cache is None:
        _state_cache = _read_local_file() or _default_data()
    return _state_cache


def save_local_only(data: dict) -> None:
    global _state_cache, _save_pending, _card_cache_dirty
    normalized = _normalize_data(data)
    _state_cache = normalized
    _save_pending = True
    _card_cache_dirty = True


def _get_card_cached(cid: str) -> dict | None:
    """Card lookup — cache သုံးပြီးမြန်အောင်"""
    global _card_cache, _card_cache_dirty
    if _card_cache_dirty:
        _card_cache = {str(k): v for k, v in get_data().get("characters", {}).items()}
        _card_cache_dirty = False
    return _card_cache.get(str(cid))


async def _save_worker() -> None:
    global _save_pending
    try:
        while True:
            await asyncio.sleep(2)
            if _save_pending:
                _save_pending = False
                try:
                    await asyncio.to_thread(_write_local_file, get_data())
                except Exception as e:
                    LOGGER.error(f"Save failed: {e}")
    except asyncio.CancelledError:
        pass


async def _auto_cleanup_worker() -> None:
    """Expired pending dicts ကို အလိုအလျောက်ရှင်း"""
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
                try:
                    await flush_channel_now("Bot Data Backup (5h Checkpoint)")
                    _checkpoint_done = True
                except Exception as e:
                    LOGGER.warning(f"5h checkpoint backup failed, will retry: {e}")

            if not _final_flush_done and elapsed >= FINAL_FLUSH_SECONDS:
                try:
                    await flush_channel_now("Bot Data Backup (Final Flush)")
                    _final_flush_done = True
                except Exception as e:
                    LOGGER.warning(f"Final flush failed, will retry: {e}")
                if _final_flush_done:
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
    "expired": (
        f"{E.TIME} <b>𝐄𝐱𝐩𝐢𝐫𝐞𝐝</b>\n"
        f"ဒီကဒ်က အချိန်ကုန်သွားပြီ (သို့) မရှိတော့ပါ။"
    ),
    "already_grabbed": (
        f"{E.LOCK} <b>𝐀𝐥𝐫𝐞𝐚𝐝𝐲 𝐆𝐫𝐚𝐛𝐛𝐞𝐝</b>\n"
        f"ဒီ waifu ကို တခြားသူက ဖမ်းသွားပြီ။\n"
        f"{E.SPARKLE} နောက်တစ်ခါ ထပ်စမ်းပါ!"
    ),
    "wrong_name": (
        f"{E.ERROR} <b>𝐖𝐫𝐨𝐧𝐠 𝐍𝐚𝐦𝐞</b>\n"
        f"နာမည် မှန်အောင် ရိုက်ပါ။"
    ),
    "not_enough_star": (
        f"{E.ERROR} <b>𝐍𝐨𝐭 𝐄𝐧𝐨𝐮𝐠𝐡 𝐒𝐭𝐚𝐫</b>\n"
        f"လက်ကျန်: <code>{{balance}}</code> {E.STAR}\n"
        f"လိုအပ်: <code>{{required}}</code> {E.STAR}"
    ),
    "not_enough_vlt": (
        f"{E.ERROR} <b>𝐍𝐨𝐭 𝐄𝐧𝐨𝐮𝐠𝐡 𝐕𝐋𝐓</b>\n"
        f"လက်ကျန်: <code>{{balance}}</code> {E.VLT}\n"
        f"လိုအပ်: <code>{{required}}</code> {E.VLT}"
    ),
    "card_not_found": (
        f"{E.ERROR} <b>𝐂𝐚𝐫𝐝 𝐍𝐨𝐭 𝐅𝐨𝐮𝐧𝐝</b>\n"
        f"ဒီ ID နဲ့ card မတွေ့ပါ။"
    ),
    "already_owned": (
        f"{E.WARNING} <b>𝐀𝐥𝐫𝐞𝐚𝐝𝐲 𝐎𝐰𝐧𝐞𝐝</b>\n"
        f"ဒီ card က သင့် collection ထဲမှာ ရှိပြီးသား။"
    ),
    "no_perm": (
        f"{E.LOCK} <b>𝐍𝐨 𝐏𝐞𝐫𝐦𝐢𝐬𝐬𝐢𝐨𝐧</b>\n"
        f"ဒီ command ကို သုံးခွင့်မရှိပါ။"
    ),
    "self_action": (
        f"{E.WARNING} <b>𝐒𝐞𝐥𝐟 𝐀𝐜𝐭𝐢𝐨𝐧</b>\n"
        f"ကိုယ့်ကိုယ်ကိုယ် လုပ်လို့မရပါ။"
    ),
    "cooldown": (
        f"{E.TIME} <b>𝐂𝐨𝐨𝐥𝐝𝐨𝐰𝐧</b>\n"
        f"ခဏစောင့်ပါ။ <code>{{seconds}}s</code> ကြာမှ ပြန်စမ်းပါ။"
    ),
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


def _build_card_lines(character: dict, owner_display: str = "", chat_type: str = ChatType.PRIVATE) -> list[str]:
    """Card info lines — group / private အတူတူ"""
    c = _normalize_card_meta(character)
    lines = [
        Msg.divider(),
        Msg.card_line(E.NAME, F.NAME, c.get('name', 'Unknown')),
        Msg.card_line(E.CATEGORY, F.CATEGORY, c.get('category') or c.get('anime') or 'Anime'),
        Msg.card_line(E.ID, F.ID, c.get('id', '')),
        Msg.card_line(E.RARITY, F.RARITY, c.get('rarity') or '🌱 COMMON', mono=False),
        Msg.card_line(E.TYPE, F.TYPE, _format_type_label(c), mono=False),
        Msg.card_line(E.MEDIA, F.MEDIA, c['media_kind']),
        Msg.card_line(E.EDITION, F.EDITION, _format_edition_label(c), mono=False),
        Msg.card_line(E.PRICE, F.PRICE, f"{get_card_price(c)} {E.STAR} Star", mono=False),
    ]
    if owner_display:
        lines.append(f"{E.OWNER} <b>{F.OWNER} ·</b> {owner_display}")
    lines.append(Msg.card_line(
        E.DATE, F.DATE, c.get('date') or datetime.now().strftime('%Y-%m-%d')
    ))
    lines.append(Msg.divider())
    return lines


def _build_channel_caption(character: dict) -> str:
    c = _normalize_card_meta(character)
    owner_html = _format_owner_link(c)
    return "\n".join(_build_card_lines(character, owner_html, ChatType.CHANNEL))


def _build_viewer_card_caption(character, viewer_doc, viewer_name, viewer_id=None, header="", chat_type: str = ChatType.PRIVATE):
    c = _normalize_card_meta(character)
    cid = str(c.get("id", ""))
    owned_cnt = _count_user_card(viewer_doc, cid)
    owner_display = (
        f"{_format_user_mention(viewer_id, viewer_name)} (x{owned_cnt})"
        if owned_cnt > 0 else "None"
    )
    prefix = f"{header}\n\n" if header else ""
    return prefix + "\n".join(_build_card_lines(character, owner_display, chat_type))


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
                chat_id=CARD_CHANNEL_ID,
                message_id=msg_id,
                caption=_build_channel_caption(character),
                parse_mode=ParseMode.HTML,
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
user_spawn_cooldowns: dict[int, float] = {}  # user per-spawn cooldown
recent_spawns: dict[int, list[str]] = defaultdict(list)  # anti-duplicate


def _cleanup_expired_pending() -> None:
    now = time.time()
    for uid in list(pending_uploads.keys()):
        if now - _pending_upload_ts.get(uid, 0) > UPLOAD_TTL:
            pending_uploads.pop(uid, None)
            _pending_upload_ts.pop(uid, None)
    for uid in list(pending_gifts.keys()):
        if now - _pending_gift_ts.get(uid, 0) > GIFT_TTL:
            pending_gifts.pop(uid, None)
            _pending_gift_ts.pop(uid, None)
    for key in list(pending_trades_map.keys()):
        if now - _pending_trade_ts.get(key, 0) > TRADE_TTL:
            pending_trades_map.pop(key, None)
            _pending_trade_ts.pop(key, None)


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


def _get_spawn_state_key(chat_type: str) -> str:
    """Private chat အတွက် သီးသန့် spawn_state key"""
    return "private_spawn_state" if chat_type == ChatType.PRIVATE else "spawn_state"


def _get_active_spawn_for_chat(chat_id: int, data: dict, chat_type: str = ChatType.GROUP) -> tuple[dict | None, bool]:
    now_ts = time.time()
    mem_char = last_characters.get(chat_id)
    if isinstance(mem_char, dict):
        exp = float(mem_char.get("_expires_at", 0) or 0)
        if exp > 0 and now_ts >= exp:
            return None, True
        return mem_char, chat_id in first_correct_guesses

    state_key = _get_spawn_state_key(chat_type)
    st = data.get(state_key, {}).get(str(chat_id))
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
                state_key = _get_spawn_state_key(chat_type)
                st = data.get(state_key, {}).get(str(chat_id))
                if isinstance(st, dict) and st.get("spawn_id") == spawn_id:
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
        u_doc = data["users"].setdefault(
            str(user_id),
            {"id": user_id, "stars": 0, "tokens": 0, "vlt": 0, "characters": [], "favorites": [], "lang": lang},
        )
        u_doc["lang"] = lang
        save_local_only(data)


# ==========================================
# Message Counter (Group + Private)
# ==========================================
async def message_counter(update: Update, context: CallbackContext) -> None:
    if not update.message or not update.effective_chat or not update.effective_user:
        return
    if update.effective_user.is_bot:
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
    chat_type = update.effective_chat.type
    lock = locks.setdefault(chat_id, asyncio.Lock())

    should_spawn = False
    should_warn = False
    async with lock:
        async with storage_lock:
            data = get_data()
            group_info = data["groups"].get(chat_id, {})
            raw_freq = group_info.get("message_frequency", DEFAULT_SPAWN_FREQUENCY)
            message_frequency = raw_freq if isinstance(raw_freq, int) and raw_freq > 0 else DEFAULT_SPAWN_FREQUENCY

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
            current_count = int(counts.get(chat_id, 0) or 0) + 1
            if current_count >= message_frequency:
                counts[chat_id] = 0
                should_spawn = True
            else:
                counts[chat_id] = current_count
            save_local_only(data)

    if should_warn:
        await update.message.reply_text(
            f"{E.WARNING} <b>𝐃𝐨𝐧'𝐭 𝐒𝐩𝐚𝐦</b> {update.effective_user.first_name}...\n"
            f"သင့် message တွေကို 10 မိနစ် ignore လုပ်ထားပါမယ်။",
            parse_mode=ParseMode.HTML,
        )
        return

    if should_spawn:
        await send_image(update, context)


# ==========================================
# Spawn (Group + Private aware)
# ==========================================
async def send_image(update: Update, context: CallbackContext) -> None:
    global spawn_seq
    chat_id = update.effective_chat.id
    chat_id_str = str(chat_id)
    chat_type = update.effective_chat.type

    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            all_characters = [
                c for c in data.get("characters", {}).values()
                if isinstance(c, dict) and c.get("img_url") and _is_card_available_for_spawn_or_buy(c)
            ]
            if not all_characters:
                return

            # Anti-duplicate: recent spawns ကို exclude
            recent = recent_spawns.get(chat_id, [])
            recent_set = set(recent[-SPAWN_DUPLICATE_WINDOW:])

            valid_ids = {str(c.get("id")) for c in all_characters if c.get("id") is not None}
            sent_map = data.setdefault("sent_characters", {})
            sent_list = [str(cid) for cid in sent_map.get(chat_id_str, []) if str(cid) in valid_ids]
            sent_set = set(sent_list)

            available = [
                c for c in all_characters
                if str(c.get("id")) not in sent_set and str(c.get("id")) not in recent_set
            ]

            if not available:
                # reset sent list
                prev_last = sent_list[-1] if sent_list else None
                sent_list = [prev_last] if prev_last else []
                available = [
                    c for c in all_characters
                    if str(c.get("id")) not in set(sent_list) and str(c.get("id")) not in recent_set
                ]
            if not available:
                available = all_characters  # fallback

            character = dict(random.choice(available))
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

        # Chat-aware caption
        if chat_type == ChatType.PRIVATE:
            caption = (
                f"{Msg.header(FT.TOM, chat_type)}\n\n"
                f"{E.SPARKLE} <b>{F.SPAWNED}!</b> {E.SPARKLE}\n\n"
                f"{E.GRAB} <b>{F.GRAB} ɴᴏᴡ ·</b> <code>/grab &lt;name&gt;</code>\n"
                f"{E.TIME} <b>{F.EXPIRES} ɪɴ ·</b> <i>{SPAWN_EXPIRE_SECONDS}s</i>"
            )
        else:
            caption = (
                f"{Msg.compact_header(F.SPAWNED)}\n"
                f"{E.GRAB} <code>/grab &lt;name&gt;</code>\n"
                f"{E.TIME} <i>{SPAWN_EXPIRE_SECONDS}s</i>"
            )

        sent_msg = await _send_card_media(context.bot, chat_id, character, caption=caption, parse_mode=ParseMode.HTML)

        character["_message_id"] = sent_msg.message_id
        last_characters[chat_id] = character
        first_correct_guesses.pop(chat_id, None)

        # Recent spawns update
        recent_spawns[chat_id].append(char_id_str)
        if len(recent_spawns[chat_id]) > SPAWN_DUPLICATE_WINDOW * 2:
            recent_spawns[chat_id] = recent_spawns[chat_id][-SPAWN_DUPLICATE_WINDOW * 2:]

        async with storage_lock:
            data = get_data()
            state_key = _get_spawn_state_key(chat_type)
            data.setdefault(state_key, {})[chat_id_str] = {
                "spawn_id": current_spawn_id,
                "char_id": char_id_str,
                "message_id": sent_msg.message_id,
                "expires_at": expires_at,
                "grabbed": False,
            }
            save_local_only(data)

        task = asyncio.create_task(
            _expire_spawn_worker(context.bot, chat_id, sent_msg.message_id, current_spawn_id, chat_type)
        )
        spawn_timers[chat_id] = {
            "spawn_id": current_spawn_id,
            "message_id": sent_msg.message_id,
            "task": task,
        }


# ==========================================
# Grab (Group + Private)
# ==========================================
async def guess(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    chat_id_str = str(chat_id)
    chat_type = update.effective_chat.type
    user = update.effective_user
    user_id = user.id

    guess_text = " ".join(context.args).strip().lower() if context.args else ""
    if not guess_text:
        await update.message.reply_text(
            f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\n<code>/grab &lt;character name&gt;</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    if "()" in guess_text or "&" in guess_text:
        await update.message.reply_text(
            f"{E.ERROR} <b>𝐈𝐧𝐯𝐚𝐥𝐢𝐝 𝐈𝐧𝐩𝐮𝐭</b>\nဒီလို character တွေ သုံးလို့မရပါ။",
            parse_mode=ParseMode.HTML,
        )
        return

    # User spawn cooldown
    now_ts = time.time()
    if now_ts - user_spawn_cooldowns.get(user_id, 0) < SPAWN_COOLDOWN_SEC:
        remain = int(SPAWN_COOLDOWN_SEC - (now_ts - user_spawn_cooldowns.get(user_id, 0)))
        await update.message.reply_text(_err("cooldown", seconds=remain), parse_mode=ParseMode.HTML)
        return

    expired_flag = None
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            char, grabbed = _get_active_spawn_for_chat(chat_id, data, chat_type)
            if not char:
                last_characters.pop(chat_id, None)
                state_key = _get_spawn_state_key(chat_type)
                data.get(state_key, {}).pop(chat_id_str, None)
                save_local_only(data)
                expired_flag = "expired"
            elif grabbed:
                expired_flag = "already_grabbed"

        if expired_flag:
            await update.message.reply_text(_err(expired_flag), parse_mode=ParseMode.HTML)
            return

        char_name_tokens = [t for t in re.split(r"\s+", str(char.get("name", "")).lower()) if t]
        guess_tokens = [t for t in re.split(r"\s+", guess_text) if t]
        is_match = (sorted(char_name_tokens) == sorted(guess_tokens)) or (
            len(guess_tokens) == 1 and guess_text in char_name_tokens
        )
        if not is_match:
            await update.message.reply_text(_err("wrong_name"), parse_mode=ParseMode.HTML)
            return

        first_correct_guesses[chat_id] = user_id
        _cancel_spawn_timer(chat_id)
        user_spawn_cooldowns[user_id] = now_ts

    reward_stars = get_card_price(char)
    clean_char = {k: v for k, v in char.items() if k not in ("_spawn_id", "_message_id", "_expires_at")}

    should_refresh_channel = False
    stored_char_snapshot = None
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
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

        # Group stats (group chat မှာပဲ)
        if chat_type != ChatType.PRIVATE:
            g_doc = data["groups"].setdefault(
                chat_id_str,
                {"group_id": chat_id, "group_name": update.effective_chat.title, "count": 0, "message_frequency": DEFAULT_SPAWN_FREQUENCY},
            )
            g_doc["group_name"] = update.effective_chat.title
            g_doc["count"] = g_doc.get("count", 0) + 1

        state_key = _get_spawn_state_key(chat_type)
        st = data.setdefault(state_key, {}).get(chat_id_str)
        if isinstance(st, dict):
            st["grabbed"] = True
            st["grabbed_by"] = user_id
        save_local_only(data)

    if should_refresh_channel and stored_char_snapshot:
        await _refresh_channel_card_meta(
            context.bot, stored_char_snapshot,
            owner_name=stored_char_snapshot.get("owner"),
            owner_username=stored_char_snapshot.get("owner_username"),
            owner_id=stored_char_snapshot.get("owner_id"),
        )

    cid_str = str(clean_char["id"])
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{E.COLLECTION} {F.HAREM}", switch_inline_query_current_chat=f"harem.{user_id}"),
            InlineKeyboardButton(f"{E.TOP} {F.TOP10}", callback_data=CB.MENU(action="top").pack()),
        ],
        [
            InlineKeyboardButton(
                f"{E.SELL} {F.SCRAP} (+{reward_stars} {E.STAR})",
                callback_data=CB.SELL(action="ask", cid=cid_str, owner_id=user_id).pack(),
            ),
        ],
    ])

    status_line = (
        f"{E.REWARD} <b>{F.DUPLICATE} ᴀᴜᴛᴏ-ᴄᴏɴᴠᴇʀᴛ ·</b> <code>+{vlt_gained}</code> {VLT_NAME} "
        f"(Bal: <code>{new_vlt}</code> {E.VLT})"
        if is_dup else f"{E.SUCCESS} <b>{F.ADDED} ᴛᴏ ʏᴏᴜʀ ʜᴀʀᴇᴍ</b>"
    )

    if chat_type == ChatType.PRIVATE:
        text = (
            f"{Msg.header(FT.CONGRATS, chat_type)}\n\n"
            f"{E.DONE} {mention_html(user_id, user.first_name)}\n\n"
            f"{Msg.card_line(E.NAME, F.NAME, clean_char['name'])}\n"
            f"{Msg.card_line(E.CATEGORY, F.CATEGORY, clean_char.get('category') or clean_char.get('anime') or 'Anime')}\n"
            f"{Msg.card_line(E.RARITY, F.RARITY, clean_char.get('rarity') or '🌱 COMMON', mono=False)}\n"
            f"{Msg.card_line(E.TYPE, F.TYPE, _format_type_label(clean_char), mono=False)}\n"
            f"{Msg.card_line(E.MEDIA, F.MEDIA, _card_media_kind(clean_char))}\n"
            f"{Msg.card_line(E.REWARD, F.REWARD, f'+{reward_stars} {E.STAR} Star', mono=False)}\n"
            f"{Msg.card_line(E.BALANCE, F.BALANCE, f'{new_stars} {E.STAR} Star', mono=False)}\n\n"
            f"{status_line}"
        )
    else:
        text = (
            f"{Msg.compact_header(F.CONGRATS)}\n"
            f"{E.DONE} {mention_html(user_id, user.first_name)}\n\n"
            f"{Msg.card_line(E.NAME, F.NAME, clean_char['name'])}\n"
            f"{Msg.card_line(E.RARITY, F.RARITY, clean_char.get('rarity') or '🌱 COMMON', mono=False)}\n"
            f"{Msg.card_line(E.REWARD, F.REWARD, f'+{reward_stars} {E.STAR}', mono=False)}\n"
            f"{Msg.card_line(E.BALANCE, F.BALANCE, f'{new_stars} {E.STAR}', mono=False)}\n\n"
            f"{status_line}"
        )

    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)


# ==========================================
# Economy Commands
# ==========================================
async def balance_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    chat_type = update.effective_chat.type
    async with storage_lock:
        u_doc = get_data()["users"].get(str(user.id), {})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        vlt = int(u_doc.get("vlt", 0) or 0)
    await update.message.reply_text(
        f"{Msg.header(FT.BALANCE, chat_type)}\n\n"
        f"{E.STAR} <b>ꜱᴛᴀʀ ·</b> <code>{stars}</code>\n"
        f"{E.VLT} <b>ᴠʟᴛ ·</b> <code>{vlt}</code>",
        parse_mode=ParseMode.HTML,
    )


async def daily_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    chat_type = update.effective_chat.type
    now_ts = time.time()
    day_seconds = 86400
    cooldown_msg = None
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
        last_ts = u_doc.get("last_daily_at")
        if last_ts is not None and (now_ts - float(last_ts)) < day_seconds:
            rem = int(day_seconds - (now_ts - float(last_ts)))
            hrs, rem = divmod(rem, 3600)
            cooldown_msg = f"{E.TIME} <b>𝐂𝐨𝐨𝐥𝐝𝐨𝐰𝐧</b>\nနောက်ထပ် <b>{hrs}h {rem // 60}m</b> ကြာမှ ပြန်ယူပါ။"
        else:
            streak = (int(u_doc.get("daily_streak", 0) or 0) + 1) if (
                last_ts is not None and (now_ts - float(last_ts)) <= day_seconds * 2
            ) else 1
            reward = 50 + min(streak - 1, 7) * 15
            u_doc["daily_streak"] = streak
            u_doc["last_daily_at"] = now_ts
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward
            u_doc["tokens"] = u_doc["stars"]
            new_stars = u_doc["stars"]
            save_local_only(data)

    if cooldown_msg:
        await update.message.reply_text(cooldown_msg, parse_mode=ParseMode.HTML)
        return

    await update.message.reply_text(
        f"{Msg.header(FT.DAILY, chat_type)}\n\n"
        f"{E.SPARKLE} <b>{F.STREAK} ·</b> <b>{streak} day(s)</b>\n"
        f"{E.REWARD} <b>{F.REWARD} ·</b> <code>+{reward}</code> {E.STAR} Star\n"
        f"{E.BALANCE} <b>{F.BALANCE} ·</b> <code>{new_stars}</code> {E.STAR} Star",
        parse_mode=ParseMode.HTML,
    )


async def market_command(update: Update, context: CallbackContext) -> None:
    chat_type = update.effective_chat.type
    await update.message.reply_text(
        f"{Msg.header(FT.MARKET, chat_type)}\n\n"
        f"{E.BULLET} Swap Rate: <code>{VLT_SWAP_RATE}</code> {E.STAR} = <code>1</code> {E.VLT}\n"
        f"{E.BULLET} <code>/buyvlt &lt;amount&gt;</code>\n"
        f"{E.BULLET} <code>/sellvlt &lt;amount&gt;</code>\n"
        f"{E.BULLET} <code>/buy &lt;ID&gt;</code>\n"
        f"{E.BULLET} <code>/sell &lt;ID&gt;</code>",
        parse_mode=ParseMode.HTML,
    )


async def buy_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await update.message.reply_text(f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\n<code>/buyvlt &lt;amount&gt;</code>", parse_mode=ParseMode.HTML)
        return
    vlt_amt = int(context.args[0])
    star_cost = vlt_amt * VLT_SWAP_RATE
    err_msg = None
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, update.effective_user)
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < star_cost:
            err_msg = _err("not_enough_star", balance=stars, required=star_cost)
        else:
            u_doc["stars"] = stars - star_cost
            u_doc["tokens"] = u_doc["stars"]
            u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + vlt_amt
            save_local_only(data)
    if err_msg:
        await update.message.reply_text(err_msg, parse_mode=ParseMode.HTML)
        return
    await update.message.reply_text(
        f"{E.SUCCESS} <b>𝐒𝐰𝐚𝐩𝐩𝐞𝐝</b>\n"
        f"{E.BULLET} <code>-{star_cost}</code> {E.STAR} {E.ARROW} <code>+{vlt_amt}</code> {E.VLT}",
        parse_mode=ParseMode.HTML,
    )


async def sell_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await update.message.reply_text(f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\n<code>/sellvlt &lt;amount&gt;</code>", parse_mode=ParseMode.HTML)
        return
    vlt_amt = int(context.args[0])
    star_gain = vlt_amt * VLT_SWAP_RATE
    err_msg = None
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, update.effective_user)
        vlt = int(u_doc.get("vlt", 0) or 0)
        if vlt < vlt_amt:
            err_msg = _err("not_enough_vlt", balance=vlt, required=vlt_amt)
        else:
            u_doc["vlt"] = vlt - vlt_amt
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + star_gain
            u_doc["tokens"] = u_doc["stars"]
            save_local_only(data)
    if err_msg:
        await update.message.reply_text(err_msg, parse_mode=ParseMode.HTML)
        return
    await update.message.reply_text(
        f"{E.SUCCESS} <b>𝐒𝐰𝐚𝐩𝐩𝐞𝐝</b>\n"
        f"{E.BULLET} <code>-{vlt_amt}</code> {E.VLT} {E.ARROW} <code>+{star_gain}</code> {E.STAR}",
        parse_mode=ParseMode.HTML,
    )


async def _gift_currency(update: Update, context: CallbackContext, currency: str) -> None:
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1 or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await msg.reply_text(f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\nReply to a user with <code>/gift{currency} &lt;amount&gt;</code>", parse_mode=ParseMode.HTML)
        return
    sender, receiver = msg.from_user, msg.reply_to_message.from_user
    if sender.id == receiver.id:
        await msg.reply_text(_err("self_action"), parse_mode=ParseMode.HTML)
        return
    amount = int(context.args[0])
    label = STAR_NAME if currency == "stars" else VLT_NAME
    err_msg = None
    async with storage_lock:
        data = get_data()
        s_doc = _ensure_user(data, sender)
        s_bal = int(s_doc.get("stars", s_doc.get("tokens", 0)) or 0) if currency == "stars" else int(s_doc.get("vlt", 0) or 0)
        if s_bal < amount:
            err_msg = _err("not_enough_star" if currency == "stars" else "not_enough_vlt", balance=s_bal, required=amount)
        else:
            r_doc = _ensure_user(data, receiver)
            if currency == "stars":
                s_doc["stars"] = s_bal - amount
                s_doc["tokens"] = s_doc["stars"]
                r_doc["stars"] = int(r_doc.get("stars", r_doc.get("tokens", 0)) or 0) + amount
                r_doc["tokens"] = r_doc["stars"]
            else:
                s_doc["vlt"] = s_bal - amount
                r_doc["vlt"] = int(r_doc.get("vlt", 0) or 0) + amount
            save_local_only(data)
    if err_msg:
        await msg.reply_text(err_msg, parse_mode=ParseMode.HTML)
        return
    await msg.reply_text(
        f"{E.GIFT} <b>𝐆𝐢𝐟𝐭 𝐒𝐞𝐧𝐭</b>\n"
        f"{E.BULLET} {mention_html(sender.id, sender.first_name)} {E.ARROW} {mention_html(receiver.id, receiver.first_name)}\n"
        f"{E.BULLET} <code>{amount}</code> {label}",
        parse_mode=ParseMode.HTML,
    )


async def gift_star_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "stars")


async def gift_vlt_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "vlt")


async def casino_command(update: Update, context: CallbackContext) -> None:
    msg, user = update.message, update.effective_user
    chat_type = update.effective_chat.type
    uid = user.id
    if not context.args or not context.args[0].isdigit():
        await msg.reply_text(
            f"{E.CASINO} <b>𝐂𝐚𝐬𝐢𝐧𝐨</b>\n<code>/casino &lt;amount&gt;</code> ({CASINO_MIN_BET}-{CASINO_MAX_BET})",
            parse_mode=ParseMode.HTML,
        )
        return
    now_ts = time.time()
    if now_ts - casino_cooldowns.get(uid, 0.0) < CASINO_COOLDOWN_SEC:
        await msg.reply_text(f"{E.TIME} ခဏစောင့်ပါ။", parse_mode=ParseMode.HTML)
        return
    bet = int(context.args[0])
    if bet < CASINO_MIN_BET or bet > CASINO_MAX_BET:
        await msg.reply_text(
            f"{E.ERROR} <b>𝐈𝐧𝐯𝐚𝐥𝐢𝐝 𝐁𝐞𝐭</b>\nRange: {CASINO_MIN_BET}-{CASINO_MAX_BET}",
            parse_mode=ParseMode.HTML,
        )
        return
    err_msg = None
    async with storage_lock:
        data = get_data()
        u_doc = _ensure_user(data, user)
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < bet:
            err_msg = _err("not_enough_star", balance=stars, required=bet)
        else:
            u_doc["stars"] = stars - bet
            u_doc["tokens"] = u_doc["stars"]
            casino_cooldowns[uid] = now_ts
            save_local_only(data)
    if err_msg:
        await msg.reply_text(err_msg, parse_mode=ParseMode.HTML)
        return

    dice_msg = await msg.reply_dice(emoji="🎰")
    val = dice_msg.dice.value if dice_msg.dice else 0
    two_match = {2, 3, 4, 5, 6, 17, 33, 49, 16, 21, 23, 24, 27, 32, 38, 42, 44, 48, 54, 59, 60, 61, 62, 63}
    mult = 5.0 if val == 64 else (3.0 if val in (1, 22, 43) else (1.5 if val in two_match else 0.0))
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
    await msg.reply_text(
        f"{Msg.header(FT.CASINO, chat_type)}\n\n"
        f"{E.BULLET} <b>{F.BET} ·</b> <code>{bet}</code> {E.STAR}\n"
        f"{E.BULLET} <b>{F.PAYOUT} ·</b> <code>{payout}</code> {E.STAR}\n"
        f"{E.BULLET} <b>{F.BALANCE} ·</b> <code>{new_stars}</code> {E.STAR}",
        parse_mode=ParseMode.HTML,
    )


async def buy_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text(f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\n<code>/buy &lt;ID&gt;</code>", parse_mode=ParseMode.HTML)
        return
    cid = context.args[0].strip()
    user = update.effective_user
    should_refresh, card_snapshot = False, None
    err_msg = None
    price = 0
    card = None
    async with storage_lock:
        data = get_data()
        card = data.get("characters", {}).get(cid)
        if not isinstance(card, dict):
            err_msg = _err("card_not_found")
        else:
            rarity_low = str(card.get("rarity") or "").lower()
            if "ultra" in rarity_low or "supreme" in rarity_low:
                err_msg = f"{E.LOCK} <b>𝐍𝐨𝐭 𝐁𝐮𝐲𝐚𝐛𝐥𝐞</b>\nULTRA / SUPREME ဝယ်မရပါ။"
            elif not _is_card_available_for_spawn_or_buy(card):
                err_msg = f"{E.LOCK} <b>𝐋𝐢𝐦𝐢𝐭𝐞𝐝 𝐅𝐮𝐥𝐥</b>\nLimited ကဒ် ပြည့်သွားပါပြီ။"
            else:
                price = get_card_price(card)
                u_doc = _ensure_user(data, user)
                stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
                if stars < price:
                    err_msg = _err("not_enough_star", balance=stars, required=price)
                else:
                    won_card = dict(card)
                    if _normalize_card_meta(card)["edition_mode"] == "limited":
                        card["edition_claimed"] = int(card.get("edition_claimed", 0) or 0) + 1
                        won_card["edition_claimed"] = card["edition_claimed"]
                        should_refresh, card_snapshot = True, dict(card)
                    u_doc["stars"] = stars - price
                    u_doc["tokens"] = u_doc["stars"]
                    is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, won_card)
                    save_local_only(data)

    if err_msg:
        await update.message.reply_text(err_msg, parse_mode=ParseMode.HTML)
        return
    if should_refresh and card_snapshot:
        await _refresh_channel_card_meta(context.bot, card_snapshot)
    status_line = (
        f"{E.REWARD} <b>{F.DUPLICATE} ·</b> <code>+{vlt_gained}</code> {E.VLT} (Bal: <code>{new_vlt}</code>)"
        if is_dup else f"{E.SUCCESS} <b>{F.ADDED} ᴛᴏ 𝐕𝐚𝐮𝐥𝐭</b>"
    )
    await _send_card_media(
        context.bot, update.effective_chat.id, card,
        caption=(
            f"{E.BUY} <b>𝐁𝐨𝐮𝐠𝐡𝐭!</b>\n"
            f"{E.NAME} <code>{escape(str(card['name']))}</code>\n"
            f"{E.PRICE} <code>-{price}</code> {E.STAR}\n\n"
            f"{status_line}"
        ),
        parse_mode=ParseMode.HTML,
    )


async def sell_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text(f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\n<code>/sell &lt;ID&gt;</code>", parse_mode=ParseMode.HTML)
        return
    cid, user = context.args[0].strip(), update.effective_user
    err_msg = None
    target_name = ""
    scrap_stars = 0
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(user.id))
        chars = (u_doc or {}).get("characters", [])
        idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and str(c.get("id")) == cid), None)
        if idx is None:
            err_msg = f"{E.ERROR} <b>𝐍𝐨𝐭 𝐅𝐨𝐮𝐧𝐝</b>\nVault ထဲမှာ မရှိပါ။"
        else:
            target = chars.pop(idx)
            target_name = str(target.get("name", "Unknown"))
            scrap_stars = get_card_price(target)
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + scrap_stars
            u_doc["tokens"] = u_doc["stars"]
            save_local_only(data)
    if err_msg:
        await update.message.reply_text(err_msg, parse_mode=ParseMode.HTML)
        return
    await update.message.reply_text(
        f"{E.SELL} <b>𝐒𝐜𝐫𝐚𝐩𝐩𝐞𝐝</b>\n"
        f"{E.NAME} <code>{escape(target_name)}</code>\n"
        f"{E.REWARD} <code>+{scrap_stars}</code> {E.STAR}",
        parse_mode=ParseMode.HTML,
    )


async def sell_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    data_parts = CB.SELL.extract(query.data)
    action, cid, owner_id = data_parts["action"], data_parts["cid"], int(data_parts["owner_id"])
    if query.from_user.id != owner_id:
        await query.answer("Owner ပဲ ရောင်းလို့ရပါမယ်!", show_alert=True)
        return

    if action == "cancel":
        await query.answer("Cancelled")
        await query.edit_message_reply_markup(
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(f"{E.COLLECTION} {F.HAREM}", switch_inline_query_current_chat=f"harem.{owner_id}")
            ]])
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

        if action == "ask":
            await query.answer()
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(
                        f"{E.CONFIRM} Confirm (+{sell_price} {E.STAR})",
                        callback_data=CB.SELL(action="ok", cid=cid, owner_id=owner_id).pack(),
                    )],
                    [InlineKeyboardButton(
                        f"{E.CANCEL} Cancel",
                        callback_data=CB.SELL(action="cancel", cid=cid, owner_id=owner_id).pack(),
                    )],
                ])
            )
            return

        chars_list.pop(idx)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + sell_price
        u_doc["tokens"] = u_doc["stars"]
        new_bal = u_doc["stars"]
        save_local_only(data)

    await query.answer(f"+{sell_price} {E.STAR}", show_alert=True)
    await query.edit_message_text(
        f"{E.SELL} <b>𝐒𝐜𝐫𝐚𝐩𝐩𝐞𝐝</b>\n"
        f"{E.NAME} <code>{escape(str(target.get('name')))}</code>\n"
        f"{E.REWARD} <code>+{sell_price}</code> {E.STAR} | {E.BALANCE} <code>{new_bal}</code>",
        parse_mode=ParseMode.HTML,
    )


# ==========================================
# Start Menu / Help / Reveal
# ==========================================
async def reveal_character_name(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id
    chat_type = update.effective_chat.type
    async with _get_grab_lock(chat_id):
        async with storage_lock:
            character, grabbed = _get_active_spawn_for_chat(chat_id, get_data(), chat_type)
    if not character:
        await update.message.reply_text(
            f"{E.ERROR} <b>𝐍𝐨𝐭 𝐅𝐨𝐮𝐧𝐝</b>\nʟᴀᴛᴇꜱᴛ ꜱᴘᴀᴡɴ ᴡᴀɪꜰᴜ ɴᴏᴛ ꜰᴏᴜɴᴅ.",
            parse_mode=ParseMode.HTML,
        )
        return
    if grabbed:
        await update.message.reply_text(_err("already_grabbed"), parse_mode=ParseMode.HTML)
        return
    safe_name = escape(str(character["name"]))
    await update.message.reply_text(
        f"{E.SPARKLE} <b>𝐍𝐚𝐦𝐞:</b> <code>{safe_name}</code>\n"
        f"{E.GRAB} <code>/grab {safe_name}</code>",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(f"{E.GRAB} {F.GRAB} ɴᴏᴡ", switch_inline_query_current_chat="")
        ]]),
    )


START_TEXT_MY = (
    f"{E.LINE}\n"
    f"{E.SPARKLE} <b>{FT.TOM}</b> {E.SPARKLE}\n"
    f"{E.LINE}\n\n"
    f"{E.BULLET} 20 messages တိုင်း ကဒ်ကျမယ်\n"
    f"{E.BULLET} Photo / Video / GIF cards\n"
    f"{E.BULLET} {E.STAR} Star &amp; {E.VLT} VLT"
)
START_TEXT_EN = (
    f"{E.LINE}\n"
    f"{E.SPARKLE} <b>{FT.TOM}</b> {E.SPARKLE}\n"
    f"{E.LINE}\n\n"
    f"{E.BULLET} Cards spawn every 20 messages\n"
    f"{E.BULLET} Photo / Video / GIF cards\n"
    f"{E.BULLET} {E.STAR} Star &amp; {E.VLT} VLT"
)


def _start_text_and_keyboard(lang: str, is_privileged: bool, bot_username: str | None, chat_type: str = ChatType.PRIVATE):
    group_url = f"https://t.me/{(bot_username or '').lstrip('@')}?startgroup=true" if bot_username else "https://t.me/"
    text = START_TEXT_EN if lang == "en" else START_TEXT_MY
    lang_btn = (
        InlineKeyboardButton("🇲🇲 MY", callback_data=CB.LANG(code="my").pack())
        if lang == "en"
        else InlineKeyboardButton("🇬🇧 EN", callback_data=CB.LANG(code="en").pack())
    )
    rows = [
        [
            InlineKeyboardButton(f"{E.GROUP} 𝐀𝐝𝐝 𝐭𝐨 𝐆𝐫𝐨𝐮𝐩", url=group_url),
            InlineKeyboardButton(f"{E.HELP} 𝐇𝐞𝐥𝐩", callback_data=CB.MENU(action="help").pack()),
        ],
        [
            lang_btn,
            InlineKeyboardButton(f"{E.COLLECTION} 𝐂𝐨𝐥𝐥𝐞𝐜𝐭𝐢𝐨𝐧", callback_data=CB.MENU(action="harem").pack()),
        ],
    ]
    if is_privileged:
        rows.append([
            InlineKeyboardButton(f"{E.ADMIN} 𝐀𝐝𝐦𝐢𝐧", callback_data=CB.MENU(action="admin").pack()),
            InlineKeyboardButton(f"{E.SYNC} 𝐒𝐲𝐧𝐜", callback_data=CB.MENU(action="sync").pack()),
        ])
    return text, InlineKeyboardMarkup(rows)


async def start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    chat_type = update.effective_chat.type
    async with storage_lock:
        data = get_data()
        _ensure_user(data, user)
        save_local_only(data)
    lang = await get_user_lang(user.id)
    text, kb = _start_text_and_keyboard(lang, await is_admin_or_sudo(user.id), context.bot.username, chat_type)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def _send_help(target, edit: bool = False) -> None:
    text = (
        f"{Msg.header(FT.COMMANDS)}\n\n"
        f"{E.SPARKLE} <b>{F.GAME}</b>\n"
        f"{E.BULLET} <code>/grab &lt;name&gt;</code> — Waifu ဖမ်းရန်\n"
        f"{E.BULLET} <code>/w</code> — Spawn ရဲ့ name ကြည့်ရန်\n\n"
        f"{E.STAR} <b>{F.ECONOMY}</b>\n"
        f"{E.BULLET} <code>/balance</code> — လက်ကျန်ကြည့်ရန်\n"
        f"{E.BULLET} <code>/daily</code> — Daily bonus ယူရန်\n"
        f"{E.BULLET} <code>/market</code> — Market menu\n"
        f"{E.BULLET} <code>/buyvlt /sellvlt &lt;amount&gt;</code>\n"
        f"{E.BULLET} <code>/buy /sell &lt;ID&gt;</code>\n"
        f"{E.BULLET} <code>/casino &lt;bet&gt;</code> — ကစားရန်\n"
        f"{E.BULLET} <code>/giftstar /giftvlt &lt;amount&gt;</code>\n\n"
        f"{E.COLLECTION} <b>{F.COLLECTION}</b>\n"
        f"{E.BULLET} <code>/harem</code> — သင့် collection\n"
        f"{E.BULLET} <code>/check &lt;ID&gt;</code> — Card အသေးစိတ်\n"
        f"{E.BULLET} <code>/find &lt;name&gt;</code> — Card ရှာရန်\n"
        f"{E.BULLET} <code>/search &lt;name&gt;</code> — Inline search\n"
        f"{E.BULLET} <code>/fav &lt;ID&gt;</code> — Favorite သတ်မှတ်ရန်\n\n"
        f"{E.GROUP} <b>{F.GROUP}</b>\n"
        f"{E.BULLET} <code>/changetime &lt;20-10000&gt;</code> — Spawn frequency\n"
        f"{E.BULLET} <code>/gstop</code> — Top 10\n"
        f"{E.BULLET} <code>/health</code> — Bot status\n\n"
        f"{E.ADMIN} <b>{F.ADMIN}</b>\n"
        f"{E.BULLET} <code>/upload</code> — Card တင်ရန်\n"
        f"{E.BULLET} <code>/delete &lt;ID&gt;</code> — Card ဖျက်ရန်\n"
        f"{E.BULLET} <code>/update &lt;ID&gt; &lt;field&gt; &lt;value&gt;</code>\n"
        f"{E.BULLET} <code>/syncdata</code> — Backup sync\n"
    )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton(f"{E.BACK} {F.BACK}", callback_data=CB.MENU(action="home").pack())
    ]])
    if edit:
        await target.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    else:
        await target.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def help_command(update: Update, context: CallbackContext) -> None:
    await _send_help(update.message, edit=False)


async def lang_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    new_lang = CB.LANG.extract(query.data)["code"]
    await set_user_lang(query.from_user.id, new_lang)
    await query.answer()
    text, kb = _start_text_and_keyboard(new_lang, await is_admin_or_sudo(query.from_user.id), context.bot.username, query.message.chat.type)
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def menu_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    action = CB.MENU.extract(query.data)["action"]
    user = query.from_user

    if action == "home":
        await query.answer()
        text, kb = _start_text_and_keyboard(await get_user_lang(user.id), await is_admin_or_sudo(user.id), context.bot.username, query.message.chat.type)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)

    elif action == "help":
        await query.answer()
        await _send_help(query.message, edit=True)

    elif action == "top":
        await query.answer()
        async with storage_lock:
            users = list(get_data()["users"].values())
        await _show_leaderboard(query.message, users, edit=True)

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
        await query.edit_message_text(
            f"{Msg.header(FT.ADMIN)}\n\n"
            f"{E.BULLET} Users: <code>{len(d['users'])}</code>\n"
            f"{E.BULLET} Groups: <code>{len(d['groups'])}</code>\n"
            f"{E.BULLET} Cards: <code>{len(d['characters'])}</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(f"{E.BACK} {F.BACK}", callback_data=CB.MENU(action="home").pack())
            ]]),
        )

    elif action == "sync":
        if int(user.id) != int(ADMIN_ID):
            await query.answer("Main Admin only!", show_alert=True)
            return
        ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
        await query.answer(f"{E.SUCCESS} Synced!" if ok else f"{E.WARNING} Local only.", show_alert=True)


# ==========================================
# Fav / Check / Find / Search
# ==========================================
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
        context.bot, update.effective_chat.id, character,
        caption=(
            f"{E.HEART} <b>𝐅𝐚𝐯𝐨𝐫𝐢𝐭𝐞</b>\n"
            f"{E.NAME} <code>{escape(character['name'])}</code>\n"
            f"{E.INFO} Set as favorite?"
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(f"{E.CONFIRM} Yes", callback_data=CB.FAV(action="yes", cid=cid).pack()),
            InlineKeyboardButton(f"{E.CANCEL} No", callback_data=CB.FAV(action="no", cid=cid).pack()),
        ]]),
    )


async def fav_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    data_parts = CB.FAV.extract(query.data)
    action, cid = data_parts["action"], data_parts["cid"]
    await query.answer()

    if action == "yes":
        async with storage_lock:
            data = get_data()
            u_doc = _ensure_user(data, query.from_user)
            u_doc["favorites"] = [cid]
            save_local_only(data)
        await query.edit_message_caption(
            caption=f"{E.HEART} <b>𝐌𝐚𝐫𝐤𝐞𝐝 𝐚𝐬 𝐅𝐚𝐯𝐨𝐫𝐢𝐭𝐞!</b>\n{E.NAME} <code>{escape(cid)}</code>",
            parse_mode=ParseMode.HTML,
        )
    else:
        await query.edit_message_caption(caption=f"{E.CANCEL} <b>{F.CANCELLED}</b>", parse_mode=ParseMode.HTML)


async def check_character(update: Update, context: CallbackContext) -> None:
    if len(context.args) != 1:
        return
    cid = context.args[0]
    chat_type = update.effective_chat.type
    async with storage_lock:
        d = get_data()
        character = d["characters"].get(cid)
        viewer_doc = d["users"].get(str(update.effective_user.id))
    if not character:
        await update.message.reply_text(_err("card_not_found"), parse_mode=ParseMode.HTML)
        return
    owned_cnt = _count_user_card(viewer_doc, cid)
    await _send_card_media(
        context.bot, update.effective_chat.id, character,
        caption=_build_viewer_card_caption(character, viewer_doc, update.effective_user.first_name, viewer_id=update.effective_user.id, chat_type=chat_type),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(
                f"{E.COLLECTION} {F.COPIES} ({owned_cnt}x)",
                callback_data=CB.CHECK(cid=cid).pack(),
            )
        ]]),
    )


async def check_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    cid = CB.CHECK.extract(query.data)["cid"]
    async with storage_lock:
        u_doc = get_data()["users"].get(str(query.from_user.id))
    cnt = _count_user_card(u_doc, cid)
    await query.answer(f"{E.COLLECTION} {F.COPIES}: {cnt}x", show_alert=True)


async def find_char_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        return
    q = " ".join(context.args).replace("-", " ").lower()
    async with storage_lock:
        d = get_data()
        viewer_doc = d["users"].get(str(update.effective_user.id))
        found = [c for c in d["characters"].values() if q in c.get("name", "").lower()]
    if not found:
        await update.message.reply_text(f"{E.ERROR} No character found.", parse_mode=ParseMode.HTML)
        return
    lines = [Msg.header(f"{F.SEARCH_RESULTS}"), ""]
    for c in found[:10]:
        lines.append(
            f"{E.BULLET} <code>{escape(str(c['id']))}</code> — "
            f"<b>{escape(c['name'])}</b> ({_card_media_kind(c)}) "
            f"x{_count_user_card(viewer_doc, str(c['id']))}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def search_command(update: Update, context: CallbackContext) -> None:
    """Inline search shortcut — user ကို inline mode သို့ပို့"""
    query_str = " ".join(context.args).strip() if context.args else ""
    await update.message.reply_text(
        f"{E.SEARCH} <b>Inline Search</b>\n\n"
        f"Search လုပ်ရန်:\n"
        f"{E.BULLET} Group မှာ: <code>@{(context.bot.username or 'bot')} {escape(query_str)}</code>\n"
        f"{E.BULLET} သို့မဟုတ် အောက်က button ကိုနှိပ်ပါ",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(f"{E.INLINE} 𝐒𝐞𝐚𝐫𝐜𝐡", switch_inline_query_current_chat=query_str)
        ]]),
    )


async def health_command(update: Update, context: CallbackContext) -> None:
    """Bot health check"""
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    async with storage_lock:
        d = get_data()
    uptime = int(time.time() - RUN_STARTED_AT)
    hrs, rem = divmod(uptime, 3600)
    mins, secs = divmod(rem, 60)
    await update.message.reply_text(
        f"{Msg.header(FT.HEALTH)}\n\n"
        f"{E.HEALTH} <b>Status ·</b> <code>{F.HEALTHY}</code>\n"
        f"{E.TIME} <b>Uptime ·</b> <code>{hrs}h {mins}m {secs}s</code>\n"
        f"{E.BULLET} <b>Users ·</b> <code>{len(d['users'])}</code>\n"
        f"{E.BULLET} <b>Groups ·</b> <code>{len(d['groups'])}</code>\n"
        f"{E.BULLET} <b>Cards ·</b> <code>{len(d['characters'])}</code>\n"
        f"{E.BULLET} <b>Active Spawns ·</b> <code>{len(last_characters)}</code>\n"
        f"{E.BULLET} <b>Cache ·</b> <code>{'dirty' if _card_cache_dirty else 'clean'}</code>",
        parse_mode=ParseMode.HTML,
    )


# ==========================================
# Group Settings
# ==========================================
async def change_time(update: Update, context: CallbackContext) -> None:
    user, chat = update.effective_user, update.effective_chat
    member = await chat.get_member(user.id)
    if member.status not in ("administrator", "creator") and int(user.id) != int(ADMIN_ID):
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text(f"{E.INFO} <b>𝐅𝐨𝐫𝐦𝐚𝐭</b>\n<code>/changetime &lt;20-10000&gt;</code>", parse_mode=ParseMode.HTML)
        return
    freq = int(context.args[0])
    if freq < 20 or freq > 10000:
        await update.message.reply_text(f"{E.ERROR} <b>𝐎𝐮𝐭 𝐨𝐟 𝐑𝐚𝐧𝐠𝐞</b>\nUse 20 to 10000.", parse_mode=ParseMode.HTML)
        return
    async with storage_lock:
        data = get_data()
        data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})["message_frequency"] = freq
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} Spawn frequency set to <code>{freq}</code> messages.", parse_mode=ParseMode.HTML)


async def change_time_sudo(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 1 or not context.args[0].isdigit():
        return
    freq = int(context.args[0])
    chat = update.effective_chat
    async with storage_lock:
        data = get_data()
        data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})["message_frequency"] = freq
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} Spawn frequency set to <code>{freq}</code> messages.", parse_mode=ParseMode.HTML)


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
    await update.message.reply_text(f"{E.SUCCESS} <b>Broadcast done.</b>\nFailed: <code>{failed}</code>", parse_mode=ParseMode.HTML)


async def sync_channel_command(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
    await update.message.reply_text(f"{E.SUCCESS} Synced." if ok else f"{E.WARNING} Local only.", parse_mode=ParseMode.HTML)


# ==========================================
# Gift / Trade / Give / Sudo / Transfer
# ==========================================
async def handle_gift_command(update: Update, context: CallbackContext):
    _cleanup_expired_pending()
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1:
        return
    sender_id, receiver = msg.from_user.id, msg.reply_to_message.from_user
    if sender_id == receiver.id:
        await msg.reply_text(_err("self_action"), parse_mode=ParseMode.HTML)
        return
    async with storage_lock:
        s_doc = get_data()["users"].get(str(sender_id))
    char = next((c for c in (s_doc or {}).get("characters", []) if isinstance(c, dict) and c.get("id") == context.args[0]), None)
    if not char:
        await msg.reply_text(_err("card_not_found"), parse_mode=ParseMode.HTML)
        return
    pending_gifts[sender_id] = {
        "character": char, "receiver_id": receiver.id,
        "receiver_username": receiver.username, "receiver_first_name": receiver.first_name,
    }
    _pending_gift_ts[sender_id] = time.time()
    await msg.reply_text(
        f"{E.GIFT} <b>𝐆𝐢𝐟𝐭 𝐂𝐨𝐧𝐟𝐢𝐫𝐦𝐚𝐭𝐢𝐨𝐧</b>\n\n"
        f"{E.NAME} <code>{escape(char['name'])}</code>\n"
        f"{E.OWNER} {mention_html(receiver.id, receiver.first_name)}\n\n"
        f"Confirm?",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(f"{E.CONFIRM} Confirm", callback_data=CB.GIFT(action="confirm").pack()),
            InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.GIFT(action="cancel").pack()),
        ]]),
    )


async def gift_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    sender_id = query.from_user.id
    gift = pending_gifts.pop(sender_id, None)
    _pending_gift_ts.pop(sender_id, None)
    action = CB.GIFT.extract(query.data)["action"]

    if not gift:
        await query.answer("Expired", show_alert=True)
        return

    if action == "confirm":
        async with storage_lock:
            data = get_data()
            s_doc = _ensure_user(data, query.from_user)
            r_doc = data["users"].setdefault(str(gift["receiver_id"]), {
                "id": gift["receiver_id"],
                "first_name": gift["receiver_first_name"],
                "username": gift["receiver_username"],
                "stars": 0, "tokens": 0, "vlt": 0,
                "characters": [], "favorites": [], "lang": "my",
            })
            if gift["character"] in s_doc.get("characters", []):
                s_doc["characters"].remove(gift["character"])
            r_doc.setdefault("characters", []).append(gift["character"])
            save_local_only(data)
        await query.message.edit_text(f"{E.GIFT} <b>𝐆𝐢𝐟𝐭 𝐒𝐞𝐧𝐭!</b>", parse_mode=ParseMode.HTML)
    else:
        await query.message.edit_text(f"{E.CANCEL} <b>{F.CANCELLED}</b>", parse_mode=ParseMode.HTML)


async def handle_trade_command(update: Update, context: CallbackContext):
    _cleanup_expired_pending()
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 2:
        return
    sender_id, receiver_id = msg.from_user.id, msg.reply_to_message.from_user.id
    if sender_id == receiver_id:
        await msg.reply_text(_err("self_action"), parse_mode=ParseMode.HTML)
        return
    pending_trades_map[(sender_id, receiver_id)] = {
        "sender_character_id": context.args[0],
        "receiver_character_id": context.args[1],
    }
    _pending_trade_ts[(sender_id, receiver_id)] = time.time()
    await msg.reply_html(
        f"{E.TRADE} <b>𝐓𝐫𝐚𝐝𝐞 𝐎𝐟𝐟𝐞𝐫</b>\n\n"
        f"{mention_html(receiver_id, msg.reply_to_message.from_user.first_name)}, "
        f"accept trade?\n\n"
        f"{E.BULLET} Your card: <code>{escape(context.args[0])}</code>\n"
        f"{E.BULLET} Their card: <code>{escape(context.args[1])}</code>",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(f"{E.CONFIRM} Confirm", callback_data=CB.TRADE(action="confirm").pack()),
            InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.TRADE(action="cancel").pack()),
        ]]),
    )


async def trade_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    receiver_id = query.from_user.id
    match_key = next((k for k in pending_trades_map if k[1] == receiver_id), None)
    if not match_key:
        await query.answer("Not for you!", show_alert=True)
        return
    trade = pending_trades_map.pop(match_key)
    _pending_trade_ts.pop(match_key, None)
    action = CB.TRADE.extract(query.data)["action"]

    if action == "confirm":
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
        await query.message.edit_text(f"{E.TRADE} <b>𝐓𝐫𝐚𝐝𝐞 𝐂𝐨𝐦𝐩𝐥𝐞𝐭𝐞𝐝!</b>", parse_mode=ParseMode.HTML)
    else:
        await query.message.edit_text(f"{E.CANCEL} <b>{F.CANCELLED}</b>", parse_mode=ParseMode.HTML)


async def give_character_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id) or not update.message.reply_to_message or len(context.args) != 1:
        return
    receiver = update.message.reply_to_message.from_user
    async with storage_lock:
        data = get_data()
        character = data["characters"].get(context.args[0])
        if not character:
            return
        u_doc = _ensure_user(data, receiver)
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, character)
        save_local_only(data)
    status_line = (
        f"{E.REWARD} <b>{F.DUPLICATE} ·</b> <code>+{vlt_gained}</code> {E.VLT} (Bal: <code>{new_vlt}</code>)"
        if is_dup else f"{E.SUCCESS} <b>{F.ADDED}</b>"
    )
    await _send_card_media(
        context.bot, update.effective_chat.id, character,
        caption=(
            f"{E.GIFT} {mention_html(receiver.id, receiver.first_name)}\n"
            f"{E.NAME} <code>{escape(character['name'])}</code>\n\n"
            f"{status_line}"
        ),
        parse_mode=ParseMode.HTML,
    )


async def add_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    t = update.message.reply_to_message.from_user
    async with storage_lock:
        data = get_data()
        data["sudo_users"][str(t.id)] = {"id": t.id, "username": t.username or t.first_name}
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} <b>Sudo added.</b>", parse_mode=ParseMode.HTML)


async def remove_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    async with storage_lock:
        data = get_data()
        data["sudo_users"].pop(str(update.message.reply_to_message.from_user.id), None)
        save_local_only(data)
    await update.message.reply_text(f"{E.SUCCESS} <b>Sudo removed.</b>", parse_mode=ParseMode.HTML)


async def sudo_list_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    async with storage_lock:
        users = list(get_data()["sudo_users"].values())
    if not users:
        await update.message.reply_text(f"{E.INFO} <b>No sudo users.</b>", parse_mode=ParseMode.HTML)
        return
    lines = [Msg.header(f"{F.ADMIN}"), ""]
    for u in users:
        lines.append(f"{E.BULLET} <code>{u.get('id')}</code> — @{escape(str(u.get('username') or 'Unknown'))}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def transfer(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 2:
        return
    context.user_data["transfer"] = {"sender_id": int(context.args[0]), "receiver_id": int(context.args[1])}
    await update.message.reply_text(
        f"{E.TRADE} <b>𝐓𝐫𝐚𝐧𝐬𝐟𝐞𝐫 𝐂𝐨𝐧𝐟𝐢𝐫𝐦𝐚𝐭𝐢𝐨𝐧</b>\n\n"
        f"{E.BULLET} From: <code>{context.args[0]}</code>\n"
        f"{E.BULLET} To: <code>{context.args[1]}</code>\n\n"
        f"Confirm?",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(f"{E.CONFIRM} Yes", callback_data=CB.TRANSFER(action="confirm").pack()),
            InlineKeyboardButton(f"{E.CANCEL} No", callback_data=CB.TRANSFER(action="cancel").pack()),
        ]]),
    )


async def transfer_confirm(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    t_data = context.user_data.get("transfer")
    action = CB.TRANSFER.extract(query.data)["action"]

    if action == "confirm" and t_data:
        added = dups = vlt_sum = 0
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(str(t_data["sender_id"]), {"id": t_data["sender_id"], "characters": []})
            r_doc = data["users"].setdefault(str(t_data["receiver_id"]), {
                "id": t_data["receiver_id"], "stars": 0, "tokens": 0, "vlt": 0, "characters": [],
            })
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
        await query.edit_message_text(
            f"{E.SUCCESS} <b>𝐓𝐫𝐚𝐧𝐬𝐟𝐞𝐫 𝐂𝐨𝐦𝐩𝐥𝐞𝐭𝐞𝐝</b>\n\n"
            f"{E.BULLET} Added: <code>{added}</code>\n"
            f"{E.BULLET} Dup→VLT: <code>{dups}</code> (+<code>{vlt_sum}</code> {E.VLT})",
            parse_mode=ParseMode.HTML,
        )
    else:
        await query.edit_message_text(f"{E.CANCEL} <b>{F.CANCELLED}</b>", parse_mode=ParseMode.HTML)


# ==========================================
# Harem / Leaderboard / Stats / Ping
# ==========================================
async def harem(update: Update, context: CallbackContext, page=0, edit=False) -> None:
    target_user = update.effective_user
    user_id = target_user.id
    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(user_id))
        all_chars_map = data.get("characters", {})
    if not user or not user.get("characters"):
        target_msg = update.message or (update.callback_query.message if update.callback_query else None)
        if target_msg:
            await target_msg.reply_text(f"{E.INFO} <b>Collection empty!</b>", parse_mode=ParseMode.HTML)
        return

    raw_characters = [c for c in user.get("characters", []) if isinstance(c, dict)]
    characters = [{**c, **(all_chars_map.get(str(c.get("id", ""))) or {})} for c in raw_characters]
    unique_chars = sorted(
        {str(c.get("id")): c for c in characters}.values(),
        key=lambda x: (str(x.get("category") or "Anime"), str(x.get("id") or "")),
    )
    counts = {}
    for c in characters:
        cid = str(c.get("id"))
        counts[cid] = counts.get(cid, 0) + 1

    per_page = 10
    total_pages = max(1, math.ceil(len(unique_chars) / per_page))
    page = 0 if page < 0 or page >= total_pages else page
    page_items = unique_chars[page * per_page : (page + 1) * per_page]

    msg_text = (
        f"{Msg.header(f'{_format_user_mention(user_id, target_user.first_name)} \\'s {E.COLLECTION} {F.HAREM}')}\n"
        f"<blockquote>{E.PAGE} Page {page + 1}/{total_pages} • {len(characters)} total</blockquote>\n"
    )
    for cat_name, grp in groupby(page_items, key=lambda x: str(x.get("category") or "Anime")):
        msg_text += f"\n{E.SPARKLE} <b>{escape(cat_name)}</b>\n"
        for c in grp:
            cid = str(c.get("id"))
            msg_text += f"{E.BULLET} <code>{escape(cid)}</code> • <b>{escape(str(c.get('name')))}</b> (x{counts.get(cid, 1)})\n"

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(
            f"{E.BACK} Prev", callback_data=CB.HAREM(page=str(page - 1), user_id=str(user_id)).pack()
        ))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(
            f"Next {E.NEXT}", callback_data=CB.HAREM(page=str(page + 1), user_id=str(user_id)).pack()
        ))
    kb = InlineKeyboardMarkup(
        ([nav] if nav else []) +
        [[InlineKeyboardButton(f"{E.INLINE} Inline Vault", switch_inline_query_current_chat=f"harem.{user_id}")]]
    )

    target_msg = update.message or (update.callback_query.message if update.callback_query else None)
    if target_msg:
        if edit:
            try:
                await target_msg.edit_caption(caption=msg_text, reply_markup=kb, parse_mode=ParseMode.HTML)
            except Exception:
                try:
                    await target_msg.edit_text(msg_text, reply_markup=kb, parse_mode=ParseMode.HTML)
                except Exception:
                    await _send_card_media(context.bot, target_msg.chat_id, characters[0], caption=msg_text, reply_markup=kb, parse_mode=ParseMode.HTML)
        else:
            await _send_card_media(context.bot, target_msg.chat_id, characters[0], caption=msg_text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def harem_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    data_parts = CB.HAREM.extract(query.data)
    page, user_id = int(data_parts["page"]), int(data_parts["user_id"])
    if query.from_user.id != user_id:
        await query.answer("Not your vault!", show_alert=True)
        return
    await query.answer()
    await harem(update, context, page, edit=True)


async def _show_leaderboard(target, users: list, edit: bool = False):
    ranked = sorted(users, key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
    medals = ["🥇", "🥈", "🥉"]
    lines = [Msg.header(FT.LEADERBOARD), ""]
    for i, u in enumerate(ranked):
        medal = medals[i] if i < 3 else E.BULLET
        lines.append(
            f"{medal} {_format_user_mention(u.get('id'), u.get('first_name') or 'Unknown')} — "
            f"<b>{len(u.get('characters', []))}</b> {E.COLLECTION}"
        )
    text = "\n".join(lines)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton(f"{E.BACK} {F.BACK}", callback_data=CB.MENU(action="home").pack())
    ]])
    if edit:
        await target.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    else:
        await target.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def leaderboard(update: Update, context: CallbackContext) -> None:
    async with storage_lock:
        users = list(get_data()["users"].values())
    await _show_leaderboard(update.message, users, edit=False)


async def stats(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    async with storage_lock:
        d = get_data()
    await update.message.reply_text(
        f"{Msg.header(FT.STATS)}\n\n"
        f"{E.BULLET} Users: <code>{len(d['users'])}</code>\n"
        f"{E.BULLET} Groups: <code>{len(d['groups'])}</code>\n"
        f"{E.BULLET} Cards: <code>{len(d['characters'])}</code>",
        parse_mode=ParseMode.HTML,
    )


async def ping(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    t0 = time.time()
    m = await update.message.reply_text("🏓 Pong!")
    await m.edit_text(f"🏓 Pong! <code>{round((time.time() - t0) * 1000, 2)}ms</code>", parse_mode=ParseMode.HTML)


# ==========================================
# Inline Query
# ==========================================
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
        # Inline search: query ပါရင် filter
        all_chars = list(data["characters"].values())
        if query:
            q_low = query.lower()
            chars = [c for c in all_chars if q_low in str(c.get("name", "")).lower()]
        else:
            chars = all_chars

    page_chars = chars[offset : offset + 50]
    results = []
    for idx, c in enumerate(page_chars):
        if not c.get("img_url"):
            continue
        cap = _build_viewer_card_caption(c, target_doc, target_name, viewer_id=target_uid)
        rid = f"{c['id']}_{offset}_{idx}"
        kind = _card_media_kind(c)
        if kind == "video":
            results.append(InlineQueryResultCachedVideo(id=rid, video_file_id=c["img_url"], title=str(c.get("name", "Card")), caption=cap, parse_mode=ParseMode.HTML))
        elif kind == "animation":
            results.append(InlineQueryResultCachedMpeg4Gif(id=rid, mpeg4_file_id=c["img_url"], caption=cap, parse_mode=ParseMode.HTML))
        else:
            results.append(InlineQueryResultCachedPhoto(id=rid, photo_file_id=c["img_url"], caption=cap, parse_mode=ParseMode.HTML))
    await update.inline_query.answer(results, next_offset=str(offset + len(page_chars)), cache_time=5)


# ==========================================
# Upload Wizard
# ==========================================
WRONG_FORMAT_TEXT = (
    f"{E.ERROR} <b>𝐖𝐫𝐨𝐧𝐠 𝐅𝐨𝐫𝐦𝐚𝐭</b>\n\n"
    f"📸 Photo / Video / GIF ကို <b>reply</b> လုပ်ပြီး ရေးပါ:\n"
    f"<code>/upload &lt;Name&gt;</code>\n\n"
    f"{E.INFO} ဥပမာ: <code>/upload Rem - Anime</code>"
)


def _category_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🏖️ Anime", callback_data=CB.UPLOAD(step="cat", choice="1").pack()),
            InlineKeyboardButton("🌸 Waifu", callback_data=CB.UPLOAD(step="cat", choice="2").pack()),
        ],
        [
            InlineKeyboardButton("⚡ Husbando", callback_data=CB.UPLOAD(step="cat", choice="3").pack()),
            InlineKeyboardButton("👥 Duo", callback_data=CB.UPLOAD(step="cat", choice="4").pack()),
        ],
        [
            InlineKeyboardButton("🎮 Game", callback_data=CB.UPLOAD(step="cat", choice="5").pack()),
            InlineKeyboardButton("✨ Custom", callback_data=CB.UPLOAD(step="cat", choice="6").pack()),
        ],
        [InlineKeyboardButton("✍️ Custom Category", callback_data=CB.UPLOAD(step="cat", choice="custom_text").pack())],
        [InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.UPLOAD(step="cat", choice="cancel").pack())],
    ])


def _rarity_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🌱 5⭐", callback_data=CB.UPLOAD(step="rar", choice="1").pack()),
            InlineKeyboardButton("🍀 10⭐", callback_data=CB.UPLOAD(step="rar", choice="2").pack()),
            InlineKeyboardButton("💎 25⭐", callback_data=CB.UPLOAD(step="rar", choice="3").pack()),
        ],
        [
            InlineKeyboardButton("🌙 100⭐", callback_data=CB.UPLOAD(step="rar", choice="4").pack()),
            InlineKeyboardButton("🔥 250⭐", callback_data=CB.UPLOAD(step="rar", choice="5").pack()),
            InlineKeyboardButton("⚜️ 500⭐", callback_data=CB.UPLOAD(step="rar", choice="6").pack()),
        ],
        [
            InlineKeyboardButton("🌌 1000⭐", callback_data=CB.UPLOAD(step="rar", choice="7").pack()),
            InlineKeyboardButton("👑 2000⭐", callback_data=CB.UPLOAD(step="rar", choice="8").pack()),
            InlineKeyboardButton("🌟 3000⭐", callback_data=CB.UPLOAD(step="rar", choice="9").pack()),
        ],
        [InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.UPLOAD(step="rar", choice="cancel").pack())],
    ])


def _type_picker_keyboard() -> InlineKeyboardMarkup:
    rows = []
    ordered_keys = [17] + list(range(1, 17))
    for i in range(0, len(ordered_keys), 3):
        rows.append([
            InlineKeyboardButton(
                f"{EVENT_MAPPING[k]['sign']} {EVENT_MAPPING[k]['name']}",
                callback_data=CB.UPLOAD(step="type", choice=str(k)).pack(),
            )
            for k in ordered_keys[i : i + 3]
        ])
    rows.append([InlineKeyboardButton("✍️ Custom Type", callback_data=CB.UPLOAD(step="type", choice="custom_text").pack())])
    rows.append([InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.UPLOAD(step="type", choice="cancel").pack())])
    return InlineKeyboardMarkup(rows)


def _edition_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("♾️ Unlimited", callback_data=CB.UPLOAD(step="ed", choice="unlimited").pack()),
            InlineKeyboardButton("🔒 Limited", callback_data=CB.UPLOAD(step="ed", choice="limited").pack()),
        ],
        [InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.UPLOAD(step="ed", choice="cancel").pack())],
    ])


def _owner_mode_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ First Grabber", callback_data=CB.UPLOAD(step="own", choice="first_grab").pack())],
        [InlineKeyboardButton("👤 Preset Owner (@username)", callback_data=CB.UPLOAD(step="own", choice="preset").pack())],
        [InlineKeyboardButton("🚫 None", callback_data=CB.UPLOAD(step="own", choice="none").pack())],
        [InlineKeyboardButton(f"{E.CANCEL} Cancel", callback_data=CB.UPLOAD(step="own", choice="cancel").pack())],
    ])


async def _publish_character_card(
    context: CallbackContext, reply_target, pending: dict,
    owner_mode: str = "none", owner_name: str = "",
    owner_username: str = "", owner_id=None,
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
        save_local_only(data)

    draft = {
        "id": char_id, "name": pending["name"],
        "anime": pending["category"], "category": pending["category"],
        "rarity": rarity, "event": event, "type": type_label,
        "media_kind": media_kind,
        "edition_mode": edition_mode, "edition_limit": clean_limit, "edition_claimed": 0,
        "owner_mode": owner_mode, "owner": clean_owner,
        "owner_username": clean_uname, "owner_id": owner_id,
        "date": datetime.now().strftime("%Y-%m-%d"),
    }
    caption = _build_channel_caption(draft)
    file_id = pending["file_id"]

    if media_kind == "video":
        sent_msg = await context.bot.send_video(chat_id=CARD_CHANNEL_ID, video=file_id, caption=caption, parse_mode=ParseMode.HTML, supports_streaming=True)
        stored_id = sent_msg.video.file_id if sent_msg.video else file_id
    elif media_kind == "animation":
        sent_msg = await context.bot.send_animation(chat_id=CARD_CHANNEL_ID, animation=file_id, caption=caption, parse_mode=ParseMode.HTML)
        stored_id = sent_msg.animation.file_id if sent_msg.animation else file_id
    else:
        sent_msg = await context.bot.send_photo(chat_id=CARD_CHANNEL_ID, photo=file_id, caption=caption, parse_mode=ParseMode.HTML)
        stored_id = sent_msg.photo[-1].file_id if sent_msg.photo else file_id

    character = {**draft, "img_url": stored_id, "message_id": sent_msg.message_id}
    async with storage_lock:
        data = get_data()
        data["characters"][char_id] = character
        save_local_only(data)

    await reply_target.reply_text(
        f"{Msg.header(FT.PUBLISHED)}\n\n"
        f"{Msg.card_line(E.ID, F.ID, char_id)}\n"
        f"{Msg.card_line(E.NAME, F.NAME, character['name'], mono=False)}\n"
        f"{Msg.card_line(E.MEDIA, F.MEDIA, media_kind)}\n"
        f"{Msg.card_line(E.EDITION, F.EDITION, _format_edition_label(character), mono=False)}",
        parse_mode=ParseMode.HTML,
    )


async def _handle_custom_upload_text(update: Update, context: CallbackContext, pending: dict) -> None:
    user_id = update.effective_user.id
    raw_val = update.message.text.strip()
    if not raw_val:
        return
    step = pending.get("awaiting")
    if step == "custom_category":
        pending["category"] = raw_val.replace("-", " ").title()
        pending["awaiting"] = None
        await update.message.reply_text(f"{E.RARITY} Choose <b>Rarity</b>:", parse_mode=ParseMode.HTML, reply_markup=_rarity_picker_keyboard())
    elif step == "custom_type":
        pending["type_value"] = raw_val.replace("-", " ").strip()
        pending["awaiting"] = None
        await update.message.reply_text(f"{E.EDITION} Choose <b>Edition</b>:", parse_mode=ParseMode.HTML, reply_markup=_edition_picker_keyboard())
    elif step == "edition_limit":
        if not raw_val.isdigit() or int(raw_val) <= 0:
            await update.message.reply_text(f"{E.ERROR} 1 ထက်ကြီးတဲ့ ဂဏန်းထည့်ပါ။", parse_mode=ParseMode.HTML)
            return
        pending["edition_limit"] = int(raw_val)
        pending["awaiting"] = None
        await update.message.reply_text(f"{E.OWNER} Choose <b>Owner</b> mode:", parse_mode=ParseMode.HTML, reply_markup=_owner_mode_picker_keyboard())
    elif step == "preset_owner":
        owner_uname = _normalize_owner_username(raw_val)
        if not owner_uname:
            await update.message.reply_text(f"{E.ERROR} Username ထည့်ပါ။", parse_mode=ParseMode.HTML)
            return
        pending_uploads.pop(user_id, None)
        _pending_upload_ts.pop(user_id, None)
        status_msg = await update.message.reply_text(f"{E.TIME} Uploading <b>{escape(pending['name'])}</b>...", parse_mode=ParseMode.HTML)
        await _publish_character_card(context, status_msg, pending, owner_mode="preset", owner_name=f"@{owner_uname}", owner_username=owner_uname)


async def upload(update: Update, context: CallbackContext) -> None:
    _cleanup_expired_pending()
    user_id = update.effective_user.id
    if not await is_admin_or_sudo(user_id):
        await update.message.reply_text(f"{E.LOCK} Ask My Admin...", parse_mode=ParseMode.HTML)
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
            "media_kind": media_kind, "file_id": file_id, "name": character_name,
            "category": "Anime", "rarity_num": 1, "type_value": 17,
            "edition_mode": "unlimited", "edition_limit": 0, "awaiting": None,
        }
        _pending_upload_ts[user_id] = time.time()
        await update.message.reply_text(
            f"{E.NAME} <b>{escape(character_name)}</b> (<code>{media_kind}</code>)\n"
            f"{E.CATEGORY} Choose <b>Category</b>:",
            parse_mode=ParseMode.HTML,
            reply_markup=_category_picker_keyboard(),
        )
        return
    await update.message.reply_text(WRONG_FORMAT_TEXT, parse_mode=ParseMode.HTML)


async def upload_callback(update: Update, context: CallbackContext) -> None:
    q = update.callback_query
    data_parts = CB.UPLOAD.extract(q.data)
    step, choice = data_parts["step"], data_parts["choice"]
    p = pending_uploads.get(q.from_user.id)

    if choice == "cancel":
        pending_uploads.pop(q.from_user.id, None)
        _pending_upload_ts.pop(q.from_user.id, None)
        await q.edit_message_text(f"{E.CANCEL} <b>{F.CANCELLED}</b>", parse_mode=ParseMode.HTML)
        return
    if not p:
        return

    if step == "cat":
        if choice == "custom_text":
            p["awaiting"] = "custom_category"
            await q.edit_message_text(f"{E.UPDATE} Send <b>Category</b>:", parse_mode=ParseMode.HTML)
            return
        p["category"] = CATEGORY_MAP.get(choice, "Anime")
        await q.edit_message_text(f"{E.RARITY} Choose <b>Rarity</b>:", parse_mode=ParseMode.HTML, reply_markup=_rarity_picker_keyboard())

    elif step == "rar":
        p["rarity_num"] = int(choice)
        await q.edit_message_text(f"{E.TYPE} Choose <b>Type</b>:", parse_mode=ParseMode.HTML, reply_markup=_type_picker_keyboard())

    elif step == "type":
        if choice == "custom_text":
            p["awaiting"] = "custom_type"
            await q.edit_message_text(f"{E.UPDATE} Send <b>Type</b>:", parse_mode=ParseMode.HTML)
            return
        p["type_value"] = int(choice)
        await q.edit_message_text(f"{E.EDITION} Choose <b>Edition</b>:", parse_mode=ParseMode.HTML, reply_markup=_edition_picker_keyboard())

    elif step == "ed":
        if choice == "limited":
            p["edition_mode"] = "limited"
            p["awaiting"] = "edition_limit"
            await q.edit_message_text(f"{E.LOCK} Limited အရေအတွက် ပို့ပေးပါ (ဥပမာ <code>5</code>):", parse_mode=ParseMode.HTML)
            return
        p["edition_mode"] = "unlimited"
        p["edition_limit"] = 0
        await q.edit_message_text(f"{E.OWNER} Choose <b>Owner</b> mode:", parse_mode=ParseMode.HTML, reply_markup=_owner_mode_picker_keyboard())

    elif step == "own":
        if choice == "preset":
            p["awaiting"] = "preset_owner"
            await q.edit_message_text(f"{E.UPDATE} Owner <code>@username</code> ပို့ပေးပါ:", parse_mode=ParseMode.HTML)
            return
        pending_uploads.pop(q.from_user.id, None)
        _pending_upload_ts.pop(q.from_user.id, None)
        status_msg = await q.edit_message_text(f"{E.TIME} Uploading <b>{escape(p['name'])}</b>...", parse_mode=ParseMode.HTML)
        await _publish_character_card(context, status_msg, p, owner_mode=choice)


async def delete(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) != 1:
        return
    async with storage_lock:
        data = get_data()
        char = data["characters"].pop(context.args[0], None)
        if char:
            save_local_only(data)
    await update.message.reply_text(
        f"{E.DELETE} <b>{F.DELETED}!</b>" if char else f"{E.ERROR} <b>Not found.</b>",
        parse_mode=ParseMode.HTML,
    )


async def update_character(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) < 3:
        return
    cid, field = context.args[0], context.args[1].lower()
    raw_val = " ".join(context.args[2:])
    char = None
    async with storage_lock:
        data = get_data()
        char = data["characters"].get(cid)
        if not char:
            await update.message.reply_text(_err("card_not_found"), parse_mode=ParseMode.HTML)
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
            await context.bot.edit_message_caption(
                chat_id=CARD_CHANNEL_ID, message_id=char["message_id"],
                caption=_build_channel_caption(char), parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass
    await update.message.reply_text(f"{E.SUCCESS} <b>{F.UPDATED}!</b>", parse_mode=ParseMode.HTML)


# ==========================================
# Error Handler
# ==========================================
async def error_handler(update: object, context: CallbackContext) -> None:
    LOGGER.error("Exception while handling update:", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                f"{E.ERROR} <b>{FT.ERROR}!</b>\nခေတ္တပြန်စမ်းပါ။",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass


# ==========================================
# Application Builder
# ==========================================
def build_application() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()

    # Start / Help / Menu
    app.add_handler(CommandHandler("start", start, block=False))
    app.add_handler(CommandHandler("help", help_command, block=False))
    app.add_handler(CallbackQueryHandler(lang_callback, pattern=f"^{CB.LANG.pattern}$", block=False))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern=f"^{CB.MENU.pattern}$", block=False))

    # Game
    app.add_handler(CommandHandler("grab", guess, block=False))
    app.add_handler(CommandHandler("w", reveal_character_name, block=False))

    # Economy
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
    app.add_handler(CallbackQueryHandler(sell_callback, pattern=f"^{CB.SELL.pattern}$", block=False))

    # Fav
    app.add_handler(CommandHandler("fav", fav))
    app.add_handler(CallbackQueryHandler(fav_callback, pattern=f"^{CB.FAV.pattern}$"))

    # Admin
    app.add_handler(CommandHandler("changetime", change_time, block=False))
    app.add_handler(CommandHandler("ctime", change_time_sudo, block=False))
    app.add_handler(CommandHandler("broadcast", broadcast, block=False))
    app.add_handler(CommandHandler("syncdata", sync_channel_command, block=False))
    app.add_handler(CommandHandler("delete", delete, block=False))
    app.add_handler(CommandHandler("update", update_character, block=False))

    # Check / Find / Search / Health
    app.add_handler(CommandHandler("check", check_character, block=False))
    app.add_handler(CallbackQueryHandler(check_callback, pattern=f"^{CB.CHECK.pattern}$", block=False))
    app.add_handler(CommandHandler("find", find_char_command, block=False))
    app.add_handler(CommandHandler("search", search_command, block=False))
    app.add_handler(CommandHandler("health", health_command, block=False))

    # Gift / Trade
    app.add_handler(CommandHandler("gift", handle_gift_command))
    app.add_handler(CallbackQueryHandler(gift_callback_query, pattern=f"^{CB.GIFT.pattern}$", block=False))
    app.add_handler(CommandHandler("trade", handle_trade_command, block=False))
    app.add_handler(CallbackQueryHandler(trade_callback_query, pattern=f"^{CB.TRADE.pattern}$", block=False))

    # Admin user management
    app.add_handler(CommandHandler("give", give_character_command))
    app.add_handler(CommandHandler("addsudo", add_sudo_command))
    app.add_handler(CommandHandler("sudoremove", remove_sudo_command))
    app.add_handler(CommandHandler("sudolist", sudo_list_command))
    app.add_handler(CommandHandler("transfer", transfer))
    app.add_handler(CallbackQueryHandler(transfer_confirm, pattern=f"^{CB.TRANSFER.pattern}$"))

    # Collection
    app.add_handler(CommandHandler(["myslave", "slaves", "harem"], harem, block=False))
    app.add_handler(CallbackQueryHandler(harem_callback, pattern=f"^{CB.HAREM.pattern}$", block=False))
    app.add_handler(CommandHandler("gstop", leaderboard, block=False))
    app.add_handler(CommandHandler("stats", stats, block=False))
    app.add_handler(CommandHandler("ping", ping))

    # Inline
    app.add_handler(InlineQueryHandler(inlinequery, block=False))

    # Upload
    app.add_handler(CommandHandler("upload", upload, block=False))
    app.add_handler(CallbackQueryHandler(upload_callback, pattern=f"^{CB.UPLOAD.pattern}$", block=False))

    # Message counter (last)
    app.add_handler(MessageHandler(tg_filters.ALL, message_counter, block=False))

    # Error handler
    app.add_error_handler(error_handler)

    return app


async def run_bot() -> None:
    global _save_task, _cleanup_task
    tg_app = build_application()
    await tg_app.initialize()
    await init_storage(tg_app.bot)
    await tg_app.start()
    await tg_app.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)

    backup_task = asyncio.create_task(_lifecycle_backup_worker())
    _save_task = asyncio.create_task(_save_worker())
    _cleanup_task = asyncio.create_task(_auto_cleanup_worker())

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        # Graceful shutdown
        backup_task.cancel()
        if _save_task:
            _save_task.cancel()
        if _cleanup_task:
            _cleanup_task.cancel()

        # Pending spawn timers cancel
        for entry in list(spawn_timers.values()):
            task = entry.get("task")
            if task and not task.done():
                task.cancel()
        spawn_timers.clear()

        # Final flush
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
