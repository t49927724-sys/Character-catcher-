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
            return

        if channel_data is not None:
            _state_cache = channel_data
            _write_local_file(_state_cache)
            return

        if local_data is not None:
            _state_cache = local_data
            _write_local_file(_state_cache)
            return

        _state_cache = _default_data()
        _write_local_file(_state_cache)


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
# Rarities, Economy, Editions & Formatting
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


def get_card_vlt_value(character: dict) -> int:
    rarity_str = str(character.get("rarity") or "").lower()
    if "ultra" in rarity_str:
        return RARITY_VLT_MAP["ultra"]
    if "supreme" in rarity_str:
        return RARITY_VLT_MAP["supreme"]
    if "crossverse" in rarity_str:
        return RARITY_VLT_MAP["crossverse"]
    if "divine" in rarity_str:
        return RARITY_VLT_MAP["divine"]
    if "incredible" in rarity_str:
        return RARITY_VLT_MAP["incredible"]
    if "goldenmoon" in rarity_str:
        return RARITY_VLT_MAP["goldenmoon"]
    if "rare" in rarity_str:
        return RARITY_VLT_MAP["rare"]
    if "uncommon" in rarity_str:
        return RARITY_VLT_MAP["uncommon"]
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
        if limit > 0:
            return f"🔒 Limited ({claimed}/{limit})"
        return f"🔒 Limited ({claimed})"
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
    char_id = str(c.get("id", ""))
    name = str(c.get("name", "Unknown"))
    category = str(c.get("category") or c.get("anime") or "Anime")
    rarity = str(c.get("rarity") or "🟤 COMMON")
    type_label = _format_type_label(c)
    price = get_card_price(c)
    edition_label = _format_edition_label(c)
    date_val = str(c.get("date") or datetime.now().strftime("%Y-%m-%d"))

    lines = [
        f"🫧 <b>name ·</b> <code>{escape(name)}</code>",
        f"🏖️ <b>category ·</b> <code>{escape(category)}</code>",
        f"🐧 <b>id ·</b> <code>{escape(char_id)}</code>",
        f"🏆 <b>rarity ·</b> {escape(rarity)}",
        f"🧬 <b>type ·</b> {escape(type_label)}",
        f"🎟️ <b>edition ·</b> {escape(edition_label)}",
        f"💰 <b>price ·</b> <code>{price}</code> {STAR_NAME}",
    ]
    owner_html = _format_owner_link(c)
    if owner_html:
        lines.append(f"👑 <b>owner ·</b> {owner_html}")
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
    edition_label = _format_edition_label(c)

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
        f"💰 <b>price ·</b> <code>{price}</code> {STAR_NAME}\n"
        f"🪷 <b>owner ·</b> {owner_display}"
    )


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
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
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
        in ("custom_category", "custom_type", "edition_limit", "preset_owner")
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
            raw_freq = group_info.get("message_frequency", DEFAULT_SPAWN_FREQUENCY)
            message_frequency = (
                raw_freq
                if isinstance(raw_freq, int) and raw_freq > 0
                else DEFAULT_SPAWN_FREQUENCY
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
                and _is_card_available_for_spawn_or_buy(c)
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

    reward_stars = get_card_price(char)
    clean_char = {
        k: v
        for k, v in char.items()
        if k not in ("_spawn_id", "_message_id", "_expires_at")
    }

    should_refresh_channel = False
    stored_char_snapshot = None
    async with storage_lock:
        data = get_data()
        uid_key = str(user_id)
        u_doc = data["users"].get(uid_key)
        if not u_doc:
            u_doc = {
                "id": user_id,
                "first_name": user.first_name,
                "username": user.username,
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "characters": [],
                "favorites": [],
                "lang": "my",
            }
            data["users"][uid_key] = u_doc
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
            if (
                meta["owner_mode"] == "first_grab"
                and not meta["owner"]
                and not meta["owner_username"]
            ):
                stored_char["owner"] = user.first_name
                stored_char["owner_id"] = user_id
                if user.username:
                    stored_char["owner_username"] = _normalize_owner_username(
                        user.username
                    )
                clean_char["owner"] = stored_char["owner"]
                clean_char["owner_id"] = stored_char["owner_id"]
                clean_char["owner_username"] = stored_char.get("owner_username", "")
                should_refresh_channel = True
            stored_char_snapshot = dict(stored_char)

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
                "message_frequency": DEFAULT_SPAWN_FREQUENCY,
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

    if should_refresh_channel and stored_char_snapshot:
        await _refresh_channel_card_meta(
            context.bot,
            stored_char_snapshot,
            owner_name=stored_char_snapshot.get("owner"),
            owner_username=stored_char_snapshot.get("owner_username"),
            owner_id=stored_char_snapshot.get("owner_id"),
        )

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
                f"🔥 Scrap (+{reward_stars} ⭐)",
                callback_data=f"sell_ask:{cid_str}:{user_id}",
            )
        ],
    ]
    rarity_str = str(clean_char.get("rarity") or "🟤 COMMON")
    cat_str = str(clean_char.get("category") or clean_char.get("anime") or "Anime")
    type_str = _format_type_label(clean_char)
    status_line = (
        f"♻️ <b>Duplicate Auto-Converted!</b> <code>+{vlt_gained}</code> {VLT_NAME} "
        f"(Balance: <code>{new_vlt}</code> {VLT_NAME})"
        if is_dup
        else "✧⁠ Character successfully added in your harem"
    )
    await update.message.reply_text(
        f"{mention_html(user_id, user.first_name)} "
        f"Congratulations 🎊 You grabbed a Waifu !!✅\n\n"
        f'🫧 𝙉𝙖𝙢𝙚: <code>{escape(str(clean_char["name"]))}</code> \n'
        f"🏖️ 𝘾𝙖𝙩𝙚𝙜𝙤𝙧𝙮: <code>{escape(cat_str)}</code> \n"
        f"🏆 𝙍𝙖𝙧𝙞𝙩𝙮: {escape(rarity_str)}\n"
        f"🧬 𝙏𝙮𝙥𝙚: <code>{escape(type_str)}</code>\n"
        f"💰 𝙍𝙚𝙬𝙖𝙧𝙙: <code>+{reward_stars}</code> {STAR_NAME}\n"
        f"💳 𝘽𝙖𝙡𝙖𝙣𝙘𝙚: <code>{new_stars}</code> {STAR_NAME}\n\n"
        f"{status_line}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


# ==========================================
# Economy Commands
# ==========================================
async def balance_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(str(user.id), {})
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        vlt = int(u_doc.get("vlt", 0) or 0)
    await update.message.reply_text(
        f"💳 {mention_html(user.id, user.first_name)}'s Balance:\n"
        f"• <code>{stars}</code> {STAR_NAME}\n"
        f"• <code>{vlt}</code> {VLT_NAME}",
        parse_mode="HTML",
    )


async def daily_command(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    uid_key = str(user.id)
    now_ts = time.time()
    day_seconds = 86400

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            uid_key,
            {
                "id": user.id,
                "first_name": user.first_name,
                "username": user.username,
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "daily_streak": 0,
                "last_daily_at": None,
                "characters": [],
                "favorites": [],
                "lang": "my",
            },
        )
        last_ts = u_doc.get("last_daily_at")
        if last_ts is not None and (now_ts - float(last_ts)) < day_seconds:
            rem = int(day_seconds - (now_ts - float(last_ts)))
            hrs, rem = divmod(rem, 3600)
            mins = rem // 60
            await update.message.reply_text(
                f"⏳ Daily bonus ယူပြီးသားပါ။ နောက်ထပ် <b>{hrs}h {mins}m</b> ကြာမှ ပြန်ယူပါ။",
                parse_mode="HTML",
            )
            return

        if last_ts is not None and (now_ts - float(last_ts)) <= day_seconds * 2:
            streak = int(u_doc.get("daily_streak", 0) or 0) + 1
        else:
            streak = 1

        reward = 50 + min(streak - 1, 7) * 15
        u_doc["daily_streak"] = streak
        u_doc["last_daily_at"] = now_ts
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + reward
        u_doc["tokens"] = u_doc["stars"]
        new_stars = u_doc["stars"]
        save_local_only(data)

    await update.message.reply_text(
        f"🎁 <b>Daily Bonus Claimed!</b>\n"
        f"• Streak: <b>{streak} day(s)</b>\n"
        f"• Reward: <code>+{reward}</code> {STAR_NAME}\n"
        f"• Balance: <code>{new_stars}</code> {STAR_NAME}",
        parse_mode="HTML",
    )


async def market_command(update: Update, context: CallbackContext) -> None:
    await update.message.reply_text(
        f"🏪 <b>Market &amp; VLT Menu</b>\n\n"
        f"• Swap Rate: <code>{VLT_SWAP_RATE}</code> {STAR_NAME} = <code>1</code> {VLT_NAME}\n"
        f"• <code>/buyvlt &lt;amount&gt;</code> — {STAR_NAME} မှ {VLT_NAME} သို့ပြောင်း\n"
        f"• <code>/sellvlt &lt;amount&gt;</code> — {VLT_NAME} မှ {STAR_NAME} သို့ပြောင်း\n"
        f"• <code>/buy &lt;ID&gt;</code> — Card ဝယ် (ULTRA / SUPREME မပါ)\n"
        f"• <code>/sell &lt;ID&gt;</code> — Card scrap ({STAR_NAME} ရမယ်)",
        parse_mode="HTML",
    )


async def buy_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await update.message.reply_text(
            f"Format: <code>/buyvlt &lt;amount&gt;</code> (Rate: {VLT_SWAP_RATE} {STAR_NAME} = 1 {VLT_NAME})",
            parse_mode="HTML",
        )
        return
    vlt_amt = int(context.args[0])
    star_cost = vlt_amt * VLT_SWAP_RATE
    uid_key = str(update.effective_user.id)

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            uid_key,
            {"id": update.effective_user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []},
        )
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < star_cost:
            await update.message.reply_text(f"{STAR_NAME} မလုံလောက်ပါ ({stars}/{star_cost})။")
            return
        u_doc["stars"] = stars - star_cost
        u_doc["tokens"] = u_doc["stars"]
        u_doc["vlt"] = int(u_doc.get("vlt", 0) or 0) + vlt_amt
        save_local_only(data)

    await update.message.reply_text(
        f"✅ Swapped <code>-{star_cost}</code> {STAR_NAME} → <code>+{vlt_amt}</code> {VLT_NAME}",
        parse_mode="HTML",
    )


