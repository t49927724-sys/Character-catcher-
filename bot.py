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
import urllib.request

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultPhoto,
    InputFile,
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
CHECKPOINT_SYNC_SECONDS = 5 * 3600          # 5 hours: upload new, then delete old
FINAL_FLUSH_SECONDS = 5 * 3600 + 50 * 60    # 5h 50m: final flush before 6h stop
SYNC_DELETE_OLD = True
CURRENCY_NAME = "🪙Gold Coin"
SPAWN_EXPIRE_SECONDS = 120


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
        try:
            u_copy["tokens"] = int(u_copy.get("tokens", 0) or 0)
        except (TypeError, ValueError):
            u_copy["tokens"] = 0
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
                LOGGER.info(f"Loaded bot data from DATA_CHANNEL_ID (msg_id={mid})")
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
                LOGGER.info(f"Restored backup from DATA_CHANNEL_ID (msg_id={mid})")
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

    all_uids = set(a["users"].keys()) | set(b["users"].keys())
    for uid in all_uids:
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

    all_gids = set(a["sent_characters"].keys()) | set(b["sent_characters"].keys())
    for gid in all_gids:
        comb = []
        for x in b["sent_characters"].get(gid, []) + a["sent_characters"].get(gid, []):
            sx = str(x)
            if sx not in comb:
                comb.append(sx)
        merged["sent_characters"][gid] = comb

    all_cids = set(a["message_counts"].keys()) | set(b["message_counts"].keys())
    for gid in all_cids:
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
            _write_local_file(_state_cache)
            LOGGER.info("Merged & restored bot_data.json from channel + local")
            return

        if channel_data is not None:
            _state_cache = channel_data
            _write_local_file(_state_cache)
            LOGGER.info("Restored bot_data.json from DATA_CHANNEL_ID")
            return

        if local_data is not None:
            _state_cache = local_data
            _write_local_file(_state_cache)
            LOGGER.info("Initialized storage from local bot_data.json")
            return

        _state_cache = _default_data()
        _write_local_file(_state_cache)
        LOGGER.info("Initialized clean bot_data.json")


def get_data() -> dict:
    global _state_cache
    if _state_cache is None:
        _state_cache = _read_local_file() or _default_data()
    return _state_cache


def save_local_only(data: dict) -> None:
    """Fast local save without touching DATA_CHANNEL_ID."""
    global _state_cache
    normalized = _normalize_data(data)
    _state_cache = normalized
    _write_local_file(normalized)


