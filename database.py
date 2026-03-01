"""
Database layer — SQLite via aiosqlite for async FastAPI compatibility.
Sync wrappers provided for agent use.
"""
import aiosqlite
import sqlite3
import json
import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional
from config import get_settings, BASE_DIR

SCHEMA_PATH = BASE_DIR / "schema.sql"


async def get_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(get_settings().database_path)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    return db


async def init_db():
    db = await get_db()
    schema = SCHEMA_PATH.read_text()
    await db.executescript(schema)
    await db.close()


def get_sync_db() -> sqlite3.Connection:
    conn = sqlite3.connect(get_settings().database_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db_sync():
    conn = get_sync_db()
    schema = SCHEMA_PATH.read_text()
    conn.executescript(schema)
    conn.close()


def generate_run_id() -> str:
    return f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"


# --- Video CRUD ---

async def create_video(mode: str, title: str, **kwargs) -> int:
    db = await get_db()
    cols = ["mode", "title"] + list(kwargs.keys())
    vals = [mode, title] + list(kwargs.values())
    placeholders = ",".join(["?"] * len(vals))
    col_str = ",".join(cols)
    cursor = await db.execute(f"INSERT INTO videos ({col_str}) VALUES ({placeholders})", vals)
    await db.commit()
    vid = cursor.lastrowid
    await db.close()
    return vid


async def update_video(video_id: int, **kwargs):
    db = await get_db()
    sets = ",".join([f"{k}=?" for k in kwargs.keys()])
    vals = list(kwargs.values()) + [video_id]
    await db.execute(f"UPDATE videos SET {sets}, updated_at=CURRENT_TIMESTAMP WHERE id=?", vals)
    await db.commit()
    await db.close()


async def get_video(video_id: int) -> Optional[dict]:
    db = await get_db()
    cursor = await db.execute("SELECT * FROM videos WHERE id=?", (video_id,))
    row = await cursor.fetchone()
    await db.close()
    return dict(row) if row else None


async def get_recent_videos(limit: int = 50) -> list:
    db = await get_db()
    cursor = await db.execute("SELECT * FROM videos ORDER BY created_at DESC LIMIT ?", (limit,))
    rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


# --- Analytics CRUD ---

async def insert_analytics(video_id: int, **kwargs):
    db = await get_db()
    cols = ["video_id"] + list(kwargs.keys())
    vals = [video_id] + list(kwargs.values())
    placeholders = ",".join(["?"] * len(vals))
    col_str = ",".join(cols)
    await db.execute(f"INSERT INTO analytics ({col_str}) VALUES ({placeholders})", vals)
    await db.commit()
    await db.close()


async def get_analytics_for_video(video_id: int) -> list:
    db = await get_db()
    cursor = await db.execute(
        "SELECT * FROM analytics WHERE video_id=? ORDER BY fetched_at DESC", (video_id,)
    )
    rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


async def get_all_analytics_recent(hours: int = 48) -> list:
    db = await get_db()
    cursor = await db.execute("""
        SELECT a.*, v.title, v.mode, v.niche, v.hook_text, v.caption_style, v.background_template
        FROM analytics a JOIN videos v ON a.video_id = v.id
        WHERE a.fetched_at >= datetime('now', ?)
        ORDER BY a.fetched_at DESC
    """, (f"-{hours} hours",))
    rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


# --- Agent Logs ---

async def log_agent(run_id: str, agent_name: str, status: str,
                    message: str = "", details: dict = None, video_id: int = None):
    db = await get_db()
    await db.execute(
        "INSERT INTO agent_logs (run_id, agent_name, status, message, details, video_id) VALUES (?,?,?,?,?,?)",
        (run_id, agent_name, status, message, json.dumps(details or {}), video_id)
    )
    await db.commit()
    await db.close()


def log_agent_sync(run_id: str, agent_name: str, status: str,
                   message: str = "", details: dict = None, video_id: int = None):
    conn = get_sync_db()
    conn.execute(
        "INSERT INTO agent_logs (run_id, agent_name, status, message, details, video_id) VALUES (?,?,?,?,?,?)",
        (run_id, agent_name, status, message, json.dumps(details or {}), video_id)
    )
    conn.commit()
    conn.close()


async def get_recent_logs(limit: int = 200) -> list:
    db = await get_db()
    cursor = await db.execute(
        "SELECT * FROM agent_logs ORDER BY created_at DESC LIMIT ?", (limit,)
    )
    rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


# --- Strategy Memory ---

async def record_strategy_change(parameter_name: str, old_value: str,
                                  new_value: str, reason: str = "",
                                  performance_snapshot: dict = None):
    db = await get_db()
    await db.execute(
        "INSERT INTO strategy_memory (parameter_name, old_value, new_value, reason, performance_snapshot) VALUES (?,?,?,?,?)",
        (parameter_name, old_value, new_value, reason, json.dumps(performance_snapshot or {}))
    )
    await db.commit()
    await db.close()


# --- Generation Settings ---

async def get_setting(key: str) -> Optional[str]:
    db = await get_db()
    cursor = await db.execute("SELECT setting_value FROM generation_settings WHERE setting_key=?", (key,))
    row = await cursor.fetchone()
    await db.close()
    return row["setting_value"] if row else None


async def set_setting(key: str, value: str):
    db = await get_db()
    await db.execute(
        "INSERT INTO generation_settings (setting_key, setting_value) VALUES (?,?) "
        "ON CONFLICT(setting_key) DO UPDATE SET setting_value=?, updated_at=CURRENT_TIMESTAMP",
        (key, value, value)
    )
    await db.commit()
    await db.close()


async def get_all_settings() -> dict:
    db = await get_db()
    cursor = await db.execute("SELECT setting_key, setting_value FROM generation_settings")
    rows = await cursor.fetchall()
    await db.close()
    return {r["setting_key"]: r["setting_value"] for r in rows}


def get_setting_sync(key: str) -> Optional[str]:
    conn = get_sync_db()
    cursor = conn.execute("SELECT setting_value FROM generation_settings WHERE setting_key=?", (key,))
    row = cursor.fetchone()
    conn.close()
    return row["setting_value"] if row else None


def set_setting_sync(key: str, value: str):
    conn = get_sync_db()
    conn.execute(
        "INSERT INTO generation_settings (setting_key, setting_value) VALUES (?,?) "
        "ON CONFLICT(setting_key) DO UPDATE SET setting_value=?, updated_at=CURRENT_TIMESTAMP",
        (key, value, value)
    )
    conn.commit()
    conn.close()


def _today_yyyymmdd() -> str:
    from datetime import date
    return date.today().strftime("%Y-%m-%d")


def get_daily_upload_count() -> int:
    """Uploads done today (resets at midnight). Used to enforce daily cap."""
    date_val = get_setting_sync("daily_upload_date") or ""
    if date_val != _today_yyyymmdd():
        return 0
    val = get_setting_sync("daily_upload_count")
    return int(val) if val else 0


def get_daily_upload_cap() -> int:
    """Max YouTube uploads per day (auto + user). Default 6."""
    val = get_setting_sync("daily_upload_cap")
    return int(val) if val else 6


def increment_daily_upload_count() -> None:
    """Call after a successful YouTube upload. Resets count if date changed."""
    today = _today_yyyymmdd()
    date_val = get_setting_sync("daily_upload_date") or ""
    if date_val != today:
        set_setting_sync("daily_upload_date", today)
        set_setting_sync("daily_upload_count", "1")
    else:
        n = get_daily_upload_count() + 1
        set_setting_sync("daily_upload_count", str(n))


# --- Video Queue CRUD ---

QUEUE_MAX_SIZE = 4


def add_to_queue(
    mode: str,
    title: str = "",
    topic: str = "",
    source_url: str = "",
    niche: str = "",
    background_template: str = "",
    duration_seconds: int = 60,
    add_captions: bool = True,
    priority: int = 10,
    research_reasoning: str = "",
) -> int | None:
    """Add item to queue. Returns id or None if queue full (max 4)."""
    conn = get_sync_db()
    count = conn.execute(
        "SELECT COUNT(*) FROM video_queue WHERE status IN ('queued', 'processing')"
    ).fetchone()[0]
    if count >= QUEUE_MAX_SIZE:
        conn.close()
        return None

    cursor = conn.execute(
        """INSERT INTO video_queue (mode, title, topic, source_url, niche, background_template,
           duration_seconds, add_captions, priority, status, research_reasoning)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)""",
        (
            mode,
            title or topic or source_url[:50] or "Untitled",
            topic,
            source_url,
            niche,
            background_template,
            duration_seconds,
            1 if add_captions else 0,
            priority,
            research_reasoning,
        ),
    )
    conn.commit()
    qid = cursor.lastrowid
    conn.close()
    return qid


async def get_queue_async() -> list:
    """Return items with status IN (queued, processing) ordered by priority DESC, created_at ASC."""
    db = await get_db()
    cursor = await db.execute(
        """SELECT * FROM video_queue WHERE status IN ('queued', 'processing')
           ORDER BY priority DESC, created_at ASC"""
    )
    rows = await cursor.fetchall()
    await db.close()
    return [dict(r) for r in rows]


def get_queue_sync() -> list:
    conn = get_sync_db()
    cursor = conn.execute(
        """SELECT * FROM video_queue WHERE status IN ('queued', 'processing')
           ORDER BY priority DESC, created_at ASC"""
    )
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_auto_videos_rendered() -> int:
    """Number of auto-generated videos rendered so far (used for cap)."""
    val = get_setting_sync("auto_videos_rendered")
    return int(val) if val is not None else 0


def get_auto_videos_cap() -> int:
    """Max auto-generated videos allowed (user submissions not counted)."""
    val = get_setting_sync("auto_videos_cap")
    return int(val) if val is not None else 6


def increment_auto_videos_rendered() -> None:
    """Increment the auto-videos-rendered counter (call after successful auto render)."""
    n = get_auto_videos_rendered() + 1
    set_setting_sync("auto_videos_rendered", str(n))


def pop_queue(only_priority_min: Optional[int] = None) -> Optional[dict]:
    """Atomically pick next queued item, set status=processing. Returns item or None.
    If only_priority_min is set (e.g. 100), only consider items with priority >= that (for user-only when at cap)."""
    conn = get_sync_db()
    if only_priority_min is not None:
        row = conn.execute(
            """SELECT * FROM video_queue WHERE status = 'queued' AND priority >= ?
               ORDER BY priority DESC, created_at ASC LIMIT 1""",
            (only_priority_min,),
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT * FROM video_queue WHERE status = 'queued'
               ORDER BY priority DESC, created_at ASC LIMIT 1"""
        ).fetchone()
    if not row:
        conn.close()
        return None

    conn.execute("UPDATE video_queue SET status = 'processing' WHERE id = ?", (row["id"],))
    conn.commit()
    conn.close()
    return dict(row)


def complete_queue_item(queue_id: int, status: str) -> None:
    """Mark queue item as done or failed."""
    conn = get_sync_db()
    conn.execute("UPDATE video_queue SET status = ? WHERE id = ?", (status, queue_id))
    conn.commit()
    conn.close()


def remove_queue_item(queue_id: int) -> None:
    """Delete queue item when video is rendered/uploaded (popped out)."""
    conn = get_sync_db()
    conn.execute("DELETE FROM video_queue WHERE id = ?", (queue_id,))
    conn.commit()
    conn.close()


def queue_count() -> int:
    """Count items with status=queued."""
    conn = get_sync_db()
    count = conn.execute("SELECT COUNT(*) FROM video_queue WHERE status = 'queued'").fetchone()[0]
    conn.close()
    return count


def queue_count_queued_or_processing() -> int:
    """Count items with status IN (queued, processing)."""
    conn = get_sync_db()
    count = conn.execute(
        "SELECT COUNT(*) FROM video_queue WHERE status IN ('queued', 'processing')"
    ).fetchone()[0]
    conn.close()
    return count