async def sell_vlt_command(update: Update, context: CallbackContext) -> None:
    if not context.args or not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await update.message.reply_text(
            f"Format: <code>/sellvlt &lt;amount&gt;</code> (Rate: 1 {VLT_NAME} = {VLT_SWAP_RATE} {STAR_NAME})",
            parse_mode="HTML",
        )
        return
    vlt_amt = int(context.args[0])
    star_gain = vlt_amt * VLT_SWAP_RATE
    uid_key = str(update.effective_user.id)

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            uid_key,
            {"id": update.effective_user.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []},
        )
        vlt = int(u_doc.get("vlt", 0) or 0)
        if vlt < vlt_amt:
            await update.message.reply_text(f"{VLT_NAME} မလုံလောက်ပါ ({vlt}/{vlt_amt})။")
            return
        u_doc["vlt"] = vlt - vlt_amt
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + star_gain
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)

    await update.message.reply_text(
        f"✅ Swapped <code>-{vlt_amt}</code> {VLT_NAME} → <code>+{star_gain}</code> {STAR_NAME}",
        parse_mode="HTML",
    )


async def _gift_currency(
    update: Update, context: CallbackContext, currency: str
) -> None:
    msg = update.message
    if not msg.reply_to_message or len(context.args) != 1:
        cmd = "/giftstar" if currency == "stars" else "/giftvlt"
        await msg.reply_text(
            f"Reply to a user with: <code>{cmd} &lt;amount&gt;</code>",
            parse_mode="HTML",
        )
        return

    sender = msg.from_user
    receiver = msg.reply_to_message.from_user
    if sender.id == receiver.id:
        await msg.reply_text("ကိုယ့်ကိုယ်ကိုယ် လွှဲလို့မရပါ။")
        return
    if not context.args[0].isdigit() or int(context.args[0]) <= 0:
        await msg.reply_text("0 ထက်ကြီးတဲ့ ဂဏန်းထည့်ပါ။")
        return

    amount = int(context.args[0])
    label = STAR_NAME if currency == "stars" else VLT_NAME

    async with storage_lock:
        data = get_data()
        s_doc = data["users"].setdefault(
            str(sender.id),
            {"id": sender.id, "stars": 0, "tokens": 0, "vlt": 0, "characters": []},
        )
        s_bal = (
            int(s_doc.get("stars", s_doc.get("tokens", 0)) or 0)
            if currency == "stars"
            else int(s_doc.get("vlt", 0) or 0)
        )
        if s_bal < amount:
            await msg.reply_text(f"{label} မလုံလောက်ပါ။ ({s_bal}/{amount})")
            return

        r_doc = data["users"].setdefault(
            str(receiver.id),
            {
                "id": receiver.id,
                "first_name": receiver.first_name,
                "username": receiver.username,
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "characters": [],
            },
        )
        if currency == "stars":
            s_doc["stars"] = s_bal - amount
            s_doc["tokens"] = s_doc["stars"]
            r_doc["stars"] = (
                int(r_doc.get("stars", r_doc.get("tokens", 0)) or 0) + amount
            )
            r_doc["tokens"] = r_doc["stars"]
        else:
            s_doc["vlt"] = s_bal - amount
            r_doc["vlt"] = int(r_doc.get("vlt", 0) or 0) + amount
        save_local_only(data)

    await msg.reply_text(
        f"💸 {mention_html(sender.id, sender.first_name)} sent <code>{amount}</code> {label} "
        f"to {mention_html(receiver.id, receiver.first_name)}!",
        parse_mode="HTML",
    )


async def gift_star_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "stars")


async def gift_vlt_command(update: Update, context: CallbackContext) -> None:
    await _gift_currency(update, context, "vlt")