async def _push_snapshot_to_channel(snapshot: dict, label: str) -> bool:
    global _last_channel_message_id
    if not _bot_instance or not DATA_CHANNEL_ID:
        return False

    normalized = _normalize_data(snapshot)
    payload = json.dumps(normalized, ensure_ascii=False, indent=2).encode("utf-8")
    bio = io.BytesIO(payload)
    bio.name = DATA_FILE

    async with channel_sync_lock:
        old_msg_id = _last_channel_message_id
        sent = await _bot_instance.send_document(
            chat_id=DATA_CHANNEL_ID,
            document=bio,
            caption=(
                f"📦 <b>{label}</b>\n"
                f"• Users: <code>{len(normalized.get('users', {}))}</code>\n"
                f"• Groups: <code>{len(normalized.get('groups', {}))}</code>\n"
                f"• Cards: <code>{len(normalized.get('characters', {}))}</code>\n"
                f"• Seq: <code>{normalized.get('seq', 0)}</code>\n"
                f"• Updated: <code>{int(time.time())}</code>"
            ),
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
        snapshot = _normalize_data(
            json.loads(json.dumps(get_data(), ensure_ascii=False))
        )
        _write_local_file(snapshot)
    return await _push_snapshot_to_channel(snapshot, label=label)


async def _lifecycle_backup_worker() -> None:
    global _checkpoint_done, _final_flush_done
    try:
        while True:
            elapsed = time.time() - RUN_STARTED_AT

            if not _checkpoint_done and elapsed >= CHECKPOINT_SYNC_SECONDS:
                _checkpoint_done = True
                LOGGER.info("5h checkpoint reached: replacing DATA_CHANNEL_ID backup.")
                try:
                    await flush_channel_now("Bot Data Backup (5h Checkpoint)")
                except Exception as e:
                    LOGGER.warning(f"5h checkpoint backup failed: {e}")

            if not _final_flush_done and elapsed >= FINAL_FLUSH_SECONDS:
                _final_flush_done = True
                LOGGER.info("5h 50m final flush: saving latest data before stop.")
                try:
                    await flush_channel_now("Bot Data Backup (Final Flush)")
                except Exception as e:
                    LOGGER.warning(f"Final flush failed: {e}")
                return

            await asyncio.sleep(60)
    except asyncio.CancelledError:
        pass


# ==========================================
# Upload Options, Rarities, Editions & Formatting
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

BUY_REDEEM_TIERS = {
    "goldenmoon": {
        "label": "🌕 GOLDENMOON → 100 🪙Gold Coin",
        "name": "🌕 GOLDENMOON",
        "price": 100,
        "match": "goldenmoon",
    },
    "incredible": {
        "label": "🐦‍🔥 INCREDIBLE → 250 🪙Gold Coin",
        "name": "🐦‍🔥 INCREDIBLE",
        "price": 250,
        "match": "incredible",
    },
    "divine": {
        "label": "⚜️ DIVINE → 500 🪙Gold Coin",
        "name": "⚜️ DIVINE",
        "price": 500,
        "match": "divine",
    },
    "crossverse": {
        "label": "🦚 CROSSVERSE → 1000 🪙Gold Coin",
        "name": "🦚 CROSSVERSE",
        "price": 1000,
        "match": "crossverse",
    },
    "supreme": {
        "label": "🪞 SUPREME → 2000 🪙Gold Coin",
        "name": "🪞 SUPREME",
        "price": 2000,
        "match": "supreme",
    },
    "ultra": {
        "label": "🎞 ULTRA → 3000 🪙Gold Coin",
        "name": "🎞 ULTRA",
        "price": 3000,
        "match": "ultra",
    },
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


def get_card_price(character: dict) -> int:
    rarity_str = str(character.get("rarity") or "").lower()
    if "ultra" in rarity_str:
        return RARITY_PRICE_MAP["ultra"]
    if "supreme" in rarity_str:
        return RARITY_PRICE_MAP["supreme"]
    if "crossverse" in rarity_str:
        return RARITY_PRICE_MAP["crossverse"]
    if "divine" in rarity_str:
        return RARITY_PRICE_MAP["divine"]
    if "incredible" in rarity_str:
        return RARITY_PRICE_MAP["incredible"]
    if "goldenmoon" in rarity_str:
        return RARITY_PRICE_MAP["goldenmoon"]
    if "rare" in rarity_str:
        return RARITY_PRICE_MAP["rare"]
    if "uncommon" in rarity_str:
        return RARITY_PRICE_MAP["uncommon"]
    return RARITY_PRICE_MAP["common"]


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


def _normalize_card_meta(character: dict) -> dict:
    c = dict(character)
    mode = str(c.get("edition_mode") or "unlimited").lower()
    c["edition_mode"] = mode if mode in EDITION_MODES else "unlimited"

    o_mode = str(c.get("owner_mode") or "none").lower()
    c["owner_mode"] = o_mode if o_mode in OWNER_MODES else "none"

    c["owner"] = str(c.get("owner") or "").strip()
    return c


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


def _build_channel_caption(character: dict) -> str:
    c = _normalize_card_meta(character)
    char_id = str(c.get("id", ""))
    name = str(c.get("name", "Unknown"))
    category = str(c.get("category") or c.get("anime") or "Anime")
    rarity = str(c.get("rarity") or "🟤 COMMON")
    type_label = _format_type_label(c)
    price = get_card_price(c)
    edition_label = EDITION_MODES[c["edition_mode"]]
    owner_val = str(c.get("owner") or "").strip()
    date_val = str(c.get("date") or datetime.now().strftime("%Y-%m-%d"))

    lines = [
        f"🫧 <b>name ·</b> <code>{escape(name)}</code>",
        f"🏖️ <b>category ·</b> <code>{escape(category)}</code>",
        f"🐧 <b>id ·</b> <code>{escape(char_id)}</code>",
        f"🏆 <b>rarity ·</b> {escape(rarity)}",
        f"🧬 <b>type ·</b> {escape(type_label)}",
        f"🎟️ <b>edition ·</b> {escape(edition_label)}",
        f"💰 <b>price ·</b> <code>{price}</code> {CURRENCY_NAME}",
    ]
    if c.get("owner_mode") != "none" and owner_val:
        lines.append(f"👑 <b>owner ·</b> {escape(owner_val)}")
    lines.append(f"📅 <b>date ·</b> <code>{escape(date_val)}</code>")
    return "\n".join(lines)


def _build_viewer_card_caption(
    character: dict,
    viewer_doc: dict | None,
    viewer_name: str,
    viewer_id: int | str | None = None,
    header: str = "",
) -> str:
    c = _normalize_card_meta(character)
    char_id = str(c.get("id", ""))
    name = str(c.get("name", "Unknown"))
    category = str(c.get("category") or c.get("anime") or "Anime")
    rarity = str(c.get("rarity") or "🟤 COMMON")
    type_label = _format_type_label(c)
    price = get_card_price(c)
    edition_label = EDITION_MODES[c["edition_mode"]]

    owned_cnt = _count_user_card(viewer_doc, char_id)
    if owned_cnt > 0:
        owner_mention = _format_user_mention(viewer_id, viewer_name)
        owner_display = f"{owner_mention} (x{owned_cnt})"
    else:
        owner_display = "None"

    prefix = f"{header}\n\n" if header else ""
    return (
        f"{prefix}"
        f"🫧 <b>name ·</b> <code>{escape(name)}</code>\n"
        f"🏖️ <b>category ·</b> <code>{escape(category)}</code>\n"
        f"🐧 <b>id ·</b> <code>{escape(char_id)}</code>\n"
        f"🏆 <b>rarity ·</b> {escape(rarity)}\n"
        f"🧬 <b>type ·</b> {escape(type_label)}\n"
        f"🎟️ <b>edition ·</b> {escape(edition_label)}\n"
        f"💰 <b>price ·</b> <code>{price}</code> {CURRENCY_NAME}\n"
        f"🪷 <b>owner ·</b> {owner_display}"
    )


async def _refresh_channel_card_owner(bot, character: dict, owner_name: str) -> None:
    character["owner"] = (owner_name or "").strip()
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
            grabbed = bool(st.get("grabbed", False))
            return merged, grabbed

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
        data = get_data()
        return str(user_id) in data["sudo_users"]


async def get_user_lang(user_id: int) -> str:
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(user_id), {})
        lang = u_doc.get("lang", "my")
        return lang if lang in ("my", "en") else "my"


async def set_user_lang(user_id: int, lang: str) -> None:
    lang = "en" if lang == "en" else "my"
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            str(user_id),
            {
                "id": user_id,
                "first_name": "",
                "username": "",
                "tokens": 0,
                "characters": [],
                "favorites": [],
                "lang": lang,
            },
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
        in ("custom_category", "custom_type", "preset_owner")
    ):
        if await is_admin_or_sudo(user_id):
            await _handle_custom_upload_text(update, context, pending_up)
            return

    chat_id_int = update.effective_chat.id
    chat_id = str(chat_id_int)
    if chat_id not in locks:
        locks[chat_id] = asyncio.Lock()
    lock = locks[chat_id]

    should_spawn = False
    async with lock:
        async with storage_lock:
            data = get_data()
            group_info = data["groups"].get(chat_id, {})
            raw_freq = group_info.get("message_frequency", 100)
            message_frequency = (
                raw_freq if isinstance(raw_freq, int) and raw_freq > 0 else 100
            )

            if chat_id in last_user and last_user[chat_id]["user_id"] == user_id:
                last_user[chat_id]["count"] += 1
                if last_user[chat_id]["count"] >= 10:
                    if (
                        user_id in warned_users
                        and time.time() - warned_users[user_id] < 600
                    ):
                        return
                    await update.message.reply_text(
                        f"⚠️ 𝘿𝙤𝙣'𝙩 𝙎𝙥𝙖𝙢 {update.effective_user.first_name}...\n"
                        f"𝙔𝙤𝙪𝙧 𝙈𝙚𝙨𝙨𝙖𝙜𝙚𝙨 𝙒𝙞𝙡𝙡 𝙗𝙚 𝙞𝙜𝙣𝙤𝙧𝙚𝙙 𝙛𝙤𝙧 10 𝙈𝙞𝙣𝙪𝙩𝙚𝙨..."
                    )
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
                and str(c.get("edition_mode") or "unlimited").lower() != "limited"
            ]
            if not all_characters:
                return

            valid_ids = {
                str(c.get("id")) for c in all_characters if c.get("id") is not None
            }
            sent_map = data.setdefault("sent_characters", {})
            raw_sent = sent_map.get(chat_id_str, [])
            sent_list = [str(cid) for cid in raw_sent if str(cid) in valid_ids]

            sent_set = set(sent_list)
            available = [
                c for c in all_characters if str(c.get("id")) not in sent_set
            ]
            if not available:
                prev_last = sent_list[-1] if sent_list else None
                sent_list = [prev_last] if prev_last else []
                available = [
                    c for c in all_characters if str(c.get("id")) not in set(sent_list)
                ] or all_characters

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

        rarity_prefix = str(character.get("rarity") or "✨")[0]
        sent_msg = await context.bot.send_photo(
            chat_id=chat_id,
            photo=character["img_url"],
            caption=(
                f"***{rarity_prefix} ʟᴏᴏᴋ ᴀ ᴡᴀɪғᴜ ʜᴀꜱ ꜱᴘᴀᴡɴᴇᴅ !! "
                f"ᴍᴀᴋᴇ ʜᴇʀ ʏᴏᴜʀ'ꜱ ʙʏ ɢɪᴠɪɴɢ\n/grab 𝚆𝚊𝚒𝚏𝚞 𝚗𝚊𝚖𝚎***\n\n"
                f"⏳ *Expires in {SPAWN_EXPIRE_SECONDS}s*"
            ),
            parse_mode="Markdown",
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
            _expire_spawn_worker(
                context.bot, chat_id, sent_msg.message_id, current_spawn_id
            )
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
        await update.message.reply_text("Format: /grab <character name>")
        return

    if "()" in guess_text or "&" in guess_text:
        await update.message.reply_text("𝙉𝙖𝙝𝙝 𝙔𝙤𝙪 𝘾𝙖𝙣'𝙩 𝙪𝙨𝙚 𝙏𝙝𝙞𝙨 𝙏𝙮𝙥𝙚𝙨 𝙤𝙛 𝙬𝙤𝙧𝙙𝙨 ❌️")
        return

    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            char, grabbed = _get_active_spawn_for_chat(chat_id, data)
            if not char:
                last_characters.pop(chat_id, None)
                data.get("spawn_state", {}).pop(chat_id_str, None)
                save_local_only(data)
                await update.message.reply_text(
                    "⏳ ဒီကဒ်က အချိန်ကုန်သွားပြီ (သို့) မရှိတော့ပါ။"
                )
                return

            if grabbed:
                await update.message.reply_text(
                    "🚫 𝙒ᴀɪғᴜ ᴀʟʀᴇᴀᴅʏ ɢʀᴀʙʙᴇᴅ ʙʏ 𝙨ᴏᴍᴇᴏɴᴇ ᴇʟ𝙨ᴇ ⚡, 𝘽ᴇᴛᴛᴇʀ 𝙇ᴜᴄᴋ 𝙉ᴇ𝙭ᴛ 𝙏ɪᴍᴇ"
                )
                return

        char_name_tokens = [
            t for t in re.split(r"\s+", str(char.get("name", "")).lower()) if t
        ]
        guess_tokens = [t for t in re.split(r"\s+", guess_text) if t]

        is_match = (sorted(char_name_tokens) == sorted(guess_tokens)) or (
            len(guess_tokens) == 1 and guess_text in char_name_tokens
        )
        if not is_match:
            await update.message.reply_text("𝙋𝙡𝙚𝙖𝙨𝙚 𝙒𝙧𝙞𝙩𝙚 𝘾𝙤𝙧𝙧𝙚𝙘𝙩 𝙉𝙖𝙢𝙚... ❌️")
            return

        first_correct_guesses[chat_id] = user_id
        _cancel_spawn_timer(chat_id)

    reward_coins = get_card_price(char)
    clean_char = {
        k: v
        for k, v in char.items()
        if k not in ("_spawn_id", "_message_id", "_expires_at")
    }

    assign_channel_owner = None
    async with storage_lock:
        data = get_data()
        uid_key = str(user_id)
        u_doc = data["users"].get(uid_key)
        if not u_doc:
            u_doc = {
                "id": user_id,
                "first_name": user.first_name,
                "username": user.username,
                "tokens": 0,
                "characters": [],
                "favorites": [],
                "lang": "my",
            }
            data["users"][uid_key] = u_doc
        u_doc["first_name"] = user.first_name
        u_doc["username"] = user.username
        u_doc["tokens"] = int(u_doc.get("tokens", 0)) + reward_coins
        new_balance = u_doc["tokens"]
        u_doc.setdefault("characters", []).append(clean_char)

        stored_char = data["characters"].get(str(clean_char.get("id")))
        if isinstance(stored_char, dict):
            meta = _normalize_card_meta(stored_char)
            if meta["owner_mode"] == "first_grab" and not meta["owner"]:
                assign_channel_owner = user.first_name
                stored_char["owner"] = assign_channel_owner

        gu_key = f"{chat_id}:{user_id}"
        gu_doc = data["group_users"].get(
            gu_key,
            {
                "group_id": chat_id,
                "user_id": user_id,
                "first_name": user.first_name,
                "username": user.username,
                "count": 0,
            },
        )
        gu_doc["first_name"] = user.first_name
        gu_doc["username"] = user.username
        gu_doc["count"] = gu_doc.get("count", 0) + 1
        data["group_users"][gu_key] = gu_doc

        g_doc = data["groups"].get(
            chat_id_str,
            {
                "group_id": chat_id,
                "group_name": update.effective_chat.title,
                "count": 0,
                "message_frequency": 100,
            },
        )
        g_doc["group_name"] = update.effective_chat.title
        g_doc["count"] = g_doc.get("count", 0) + 1
        data["groups"][chat_id_str] = g_doc

        st = data.setdefault("spawn_state", {}).get(chat_id_str)
        if isinstance(st, dict):
            st["grabbed"] = True
            st["grabbed_by"] = user_id

        save_local_only(data)

    if assign_channel_owner:
        await _refresh_channel_card_owner(context.bot, clean_char, assign_channel_owner)

    cid_str = str(clean_char["id"])
    keyboard = [
        [
            InlineKeyboardButton(
                "🪼 ʜᴀʀᴇᴍ", switch_inline_query_current_chat=f"harem.{user_id}"
            ),
            InlineKeyboardButton("🏆 Top 10", callback_data="menu:top"),
        ],
        [
            InlineKeyboardButton(
                f"💰 Sell (+{reward_coins} 🪙)",
                callback_data=f"sell_ask:{cid_str}:{user_id}",
            )
        ],
    ]
    rarity_str = str(clean_char.get("rarity") or "🟤 COMMON")
    cat_str = str(clean_char.get("category") or clean_char.get("anime") or "Anime")
    type_str = _format_type_label(clean_char)
    await update.message.reply_text(
        f"{mention_html(user_id, user.first_name)} "
        f"Congratulations 🎊 You grabbed a new Waifu !!✅\n\n"
        f'🫧 𝙉𝙖𝙢𝙚: <code>{escape(str(clean_char["name"]))}</code> \n'
        f"🏖️ 𝘾𝙖𝙩𝙚𝙜𝙤𝙧𝙮: <code>{escape(cat_str)}</code> \n"
        f"🏆 𝙍𝙖𝙧𝙞𝙩𝙮: {escape(rarity_str)}\n"
        f"🧬 𝙏𝙮𝙥𝙚: <code>{escape(type_str)}</code>\n"
        f"💰 𝙍𝙚𝙬𝙖𝙧𝙙: <code>+{reward_coins}</code> {CURRENCY_NAME}\n"
        f"💳 𝘽𝙖𝙡𝙖𝙣𝙘𝙚: <code>{new_balance}</code> {CURRENCY_NAME}\n\n"
        f"✧⁠ Character successfully added in your harem",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def balance_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(user.id), {})
        coins = int(u_doc.get("tokens", 0))
    await update.message.reply_text(
        f"💳 {mention_html(user.id, user.first_name)}'s Balance:\n"
        f"• <code>{coins}</code> {CURRENCY_NAME}",
        parse_mode="HTML",
    )


async def sell_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    action = parts[0]
    cid = parts[1]
    owner_id = int(parts[2])

    if query.from_user.id != owner_id:
        await query.answer("ဒီကဒ်ကို ဖမ်းခဲ့တဲ့သူပဲ ရောင်းလို့ရပါမယ်!", show_alert=True)
        return

    if action == "sell_cancel":
        await query.answer("Cancelled")
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🪼 ʜᴀʀᴇᴍ",
                        switch_inline_query_current_chat=f"harem.{owner_id}",
                    ),
                    InlineKeyboardButton("🏆 Top 10", callback_data="menu:top"),
                ]
            ]
        )
        await query.edit_message_reply_markup(reply_markup=kb)
        return

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(owner_id))
        if not u_doc:
            await query.answer("User data not found.", show_alert=True)
            return

        chars_list = u_doc.get("characters", [])
        match_idx = next(
            (
                i
                for i, c in enumerate(chars_list)
                if isinstance(c, dict) and str(c.get("id")) == str(cid)
            ),
            None,
        )
        if match_idx is None:
            await query.answer("ဒီကဒ်ကို သင့် Vault ထဲမှာ မတွေ့တော့ပါ။", show_alert=True)
            return

        target_char = chars_list[match_idx]
        sell_price = get_card_price(target_char)

        if action == "sell_ask":
            await query.answer()
            kb = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            f"✅ Confirm Sell (+{sell_price} 🪙)",
                            callback_data=f"sell_ok:{cid}:{owner_id}",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            "❌ Cancel",
                            callback_data=f"sell_cancel:{cid}:{owner_id}",
                        )
                    ],
                ]
            )
            await query.edit_message_reply_markup(reply_markup=kb)
            return

        if action == "sell_ok":
            chars_list.pop(match_idx)
            u_doc["tokens"] = int(u_doc.get("tokens", 0)) + sell_price
            new_bal = u_doc["tokens"]
            save_local_only(data)

    await query.answer(f"Sold for +{sell_price} {CURRENCY_NAME}!", show_alert=True)
    await query.edit_message_text(
        f"💸 <b>Sold Successfully!</b>\n\n"
        f"• Card: <code>{escape(str(target_char.get('name', 'Unknown')))}</code> "
        f"(ID: <code>{escape(str(cid))}</code>)\n"
        f"• Received: <code>+{sell_price}</code> {CURRENCY_NAME}\n"
        f"• New Balance: <code>{new_bal}</code> {CURRENCY_NAME}",
        parse_mode="HTML",
    )


