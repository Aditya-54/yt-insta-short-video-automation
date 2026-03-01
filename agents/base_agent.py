"""
BaseAgent — Abstract base class all agents inherit from.

Provides:
- Structured logging to DB
- Status tracking (idle / running / success / failed)
- Automatic retry with exponential backoff
- Timing instrumentation
"""
import time
import traceback
import logging
from abc import ABC, abstractmethod
from typing import Any
from database import log_agent_sync

logger = logging.getLogger("agents")


class AgentStatus:
    IDLE = "idle"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class BaseAgent(ABC):
    name: str = "base"
    max_retries: int = 2
    retry_delay: float = 3.0

    def __init__(self):
        self.status = AgentStatus.IDLE
        self.last_error = ""
        self.last_run_duration = 0.0
        self._run_id = ""

    @abstractmethod
    def execute(self, context: dict) -> dict:
        """
        Core logic. Receives pipeline context dict, returns updated context.
        Must be implemented by each agent.
        """
        ...

    def run(self, context: dict) -> dict:
        """
        Public entry point — wraps execute() with logging, retry, timing.
        """
        self._run_id = context.get("run_id", "unknown")
        video_id = context.get("video_id")
        self.status = AgentStatus.RUNNING
        self._log("started", f"{self.name} agent started")

        for attempt in range(1, self.max_retries + 1):
            try:
                start = time.time()
                result = self.execute(context)
                self.last_run_duration = time.time() - start
                self.status = AgentStatus.SUCCESS
                self._log("success", f"Completed in {self.last_run_duration:.1f}s",
                          {"duration": self.last_run_duration, "attempt": attempt})
                return result

            except Exception as e:
                self.last_error = str(e)
                tb = traceback.format_exc()
                logger.error(f"[{self.name}] Attempt {attempt}/{self.max_retries} failed: {e}")

                is_rate_limit = "429" in str(e) or "quota" in str(e).lower()
                delay = max(self.retry_delay * attempt, 20.0) if is_rate_limit else self.retry_delay * attempt

                if attempt < self.max_retries:
                    self._log("running", f"Retry {attempt}/{self.max_retries} (wait {delay:.0f}s): {e}",
                              {"traceback": tb})
                    time.sleep(delay)
                else:
                    self.status = AgentStatus.FAILED
                    self._log("failed", f"All {self.max_retries} attempts failed: {e}",
                              {"traceback": tb})
                    raise

    def skip(self, context: dict, reason: str = "") -> dict:
        self.status = AgentStatus.SKIPPED
        self._log("skipped", reason or f"{self.name} skipped")
        return context

    def _log(self, status: str, message: str, details: dict = None):
        try:
            log_agent_sync(
                run_id=self._run_id,
                agent_name=self.name,
                status=status,
                message=message,
                details=details,
                video_id=None,
            )
        except Exception:
            logger.warning(f"Failed to write agent log for {self.name}")

    def get_status_dict(self) -> dict:
        return {
            "agent": self.name,
            "status": self.status,
            "last_error": self.last_error,
            "last_run_duration": round(self.last_run_duration, 2),
        }