async def casino_command(update: Update, context: CallbackContext) -> None:
    msg = update.message
    user = update.effective_user
    uid = user.id
    uid_key = str(uid)

    if not context.args or not context.args[0].isdigit():
        await msg.reply_text(
            f"🎰 <b>Star Casino</b>\n"
            f"Format: <code>/casino &lt;amount&gt;</code>\n"
            f"• Min: <code>{CASINO_MIN_BET}</code> {STAR_NAME}\n"
            f"• Max: <code>{CASINO_MAX_BET}</code> {STAR_NAME}\n"
            f"• Payouts: <b>777 = 5x</b> • <b>3-Match = 3x</b> • <b>2-Match = 1.5x</b>",
            parse_mode="HTML",
        )
        return

    now_ts = time.time()
    last_ts = casino_cooldowns.get(uid, 0.0)
    if now_ts - last_ts < CASINO_COOLDOWN_SEC:
        rem = math.ceil(CASINO_COOLDOWN_SEC - (now_ts - last_ts))
        await msg.reply_text(f"⏳ ခဏစောင့်ပါ ({rem}s ကြာမှ ထပ်ဆော့ပါ)။")
        return

    bet = int(context.args[0])
    if bet < CASINO_MIN_BET or bet > CASINO_MAX_BET:
        await msg.reply_text(
            f"❌ လောင်းကြေးကို <code>{CASINO_MIN_BET}</code> မှ <code>{CASINO_MAX_BET}</code> {STAR_NAME} အတွင်း ထည့်ပါ။",
            parse_mode="HTML",
        )
        return

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            uid_key,
            {
                "id": uid,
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
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < bet:
            await msg.reply_text(f"❌ {STAR_NAME} မလုံလောက်ပါ။ ({stars}/{bet})")
            return

        u_doc["stars"] = stars - bet
        u_doc["tokens"] = u_doc["stars"]
        casino_cooldowns[uid] = now_ts
        save_local_only(data)

    dice_msg = await msg.reply_dice(emoji="🎰")
    val = dice_msg.dice.value if dice_msg.dice else 0

    two_match_values = {
        2, 3, 4, 5, 6, 17, 33, 49,
        16, 21, 23, 24, 27, 32, 38, 42,
        44, 48, 54, 59, 60, 61, 62, 63,
    }
    if val == 64:
        mult = 5.0
        result_label = "🎉 JACKPOT (777) — 5x!"
    elif val in (1, 22, 43):
        mult = 3.0
        result_label = "✨ TRIPLE MATCH — 3x!"
    elif val in two_match_values:
        mult = 1.5
        result_label = "👍 PAIR — 1.5x!"
    else:
        mult = 0.0
        result_label = "💨 Better luck next time!"

    payout = int(bet * mult)
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(
            uid_key, {"id": uid, "stars": 0, "tokens": 0, "vlt": 0, "characters": []}
        )
        if payout > 0:
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + payout
            u_doc["tokens"] = u_doc["stars"]
            save_local_only(data)
        new_stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)

    await asyncio.sleep(2.2)
    net = payout - bet
    net_str = f"+{net}" if net >= 0 else str(net)
    await msg.reply_text(
        f"🎰 <b>{result_label}</b>\n"
        f"• Player: {mention_html(uid, user.first_name)}\n"
        f"• Bet: <code>{bet}</code> {STAR_NAME}\n"
        f"• Payout: <code>{payout}</code> {STAR_NAME} (<code>{net_str}</code>)\n"
        f"• Balance: <code>{new_stars}</code> {STAR_NAME}",
        parse_mode="HTML",
    )


async def buy_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text(
            "Format: <code>/buy &lt;ID&gt;</code> (ULTRA / SUPREME ဝယ်မရပါ)",
            parse_mode="HTML",
        )
        return
    cid = context.args[0].strip()
    user = update.effective_user
    uid_key = str(user.id)

    should_refresh = False
    card_snapshot = None
    async with storage_lock:
        data = get_data()
        card = data.get("characters", {}).get(cid)
        if not isinstance(card, dict):
            await update.message.reply_text("Card ID မတွေ့ပါ။")
            return

        rarity_low = str(card.get("rarity") or "").lower()
        if "ultra" in rarity_low or "supreme" in rarity_low:
            await update.message.reply_text(
                "❌ ULTRA နဲ့ SUPREME ကဒ်တွေကို <code>/buy</code> နဲ့ ဝယ်လို့မရပါ။",
                parse_mode="HTML",
            )
            return

        if not _is_card_available_for_spawn_or_buy(card):
            await update.message.reply_text("❌ ဒီ Limited ကဒ် အရေအတွက် ပြည့်သွားပါပြီ။")
            return

        price = get_card_price(card)
        u_doc = data["users"].setdefault(
            uid_key,
            {
                "id": user.id,
                "first_name": user.first_name,
                "username": user.username,
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "characters": [],
            },
        )
        stars = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0)
        if stars < price:
            await update.message.reply_text(f"{STAR_NAME} မလုံလောက်ပါ ({stars}/{price})။")
            return

        won_card = dict(card)
        if _normalize_card_meta(card)["edition_mode"] == "limited":
            card["edition_claimed"] = int(card.get("edition_claimed", 0) or 0) + 1
            won_card["edition_claimed"] = card["edition_claimed"]
            should_refresh = True
            card_snapshot = dict(card)

        u_doc["stars"] = stars - price
        u_doc["tokens"] = u_doc["stars"]
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, won_card)
        save_local_only(data)

    if should_refresh and card_snapshot:
        await _refresh_channel_card_meta(context.bot, card_snapshot)

    status_line = (
        f"♻️ Duplicate Auto-Converted → <code>+{vlt_gained}</code> {VLT_NAME} "
        f"(Balance: <code>{new_vlt}</code> {VLT_NAME})"
        if is_dup
        else "✅ Added to Vault"
    )
    await update.message.reply_photo(
        photo=card["img_url"],
        caption=(
            f"🛒 <b>Bought Successfully!</b>\n"
            f"• Card: <code>{escape(str(card['name']))}</code> (ID: <code>{escape(cid)}</code>)\n"
            f"• Paid: <code>-{price}</code> {STAR_NAME}\n"
            f"• Balance: <code>{stars - price}</code> {STAR_NAME}\n"
            f"• {status_line}"
        ),
        parse_mode="HTML",
    )