def _buy_menu_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    BUY_REDEEM_TIERS["goldenmoon"]["label"],
                    callback_data=f"redeem_ask:goldenmoon:{user_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    BUY_REDEEM_TIERS["incredible"]["label"],
                    callback_data=f"redeem_ask:incredible:{user_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    BUY_REDEEM_TIERS["divine"]["label"],
                    callback_data=f"redeem_ask:divine:{user_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    BUY_REDEEM_TIERS["crossverse"]["label"],
                    callback_data=f"redeem_ask:crossverse:{user_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    BUY_REDEEM_TIERS["supreme"]["label"],
                    callback_data=f"redeem_ask:supreme:{user_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    BUY_REDEEM_TIERS["ultra"]["label"],
                    callback_data=f"redeem_ask:ultra:{user_id}",
                )
            ],
        ]
    )


async def buy_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    text = (
        "<b>🛒 Redeem Shop</b>\n\n"
        "ဝယ်ယူလိုတဲ့ Rarity ခလုပ်ကို ရွေးပါ။\n"
        "ဝယ်ယူပြီးရင် ရွေးထားတဲ့ Rarity ထဲက <b>Unlimited</b> ကဒ်တစ်ခုကို <b>Random (Redeem)</b> ရရှိပါမယ်။"
    )
    await update.message.reply_text(
        text,
        parse_mode="HTML",
        reply_markup=_buy_menu_keyboard(user.id),
    )


async def redeem_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    parts = query.data.split(":")
    action = parts[0]
    tier_key = parts[1]
    buyer_id = int(parts[2])

    if query.from_user.id != buyer_id:
        await query.answer("ဒါက သင့်အတွက် မဟုတ်ပါ!", show_alert=True)
        return

    if action == "redeem_cancel":
        await query.answer("Cancelled")
        text = (
            "<b>🛒 Redeem Shop</b>\n\n"
            "ဝယ်ယူလိုတဲ့ Rarity ခလုပ်ကို ရွေးပါ။\n"
            "ဝယ်ယူပြီးရင် ရွေးထားတဲ့ Rarity ထဲက <b>Unlimited</b> ကဒ်တစ်ခုကို <b>Random (Redeem)</b> ရရှိပါမယ်။"
        )
        await query.edit_message_text(
            text,
            parse_mode="HTML",
            reply_markup=_buy_menu_keyboard(buyer_id),
        )
        return

    tier = BUY_REDEEM_TIERS.get(tier_key)
    if not tier:
        await query.answer("Invalid tier.", show_alert=True)
        return

    price = tier["price"]
    match_word = tier["match"]

    if action == "redeem_ask":
        await query.answer()
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        f"✅ Redeem ({price} 🪙)",
                        callback_data=f"redeem_ok:{tier_key}:{buyer_id}",
                    ),
                    InlineKeyboardButton(
                        "❌ Back",
                        callback_data=f"redeem_cancel:{tier_key}:{buyer_id}",
                    ),
                ]
            ]
        )
        await query.edit_message_text(
            f"🎁 <b>Confirm Redeem</b>\n\n"
            f"• Rarity: {escape(tier['name'])}\n"
            f"• Cost: <code>{price}</code> {CURRENCY_NAME}\n\n"
            f"ဒီ Rarity ထဲက <b>Unlimited</b> ကဒ်တစ်ခုကို <b>Random (Redeem)</b> ရရှိပါမယ်။",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    if action == "redeem_ok":
        async with storage_lock:
            data = get_data()
            pool = [
                c
                for c in data.get("characters", {}).values()
                if match_word in str(c.get("rarity") or "").lower()
                and str(c.get("edition_mode") or "unlimited").lower() != "limited"
            ]
            if not pool:
                await query.answer(
                    f"{tier['name']} Unlimited ကဒ် မရှိသေးပါ။", show_alert=True
                )
                return

            u_doc = data["users"].setdefault(
                str(buyer_id),
                {
                    "id": buyer_id,
                    "first_name": query.from_user.first_name,
                    "username": query.from_user.username,
                    "tokens": 0,
                    "characters": [],
                    "favorites": [],
                    "lang": "my",
                },
            )
            bal = int(u_doc.get("tokens", 0))
            if bal < price:
                await query.answer(
                    f"{CURRENCY_NAME} မလုံလောက်ပါ! ({bal}/{price})", show_alert=True
                )
                return

            won_char = random.choice(pool)
            u_doc["tokens"] = bal - price
            new_bal = u_doc["tokens"]
            u_doc.setdefault("characters", []).append(won_char)
            save_local_only(data)

        await query.answer("Redeem Successful!", show_alert=True)

        cat_str = won_char.get("category") or won_char.get("anime") or "Anime"
        rarity_str = won_char.get("rarity") or tier["name"]
        type_str = _format_type_label(won_char)
        caption = (
            f"🎉 <b>Redeem Successful!</b>\n\n"
            f"🫧 <b>Name:</b> <code>{escape(str(won_char.get('name', 'Unknown')))}</code>\n"
            f"🏖️ <b>Category:</b> <code>{escape(cat_str)}</code>\n"
            f"🆔 <b>ID:</b> <code>{escape(str(won_char.get('id', '')))}</code>\n"
            f"🏆 <b>Rarity:</b> {escape(rarity_str)}\n"
            f"🧬 <b>Type:</b> <code>{escape(type_str)}</code>\n"
            f"💰 <b>Paid:</b> <code>-{price}</code> {CURRENCY_NAME}\n"
            f"💳 <b>New Balance:</b> <code>{new_bal}</code> {CURRENCY_NAME}"
        )
        try:
            await query.message.delete()
        except Exception:
            pass
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=won_char["img_url"],
            caption=caption,
            parse_mode="HTML",
        )


async def reveal_character_name(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id

    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            character, grabbed = _get_active_spawn_for_chat(chat_id, data)

    if not character:
        await update.message.reply_text(
            "❌ ʟᴀᴛᴇꜱᴛ ꜱᴘᴀᴡɴ ᴡᴀɪꜰᴜ ɴᴏᴛ ꜰᴏᴜɴᴅ ɪɴ ᴛʜɪꜱ ᴄʜᴀᴛ."
        )
        return

    if grabbed:
        await update.message.reply_text(
            "🚫 ᴛʜɪꜱ ᴡᴀɪꜰᴜ ʜᴀꜱ ᴀʟʀᴇᴀᴅʏ ʙᴇᴇɴ ɢʀᴀʙʙᴇᴅ."
        )
        return

    safe_name = escape(str(character["name"]))
    safe_cat = escape(
        str(character.get("category") or character.get("anime") or "Anime")
    )

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "⚡ Grab Now", switch_inline_query_current_chat=""
                )
            ]
        ]
    )
    await update.message.reply_text(
        f"🫧 <b>𝗡𝗮𝗺𝗲:</b> <code>{safe_name}</code>\n"
        f"🏖️ <b>𝗖𝗮𝘁𝗲𝗴𝗼𝗿𝘆:</b> <code>{safe_cat}</code>\n"
        f"📋 <b>𝗖𝗼𝗽𝘆 & 𝗚𝗿𝗮𝗯:</b> <code>/grab {safe_name}</code>",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


# ==========================================
# Start, Bilingual Toggle, Add Group & Help
# ==========================================
START_TEXT_MY = (
    "<b>𝐓ᴏᴍ</b> ✨\n"
    "━━━━━━━━━━━━━━━\n"
    "<b>Anime ကမ္ဘာကြီးက သင့်ကို စောင့်ကြိုနေပါတယ်</b>\n\n"
    "• ဇာတ်ကောင်များ ကျပန်းပေါ်လာပါမည်။\n"
    "• အခြားသူများမလုပ်မီ သင့်စိတ်ကြိုက် waifus နှင့် "
    "ခင်ပွန်းဖြစ်သူများကို ဖမ်းပြီး စုဆောင်းပါ။\n"
    "• ကိုယ်ပိုင်စုဆောင်းမှုကို တည်ဆောက်ပါ၊ အခြားကစားသမားများနှင့် "
    "ယှဉ်ပြိုင်ပြီး ထိပ်တန်းမှာ တက်လှမ်းပါ။\n\n"
    "<blockquote><b>စုဆောင်းပါ • ရယူပါ • ယှဉ်ပြိုင်ပါ</b></blockquote>"
)

START_TEXT_EN = (
    "<b>𝐓ᴏᴍ</b> ✨\n"
    "━━━━━━━━━━━━━━━\n"
    "<b>The Anime world is waiting for you.</b>\n\n"
    "• Characters will appear randomly.\n"
    "• Catch and collect your favorite waifus and "
    "husbandos before others do.\n"
    "• Build your own collection, compete with other "
    "players, and rise to the top.\n\n"
    "<blockquote><b>Collect • Grab • Compete</b></blockquote>"
)


def _add_group_url(bot_username: str | None) -> str:
    uname = (bot_username or "").lstrip("@")
    if uname:
        return f"https://t.me/{uname}?startgroup=true"
    return "https://t.me/"


def _start_text_and_keyboard(
    lang: str,
    is_privileged: bool,
    bot_username: str | None,
) -> tuple[str, InlineKeyboardMarkup]:
    group_url = _add_group_url(bot_username)

    if lang == "en":
        text = START_TEXT_EN
        lang_btn = InlineKeyboardButton("🇲🇾 MY", callback_data="lang:my")
    else:
        text = START_TEXT_MY
        lang_btn = InlineKeyboardButton("🇬🇧 EN", callback_data="lang:en")

    rows = [
        [
            InlineKeyboardButton("➕ Add to Group", url=group_url),
            InlineKeyboardButton("📖 Help", callback_data="menu:help"),
        ],
        [
            lang_btn,
            InlineKeyboardButton("📦 Collection", callback_data="menu:harem"),
        ],
    ]

    if is_privileged:
        rows.append(
            [
                InlineKeyboardButton("🛠 Admin", callback_data="menu:admin"),
                InlineKeyboardButton("☁️ Sync", callback_data="menu:sync"),
            ]
        )

    return text, InlineKeyboardMarkup(rows)


def _help_text(is_privileged: bool) -> str:
    msg = (
        "<b>📖 Help &amp; Commands</b>\n\n"
        "• <code>/start</code> — Start menu\n"
        "• <code>/grab &lt;name&gt;</code> — Grab character (+🪙Gold Coin)\n"
        "• <code>/buy</code> — Redeem random Unlimited card with 🪙Gold Coin\n"
        "• <code>/balance</code> — Check 🪙Gold Coin balance\n"
        "• <code>/w</code> — Current spawn name\n"
        "• <code>/harem</code> — Your vault collection\n"
        "• <code>/fav &lt;id&gt;</code> &amp; <code>/gstop</code> — Favorite &amp; Top 10\n"
        "• <code>/gift &lt;id&gt;</code> &amp; <code>/trade &lt;id1&gt; &lt;id2&gt;</code> — Gift/Trade\n"
        "• <code>/check &lt;id&gt;</code> &amp; <code>/find &lt;name&gt;</code> — Card lookup\n"
        "• <code>/changetime &lt;100-10000&gt;</code> — Spawn interval"
    )
    if is_privileged:
        msg += (
            "\n\n<b>Admin / Sudo:</b>\n"
            "• Reply photo + <code>/upload &lt;Name&gt;</code>\n"
            "• <code>/delete &lt;id&gt;</code>, <code>/update</code>, <code>/give &lt;id&gt;</code>, <code>/transfer</code>\n"
            "• <code>/addsudo</code>, <code>/sudoremove</code>, <code>/sudolist</code>, <code>/broadcast</code>, <code>/syncdata</code>, <code>/stats</code>, <code>/ping</code>"
        )
    return msg


async def start(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    uid_key = str(user.id)

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(uid_key)
        if not u_doc:
            data["users"][uid_key] = {
                "id": user.id,
                "first_name": user.first_name,
                "username": user.username,
                "tokens": 0,
                "characters": [],
                "favorites": [],
                "lang": "my",
            }
        else:
            u_doc["first_name"] = user.first_name
            u_doc["username"] = user.username
            u_doc.setdefault("lang", "my")
            u_doc.setdefault("tokens", 0)
        save_local_only(data)

    lang = await get_user_lang(user.id)
    privileged = await is_admin_or_sudo(user.id)
    text, kb = _start_text_and_keyboard(lang, privileged, context.bot.username)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def help_command(update: Update, context: CallbackContext) -> None:
    privileged = await is_admin_or_sudo(update.effective_user.id)
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]]
    )
    await update.message.reply_text(
        _help_text(privileged), parse_mode="HTML", reply_markup=kb
    )


