"""
Video download and utility functions.
Wraps yt-dlp for downloading YouTube videos.
"""
import os
import logging

logger = logging.getLogger("services.video")


def download_video(url: str, output_dir: str, filename: str = "source") -> str:
    """Download a YouTube video using yt-dlp. Returns path to downloaded file."""
    import yt_dlp

    output_template = os.path.join(output_dir, f"{filename}.%(ext)s")

    ydl_opts = {
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "outtmpl": output_template,
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        ext = info.get("ext", "mp4")

    output_path = os.path.join(output_dir, f"{filename}.{ext}")
    if not os.path.exists(output_path):
        output_path = os.path.join(output_dir, f"{filename}.mp4")

    if not os.path.exists(output_path):
        for f in os.listdir(output_dir):
            if f.startswith(filename) and f.endswith((".mp4", ".webm", ".mkv")):
                output_path = os.path.join(output_dir, f)
                break

    if not os.path.exists(output_path):
        raise FileNotFoundError(f"Download completed but output file not found in {output_dir}")

    return output_path


def get_video_duration(path: str) -> float:
    """Get video duration in seconds using moviepy."""
    from moviepy import VideoFileClip
    clip = VideoFileClip(path)
    duration = clip.duration
    clip.close()
    return duration