async def sell_command(update: Update, context: CallbackContext) -> None:
    if not context.args:
        await update.message.reply_text("Format: <code>/sell &lt;ID&gt;</code>", parse_mode="HTML")
        return
    cid = context.args[0].strip()
    uid_key = str(update.effective_user.id)

    async with storage_lock:
        data = get_data()
        u_doc = data["users"].get(uid_key)
        chars = (u_doc or {}).get("characters", [])
        idx = next(
            (i for i, c in enumerate(chars) if isinstance(c, dict) and str(c.get("id")) == cid),
            None,
        )
        if idx is None:
            await update.message.reply_text("သင့် Vault ထဲမှာ ဒီ Card ID မရှိပါ။")
            return
        target = chars.pop(idx)
        scrap_stars = get_card_price(target)
        u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + scrap_stars
        u_doc["tokens"] = u_doc["stars"]
        save_local_only(data)

    await update.message.reply_text(
        f"🔥 Scrapped <code>{escape(str(target.get('name', 'Unknown')))}</code> (ID: <code>{escape(cid)}</code>) "
        f"for <code>+{scrap_stars}</code> {STAR_NAME}!",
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
                            f"✅ Confirm Scrap (+{sell_price} ⭐)",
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
            u_doc["stars"] = int(u_doc.get("stars", u_doc.get("tokens", 0)) or 0) + sell_price
            u_doc["tokens"] = u_doc["stars"]
            new_bal = u_doc["stars"]
            save_local_only(data)

    await query.answer(f"Scrapped for +{sell_price} {STAR_NAME}!", show_alert=True)
    await query.edit_message_text(
        f"🔥 <b>Scrapped Successfully!</b>\n\n"
        f"• Card: <code>{escape(str(target_char.get('name', 'Unknown')))}</code> "
        f"(ID: <code>{escape(str(cid))}</code>)\n"
        f"• Received: <code>+{sell_price}</code> {STAR_NAME}\n"
        f"• New Balance: <code>{new_bal}</code> {STAR_NAME}",
        parse_mode="HTML",
    )


# ==========================================
# Spawn Reveal & Start Menu
# ==========================================
async def reveal_character_name(update: Update, context: CallbackContext) -> None:
    chat_id = update.effective_chat.id

    async with _get_grab_lock(chat_id):
        async with storage_lock:
            data = get_data()
            character, grabbed = _get_active_spawn_for_chat(chat_id, data)

    if not character:
        await update.message.reply_text("❌ ʟᴀᴛᴇꜱᴛ ꜱᴘᴀᴡɴ ᴡᴀɪꜰᴜ ɴᴏᴛ ꜰᴏᴜɴᴅ ɪɴ ᴛʜɪꜱ ᴄʜᴀᴛ.")
        return
    if grabbed:
        await update.message.reply_text("🚫 ᴛʜɪꜱ ᴡᴀɪꜰᴜ ʜᴀꜱ ᴀʟʀᴇᴀᴅʏ ʙᴇᴇɴ ɢʀᴀʙʙᴇᴅ.")
        return

    safe_name = escape(str(character["name"]))
    safe_cat = escape(str(character.get("category") or character.get("anime") or "Anime"))
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("⚡ Grab Now", switch_inline_query_current_chat="")]]
    )
    await update.message.reply_text(
        f"🫧 <b>𝗡𝗮𝗺𝗲:</b> <code>{safe_name}</code>\n"
        f"🏖️ <b>𝗖𝗮𝘁𝗲𝗴𝗼𝗿𝘆:</b> <code>{safe_cat}</code>\n"
        f"📋 <b>𝗖𝗼𝗽𝘆 & 𝗚𝗿𝗮𝗯:</b> <code>/grab {safe_name}</code>",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


START_TEXT_MY = (
    "<b>𝐓ᴏᴍ</b> ✨\n"
    "━━━━━━━━━━━━━━━\n"
    "<b>Anime ကမ္ဘာကြီးက သင့်ကို စောင့်ကြိုနေပါတယ်</b>\n\n"
    "• ဇာတ်ကောင်များ ကျပန်းပေါ်လာပါမည်။\n"
    "• အခြားသူများမလုပ်မီ သင့်စိတ်ကြိုက် waifus နှင့် စုဆောင်းပါ။\n"
    "• ⭐ Star နဲ့ 💠 VLT နှစ်မျိုးစနစ်ဖြင့် ယှဉ်ပြိုင်ပါ။\n\n"
    "<blockquote><b>စုဆောင်းပါ • ရယူပါ • ယှဉ်ပြိုင်ပါ</b></blockquote>"
)

START_TEXT_EN = (
    "<b>𝐓ᴏᴍ</b> ✨\n"
    "━━━━━━━━━━━━━━━\n"
    "<b>The Anime world is waiting for you.</b>\n\n"
    "• Characters will appear randomly.\n"
    "• Catch and collect your favorite characters before others do.\n"
    "• Compete with ⭐ Star and 💠 VLT.\n\n"
    "<blockquote><b>Collect • Grab • Compete</b></blockquote>"
)


def _add_group_url(bot_username: str | None) -> str:
    uname = (bot_username or "").lstrip("@")
    return f"https://t.me/{uname}?startgroup=true" if uname else "https://t.me/"


def _start_text_and_keyboard(
    lang: str, is_privileged: bool, bot_username: str | None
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
        "• <code>/grab &lt;name&gt;</code> — Grab character (+⭐ Star, dup→💠 VLT)\n"
        "• <code>/balance</code> — Check ⭐ Star &amp; 💠 VLT\n"
        "• <code>/daily</code> — Daily streak bonus\n"
        "• <code>/market</code> — VLT swap &amp; shop info\n"
        "• <code>/buyvlt &lt;amt&gt;</code> &amp; <code>/sellvlt &lt;amt&gt;</code> — Swap ⭐/💠\n"
        "• <code>/buy &lt;ID&gt;</code> &amp; <code>/sell &lt;ID&gt;</code> — Buy/Scrap card\n"
        "• <code>/giftstar</code> &amp; <code>/giftvlt</code> — Send currency\n"
        "• <code>/casino &lt;amt&gt;</code> — Play slots with ⭐ Star\n"
        "• <code>/w</code>, <code>/harem</code>, <code>/fav</code>, <code>/gstop</code>, <code>/gift</code>, <code>/trade</code>, <code>/check</code>, <code>/find</code>"
    )
    if is_privileged:
        msg += (
            "\n\n<b>Admin / Sudo:</b>\n"
            "• Reply photo + <code>/upload &lt;Name&gt;</code>\n"
            "• <code>/delete</code>, <code>/update</code>, <code>/give</code>, <code>/transfer</code>, <code>/syncdata</code>, <code>/stats</code>, <code>/ping</code>"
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
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "characters": [],
                "favorites": [],
                "lang": "my",
            }
        else:
            u_doc["first_name"] = user.first_name
            u_doc["username"] = user.username
            u_doc.setdefault("lang", "my")
            u_doc.setdefault("stars", int(u_doc.get("tokens", 0) or 0))
            u_doc.setdefault("vlt", 0)
        save_local_only(data)

    lang = await get_user_lang(user.id)
    privileged = await is_admin_or_sudo(user.id)
    text, kb = _start_text_and_keyboard(lang, privileged, context.bot.username)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def help_command(update: Update, context: CallbackContext) -> None:
    privileged = await is_admin_or_sudo(update.effective_user.id)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]])
    await update.message.reply_text(_help_text(privileged), parse_mode="HTML", reply_markup=kb)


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
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]])
        await query.edit_message_text(_help_text(privileged), parse_mode="HTML", reply_markup=kb)
    elif action == "top":
        await query.answer()
        async with storage_lock:
            data = get_data()
            users = list(data["users"].values())
        ranked = sorted(users, key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
        lines = ["<b>🏆 Top 10 Collectors:</b>\n───────────────────"]
        for i, u in enumerate(ranked, start=1):
            uid = u.get("id") or u.get("user_id")
            raw_name = str(u.get("first_name") or u.get("username") or "Unknown")
            cnt = len(u.get("characters", []))
            lines.append(f"{i}. {_format_user_mention(uid, raw_name)} - <b>{cnt}</b>")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="menu:home")]])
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
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("☁️ Sync", callback_data="menu:sync"),
                    InlineKeyboardButton("⬅️ Back", callback_data="menu:home"),
                ]
            ]
        )
        await query.edit_message_text(
            f"<b>🛠 Admin Panel</b>\n\n• Users: <code>{u_cnt}</code>\n• Groups: <code>{g_cnt}</code>\n• Cards: <code>{c_cnt}</code>",
            parse_mode="HTML",
            reply_markup=kb,
        )
    elif action == "sync":
        if int(user.id) != int(ADMIN_ID):
            await query.answer("Main Admin only!", show_alert=True)
            return
        ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
        await query.answer("✅ Synced!" if ok else "⚠️ Local only.", show_alert=True)