async def lang_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user = query.from_user
    new_lang = query.data.split(":", 1)[1]
    await set_user_lang(user.id, new_lang)
    await query.answer("English" if new_lang == "en" else "Myanmar")
    privileged = await is_admin_or_sudo(user.id)
    text, kb = _start_text_and_keyboard(new_lang, privileged, context.bot.username)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)


async def menu_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user = query.from_user
    action = query.data.split(":", 1)[1]
    lang = await get_user_lang(user.id)
    privileged = await is_admin_or_sudo(user.id)

    if action == "home":
        await query.answer()
        text, kb = _start_text_and_keyboard(lang, privileged, context.bot.username)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
    elif action == "help":
        await query.answer()
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]]
        )
        await query.edit_message_text(
            _help_text(privileged), parse_mode="HTML", reply_markup=kb
        )
    elif action == "top":
        await query.answer()
        async with storage_lock:
            data = get_data()
            users = list(data["users"].values())
        ranked = sorted(
            users, key=lambda u: len(u.get("characters", [])), reverse=True
        )[:10]
        lines = ["<b>🏆 Top 10 Collectors:</b>\n───────────────────"]
        for i, u in enumerate(ranked, start=1):
            uid = u.get("id") or u.get("user_id")
            raw_name = str(u.get("first_name") or u.get("username") or "Unknown")
            cnt = len(u.get("characters", []))
            lines.append(f"{i}. {_format_user_mention(uid, raw_name)} - <b>{cnt}</b>")
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]]
        )
        await query.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)
    elif action == "harem":
        await query.answer()
        await harem(update, context, page=0, edit=False)
    elif action == "admin":
        if not privileged:
            await query.answer("Admin / Sudo only!", show_alert=True)
            return
        await query.answer()
        async with storage_lock:
            data = get_data()
            u_cnt = len(data["users"])
            g_cnt = len(data["groups"])
            c_cnt = len(data["characters"])
        admin_text = (
            f"<b>🛠 Admin Panel</b>\n\n"
            f"• Users: <code>{u_cnt}</code>\n"
            f"• Groups: <code>{g_cnt}</code>\n"
            f"• Cards: <code>{c_cnt}</code>"
        )
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("☁️ Sync", callback_data="menu:sync"),
                    InlineKeyboardButton("⬅️ Back", callback_data="menu:home"),
                ]
            ]
        )
        await query.edit_message_text(admin_text, parse_mode="HTML", reply_markup=kb)
    elif action == "sync":
        if int(user.id) != int(ADMIN_ID):
            await query.answer("Main Admin only!", show_alert=True)
            return
        ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
        if ok:
            await query.answer("✅ Synced!", show_alert=True)
        else:
            await query.answer("⚠️ Local only.", show_alert=True)


async def fav(update: Update, context: CallbackContext) -> None:
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("𝙋𝙡𝙚𝙖𝙨𝙚 𝙥𝙧𝙤𝙫𝙞𝙙𝙚 𝙒𝘼𝙄𝙁𝙐 𝙞𝙙...")
        return

    character_id = context.args[0]
    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(user_id))

    if not user:
        await update.message.reply_text("𝙔𝙤𝙪 𝙝𝙖𝙫𝙚 𝙣𝙤𝙩 𝙂𝙤𝙩 𝘼𝙣𝙮 𝙒𝘼𝙄𝙁𝙐 𝙮𝙚𝙩...")
        return

    character = next(
        (c for c in user.get("characters", []) if c.get("id") == character_id), None
    )
    if not character:
        await update.message.reply_text("𝙏𝙝𝙞𝙨 𝙒𝘼𝙄𝙁𝙐 𝙞𝙨 𝙉𝙤𝙩 𝙄𝙣 𝙮𝙤𝙪𝙧 𝙒𝘼𝙄𝙁𝙐 𝙡𝙞𝙨𝙩")
        return

    buttons = [
        [
            InlineKeyboardButton("Yes", callback_data=f"yes_{character_id}"),
            InlineKeyboardButton("No", callback_data=f"no_{character_id}"),
        ]
    ]
    cat_label = character.get("category") or character.get("anime") or "Anime"
    await update.message.reply_photo(
        photo=character["img_url"],
        caption=(
            f"<b>Do you want to make this waifu your favorite..!</b>\n"
            f"↬ <code>{escape(character['name'])}</code> <code>({escape(cat_label)})</code>"
        ),
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML",
    )


async def handle_yes(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    await query.answer()
    character_id = query.data.split("_")[1]
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            str(query.from_user.id), {"id": query.from_user.id}
        )
        u_doc["favorites"] = [character_id]
        save_local_only(data)
    await query.edit_message_caption(caption="Waifu marked as favorite!")


async def handle_no(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    await query.answer("Okay, no worries!")
    await query.edit_message_caption(caption="Action canceled.")


# ==========================================
# Time, Broadcast & Manual Channel Sync
# ==========================================
async def change_time(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    chat = update.effective_chat
    try:
        member = await chat.get_member(user.id)
        if member.status not in ("administrator", "creator") and int(user.id) != int(
            ADMIN_ID
        ):
            await update.message.reply_text(
                "You do not have permission to use this command."
            )
            return

        if len(context.args) != 1:
            await update.message.reply_text("Format: /changetime <100-10000>")
            return

        new_frequency = int(context.args[0])
        if new_frequency < 100 or new_frequency > 10000:
            await update.message.reply_text("Use a number between 100 and 10000.")
            return

        async with storage_lock:
            data = get_data()
            g_doc = data["groups"].setdefault(
                str(chat.id),
                {"group_id": chat.id, "group_name": chat.title, "count": 0},
            )
            g_doc["message_frequency"] = new_frequency
            save_local_only(data)

        await update.message.reply_text(
            f"Successfully changed spawn frequency to every {new_frequency} messages."
        )
    except Exception:
        await update.message.reply_text("Failed to change spawn frequency.")


async def change_time_sudo(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You do not have permission to use this command.")
        return
    if len(context.args) != 1:
        await update.message.reply_text("Format: /ctime <number>")
        return

    new_frequency = int(context.args[0])
    chat = update.effective_chat
    async with storage_lock:
        data = get_data()
        g_doc = data["groups"].setdefault(
            str(chat.id),
            {"group_id": chat.id, "group_name": chat.title, "count": 0},
        )
        g_doc["message_frequency"] = new_frequency
        save_local_only(data)

    await update.message.reply_text(
        f"Successfully changed spawn frequency to every {new_frequency} messages."
    )


async def broadcast(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return

    message_to_broadcast = update.message.reply_to_message
    if message_to_broadcast is None:
        await update.message.reply_text("Reply to a message to broadcast.")
        return

    async with storage_lock:
        data = get_data()
        group_ids = [g.get("group_id") for g in data["groups"].values()]
        user_ids = [u.get("id") for u in data["users"].values()]

    targets = {cid for cid in (group_ids + user_ids) if cid is not None}
    failed_sends = 0
    for chat_id in targets:
        try:
            await context.bot.forward_message(
                chat_id=chat_id,
                from_chat_id=message_to_broadcast.chat_id,
                message_id=message_to_broadcast.message_id,
            )
        except Exception:
            failed_sends += 1

    await update.message.reply_text(
        f"Broadcast complete. Failed to send to {failed_sends} chats/users."
    )


async def sync_channel_command(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
    if ok:
        await update.message.reply_text("✅ Data synced to DATA_CHANNEL_ID.")
    else:
        await update.message.reply_text("⚠️ Saved locally.")


# ==========================================
# Check & Find
# ==========================================
async def check_character(update: Update, context: CallbackContext) -> None:
    if len(context.args) != 1:
        await update.message.reply_text("Format: /check <character_id>")
        return

    cid = context.args[0]
    async with storage_lock:
        data = get_data()
        character = data["characters"].get(cid)
        viewer_doc = data["users"].get(str(update.effective_user.id))

    if not character:
        await update.message.reply_text("Wrong id.")
        return

    owned_cnt = _count_user_card(viewer_doc, cid)
    response_message = _build_viewer_card_caption(
        character,
        viewer_doc,
        update.effective_user.first_name,
        viewer_id=update.effective_user.id,
    )

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Your Copies",
                    callback_data=f"slaves_{character['id']}_{owned_cnt}",
                )
            ]
        ]
    )

    await context.bot.send_photo(
        chat_id=update.effective_chat.id,
        photo=character["img_url"],
        caption=response_message,
        parse_mode="HTML",
        reply_markup=keyboard,
    )


async def handle_callback_query(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    parts = query.data.split("_")
    if parts[0] == "slaves" and len(parts) >= 3:
        await query.answer(f"🪷 Your Copies : {parts[2]}x.", show_alert=True)


async def find_char_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text("Format: /find <name>")
        return

    search_query = " ".join(context.args).replace("-", " ").lower()
    async with storage_lock:
        data = get_data()
        viewer_doc = data["users"].get(str(update.effective_user.id))
        found = [
            c
            for c in data["characters"].values()
            if search_query in c.get("name", "").lower()
        ]

    if found:
        lines = []
        for c in found[:10]:
            owned_cnt = _count_user_card(viewer_doc, str(c["id"]))
            ed_label = EDITION_MODES[
                str(c.get("edition_mode") or "unlimited").lower()
                if str(c.get("edition_mode") or "unlimited").lower() in EDITION_MODES
                else "unlimited"
            ]
            lines.append(
                f"• <code>{escape(str(c['id']))}</code> — <b>{escape(c['name'])}</b> | "
                f"{ed_label} | 💰 <code>{get_card_price(c)}</code> | x{owned_cnt}"
            )
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
    else:
        await update.message.reply_text("No character found.")


# ==========================================
# Gift, Trade, Give, Transfer & Sudo
# ==========================================
async def handle_gift_command(update: Update, context: CallbackContext):
    message = update.message
    sender_id = message.from_user.id

    if not message.reply_to_message:
        await message.reply_html(
            "<b>You need to reply to a user's message to gift a character!</b>"
        )
        return

    receiver = message.reply_to_message.from_user
    if sender_id == receiver.id:
        await message.reply_html("<b>You can't gift a character to yourself!</b>")
        return

    if len(context.args) != 1:
        await message.reply_html("<b>You need to provide a character ID!</b>")
        return

    character_id = context.args[0]
    async with storage_lock:
        data = get_data()
        sender = data["users"].get(str(sender_id))

    character = next(
        (
            c
            for c in (sender or {}).get("characters", [])
            if isinstance(c, dict) and c.get("id") == character_id
        ),
        None,
    )

    if not character:
        await message.reply_text("You don't have this character in your collection!")
        return

    if sender_id in pending_gifts:
        await message.reply_html(
            "<b>You already have a pending gift. Confirm or cancel it first.</b>"
        )
        return

    pending_gifts[sender_id] = {
        "character": character,
        "receiver_id": receiver.id,
        "receiver_username": receiver.username,
        "receiver_first_name": receiver.first_name,
    }

    caption = (
        f"<b>Do you really want to gift this character to {mention_html(receiver.id, receiver.first_name)}?</b>\n"
        f"<b>Name: {escape(character['name'])}</b>\n"
        f"<b>ID: {escape(str(character['id']))}</b>\n"
        f"<b>Rarity: {escape(character.get('rarity', ''))}</b>"
    )
    keyboard = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Confirm ✅", callback_data="confirm_gift")],
            [InlineKeyboardButton("Cancel ❌", callback_data="cancel_gift")],
        ]
    )
    await message.reply_text(caption, reply_markup=keyboard, parse_mode="HTML")


