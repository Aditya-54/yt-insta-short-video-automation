"""
Caption rendering — ported from Workflow2.

Two rendering modes:
1. PIL per-frame rendering (AI mode): pink-to-yellow highlight strips, bold white text,
   centered on screen, pre-rendered with alpha blending. This is the Workflow2 style.
2. SRT generation (clip mode): standard SRT for FFmpeg burning.
"""
import os
import logging
import numpy as np
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("services.caption_renderer")

# ── Workflow2 caption constants ──
REELS_W, REELS_H = 1080, 1920
CAPTION_FONT_SIZE = 90
MAX_CHARS_PER_LINE = 18

CAPTION_COLOR_WHITE = (255, 255, 255)
CAPTION_COLOR_YELLOW = (255, 220, 60)

HIGHLIGHT_PINK = (255, 20, 147)
HIGHLIGHT_YELLOW = (255, 220, 60)
HIGHLIGHT_BLACK = (30, 30, 30)

TEMPLE_RUN_IDS = {"temple_run", "templerun", "temple run"}

_FONT_CACHE: dict[str, ImageFont.FreeTypeFont] = {}

OUTRO_KEYWORDS = ["follow for more", "subscribe", "real-world insights"]


def _get_font_path() -> str | None:
    for p in [
        os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts", "arialbd.ttf"),
        os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts", "arial.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]:
        if os.path.isfile(p):
            return p
    return None


def _get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = str(size)
    if key not in _FONT_CACHE:
        fp = _get_font_path()
        _FONT_CACHE[key] = ImageFont.truetype(fp, size) if fp else ImageFont.load_default()
    return _FONT_CACHE[key]


def _wrap_text(text: str) -> list[str]:
    if len(text) <= MAX_CHARS_PER_LINE:
        return [text]
    words = text.split()
    l1: list[str] = []
    l2: list[str] = []
    for w in words:
        if len(" ".join(l1 + [w])) <= MAX_CHARS_PER_LINE:
            l1.append(w)
        else:
            l2.append(w)
    lines = [" ".join(l1)]
    if l2:
        lines.append(" ".join(l2))
    return lines


def _is_outro_segment(text: str) -> bool:
    low = text.lower()
    return any(kw in low for kw in OUTRO_KEYWORDS)