async def fav(update: Update, context: CallbackContext) -> None:
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("𝙋𝙡𝙚𝙖𝙨𝙚 𝙥𝙧𝙤𝙫𝙞𝙙𝙚 𝙒𝘼𝙄𝙁𝙐 𝙞𝙙...")
        return
    character_id = context.args[0]
    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(user_id))
    character = next((c for c in (user or {}).get("characters", []) if c.get("id") == character_id), None)
    if not character:
        await update.message.reply_text("𝙏𝙝𝙞𝙨 𝙒𝘼𝙄𝙁𝙐 𝙞𝙨 𝙉𝙤𝙩 𝙄𝙣 𝙮𝙤𝙪𝙧 𝙒𝘼𝙄𝙁𝙐 𝙡𝙞𝙨𝙩")
        return
    buttons = [[InlineKeyboardButton("Yes", callback_data=f"yes_{character_id}"), InlineKeyboardButton("No", callback_data=f"no_{character_id}")]]
    cat_label = character.get("category") or character.get("anime") or "Anime"
    await update.message.reply_photo(
        photo=character["img_url"],
        caption=f"<b>Do you want to make this waifu your favorite..!</b>\n↬ <code>{escape(character['name'])}</code> <code>({escape(cat_label)})</code>",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML",
    )


async def handle_yes(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    await query.answer()
    character_id = query.data.split("_")[1]
    async with storage_lock:
        data = get_data()
        u_doc = data["users"].setdefault(str(query.from_user.id), {"id": query.from_user.id})
        u_doc["favorites"] = [character_id]
        save_local_only(data)
    await query.edit_message_caption(caption="Waifu marked as favorite!")


async def handle_no(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    await query.answer("Okay, no worries!")
    await query.edit_message_caption(caption="Action canceled.")


async def change_time(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    chat = update.effective_chat
    try:
        member = await chat.get_member(user.id)
        if member.status not in ("administrator", "creator") and int(user.id) != int(ADMIN_ID):
            await update.message.reply_text("You do not have permission to use this command.")
            return
        if len(context.args) != 1:
            await update.message.reply_text("Format: /changetime <20-10000>")
            return
        new_frequency = int(context.args[0])
        if new_frequency < 20 or new_frequency > 10000:
            await update.message.reply_text("Use a number between 20 and 10000.")
            return
        async with storage_lock:
            data = get_data()
            g_doc = data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})
            g_doc["message_frequency"] = new_frequency
            save_local_only(data)
        await update.message.reply_text(f"Successfully changed spawn frequency to every {new_frequency} messages.")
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
        g_doc = data["groups"].setdefault(str(chat.id), {"group_id": chat.id, "group_name": chat.title, "count": 0})
        g_doc["message_frequency"] = new_frequency
        save_local_only(data)
    await update.message.reply_text(f"Successfully changed spawn frequency to every {new_frequency} messages.")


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
        targets = {cid for cid in ([g.get("group_id") for g in data["groups"].values()] + [u.get("id") for u in data["users"].values()]) if cid is not None}
    failed_sends = 0
    for chat_id in targets:
        try:
            await context.bot.forward_message(chat_id=chat_id, from_chat_id=message_to_broadcast.chat_id, message_id=message_to_broadcast.message_id)
        except Exception:
            failed_sends += 1
    await update.message.reply_text(f"Broadcast complete. Failed to send to {failed_sends} chats/users.")


async def sync_channel_command(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        await update.message.reply_text("You are not authorized to use this command.")
        return
    ok = await flush_channel_now("Bot Data Backup (Manual Sync)")
    await update.message.reply_text("✅ Data synced to DATA_CHANNEL_ID." if ok else "⚠️ Saved locally.")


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
        character, viewer_doc, update.effective_user.first_name, viewer_id=update.effective_user.id
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Your Copies", callback_data=f"slaves_{character['id']}_{owned_cnt}")]])
    await context.bot.send_photo(chat_id=update.effective_chat.id, photo=character["img_url"], caption=response_message, parse_mode="HTML", reply_markup=keyboard)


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
        found = [c for c in data["characters"].values() if search_query in c.get("name", "").lower()]
    if found:
        lines = [
            f"• <code>{escape(str(c['id']))}</code> — <b>{escape(c['name'])}</b> | "
            f"{_format_edition_label(c)} | 💰 <code>{get_card_price(c)}</code> | x{_count_user_card(viewer_doc, str(c['id']))}"
            for c in found[:10]
        ]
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
        await message.reply_html("<b>You need to reply to a user's message to gift a character!</b>")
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
    character = next((c for c in (sender or {}).get("characters", []) if isinstance(c, dict) and c.get("id") == character_id), None)
    if not character:
        await message.reply_text("You don't have this character in your collection!")
        return
    if sender_id in pending_gifts:
        await message.reply_html("<b>You already have a pending gift. Confirm or cancel it first.</b>")
        return
    pending_gifts[sender_id] = {
        "character": character,
        "receiver_id": receiver.id,
        "receiver_username": receiver.username,
        "receiver_first_name": receiver.first_name,
    }
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("Confirm ✅", callback_data="confirm_gift"), InlineKeyboardButton("Cancel ❌", callback_data="cancel_gift")]]
    )
    await message.reply_text(
        f"<b>Gift {escape(character['name'])} (<code>{escape(str(character['id']))}</code>) to {mention_html(receiver.id, receiver.first_name)}?</b>",
        reply_markup=keyboard,
        parse_mode="HTML",
    )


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
            s_doc = data["users"].setdefault(str(sender_id), {"id": sender_id, "characters": []})
            r_doc = data["users"].setdefault(str(receiver_id), {"id": receiver_id, "username": gift["receiver_username"], "first_name": gift["receiver_first_name"], "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
            if gift["character"] in s_doc.get("characters", []):
                s_doc["characters"].remove(gift["character"])
            r_doc.setdefault("characters", []).append(gift["character"])
            save_local_only(data)
        del pending_gifts[sender_id]
        await query.message.edit_text(f"🎁 Successfully gifted to {mention_html(receiver_id, gift['receiver_first_name'])}!", parse_mode="HTML")
    elif query.data == "cancel_gift":
        del pending_gifts[sender_id]
        await query.message.edit_text("❌️ Gifting cancelled.")


async def handle_trade_command(update: Update, context: CallbackContext):
    message = update.message
    sender_id = message.from_user.id
    if not message.reply_to_message or len(context.args) != 2:
        await message.reply_html("<b>Reply to a user: /trade id1 id2</b>")
        return
    receiver_id = message.reply_to_message.from_user.id
    if sender_id == receiver_id:
        await message.reply_html("<b>You can't trade with yourself!</b>")
        return
    sender_char_id, receiver_char_id = context.args[0], context.args[1]
    async with storage_lock:
        data = get_data()
        sender = data["users"].get(str(sender_id))
        receiver = data["users"].get(str(receiver_id))
    s_char = next((c for c in (sender or {}).get("characters", []) if c.get("id") == sender_char_id), None)
    r_char = next((c for c in (receiver or {}).get("characters", []) if c.get("id") == receiver_char_id), None)
    if not s_char or not r_char:
        await message.reply_text("One of the characters was not found in collections.")
        return
    pending_trades_map[(sender_id, receiver_id)] = {"sender_character_id": sender_char_id, "receiver_character_id": receiver_char_id}
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Confirm ✅", callback_data="confirm_trade"), InlineKeyboardButton("Cancel ❌", callback_data="cancel_trade")]])
    await message.reply_html(f"{mention_html(receiver_id, message.reply_to_message.from_user.first_name)}, do you accept this trade?", reply_markup=keyboard)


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
            s_char = next((c for c in (s_doc or {}).get("characters", []) if c.get("id") == trade_data["sender_character_id"]), None)
            r_char = next((c for c in (r_doc or {}).get("characters", []) if c.get("id") == trade_data["receiver_character_id"]), None)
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
                "stars": 0,
                "tokens": 0,
                "vlt": 0,
                "characters": [],
                "favorites": [],
                "lang": "my",
            },
        )
        is_dup, vlt_gained, new_vlt = _grant_card_or_convert_vlt(u_doc, character)
        save_local_only(data)

    status_line = (
        f"♻️ Duplicate Auto-Converted → <code>+{vlt_gained}</code> {VLT_NAME} "
        f"(Balance: <code>{new_vlt}</code> {VLT_NAME})"
        if is_dup
        else "✅ Added to Vault"
    )
    await update.message.reply_photo(
        photo=character["img_url"],
        caption=(
            f"🍀 Target: {mention_html(receiver.id, receiver.first_name)} (<code>{receiver.id}</code>)\n"
            f"🍥 Name : {escape(str(character['name']))}\n"
            f"🆔 ID : {escape(str(character['id']))}\n"
            f"{status_line}"
        ),
        parse_mode="HTML",
    )