async def gift_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    sender_id = query.from_user.id

    if sender_id not in pending_gifts:
        await query.answer("No pending gift found.", show_alert=True)
        return

    gift = pending_gifts[sender_id]
    receiver_id = gift["receiver_id"]

    if query.data == "confirm_gift":
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(
                str(sender_id), {"id": sender_id, "characters": []}
            )
            r_doc = data["users"].setdefault(
                str(receiver_id),
                {
                    "id": receiver_id,
                    "username": gift["receiver_username"],
                    "first_name": gift["receiver_first_name"],
                    "tokens": 0,
                    "characters": [],
                },
            )
            if gift["character"] in s_doc.get("characters", []):
                s_doc["characters"].remove(gift["character"])
            r_doc.setdefault("characters", []).append(gift["character"])
            save_local_only(data)

        del pending_gifts[sender_id]
        await query.message.edit_text(
            f"🎁 Successfully gifted to {mention_html(receiver_id, gift['receiver_first_name'])}!",
            parse_mode="HTML",
        )
    elif query.data == "cancel_gift":
        del pending_gifts[sender_id]
        await query.message.edit_text("❌️ Gifting cancelled.")


async def handle_trade_command(update: Update, context: CallbackContext):
    message = update.message
    sender_id = message.from_user.id

    if not message.reply_to_message:
        await message.reply_html(
            "<b>You need to reply to a user's message to trade!</b>"
        )
        return

    receiver_id = message.reply_to_message.from_user.id
    if sender_id == receiver_id:
        await message.reply_html("<b>You can't trade with yourself!</b>")
        return

    if len(context.args) != 2:
        await message.reply_html("<b>Provide two character IDs: /trade id1 id2</b>")
        return

    sender_char_id, receiver_char_id = context.args[0], context.args[1]
    async with storage_lock:
        data = get_data()
        sender = data["users"].get(str(sender_id))
        receiver = data["users"].get(str(receiver_id))

    sender_char = next(
        (
            c
            for c in (sender or {}).get("characters", [])
            if c.get("id") == sender_char_id
        ),
        None,
    )
    receiver_char = next(
        (
            c
            for c in (receiver or {}).get("characters", [])
            if c.get("id") == receiver_char_id
        ),
        None,
    )

    if not sender_char or not receiver_char:
        await message.reply_text("One of the characters was not found in collections.")
        return

    pending_trades_map[(sender_id, receiver_id)] = {
        "sender_character_id": sender_char_id,
        "receiver_character_id": receiver_char_id,
    }

    keyboard = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Confirm ✅", callback_data="confirm_trade")],
            [InlineKeyboardButton("Cancel ❌", callback_data="cancel_trade")],
        ]
    )
    mention = mention_html(
        message.reply_to_message.from_user.id,
        message.reply_to_message.from_user.first_name,
    )
    await message.reply_html(
        f"{mention}, do you accept this trade?", reply_markup=keyboard
    )


async def trade_callback_query(update: Update, context: CallbackContext):
    query = update.callback_query
    receiver_id = query.from_user.id

    for (sender_id, _receiver_id), trade_data in list(pending_trades_map.items()):
        if _receiver_id == receiver_id:
            break
    else:
        await query.answer("This is not for you!", show_alert=True)
        return

    if query.data == "confirm_trade":
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].get(str(sender_id))
            r_doc = data["users"].get(str(receiver_id))

            s_char = next(
                (
                    c
                    for c in (s_doc or {}).get("characters", [])
                    if c.get("id") == trade_data["sender_character_id"]
                ),
                None,
            )
            r_char = next(
                (
                    c
                    for c in (r_doc or {}).get("characters", [])
                    if c.get("id") == trade_data["receiver_character_id"]
                ),
                None,
            )

            if not s_char or not r_char:
                del pending_trades_map[(sender_id, receiver_id)]
                await query.message.edit_text("Character no longer available.")
                return

            s_doc["characters"].remove(s_char)
            r_doc["characters"].remove(r_char)
            s_doc["characters"].append(r_char)
            r_doc["characters"].append(s_char)
            save_local_only(data)

        del pending_trades_map[(sender_id, receiver_id)]
        await query.message.edit_text("🎁 Trade completed successfully!")
    elif query.data == "cancel_trade":
        del pending_trades_map[(sender_id, receiver_id)]
        await query.message.edit_text("❌️ Trade canceled.")


async def give_character_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    if not update.message.reply_to_message or len(context.args) != 1:
        await update.message.reply_text("Reply to a user with: /give <character_id>")
        return

    receiver = update.message.reply_to_message.from_user
    async with storage_lock:
        data = get_data()
        character = data["characters"].get(context.args[0])
        if not character:
            await update.message.reply_text("Character not found.")
            return
        u_doc = data["users"].setdefault(
            str(receiver.id),
            {
                "id": receiver.id,
                "first_name": receiver.first_name,
                "username": receiver.username,
                "tokens": 0,
                "characters": [],
                "favorites": [],
            },
        )
        u_doc.setdefault("characters", []).append(character)
        save_local_only(data)

    await update.message.reply_photo(
        photo=character["img_url"],
        caption=(
            f"🍀 Added to {mention_html(receiver.id, receiver.first_name)} (<code>{receiver.id}</code>)\n"
            f"🍥 Name : {escape(str(character['name']))}\n"
            f"🆔 ID : {escape(str(character['id']))}"
        ),
        parse_mode="HTML",
    )


async def add_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Reply to a user to add as sudo.")
        return

    target = update.message.reply_to_message.from_user
    sudo_title = " ".join(context.args) if context.args else "Sudo User"
    async with storage_lock:
        data = get_data()
        data["sudo_users"][str(target.id)] = {
            "id": target.id,
            "user_id": target.id,
            "username": target.username or target.first_name,
            "sudo_title": sudo_title,
        }
        save_local_only(data)

    await update.message.reply_text(
        f"Added {mention_html(target.id, target.first_name)} as sudo.",
        parse_mode="HTML",
    )


async def remove_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Reply to a user to remove from sudo.")
        return

    uid = str(update.message.reply_to_message.from_user.id)
    async with storage_lock:
        data = get_data()
        data["sudo_users"].pop(uid, None)
        save_local_only(data)

    await update.message.reply_text("Removed from sudo users.")


async def sudo_list_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id):
        await update.message.reply_text("You are not authorized to view the sudo list.")
        return

    async with storage_lock:
        data = get_data()
        users = list(data["sudo_users"].values())

    if not users:
        await update.message.reply_text("No sudo users found.")
        return

    text = "Sudo Users:\n" + "\n".join(
        f"- {u.get('user_id', u.get('id'))} (@{u.get('username')}) [{u.get('sudo_title')}]"
        for u in users
    )
    await update.message.reply_text(text)


async def transfer(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    if len(context.args) != 2:
        await update.message.reply_text("Use: /transfer <sender_id> <receiver_id>")
        return

    sender_id, receiver_id = int(context.args[0]), int(context.args[1])
    context.user_data["transfer"] = {
        "sender_id": sender_id,
        "receiver_id": receiver_id,
    }
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "✅ Yes, Transfer", callback_data="confirm_transfer"
                ),
                InlineKeyboardButton(
                    "❌ No, Cancel", callback_data="cancel_transfer"
                ),
            ]
        ]
    )
    await update.message.reply_text(
        f"Transfer all characters from {sender_id} to {receiver_id}?",
        reply_markup=keyboard,
    )