def _draw_bell(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color: tuple):
    s = size
    half = s // 2
    draw.ellipse([cx - half, cy - half, cx + half, cy + int(half * 0.3)], fill=color)
    draw.rectangle([cx - half, cy - int(half * 0.2), cx + half, cy + int(half * 0.6)], fill=color)
    rim_w = int(half * 1.3)
    draw.ellipse([cx - rim_w, cy + int(half * 0.3), cx + rim_w, cy + int(half * 0.8)], fill=color)
    clap_r = max(3, s // 10)
    draw.ellipse([cx - clap_r, cy + int(half * 0.75), cx + clap_r, cy + int(half * 0.75) + clap_r * 2], fill=color)
    handle_r = max(3, s // 6)
    draw.arc([cx - handle_r, cy - half - handle_r, cx + handle_r, cy - half + handle_r],
             0, 360, fill=color, width=max(2, s // 15))


def _render_caption(
    text: str,
    video_w: int,
    text_color: tuple[int, int, int],
    highlight_color: tuple[int, int, int],
    add_bell: bool = False,
) -> np.ndarray:
    """Bold white text on a tight per-line highlight strip. Returns RGBA numpy array."""
    font = _get_font(CAPTION_FONT_SIZE)
    display_text = text.replace("🔔", "").strip() if add_bell else text
    lines = _wrap_text(display_text)

    line_h = CAPTION_FONT_SIZE + 16
    pad_x, pad_y = 20, 6
    gap = 6
    bell_size = CAPTION_FONT_SIZE

    dummy = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    line_widths = []
    line_heights = []
    for line in lines:
        try:
            bbox = dummy.textbbox((0, 0), line, font=font)
            line_widths.append(bbox[2] - bbox[0])
            line_heights.append(bbox[3] - bbox[1])
        except AttributeError:
            line_widths.append(len(line) * (CAPTION_FONT_SIZE // 2))
            line_heights.append(CAPTION_FONT_SIZE)

    bell_gap = 28
    bell_extra = bell_size + bell_gap if add_bell else 0
    max_content_w = (max(line_widths) + bell_extra if add_bell and len(lines) == 1
                     else max(line_widths))
    img_w = min(max_content_w + pad_x * 2, video_w)
    img_h = len(lines) * (line_h + gap) + pad_y * 2

    img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = pad_y
    for i, line in enumerate(lines):
        tw = line_widths[i]
        is_last_line = (i == len(lines) - 1)
        strip_content_w = tw + (bell_extra if add_bell and is_last_line else 0)
        strip_w = strip_content_w + pad_x * 2
        strip_x = (img_w - strip_w) // 2
        draw.rectangle(
            [(strip_x, y), (strip_x + strip_w, y + line_h)],
            fill=(*highlight_color, 240),
        )
        text_x = strip_x + pad_x
        text_y = y + (line_h - line_heights[i]) // 2
        draw.text((text_x, text_y), line, font=font, fill=(*text_color, 255))

        if add_bell and is_last_line:
            bell_cx = text_x + tw + bell_gap + bell_size // 2
            bell_cy = y + line_h // 2
            _draw_bell(draw, bell_cx, bell_cy, bell_size, (*CAPTION_COLOR_YELLOW, 255))

        y += line_h + gap

    return np.array(img)


# ── Pre-rendered caption system for per-frame compositing ──

def prerender_captions(
    segments: list[dict], video_w: int, video_h: int, game_template: str = ""
) -> list[dict]:
    """
    Pre-render all caption images with alpha for fast per-frame compositing.
    Unread = white on pink. Read (after 25% of duration) = white on yellow.
    """
    is_temple_run = game_template.lower().replace(" ", "_").strip() in TEMPLE_RUN_IDS
    read_highlight = HIGHLIGHT_BLACK if is_temple_run else HIGHLIGHT_YELLOW
    rendered = []

    for seg in segments:
        start = float(seg.get("start", 0))
        end = float(seg.get("end", start + 2))
        text = (seg.get("text") or "").strip()
        if not text or end <= start:
            continue

        if _is_outro_segment(text):
            continue

        unread_rgba = _render_caption(text, video_w, CAPTION_COLOR_WHITE, HIGHLIGHT_PINK)
        read_rgba = _render_caption(text, video_w, CAPTION_COLOR_WHITE, read_highlight)

        ch, cw = unread_rgba.shape[:2]
        cx = (video_w - cw) // 2
        cy = (video_h - ch) // 2

        def _premultiply(rgba):
            a = rgba[:, :, 3:4].astype(np.float32) / 255.0
            rgb = rgba[:, :, :3].astype(np.float32)
            return rgb * a, a

        u_rgb, u_a = _premultiply(unread_rgba)
        r_rgb, r_a = _premultiply(read_rgba)

        rendered.append({
            "start": start, "end": end,
            "switch_t": start + (end - start) * 0.25,
            "w_rgb": u_rgb, "w_inv_a": 1.0 - u_a,
            "r_rgb": r_rgb, "r_inv_a": 1.0 - r_a,
            "cx": cx, "cy": cy, "cw": cw, "ch": ch,
        })

    logger.info(f"Pre-rendered {len(rendered)} caption overlays")
    return rendered


def burn_caption_onto_frame(frame: np.ndarray, t: float, captions: list[dict]) -> np.ndarray:
    """Alpha-blend the active caption onto a video frame. Pre-multiplied alpha."""
    for cap in captions:
        if cap["start"] <= t < cap["end"]:
            cx, cy, cw, ch = cap["cx"], cap["cy"], cap["cw"], cap["ch"]
            if t < cap["switch_t"]:
                premul_rgb, inv_a = cap["w_rgb"], cap["w_inv_a"]
            else:
                premul_rgb, inv_a = cap["r_rgb"], cap["r_inv_a"]

            out = frame.copy()
            roi = out[cy:cy + ch, cx:cx + cw].astype(np.float32)
            out[cy:cy + ch, cx:cx + cw] = (roi * inv_a + premul_rgb).astype(np.uint8)
            return out
    return frame


# ── SRT generation (for clip mode FFmpeg burning) ──

def format_srt_time(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def timings_to_srt(word_timings: list, words_per_group: int = 4) -> str:
    if not word_timings:
        return ""
    srt_lines = []
    idx = 1
    for i in range(0, len(word_timings), words_per_group):
        group = word_timings[i:i + words_per_group]
        start = group[0]["start"]
        end = group[-1]["end"]
        text = " ".join(w.get("word", w.get("text", "")) for w in group)
        srt_lines.append(str(idx))
        srt_lines.append(f"{format_srt_time(start)} --> {format_srt_time(end)}")
        srt_lines.append(text)
        srt_lines.append("")
        idx += 1
    return "\n".join(srt_lines)


def transcript_to_srt(transcript: list, words_per_group: int = 5) -> str:
    if not transcript:
        return ""
    srt_lines = []
    idx = 1
    for i in range(0, len(transcript), words_per_group):
        group = transcript[i:i + words_per_group]
        start = group[0]["start"]
        end = group[-1]["end"]
        text = " ".join(w["text"] for w in group)
        srt_lines.append(str(idx))
        srt_lines.append(f"{format_srt_time(start)} --> {format_srt_time(end)}")
        srt_lines.append(text)
        srt_lines.append("")
        idx += 1
    return "\n".join(srt_lines)