async def add_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    if not update.message.reply_to_message:
        return
    target = update.message.reply_to_message.from_user
    sudo_title = " ".join(context.args) if context.args else "Sudo User"
    async with storage_lock:
        data = get_data()
        data["sudo_users"][str(target.id)] = {"id": target.id, "user_id": target.id, "username": target.username or target.first_name, "sudo_title": sudo_title}
        save_local_only(data)
    await update.message.reply_text(f"Added {mention_html(target.id, target.first_name)} as sudo.", parse_mode="HTML")


async def remove_sudo_command(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or not update.message.reply_to_message:
        return
    async with storage_lock:
        data = get_data()
        data["sudo_users"].pop(str(update.message.reply_to_message.from_user.id), None)
        save_local_only(data)
    await update.message.reply_text("Removed from sudo users.")


async def sudo_list_command(update: Update, context: CallbackContext):
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    async with storage_lock:
        data = get_data()
        users = list(data["sudo_users"].values())
    if not users:
        await update.message.reply_text("No sudo users found.")
        return
    await update.message.reply_text("Sudo Users:\n" + "\n".join(f"- {u.get('id')} (@{u.get('username')})" for u in users))


async def transfer(update: Update, context: CallbackContext):
    if int(update.effective_user.id) != int(ADMIN_ID) or len(context.args) != 2:
        return
    sender_id, receiver_id = int(context.args[0]), int(context.args[1])
    context.user_data["transfer"] = {"sender_id": sender_id, "receiver_id": receiver_id}
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Yes, Transfer", callback_data="confirm_transfer"), InlineKeyboardButton("❌ No, Cancel", callback_data="cancel_transfer")]])
    await update.message.reply_text(f"Transfer all characters from {sender_id} to {receiver_id}?", reply_markup=keyboard)


async def transfer_confirm(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    t_data = context.user_data.get("transfer")
    if query.data == "confirm_transfer" and t_data:
        s_key = str(t_data["sender_id"])
        r_key = str(t_data["receiver_id"])
        added_count = 0
        dup_count = 0
        total_vlt = 0
        async with storage_lock:
            data = get_data()
            s_doc = data["users"].setdefault(s_key, {"id": t_data["sender_id"], "characters": []})
            r_doc = data["users"].setdefault(r_key, {"id": t_data["receiver_id"], "stars": 0, "tokens": 0, "vlt": 0, "characters": []})
            for card in list(s_doc.get("characters", [])):
                if not isinstance(card, dict):
                    continue
                is_dup, vlt_gained, _ = _grant_card_or_convert_vlt(r_doc, card)
                if is_dup:
                    dup_count += 1
                    total_vlt += vlt_gained
                else:
                    added_count += 1
            s_doc["characters"] = []
            new_vlt_bal = int(r_doc.get("vlt", 0) or 0)
            save_local_only(data)
        await query.edit_message_text(
            f"✅ <b>Transfer Completed!</b>\n"
            f"• Added to Vault: <code>{added_count}</code>\n"
            f"• Duplicate → VLT: <code>{dup_count}</code> (<code>+{total_vlt}</code> {VLT_NAME})\n"
            f"• Receiver VLT Balance: <code>{new_vlt_bal}</code> {VLT_NAME}",
            parse_mode="HTML",
        )
    elif query.data == "cancel_transfer":
        await query.edit_message_text("Transfer canceled.")


# ==========================================
# Vault Collection (/harem), Leaderboard & Inline
# ==========================================
async def harem(update: Update, context: CallbackContext, page=0, edit=False) -> None:
    target_user = update.effective_user
    user_id = target_user.id
    async with storage_lock:
        data = get_data()
        user = data["users"].get(str(user_id))
        all_chars_map = data.get("characters", {})
    if not user:
        return
    raw_characters = [c for c in user.get("characters", []) if isinstance(c, dict)]
    if not raw_characters:
        return
    characters = [{**c, **(all_chars_map.get(str(c.get("id", ""))) or {})} for c in raw_characters]
    total_owned = len(characters)
    unique_chars = sorted(
        {str(c.get("id")): c for c in characters}.values(),
        key=lambda x: (str(x.get("category") or x.get("anime") or "Anime"), str(x.get("id") or "")),
    )
    counts: dict[str, int] = {}
    for c in characters:
        cid = str(c.get("id"))
        counts[cid] = counts.get(cid, 0) + 1
    per_page = 10
    total_pages = max(1, math.ceil(len(unique_chars) / per_page))
    page = 0 if page < 0 or page >= total_pages else page
    page_items = unique_chars[page * per_page : (page + 1) * per_page]
    cat_totals: dict[str, int] = {}
    for c in characters:
        cat_name = str(c.get("category") or c.get("anime") or "Anime")
        cat_totals[cat_name] = cat_totals.get(cat_name, 0) + 1

    owner_display = _format_user_mention(user.get("id") or user_id, str(user.get("first_name") or target_user.first_name or "Collector"))
    msg_text = (
        f"{owner_display}\n"
        f"<blockquote><b>Your Vault</b> • {total_owned} pts\n"
        f"Collector\n"
        f"Page {page + 1}/{total_pages} • {len({str(c.get('id')) for c in characters})} unique • {total_owned} total</blockquote>\n"
    )
    for cat_name, group_items in groupby(page_items, key=lambda x: str(x.get("category") or x.get("anime") or "Anime")):
        group_list = list(group_items)
        msg_text += f"\n✨ <b>{escape(cat_name)}</b> {len(group_list)}/{cat_totals.get(cat_name, len(group_list))}\n"
        for c in group_list:
            cid = str(c.get("id"))
            r_sign = str(c.get("rarity") or "🟤")[0]
            msg_text += f"<code>{escape(cid)}</code> {r_sign} • <b>{escape(str(c.get('name', 'Unknown')))}</b> <b>(x{counts.get(cid, 1)})</b>\n"

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("< Prev", callback_data=f"harem:{page - 1}:{user_id}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next >", callback_data=f"harem:{page + 1}:{user_id}"))
    rows = ([nav] if nav else []) + [[InlineKeyboardButton("🪼 Inline Vault", switch_inline_query_current_chat=f"harem.{user_id}")]]
    reply_markup = InlineKeyboardMarkup(rows)

    target_msg = update.message or (update.callback_query.message if update.callback_query else None)
    photo_url = characters[0].get("img_url")
    if target_msg and photo_url:
        if edit:
            await target_msg.edit_caption(caption=msg_text, reply_markup=reply_markup, parse_mode="HTML")
        else:
            await target_msg.reply_photo(photo=photo_url, caption=msg_text, reply_markup=reply_markup, parse_mode="HTML")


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
    ranked = sorted(users, key=lambda u: len(u.get("characters", [])), reverse=True)[:10]
    lines = ["<b>🏆 Top 10 Collectors:</b>\n───────────────────"]
    for i, u in enumerate(ranked, start=1):
        lines.append(f"{i}. {_format_user_mention(u.get('id'), str(u.get('first_name') or u.get('username') or 'Unknown'))} - <b>{len(u.get('characters', []))}</b>")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def stats(update: Update, context: CallbackContext) -> None:
    if int(update.effective_user.id) != int(ADMIN_ID):
        return
    async with storage_lock:
        data = get_data()
    await update.message.reply_text(f"Users: {len(data['users'])}\nGroups: {len(data['groups'])}\nCards: {len(data['characters'])}")


async def ping(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id):
        return
    t0 = time.time()
    m = await update.message.reply_text("Pong!")
    await m.edit_text(f"Pong! {round((time.time() - t0) * 1000, 2)}ms")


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
    results = [
        InlineQueryResultPhoto(
            id=f"{c['id']}_{offset}_{time.time()}",
            photo_url=c["img_url"],
            thumbnail_url=c["img_url"],
            caption=_build_viewer_card_caption(c, target_doc, target_name, viewer_id=target_uid),
            parse_mode="HTML",
        )
        for c in page_chars
        if c.get("img_url")
    ]
    await update.inline_query.answer(results, next_offset=str(offset + len(page_chars)), cache_time=5)


# ==========================================
# Upload Wizard (Limited Count + @username Owner)
# ==========================================
WRONG_FORMAT_TEXT = "Format: /upload <Name>"


def _category_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🏖️ Anime", callback_data="up_cat:1"), InlineKeyboardButton("🌸 Waifu", callback_data="up_cat:2")],
            [InlineKeyboardButton("⚡ Husbando", callback_data="up_cat:3"), InlineKeyboardButton("👥 Duo", callback_data="up_cat:4")],
            [InlineKeyboardButton("🎮 Game", callback_data="up_cat:5"), InlineKeyboardButton("✨ Custom", callback_data="up_cat:6")],
            [InlineKeyboardButton("✍️ Type Custom Category", callback_data="up_cat:custom_text")],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_cat:cancel")],
        ]
    )