async def transfer_confirm(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    t_data = context.user_data.get("transfer")
    if query.data == "confirm_transfer" and t_data:
        s_key = str(t_data["sender_id"])
        r_key = str(t_data["receiver_id"])
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(
                s_key, {"id": t_data["sender_id"], "characters": []}
            )
            r_doc = data["users"].setdefault(
                r_key, {"id": t_data["receiver_id"], "characters": []}
            )
            moved_chars = list(s_doc.get("characters", []))
            r_doc.setdefault("characters", []).extend(moved_chars)
            s_doc["characters"] = []
            save_local_only(data)
        await query.edit_message_text("All characters transferred!")
    elif query.data == "cancel_transfer":
        await query.edit_message_text("Transfer canceled.")


# ==========================================
# Vault Collection (/harem) & Leaderboard (/gstop)
# ==========================================
async def harem(update: Update, context: CallbackContext, page=0, edit=False) -> None:
    target_user = update.effective_user
    user_id = target_user.id

    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(user_id))
        all_chars_map = data.get("characters", {})

    if not user:
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🚀 Start", callback_data="menu:home")]]
        )
        msg_obj = update.message or (
            update.callback_query.message if update.callback_query else None
        )
        if msg_obj:
            await msg_obj.reply_text("Use /start first.", reply_markup=kb)
        return

    raw_characters = [c for c in user.get("characters", []) if isinstance(c, dict)]
    if not raw_characters:
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🔎 Cards", switch_inline_query_current_chat=""
                    ),
                    InlineKeyboardButton("🏆 Top 10", callback_data="menu:top"),
                ]
            ]
        )
        msg_obj = update.message or (
            update.callback_query.message if update.callback_query else None
        )
        if msg_obj:
            await msg_obj.reply_text(
                "You don't have any characters yet.", reply_markup=kb
            )
        return

    characters = []
    for c in raw_characters:
        cid = str(c.get("id", ""))
        latest = all_chars_map.get(cid)
        merged = {**c, **(latest if isinstance(latest, dict) else {})}
        characters.append(merged)

    total_owned = len(characters)
    unique_ids = {str(c.get("id")) for c in characters}
    unique_owned = len(unique_ids)

    counts: dict[str, int] = {}
    for c in characters:
        cid = str(c.get("id"))
        counts[cid] = counts.get(cid, 0) + 1

    unique_chars = sorted(
        {str(c.get("id")): c for c in characters}.values(),
        key=lambda x: (
            str(x.get("category") or x.get("anime") or "Anime"),
            str(x.get("id") or ""),
        ),
    )

    per_page = 10
    total_pages = max(1, math.ceil(len(unique_chars) / per_page))
    page = 0 if page < 0 or page >= total_pages else page
    page_items = unique_chars[page * per_page : (page + 1) * per_page]

    cat_totals: dict[str, int] = {}
    for c in characters:
        cat_name = str(c.get("category") or c.get("anime") or "Anime")
        cat_totals[cat_name] = cat_totals.get(cat_name, 0) + 1

    owner_raw_name = str(
        user.get("first_name") or target_user.first_name or "Collector"
    )
    owner_uid = user.get("id") or user_id
    owner_display = _format_user_mention(owner_uid, owner_raw_name)

    msg_text = (
        f"{owner_display}\n"
        f"<blockquote><b>Your Vault</b> • {total_owned} pts\n"
        f"Collector\n"
        f"Page {page + 1}/{total_pages} • {unique_owned} unique • {total_owned} total</blockquote>\n"
    )

    for cat_name, group_items in groupby(
        page_items,
        key=lambda x: str(x.get("category") or x.get("anime") or "Anime"),
    ):
        group_list = list(group_items)
        shown_in_cat = len(group_list)
        total_in_cat = cat_totals.get(cat_name, shown_in_cat)
        msg_text += f"\n✨ <b>{escape(cat_name)}</b> {shown_in_cat}/{total_in_cat}\n"
        for c in group_list:
            cid = str(c.get("id"))
            rarity_str = str(c.get("rarity") or "🟤 COMMON")
            r_sign = rarity_str[0] if rarity_str else "🟤"
            ev_sign = ""
            if isinstance(c.get("event"), dict) and c["event"].get("sign"):
                ev_sign = f" {c['event']['sign']}"
            msg_text += (
                f"<code>{escape(cid)}</code> {r_sign}{ev_sign} • "
                f"<b>{escape(str(c.get('name', 'Unknown')))}</b> <b>(x{counts.get(cid, 1)})</b>\n"
            )

    nav = []
    if page > 0:
        nav.append(
            InlineKeyboardButton(
                "< Prev", callback_data=f"harem:{page - 1}:{user_id}"
            )
        )
    if page < total_pages - 1:
        nav.append(
            InlineKeyboardButton(
                "Next >", callback_data=f"harem:{page + 1}:{user_id}"
            )
        )

    rows = []
    if nav:
        rows.append(nav)
    rows.append(
        [
            InlineKeyboardButton(
                "🪼 Inline Vault",
                switch_inline_query_current_chat=f"harem.{user_id}",
            )
        ]
    )
    reply_markup = InlineKeyboardMarkup(rows)

    target_msg = update.message or (
        update.callback_query.message if update.callback_query else None
    )
    fav_id = (user.get("favorites") or [None])[0]
    fav_char = next((c for c in characters if str(c.get("id")) == str(fav_id)), None)
    photo_url = (fav_char or characters[0]).get("img_url")

    if target_msg:
        if photo_url:
            if edit:
                await target_msg.edit_caption(
                    caption=msg_text, reply_markup=reply_markup, parse_mode="HTML"
                )
            else:
                await target_msg.reply_photo(
                    photo=photo_url,
                    caption=msg_text,
                    reply_markup=reply_markup,
                    parse_mode="HTML",
                )
        else:
            if edit:
                await target_msg.edit_text(
                    text=msg_text, reply_markup=reply_markup, parse_mode="HTML"
                )
            else:
                await target_msg.reply_text(
                    text=msg_text, reply_markup=reply_markup, parse_mode="HTML"
                )


async def harem_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    _, page, user_id = query.data.split(":")
    if query.from_user.id != int(user_id):
        await query.answer("It's Not Your Vault!", show_alert=True)
        return
    await query.answer()
    await harem(update, context, int(page), edit=True)


async def leaderboard(update: Update, context: CallbackContext) -> None:
    async with storage_lock:
        data = get_data()
        users = list(data["users"].values())

    ranked = sorted(
        users, key=lambda u: len(u.get("characters", [])), reverse=True
    )[:10]
    lines = ["<b>🏆 Top 10 Collectors:</b>\n───────────────────"]
    for i, u in enumerate(ranked, start=1):
        uid = u.get("id") or u.get("user_id")
        raw_name = str(u.get("first_name") or u.get("username") or "Unknown")
        cnt = len(u.get("characters", []))
        lines.append(f"{i}. {_format_user_mention(uid, raw_name)} - <b>{cnt}</b>")
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("📦 Collection", callback_data="menu:harem")]]
    )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=kb)


async def stats(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    async with storage_lock:
        data = get_data()
        user_count = len(data["users"])
        group_count = len(data["groups"])
        char_count = len(data["characters"])
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("☁️ Sync", callback_data="menu:sync")]]
    )
    await update.message.reply_text(
        f"Total Users: {user_count}\nTotal Groups: {group_count}\nTotal Cards: {char_count}",
        reply_markup=kb,
    )


async def ping(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        await update.message.reply_text("Admin / Sudo only.")
        return
    start_t = time.time()
    m = await update.message.reply_text("Pong!")
    ms = round((time.time() - start_t) * 1000, 2)
    await m.edit_text(f"Pong! {ms}ms")


# ==========================================
# Inline Search & Inline Vault Grid
# ==========================================
async def inlinequery(update: Update, context: CallbackContext) -> None:
    query = (update.inline_query.query or "").strip()
    offset = int(update.inline_query.offset) if update.inline_query.offset else 0
    viewer = update.inline_query.from_user
    viewer_id = viewer.id
    viewer_fallback_name = viewer.first_name or viewer.username or str(viewer_id)

    async with storage_lock:
        data = get_data()

    if query.startswith(("harem.", "collection.")):
        parts = query.split(" ", 1)
        uid_str = parts[0].split(".", 1)[1]
        search_term = parts[1].strip() if len(parts) > 1 else ""
        if uid_str.isdigit():
            target_doc = data["users"].get(uid_str)
            target_uid_for_caption = (target_doc or {}).get("id") or uid_str
            target_name = str(
                (target_doc or {}).get("first_name")
                or (target_doc or {}).get("username")
                or uid_str
            )
            chars = list(
                {str(v["id"]): v for v in (target_doc or {}).get("characters", [])}.values()
            )
            if search_term:
                rx = re.compile(re.escape(search_term), re.IGNORECASE)
                chars = [
                    c
                    for c in chars
                    if rx.search(str(c.get("name", "")))
                    or rx.search(str(c.get("category") or c.get("anime") or ""))
                    or rx.search(str(c.get("id", "")))
                ]
        else:
            target_doc = None
            target_uid_for_caption = viewer_id
            target_name = viewer_fallback_name
            chars = []
    else:
        target_doc = data["users"].get(str(viewer_id))
        target_uid_for_caption = (target_doc or {}).get("id") or viewer_id
        target_name = str(
            (target_doc or {}).get("first_name") or viewer_fallback_name
        )
        if query:
            rx = re.compile(re.escape(query), re.IGNORECASE)
            chars = [
                c
                for c in data["characters"].values()
                if rx.search(str(c.get("name", "")))
                or rx.search(str(c.get("category") or c.get("anime") or ""))
                or rx.search(str(c.get("id", "")))
            ]
        else:
            chars = list(data["characters"].values())

    page_chars = chars[offset : offset + 50]
    next_offset = str(offset + len(page_chars))

    results = []
    for c in page_chars:
        if not c.get("img_url"):
            continue
        caption = _build_viewer_card_caption(
            c,
            target_doc,
            target_name,
            viewer_id=target_uid_for_caption,
        )
        results.append(
            InlineQueryResultPhoto(
                id=f"{c['id']}_{offset}_{time.time()}",
                photo_url=c["img_url"],
                thumbnail_url=c["img_url"],
                caption=caption,
                parse_mode="HTML",
            )
        )

    await update.inline_query.answer(results, next_offset=next_offset, cache_time=5)


# ==========================================
# Upload Wizard (Edition + Owner Mode)
# ==========================================
WRONG_FORMAT_TEXT = "Format: /upload <Name>"


def _category_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🏖️ Anime", callback_data="up_cat:1"),
                InlineKeyboardButton("🌸 Waifu", callback_data="up_cat:2"),
            ],
            [
                InlineKeyboardButton("⚡ Husbando", callback_data="up_cat:3"),
                InlineKeyboardButton("👥 Duo", callback_data="up_cat:4"),
            ],
            [
                InlineKeyboardButton("🎮 Game", callback_data="up_cat:5"),
                InlineKeyboardButton("✨ Custom", callback_data="up_cat:6"),
            ],
            [
                InlineKeyboardButton(
                    "✍️ Type Custom Category", callback_data="up_cat:custom_text"
                ),
            ],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_cat:cancel")],
        ]
    )


def _rarity_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("1 (🟤 COMMON • 5🪙)", callback_data="up_rar:1"),
                InlineKeyboardButton("2 (⚪ UNCOMMON • 10🪙)", callback_data="up_rar:2"),
            ],
            [
                InlineKeyboardButton("3 (🫐 RARE • 25🪙)", callback_data="up_rar:3"),
                InlineKeyboardButton("4 (🌕 GOLDENMOON • 100🪙)", callback_data="up_rar:4"),
            ],
            [
                InlineKeyboardButton("5 (🐦‍🔥 INCREDIBLE • 250🪙)", callback_data="up_rar:5"),
                InlineKeyboardButton("6 (⚜️ DIVINE • 500🪙)", callback_data="up_rar:6"),
            ],
            [
                InlineKeyboardButton("7 (🦚 CROSSVERSE • 1000🪙)", callback_data="up_rar:7"),
                InlineKeyboardButton("8 (🪞 SUPREME • 2000🪙)", callback_data="up_rar:8"),
            ],
            [
                InlineKeyboardButton("9 (🎞 ULTRA • 3000🪙)", callback_data="up_rar:9"),
            ],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_rar:cancel")],
        ]
    )


