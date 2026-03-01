"""
MasterOrchestrator — Central controller for the AI Shorts Engine.

Responsibilities:
- Route requests to correct pipeline (clip vs ai)
- Track all agent statuses
- Handle the 4-hour shuffle
- Handle the 24-hour strategy update
- Process one-time instructions
- Provide system state for the dashboard
"""
import json
import logging
import threading
import asyncio
from datetime import datetime, timedelta
from config import get_settings
from typing import Optional
from database import (
    get_setting_sync, set_setting_sync, log_agent_sync,
    generate_run_id, get_all_settings,
    add_to_queue, pop_queue, get_queue_sync, remove_queue_item,
    queue_count_queued_or_processing,
    get_auto_videos_rendered, get_auto_videos_cap, increment_auto_videos_rendered,
)
from pipelines.clip_pipeline import run_clip_pipeline
from pipelines.ai_pipeline import run_ai_pipeline
from agents import (
    ScriptAgent, HookAgent, VoiceAgent, CaptionAgent,
    BackgroundAgent, ComposerAgent, UploadAgent,
    AnalyticsAgent, StrategyAgent, ResearchAgent,
)

logger = logging.getLogger("orchestrator")


class MasterOrchestrator:
    def __init__(self):
        self._agents = {
            "script_agent": ScriptAgent(),
            "hook_agent": HookAgent(),
            "voice_agent": VoiceAgent(),
            "caption_agent": CaptionAgent(),
            "background_agent": BackgroundAgent(),
            "composer_agent": ComposerAgent(),
            "upload_agent": UploadAgent(),
            "analytics_agent": AnalyticsAgent(),
            "strategy_agent": StrategyAgent(),
            "research_agent": ResearchAgent(),
        }
        self._lock = threading.Lock()
        self._fill_lock = threading.Lock()
        self._current_run_id: Optional[str] = None
        self._is_running = False
        self._last_shuffle: Optional[datetime] = None
        self._last_strategy_update: Optional[datetime] = None
        self.system_start_time = datetime.now()

    @property
    def is_paused(self) -> bool:
        return get_setting_sync("system_paused") == "true"

    def get_system_state(self) -> dict:
        queue_items = get_queue_sync()
        queue_mins = get_settings().queue_interval_minutes
        return {
            "is_running": self._is_running,
            "is_paused": self.is_paused,
            "current_run_id": self._current_run_id,
            "last_shuffle": self._last_shuffle.isoformat() if self._last_shuffle else None,
            "last_strategy_update": self._last_strategy_update.isoformat() if self._last_strategy_update else None,
            "next_shuffle": self._next_time_minutes(self._last_shuffle, minutes=max(1, queue_mins)),
            "next_strategy_update": self._next_time(self._last_strategy_update, hours=24),
            "uptime_seconds": (datetime.now() - self.system_start_time).total_seconds(),
            "agents": {name: agent.get_status_dict() for name, agent in self._agents.items()},
            "queue": [dict(q) for q in queue_items],
        }

    def _next_time(self, last: Optional[datetime], hours: int) -> Optional[str]:
        if last is None:
            return (self.system_start_time + timedelta(hours=hours)).isoformat()
        return (last + timedelta(hours=hours)).isoformat()

    def _next_time_minutes(self, last: Optional[datetime], minutes: int) -> Optional[str]:
        if last is None:
            return (self.system_start_time + timedelta(minutes=minutes)).isoformat()
        return (last + timedelta(minutes=minutes)).isoformat()

    # --- Pipeline Execution ---

    def run_clip(self, source_url: str, title: str = "") -> dict:
        if self.is_paused:
            return {"status": "paused", "message": "System is paused"}

        with self._lock:
            if self._is_running:
                return {"status": "busy", "message": "Another pipeline is running"}
            self._is_running = True

        try:
            self._current_run_id = generate_run_id()
            result = run_clip_pipeline(source_url, title)
            return result
        finally:
            self._is_running = False
            self._current_run_id = None

    def run_ai(self, topic: str, niche: str = "", title: str = "",
               background_template: str = "", caption_style: str = "",
               duration_seconds: int = 60, add_captions: bool = True) -> dict:
        if self.is_paused:
            return {"status": "paused", "message": "System is paused"}

        with self._lock:
            if self._is_running:
                return {"status": "busy", "message": "Another pipeline is running"}
            self._is_running = True

        try:
            self._current_run_id = generate_run_id()
            result = run_ai_pipeline(topic, niche, title, background_template,
                                     caption_style, duration_seconds, add_captions)
            return result
        finally:
            self._is_running = False
            self._current_run_id = None

    def run_in_background(self, mode: str, **kwargs) -> dict:
        """Fire-and-forget pipeline execution in a background thread."""
        run_id = generate_run_id()

        def _worker():
            try:
                if mode == "clip":
                    self.run_clip(**kwargs)
                elif mode == "ai":
                    self.run_ai(**kwargs)
            except Exception as e:
                logger.error(f"Background pipeline failed: {e}")

        thread = threading.Thread(target=_worker, daemon=True, name=f"pipeline-{run_id}")
        thread.start()
        return {"status": "started", "run_id": run_id, "mode": mode}

    # --- Video Queue ---

    def add_user_to_queue(self, mode: str, **kwargs) -> dict:
        """Add user-submitted video to queue with priority=100 (front of queue)."""
        title = kwargs.get("title", "") or kwargs.get("topic", kwargs.get("source_url", ""))[:50] or "User request"
        qid = add_to_queue(
            mode=mode,
            title=title,
            topic=kwargs.get("topic", ""),
            source_url=kwargs.get("source_url", ""),
            niche=kwargs.get("niche", ""),
            background_template=kwargs.get("background_template", ""),
            duration_seconds=kwargs.get("duration_seconds", 60),
            add_captions=kwargs.get("add_captions", True),
            priority=100,
            research_reasoning="User submitted",
        )
        if qid is None:
            return {"status": "error", "message": "Queue full (max 4)"}
        run_id = generate_run_id()
        log_agent_sync(run_id, "queue", "success", f"User queued: {mode} — {title[:50]}", {"queue_id": qid})
        return {"status": "queued", "queue_id": qid, "run_id": run_id, "mode": mode}

    def fill_queue(self) -> int:
        """Call ResearchAgent if queue has fewer than 2 items. Returns number added.
        Skips when auto-videos cap is reached (only user submissions allowed beyond cap)."""
        if self.is_paused:
            return 0
        if get_auto_videos_rendered() >= get_auto_videos_cap():
            logger.info("Auto-videos cap reached — skipping fill_queue (user submissions still allowed)")
            return 0
        if queue_count_queued_or_processing() >= 2:
            return 0
        run_id = generate_run_id()
        context = {"run_id": run_id, "mode": "research"}
        try:
            context = self._agents["research_agent"].run(context)
            return context.get("research_added", 0)
        except Exception as e:
            logger.error(f"ResearchAgent failed: {e}")
            return 0

    def process_queue(self) -> bool:
        """Pop highest-priority item, run pipeline, remove from queue on success. Returns True if processed.
        When auto-videos cap is reached, only user-submitted items (priority >= 100) are processed."""
        if self.is_paused:
            return False
        at_auto_cap = get_auto_videos_rendered() >= get_auto_videos_cap()
        with self._lock:
            if self._is_running:
                return False
            item = pop_queue(only_priority_min=100 if at_auto_cap else None)
            if not item:
                return False
            self._is_running = True
            self._current_run_id = generate_run_id()

        queue_id = item["id"]
        mode = item["mode"]
        is_auto = (item.get("priority", 10) < 100)

        try:
            if mode == "clip":
                result = run_clip_pipeline(
                    source_url=item["source_url"],
                    title=item["title"] or "Clip from queue",
                )
            else:
                result = run_ai_pipeline(
                    topic=item["topic"] or "AI topic",
                    niche=item["niche"] or "",
                    title=item["title"] or "",
                    background_template=item["background_template"] or "",
                    duration_seconds=item["duration_seconds"] or 60,
                    add_captions=bool(item.get("add_captions", 1)),
                )

            status = result.get("status", "failed")
            if status in ("uploaded", "rendered"):
                remove_queue_item(queue_id)
                if is_auto:
                    increment_auto_videos_rendered()
                    logger.info(f"Queue item {queue_id} completed (auto). Auto-videos count: {get_auto_videos_rendered()}/{get_auto_videos_cap()}")
                else:
                    logger.info(f"Queue item {queue_id} completed and removed from queue")
            else:
                remove_queue_item(queue_id)
                logger.info(f"Queue item {queue_id} finished with status {status}, removed")
            return True
        except Exception as e:
            logger.error(f"Queue pipeline failed: {e}")
            remove_queue_item(queue_id)
            return True
        finally:
            self._is_running = False
            self._current_run_id = None

    def fill_and_process_queue(self):
        """Fill queue if needed, then process one item. Only one runs at a time."""
        with self._fill_lock:
            if self.is_paused:
                logger.info("Queue processing skipped — system paused")
                return
            shuffle_enabled = get_setting_sync("shuffle_enabled")
            if shuffle_enabled == "false":
                logger.info("Queue processing skipped — shuffle disabled")
                return

            logger.info("Executing fill_and_process_queue...")
            added = self.fill_queue()
            if added > 0:
                logger.info(f"ResearchAgent added {added} items to queue")
            self.process_queue()
            self._last_shuffle = datetime.now()

    # --- 4-Hour Shuffle ---

    def execute_shuffle(self):
        """Rotate through niches, hook styles, caption styles, backgrounds."""
        if self.is_paused:
            logger.info("Shuffle skipped — system paused")
            return

        shuffle_enabled = get_setting_sync("shuffle_enabled")
        if shuffle_enabled == "false":
            logger.info("Shuffle disabled by user")
            return

        logger.info("Executing 4-hour shuffle...")
        run_id = generate_run_id()

        pools = {
            "niche": ("niche_pool", "current_niche_index", "niche"),
            "hook_style": ("hook_styles_pool", "current_hook_index", "hook_style"),
            "caption_style": ("caption_styles_pool", "current_caption_index", "caption_style"),
            "background_template": ("background_templates_pool", "current_bg_index", "background_template"),
        }

        for name, (pool_key, index_key, setting_key) in pools.items():
            try:
                pool = json.loads(get_setting_sync(pool_key) or "[]")
                if not pool:
                    continue

                current_idx = int(get_setting_sync(index_key) or "0")
                next_idx = (current_idx + 1) % len(pool)
                new_value = pool[next_idx]

                set_setting_sync(index_key, str(next_idx))
                set_setting_sync(setting_key, new_value)

                log_agent_sync(run_id, "scheduler", "success",
                              f"Shuffled {name}: {new_value}", {"index": next_idx})
                logger.info(f"Shuffled {name} → {new_value}")

            except Exception as e:
                logger.error(f"Shuffle error for {name}: {e}")

        self._last_shuffle = datetime.now()

    # --- 24-Hour Strategy Update ---

    def execute_strategy_update(self):
        """Run analytics collection and strategy adjustment."""
        if self.is_paused:
            logger.info("Strategy update skipped — system paused")
            return

        logger.info("Executing 24-hour strategy update...")
        run_id = generate_run_id()
        context = {"run_id": run_id, "mode": "strategy"}

        try:
            analytics_agent = self._agents["analytics_agent"]
            context = analytics_agent.run(context)

            strategy_agent = self._agents["strategy_agent"]
            context = strategy_agent.run(context)

            self._last_strategy_update = datetime.now()
            logger.info("Strategy update complete")

        except Exception as e:
            logger.error(f"Strategy update failed: {e}")

    # --- One-Time Instructions ---

    def process_instruction(self, instruction: dict) -> dict:
        """Process a one-time instruction from the dashboard."""
        action = instruction.get("action", "")
        value = instruction.get("value", "")

        actions = {
            "change_niche": lambda: set_setting_sync("niche", value),
            "force_topic": lambda: self.run_in_background("ai", topic=value),
            "disable_shuffle": lambda: set_setting_sync("shuffle_enabled", "false"),
            "enable_shuffle": lambda: set_setting_sync("shuffle_enabled", "true"),
            "change_caption_style": lambda: set_setting_sync("caption_style", value),
            "pause": lambda: set_setting_sync("system_paused", "true"),
            "resume": lambda: set_setting_sync("system_paused", "false"),
            "force_shuffle": lambda: self.fill_and_process_queue(),
            "force_strategy": lambda: self.execute_strategy_update(),
            "change_hook_style": lambda: set_setting_sync("hook_style", value),
            "change_background": lambda: set_setting_sync("background_template", value),
        }

        handler = actions.get(action)
        if not handler:
            return {"status": "error", "message": f"Unknown action: {action}"}

        try:
            result = handler()
            log_agent_sync(generate_run_id(), "instruction", "success",
                          f"{action}: {value}", instruction)
            return {"status": "ok", "action": action, "value": value, "result": result}
        except Exception as e:
            return {"status": "error", "message": str(e)}