def _rarity_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("1 (🟤 COMMON • 5⭐)", callback_data="up_rar:1"), InlineKeyboardButton("2 (⚪ UNCOMMON • 10⭐)", callback_data="up_rar:2")],
            [InlineKeyboardButton("3 (🫐 RARE • 25⭐)", callback_data="up_rar:3"), InlineKeyboardButton("4 (🌕 GOLDENMOON • 100⭐)", callback_data="up_rar:4")],
            [InlineKeyboardButton("5 (🐦‍🔥 INCREDIBLE • 250⭐)", callback_data="up_rar:5"), InlineKeyboardButton("6 (⚜️ DIVINE • 500⭐)", callback_data="up_rar:6")],
            [InlineKeyboardButton("7 (🦚 CROSSVERSE • 1000⭐)", callback_data="up_rar:7"), InlineKeyboardButton("8 (🪞 SUPREME • 2000⭐)", callback_data="up_rar:8")],
            [InlineKeyboardButton("9 (🎞 ULTRA • 3000⭐)", callback_data="up_rar:9")],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_rar:cancel")],
        ]
    )


def _type_picker_keyboard() -> InlineKeyboardMarkup:
    rows = []
    ordered_keys = [17] + list(range(1, 17))
    for i in range(0, len(ordered_keys), 3):
        rows.append([InlineKeyboardButton(f"{EVENT_MAPPING[k]['sign']} {EVENT_MAPPING[k]['name']}", callback_data=f"up_type:{k}") for k in ordered_keys[i : i + 3]])
    rows.append([InlineKeyboardButton("✍️ Type Custom Type", callback_data="up_type:custom_text")])
    rows.append([InlineKeyboardButton("❌ Cancel", callback_data="up_type:cancel")])
    return InlineKeyboardMarkup(rows)


def _edition_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("♾️ Unlimited", callback_data="up_ed:unlimited"), InlineKeyboardButton("🔒 Limited", callback_data="up_ed:limited")],
            [InlineKeyboardButton("❌ Cancel", callback_data="up_ed:cancel")],
        ]
    )