def _type_picker_keyboard() -> InlineKeyboardMarkup:
    rows = []
    ordered_keys = [17] + list(range(1, 17))
    for i in range(0, len(ordered_keys), 3):
        row = []
        for k in ordered_keys[i : i + 3]:
            ev = EVENT_MAPPING[k]
            row.append(
                InlineKeyboardButton(
                    f"{ev['sign']} {ev['name']}", callback_data=f"up_type:{k}"
                )
            )
        rows.append(row)
    rows.append(
        [
            InlineKeyboardButton(
                "✍️ Type Custom Type", callback_data="up_type:custom_text"
            )
        ]
    )
    rows.append([InlineKeyboardButton("❌ Cancel", callback_data="up_type:cancel")])
    return InlineKeyboardMarkup(rows)


def _edition_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("♾️ Unlimited", callback_data="up_ed:unlimited"),
                InlineKeyboardButton("🔒 Limited", callback_data="up_ed:limited"),
            ],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_ed:cancel")],
        ]
    )


def _owner_mode_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "⚡ First Grabber", callback_data="up_own:first_grab"
                )
            ],
            [
                InlineKeyboardButton(
                    "👤 Preset Owner (Type)", callback_data="up_own:preset"
                )
            ],
            [InlineKeyboardButton("🚫 None", callback_data="up_own:none")],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_own:cancel")],
        ]
    )


async def _publish_character_card(
    context: CallbackContext,
    reply_target,
    img_source,
    character_name: str,
    category_name: str,
    rarity_num: int,
    type_value=17,
    edition_mode: str = "unlimited",
    owner_mode: str = "none",
    owner_name: str = "",
) -> None:
    rarity = RARITY_MAP[rarity_num]
    if isinstance(type_value, int):
        event = EVENT_MAPPING.get(type_value, EVENT_MAPPING[17])
        type_label = _resolve_type_value(event)
    else:
        type_label = _resolve_type_value(type_value)
        event = {"name": type_label, "sign": ""}

    created_date = datetime.now().strftime("%Y-%m-%d")
    edition_mode = edition_mode if edition_mode in EDITION_MODES else "unlimited"
    owner_mode = owner_mode if owner_mode in OWNER_MODES else "none"
    clean_owner = "" if owner_mode == "none" else (owner_name or "").strip()

    async with storage_lock:
        data = get_data()
        data["seq"] = data.get("seq", 0) + 1
        char_id = str(data["seq"]).zfill(2)

    draft_character = {
        "id": char_id,
        "name": character_name,
        "anime": category_name,
        "category": category_name,
        "rarity": rarity,
        "event": event,
        "type": type_label,
        "edition_mode": edition_mode,
        "owner_mode": owner_mode,
        "owner": clean_owner,
        "date": created_date,
    }
    caption = _build_channel_caption(draft_character)

    if isinstance(img_source, (bytes, bytearray)):
        buf = io.BytesIO(img_source)
        buf.name = "card.jpg"
        buf.seek(0)
        photo_payload = InputFile(buf, filename="card.jpg")
    else:
        photo_payload = img_source

    sent_msg = await context.bot.send_photo(
        chat_id=CARD_CHANNEL_ID,
        photo=photo_payload,
        caption=caption,
        parse_mode="HTML",
    )
    stored_img = sent_msg.photo[-1].file_id if sent_msg.photo else str(img_source)
    character = {
        **draft_character,
        "img_url": stored_img,
        "message_id": sent_msg.message_id,
    }
    async with storage_lock:
        data = get_data()
        data["characters"][char_id] = character
        save_local_only(data)

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"🔍 #{char_id}",
                    switch_inline_query_current_chat=character_name,
                )
            ]
        ]
    )
    await reply_target.reply_text(
        f"✅ ID: <code>{char_id}</code> | {escape(character_name)} | "
        f"{escape(category_name)} | {escape(rarity)} | {escape(type_label)} | "
        f"{EDITION_MODES[edition_mode]} | {get_card_price(character)} {CURRENCY_NAME}",
        parse_mode="HTML",
        reply_markup=kb,
    )


async def _handle_custom_upload_text(
    update: Update, context: CallbackContext, pending: dict
) -> None:
    user_id = update.effective_user.id
    raw_val = update.message.text.strip()
    if not raw_val:
        return

    step = pending.get("awaiting")
    if step == "custom_category":
        cat_name = raw_val.replace("-", " ").title()
        pending["category"] = cat_name
        pending["awaiting"] = None
        await update.message.reply_text(
            f"🫧 <b>{escape(pending['name'])}</b>\n"
            f"🏖️ Category: <code>{escape(cat_name)}</code>\n"
            f"🏆 Choose <b>Rarity</b>:",
            parse_mode="HTML",
            reply_markup=_rarity_picker_keyboard(),
        )
    elif step == "custom_type":
        type_val = raw_val.replace("-", " ").strip()
        pending["type_value"] = type_val
        pending["awaiting"] = None
        await update.message.reply_text(
            f"🫧 <b>{escape(pending['name'])}</b>\n"
            f"🧬 Type: <code>{escape(type_val)}</code>\n"
            f"🎟️ Choose <b>Edition</b>:",
            parse_mode="HTML",
            reply_markup=_edition_picker_keyboard(),
        )
    elif step == "preset_owner":
        owner_val = raw_val.lstrip("@").strip()
        pending["owner"] = owner_val
        pending["owner_mode"] = "preset"
        pending["awaiting"] = None
        pending_uploads.pop(user_id, None)
        status_msg = await update.message.reply_text(
            f"⏳ Uploading <b>{escape(pending['name'])}</b>...",
            parse_mode="HTML",
        )
        try:
            await _publish_character_card(
                context,
                status_msg,
                pending["img_bytes"],
                pending["name"],
                pending["category"],
                pending["rarity_num"],
                pending["type_value"],
                edition_mode=pending["edition_mode"],
                owner_mode="preset",
                owner_name=owner_val,
            )
        except Exception as e:
            await update.message.reply_text(f"Failed: {e}")


async def upload(update: Update, context: CallbackContext) -> None:
    user_id = update.effective_user.id
    if not await is_admin_or_sudo(user_id):
        await update.message.reply_text("Ask My Admin...")
        return

    args = context.args or []
    replied = update.message.reply_to_message
    replied_photo = replied.photo[-1] if (replied and replied.photo) else None

    if len(args) == 5 and args[0].startswith(("http://", "https://")):
        img_source = args[0]
        character_name = args[1].replace("-", " ").title()
        category_name = args[2].replace("-", " ").title()
        try:
            with urllib.request.urlopen(img_source, timeout=10):
                pass
        except Exception:
            await update.message.reply_text("Invalid image URL.")
            return
        try:
            rarity_num = int(args[3])
            if rarity_num not in RARITY_MAP:
                raise ValueError()
        except ValueError:
            await update.message.reply_text("Invalid rarity (1-9).")
            return
        raw_ev = args[4]
        if raw_ev.isdigit() and int(raw_ev) in EVENT_MAPPING:
            type_val = int(raw_ev)
        else:
            type_val = raw_ev.replace("-", " ").strip()

        try:
            await _publish_character_card(
                context,
                update.message,
                img_source,
                character_name,
                category_name,
                rarity_num,
                type_val,
                edition_mode="unlimited",
                owner_mode="none",
                owner_name="",
            )
        except Exception as e:
            await update.message.reply_text(f"Failed: {e}")
        return

    if replied_photo and len(args) >= 1:
        raw_text = " ".join(args).replace("-", " ").strip()
        character_name = raw_text.title() if raw_text else "Unknown"
        tg_file = await replied_photo.get_file()
        buf = io.BytesIO()
        await tg_file.download_to_memory(out=buf)
        pending_uploads[user_id] = {
            "img_bytes": buf.getvalue(),
            "name": character_name,
            "category": "Anime",
            "rarity_num": 1,
            "type_value": 17,
            "edition_mode": "unlimited",
            "owner_mode": "none",
            "owner": "",
            "awaiting": None,
        }
        await update.message.reply_text(
            f"🫧 <b>{escape(character_name)}</b>\n🏖️ Choose <b>Category</b> (or type custom):",
            parse_mode="HTML",
            reply_markup=_category_picker_keyboard(),
        )
        return

    await update.message.reply_text(WRONG_FORMAT_TEXT)


async def upload_category_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    if not await is_admin_or_sudo(user_id):
        await query.answer("Admin / Sudo only!", show_alert=True)
        return

    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.answer("Cancelled")
        await query.edit_message_text("❌ Cancelled.")
        return

    pending = pending_uploads.get(user_id)
    if not pending:
        await query.answer("Expired. Run /upload again.", show_alert=True)
        return

    if choice == "custom_text":
        pending["awaiting"] = "custom_category"
        await query.answer("Type category name")
        await query.edit_message_text(
            f"🫧 <b>{escape(pending['name'])}</b>\n"
            f"✍️ Send the <b>Category</b> name in your next message:",
            parse_mode="HTML",
        )
        return

    cat_name = CATEGORY_MAP.get(choice)
    if not cat_name:
        await query.answer("Invalid category.", show_alert=True)
        return

    pending["category"] = cat_name
    pending["awaiting"] = None
    await query.answer(f"Category: {cat_name}")
    await query.edit_message_text(
        f"🫧 <b>{escape(pending['name'])}</b>\n"
        f"🏖️ Category: <code>{escape(cat_name)}</code>\n"
        f"🏆 Choose <b>Rarity</b>:",
        parse_mode="HTML",
        reply_markup=_rarity_picker_keyboard(),
    )


async def upload_rarity_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    if not await is_admin_or_sudo(user_id):
        await query.answer("Admin / Sudo only!", show_alert=True)
        return

    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.answer("Cancelled")
        await query.edit_message_text("❌ Cancelled.")
        return

    pending = pending_uploads.get(user_id)
    if not pending:
        await query.answer("Expired. Run /upload again.", show_alert=True)
        return

    try:
        rarity_num = int(choice)
        if rarity_num not in RARITY_MAP:
            raise ValueError()
    except ValueError:
        await query.answer("Invalid rarity.", show_alert=True)
        return

    pending["rarity_num"] = rarity_num
    pending["awaiting"] = None
    rarity_label = RARITY_MAP[rarity_num]
    await query.answer(f"Rarity: {rarity_label}")
    await query.edit_message_text(
        f"🫧 <b>{escape(pending['name'])}</b>\n"
        f"🏖️ Category: <code>{escape(pending['category'])}</code>\n"
        f"🏆 Rarity: {escape(rarity_label)}\n"
        f"🧬 Choose <b>Type</b> (or type custom):",
        parse_mode="HTML",
        reply_markup=_type_picker_keyboard(),
    )


