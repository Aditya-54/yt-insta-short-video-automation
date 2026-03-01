"""
BackgroundAgent — Selects and prepares background gameplay footage.

Mode A (clip): No background needed — the source video IS the content.
Mode B (ai): Selects a game template video, trims to match narration duration.
"""
import os
import random
from agents.base_agent import BaseAgent
from database import get_setting_sync
from config import get_settings


class BackgroundAgent(BaseAgent):
    name = "background_agent"

    def execute(self, context: dict) -> dict:
        mode = context.get("mode")
        if mode == "clip":
            return self.skip(context, "Clip mode — source video is the background")

        settings = get_settings()
        template = context.get("background_template") or get_setting_sync("background_template") or "subway_surfers"

        bg_dir = settings.background_videos_dir
        template_path = self._find_template_video(bg_dir, template)

        if not template_path:
            available = self._list_available_templates(bg_dir)
            if available:
                template = random.choice(available)
                template_path = self._find_template_video(bg_dir, template)

        if not template_path:
            raise FileNotFoundError(
                f"No background video found in {bg_dir}. "
                f"Place gameplay .mp4 files in the background_videos/ directory."
            )

        context["background_video_path"] = template_path
        context["background_template"] = template
        return context

    def _find_template_video(self, bg_dir: str, template: str) -> str:
        for ext in [".mp4", ".webm", ".mkv"]:
            path = os.path.join(bg_dir, f"{template}{ext}")
            if os.path.exists(path):
                return path

        for f in os.listdir(bg_dir):
            if template.lower() in f.lower() and f.endswith((".mp4", ".webm", ".mkv")):
                return os.path.join(bg_dir, f)
        return ""

    def _list_available_templates(self, bg_dir: str) -> list:
        if not os.path.isdir(bg_dir):
            return []
        templates = []
        for f in os.listdir(bg_dir):
            if f.endswith((".mp4", ".webm", ".mkv")):
                templates.append(os.path.splitext(f)[0])
        return templates