def _owner_mode_picker_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("⚡ First Grabber", callback_data="up_own:first_grab")],
            [InlineKeyboardButton("👤 Preset Owner (@username)", callback_data="up_own:preset")],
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
    edition_limit: int = 0,
    owner_mode: str = "none",
    owner_name: str = "",
    owner_username: str = "",
    owner_id=None,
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
    clean_limit = max(0, int(edition_limit or 0)) if edition_mode == "limited" else 0
    owner_mode = owner_mode if owner_mode in OWNER_MODES else "none"
    clean_uname = _normalize_owner_username(owner_username or owner_name)
    clean_owner = f"@{clean_uname}" if clean_uname else (owner_name or "").strip()
    if owner_mode == "none":
        clean_owner = ""
        clean_uname = ""
        owner_id = None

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
        "edition_limit": clean_limit,
        "edition_claimed": 0,
        "owner_mode": owner_mode,
        "owner": clean_owner,
        "owner_username": clean_uname,
        "owner_id": owner_id,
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

    sent_msg = await context.bot.send_photo(chat_id=CARD_CHANNEL_ID, photo=photo_payload, caption=caption, parse_mode="HTML")
    stored_img = sent_msg.photo[-1].file_id if sent_msg.photo else str(img_source)
    character = {**draft_character, "img_url": stored_img, "message_id": sent_msg.message_id}

    async with storage_lock:
        data = get_data()
        data["characters"][char_id] = character
        save_local_only(data)

    await reply_target.reply_text(
        f"✅ ID: <code>{char_id}</code> | {escape(character_name)} | {_format_edition_label(character)} | {get_card_price(character)} {STAR_NAME}",
        parse_mode="HTML",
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
        await update.message.reply_text(f"🏆 Choose <b>Rarity</b>:", parse_mode="HTML", reply_markup=_rarity_picker_keyboard())
    elif step == "custom_type":
        pending["type_value"] = raw_val.replace("-", " ").strip()
        pending["awaiting"] = None
        await update.message.reply_text(f"🎟️ Choose <b>Edition</b>:", parse_mode="HTML", reply_markup=_edition_picker_keyboard())
    elif step == "edition_limit":
        if not raw_val.isdigit() or int(raw_val) <= 0:
            await update.message.reply_text("❌ 1 ထက်ကြီးတဲ့ ဂဏန်းပဲ ရိုက်ထည့်ပေးပါ (ဥပမာ <code>5</code>)။", parse_mode="HTML")
            return
        limit_num = int(raw_val)
        pending["edition_limit"] = limit_num
        pending["awaiting"] = None
        await update.message.reply_text(f"🎟️ Edition: <b>🔒 Limited (0/{limit_num})</b>\n👑 Choose <b>Channel Owner</b> mode:", parse_mode="HTML", reply_markup=_owner_mode_picker_keyboard())
    elif step == "preset_owner":
        owner_uname = _normalize_owner_username(raw_val)
        if not owner_uname:
            await update.message.reply_text("❌ Username ပဲ ရိုက်ထည့်ပေးပါ (ဥပမာ <code>@MgBanOffcial</code>)။", parse_mode="HTML")
            return
        owner_display = f"@{owner_uname}"
        pending_uploads.pop(user_id, None)
        status_msg = await update.message.reply_text(f"⏳ Uploading <b>{escape(pending['name'])}</b>...", parse_mode="HTML")
        await _publish_character_card(
            context, status_msg, pending["img_bytes"], pending["name"], pending["category"],
            pending["rarity_num"], pending["type_value"], edition_mode=pending["edition_mode"],
            edition_limit=pending.get("edition_limit", 0), owner_mode="preset",
            owner_name=owner_display, owner_username=owner_uname, owner_id=None,
        )


async def upload(update: Update, context: CallbackContext) -> None:
    user_id = update.effective_user.id
    if not await is_admin_or_sudo(user_id):
        await update.message.reply_text("Ask My Admin...")
        return
    args = context.args or []
    replied = update.message.reply_to_message
    replied_photo = replied.photo[-1] if (replied and replied.photo) else None
    if replied_photo and len(args) >= 1:
        character_name = " ".join(args).replace("-", " ").strip().title() or "Unknown"
        tg_file = await replied_photo.get_file()
        buf = io.BytesIO()
        await tg_file.download_to_memory(out=buf)
        pending_uploads[user_id] = {
            "img_bytes": buf.getvalue(), "name": character_name, "category": "Anime",
            "rarity_num": 1, "type_value": 17, "edition_mode": "unlimited", "edition_limit": 0,
            "owner_mode": "none", "owner": "", "owner_username": "", "owner_id": None, "awaiting": None,
        }
        await update.message.reply_text(f"🫧 <b>{escape(character_name)}</b>\n🏖️ Choose <b>Category</b>:", parse_mode="HTML", reply_markup=_category_picker_keyboard())
        return
    await update.message.reply_text(WRONG_FORMAT_TEXT)


async def upload_category_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.edit_message_text("❌ Cancelled.")
        return
    pending = pending_uploads.get(user_id)
    if not pending:
        return
    if choice == "custom_text":
        pending["awaiting"] = "custom_category"
        await query.edit_message_text("✍️ Send the <b>Category</b> name:", parse_mode="HTML")
        return
    pending["category"] = CATEGORY_MAP.get(choice, "Anime")
    await query.edit_message_text("🏆 Choose <b>Rarity</b>:", parse_mode="HTML", reply_markup=_rarity_picker_keyboard())


async def upload_rarity_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.edit_message_text("❌ Cancelled.")
        return
    pending = pending_uploads.get(user_id)
    if not pending:
        return
    pending["rarity_num"] = int(choice)
    await query.edit_message_text("🧬 Choose <b>Type</b>:", parse_mode="HTML", reply_markup=_type_picker_keyboard())


async def upload_type_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.edit_message_text("❌ Cancelled.")
        return
    pending = pending_uploads.get(user_id)
    if not pending:
        return
    if choice == "custom_text":
        pending["awaiting"] = "custom_type"
        await query.edit_message_text("✍️ Send the <b>Type</b> name:", parse_mode="HTML")
        return
    pending["type_value"] = int(choice)
    await query.edit_message_text("🎟️ Choose <b>Edition</b>:", parse_mode="HTML", reply_markup=_edition_picker_keyboard())


async def upload_edition_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.edit_message_text("❌ Cancelled.")
        return
    pending = pending_uploads.get(user_id)
    if not pending:
        return
    if choice == "limited":
        pending["edition_mode"] = "limited"
        pending["awaiting"] = "edition_limit"
        await query.edit_message_text("🔒 Limited အတွက် အရေအတွက် (ဥပမာ <code>5</code>) ပို့ပေးပါ:", parse_mode="HTML")
        return
    pending["edition_mode"] = "unlimited"
    pending["edition_limit"] = 0
    await query.edit_message_text("👑 Choose <b>Channel Owner</b> mode:", parse_mode="HTML", reply_markup=_owner_mode_picker_keyboard())


async def upload_owner_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    user_id = query.from_user.id
    choice = query.data.split(":", 1)[1]
    if choice == "cancel":
        pending_uploads.pop(user_id, None)
        await query.edit_message_text("❌ Cancelled.")
        return
    pending = pending_uploads.get(user_id)
    if not pending:
        return
    if choice == "preset":
        pending["awaiting"] = "preset_owner"
        await query.edit_message_text("✍️ Owner ရဲ့ <b>Username</b> ကို ပို့ပေးပါ (ဥပမာ <code>@MgBanOffcial</code>):", parse_mode="HTML")
        return
    pending_uploads.pop(user_id, None)
    status_msg = await query.edit_message_text(f"⏳ Uploading <b>{escape(pending['name'])}</b>...", parse_mode="HTML")
    await _publish_character_card(
        context, status_msg, pending["img_bytes"], pending["name"], pending["category"],
        pending["rarity_num"], pending["type_value"], edition_mode=pending["edition_mode"],
        edition_limit=pending.get("edition_limit", 0), owner_mode=choice,
    )


async def delete(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) != 1:
        return
    cid = context.args[0]
    async with storage_lock:
        data = get_data()
        char = data["characters"].pop(cid, None)
        if char:
            save_local_only(data)
    await update.message.reply_text("Deleted!" if char else "Not found.")


async def update_character(update: Update, context: CallbackContext) -> None:
    if not await is_admin_or_sudo(update.effective_user.id) or len(context.args) < 3:
        return
    cid, field = context.args[0], context.args[1].lower()
    raw_val = " ".join(context.args[2:])
    async with storage_lock:
        data = get_data()
        char = data["characters"].get(cid)
        if not char:
            await update.message.reply_text("Not found.")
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
    await update.message.reply_text("Updated!")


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