async def upload_type_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    if not await is_admin_or_sudo(user_id):
        await query.answer("Admin / Sudo only!", show_alert=True)
        return

    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.answer("Cancelled")
        await query.edit_message_text("❌ Cancelled.")
        return

    pending = pending_uploads.get(user_id)
    if not pending:
        await query.answer("Expired. Run /upload again.", show_alert=True)
        return

    if choice == "custom_text":
        pending["awaiting"] = "custom_type"
        await query.answer("Type type name")
        await query.edit_message_text(
            f"🫧 <b>{escape(pending['name'])}</b>\n"
            f"✍️ Send the <b>Type</b> name in your next message:",
            parse_mode="HTML",
        )
        return

    try:
        event_num = int(choice)
        if event_num not in EVENT_MAPPING:
            raise ValueError()
    except ValueError:
        await query.answer("Invalid type.", show_alert=True)
        return

    ev_info = EVENT_MAPPING[event_num]
    type_label = f"{ev_info['name']} {ev_info['sign']}".strip()
    pending["type_value"] = event_num
    pending["awaiting"] = None
    await query.answer(f"Type: {type_label}")
    await query.edit_message_text(
        f"🫧 <b>{escape(pending['name'])}</b>\n"
        f"🧬 Type: <code>{escape(type_label)}</code>\n"
        f"🎟️ Choose <b>Edition</b>:",
        parse_mode="HTML",
        reply_markup=_edition_picker_keyboard(),
    )


async def upload_edition_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    if not await is_admin_or_sudo(user_id):
        await query.answer("Admin / Sudo only!", show_alert=True)
        return

    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.answer("Cancelled")
        await query.edit_message_text("❌ Cancelled.")
        return

    pending = pending_uploads.get(user_id)
    if not pending:
        await query.answer("Expired. Run /upload again.", show_alert=True)
        return

    if choice not in EDITION_MODES:
        await query.answer("Invalid edition.", show_alert=True)
        return

    pending["edition_mode"] = choice
    pending["awaiting"] = None
    await query.answer(EDITION_MODES[choice])
    await query.edit_message_text(
        f"🫧 <b>{escape(pending['name'])}</b>\n"
        f"🎟️ Edition: {EDITION_MODES[choice]}\n"
        f"👑 Choose <b>Channel Owner</b> mode:",
        parse_mode="HTML",
        reply_markup=_owner_mode_picker_keyboard(),
    )


async def upload_owner_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    if not await is_admin_or_sudo(user_id):
        await query.answer("Admin / Sudo only!", show_alert=True)
        return

    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.answer("Cancelled")
        await query.edit_message_text("❌ Cancelled.")
        return

    pending = pending_uploads.get(user_id)
    if not pending:
        await query.answer("Expired. Run /upload again.", show_alert=True)
        return

    if choice == "preset":
        pending["awaiting"] = "preset_owner"
        await query.answer("Type owner name")
        await query.edit_message_text(
            f"🫧 <b>{escape(pending['name'])}</b>\n"
            f"✍️ Send the <b>Channel Owner</b> name in your next message:",
            parse_mode="HTML",
        )
        return

    owner_mode = choice if choice in OWNER_MODES else "none"
    pending["owner_mode"] = owner_mode
    pending["owner"] = ""
    pending_uploads.pop(user_id, None)

    await query.answer("Uploading...")
    await query.edit_message_text(
        f"⏳ Uploading <b>{escape(pending['name'])}</b>...",
        parse_mode="HTML",
    )

    try:
        await _publish_character_card(
            context,
            query.message,
            pending["img_bytes"],
            pending["name"],
            pending["category"],
            pending["rarity_num"],
            pending["type_value"],
            edition_mode=pending["edition_mode"],
            owner_mode=owner_mode,
            owner_name="",
        )
    except Exception as e:
        await query.message.reply_text(f"Failed: {e}")


async def delete(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        await update.message.reply_text("Ask My Admin...")
        return
    if len(context.args) != 1:
        await update.message.reply_text("Use: /delete <ID>")
        return

    cid = context.args[0]
    async with storage_lock:
        data = get_data()
        char = data["characters"].pop(cid, None)
        if char:
            sent_map = data.get("sent_characters", {})
            for gid in list(sent_map.keys()):
                sent_map[gid] = [x for x in sent_map[gid] if str(x) != str(cid)]
            save_local_only(data)

    if char:
        if char.get("message_id"):
            try:
                await context.bot.delete_message(
                    chat_id=CARD_CHANNEL_ID, message_id=char["message_id"]
                )
            except Exception:
                pass
        await update.message.reply_text("Deleted!")
    else:
        await update.message.reply_text("Character not found.")


async def update_character(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        await update.message.reply_text("Ask My Admin...")
        return
    if len(context.args) < 3:
        await update.message.reply_text(
            "Use: /update <id> <name|category|anime|img_url|rarity|type|edition|owner> <value>"
        )
        return

    cid, field = context.args[0], context.args[1].lower()
    raw_val = " ".join(context.args[2:])
    if field not in (
        "name",
        "category",
        "anime",
        "img_url",
        "rarity",
        "type",
        "edition",
        "owner",
    ):
        await update.message.reply_text("Invalid field.")
        return

    async with storage_lock:
        data = get_data()
        char = data["characters"].get(cid)
        if not char:
            await update.message.reply_text("Character not found.")
            return

        if field in ("name", "category", "anime"):
            new_val = raw_val.replace("-", " ").title()
            char[field] = new_val
            if field in ("category", "anime"):
                char["category"] = new_val
                char["anime"] = new_val
        elif field == "rarity":
            try:
                char["rarity"] = RARITY_MAP[int(raw_val)]
            except (KeyError, ValueError):
                await update.message.reply_text("Invalid rarity. Use 1 to 9.")
                return
        elif field == "type":
            if raw_val.isdigit() and int(raw_val) in EVENT_MAPPING:
                ev = EVENT_MAPPING[int(raw_val)]
                new_val = f"{ev['name']} {ev['sign']}".strip()
            else:
                new_val = raw_val.strip()
            char["type"] = new_val
            char["event"] = {"name": new_val, "sign": ""}
        elif field == "edition":
            mode = raw_val.strip().lower()
            if mode not in EDITION_MODES:
                await update.message.reply_text("Use: unlimited or limited")
                return
            char["edition_mode"] = mode
        elif field == "owner":
            if raw_val.strip().lower() in ("clear", "none", "-"):
                char["owner_mode"] = "none"
                char["owner"] = ""
            else:
                char["owner_mode"] = "preset"
                char["owner"] = raw_val.lstrip("@").strip()
        else:
            char["img_url"] = raw_val

        save_local_only(data)

    if char.get("message_id"):
        try:
            await context.bot.edit_message_caption(
                chat_id=CARD_CHANNEL_ID,
                message_id=char["message_id"],
                caption=_build_channel_caption(char),
                parse_mode="HTML",
            )
        except Exception:
            pass

    await update.message.reply_text("Updated!")


def build_application() -> Application:
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start, block=False))
    app.add_handler(CommandHandler("help", help_command, block=False))
    app.add_handler(CallbackQueryHandler(lang_callback, pattern="^lang:", block=False))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern="^menu:", block=False))

    app.add_handler(CommandHandler("grab", guess, block=False))
    app.add_handler(CommandHandler("buy", buy_command, block=False))
    app.add_handler(CommandHandler("balance", balance_command, block=False))
    app.add_handler(CallbackQueryHandler(sell_callback, pattern="^sell_", block=False))
    app.add_handler(CallbackQueryHandler(redeem_callback, pattern="^redeem_", block=False))

    app.add_handler(CommandHandler("w", reveal_character_name, block=False))
    app.add_handler(CommandHandler("fav", fav))
    app.add_handler(CallbackQueryHandler(handle_yes, pattern="^yes_"))
    app.add_handler(CallbackQueryHandler(handle_no, pattern="^no_"))

    app.add_handler(CommandHandler("changetime", change_time, block=False))
    app.add_handler(CommandHandler("ctime", change_time_sudo, block=False))
    app.add_handler(CommandHandler("broadcast", broadcast, block=False))
    app.add_handler(CommandHandler("syncdata", sync_channel_command, block=False))

    app.add_handler(CommandHandler("check", check_character, block=False))
    app.add_handler(
        CallbackQueryHandler(handle_callback_query, pattern="^slaves_", block=False)
    )
    app.add_handler(CommandHandler("find", find_char_command, block=False))

    app.add_handler(CommandHandler("gift", handle_gift_command))
    app.add_handler(
        CallbackQueryHandler(
            gift_callback_query, pattern="^confirm_gift$|^cancel_gift$", block=False
        )
    )

    app.add_handler(CommandHandler("trade", handle_trade_command, block=False))
    app.add_handler(
        CallbackQueryHandler(
            trade_callback_query, pattern="^confirm_trade$|^cancel_trade$", block=False
        )
    )

    app.add_handler(CommandHandler("give", give_character_command))
    app.add_handler(CommandHandler("addsudo", add_sudo_command))
    app.add_handler(CommandHandler("sudoremove", remove_sudo_command))
    app.add_handler(CommandHandler("sudolist", sudo_list_command))
    app.add_handler(CommandHandler("transfer", transfer))
    app.add_handler(
        CallbackQueryHandler(
            transfer_confirm, pattern="^confirm_transfer$|^cancel_transfer$"
        )
    )

    app.add_handler(CommandHandler(["myslave", "slaves", "harem"], harem, block=False))
    app.add_handler(
        CallbackQueryHandler(harem_callback, pattern="^harem:", block=False)
    )
    app.add_handler(CommandHandler("gstop", leaderboard, block=False))
    app.add_handler(CommandHandler("stats", stats, block=False))
    app.add_handler(CommandHandler("ping", ping))

    app.add_handler(InlineQueryHandler(inlinequery, block=False))

    app.add_handler(CommandHandler("upload", upload, block=False))
    app.add_handler(
        CallbackQueryHandler(upload_category_callback, pattern="^up_cat:", block=False)
    )
    app.add_handler(
        CallbackQueryHandler(upload_rarity_callback, pattern="^up_rar:", block=False)
    )
    app.add_handler(
        CallbackQueryHandler(upload_type_callback, pattern="^up_type:", block=False)
    )
    app.add_handler(
        CallbackQueryHandler(upload_edition_callback, pattern="^up_ed:", block=False)
    )
    app.add_handler(
        CallbackQueryHandler(upload_owner_callback, pattern="^up_own:", block=False)
    )
    app.add_handler(CommandHandler("delete", delete, block=False))
    app.add_handler(CommandHandler("update", update_character, block=False))

    app.add_handler(
        MessageHandler(tg_filters.ALL, message_counter, block=False)
    )
    return app


async def run_bot() -> None:
    tg_app = build_application()

    await tg_app.initialize()
    await init_storage(tg_app.bot)
    await tg_app.start()
    await tg_app.updater.start_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,
    )
    LOGGER.info("Bot started with 5h checkpoint backup & zero per-message channel spam")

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
