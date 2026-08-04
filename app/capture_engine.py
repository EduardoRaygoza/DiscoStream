import os
import re
import json
import subprocess
import logging
from datetime import datetime
from app import db

logger = logging.getLogger("ArchivistEngine")

# Target fallback string (FR-2.4)
QUALITY_CASCADE = "720p,720p60,720p30,best,worst"

def sanitize_filename(title: str) -> str:
    """Removes emojis, special characters, and filesystem-illegal characters."""
    title_clean = title.encode('ascii', 'ignore').decode('ascii')
    title_clean = re.sub(r'[\\/*?:"<>|]', "", title_clean)
    title_clean = re.sub(r'\s+', '_', title_clean).strip('_')
    return title_clean if title_clean else "Live_Stream"

def get_duration_seconds(file_path: str) -> float | None:
    """Extracts media duration in seconds via ffprobe."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", file_path],
            capture_output=True, text=True, timeout=30
        )
        data = json.loads(result.stdout)
        duration = data.get("format", {}).get("duration")
        return float(duration) if duration else None
    except Exception as e:
        logger.warning(f"ffprobe failed for {file_path}: {e}")
        return None

def capture_and_package_stream(streamer_id: int, username: str, stream_title: str):
    today = datetime.now().strftime("%Y-%m-%d")
    clean_title = sanitize_filename(stream_title)
    
    streamer_dir = os.path.join(os.getenv("RECORDINGS_DIR", "/recordings"), username)
    os.makedirs(streamer_dir, exist_ok=True)
    
    temp_ts = os.path.join(streamer_dir, f"temp_{today}_{clean_title}.ts")
    final_mp4 = os.path.join(streamer_dir, f"{today}_{clean_title}.mp4")
    
    channel_url = f"https://twitch.tv/{username}"

    # Build Streamlink CLI command
    cmd = [
        "streamlink",
        "--output", temp_ts,
        "--hls-live-restart",
        "--stream-segment-timeout", "15",
        "--stream-segment-attempts", "10",
        "--retry-max", "5",
        "--retry-streams", "10",
        channel_url,
        QUALITY_CASCADE
    ]
    
    oauth_token = db.get_setting("oauth_token")
    if oauth_token:
        cmd.extend(["--http-header", f"Authorization=OAuth {oauth_token}"])

    logger.info(f"Starting recording for {username} -> {temp_ts}")
    
    # Stage 1: Streamlink Capture (.ts)
    try:
        subprocess.run(cmd, check=True)
        logger.info(f"Capture finished for {username}. Starting Stage 2 remux...")
    except subprocess.CalledProcessError as e:
        logger.error(f"Streamlink exited with code {e.returncode}")

    # Stage 2: FFmpeg Remux (.ts to .mp4)
    if os.path.exists(temp_ts) and os.path.getsize(temp_ts) > 0:
        ffmpeg_cmd = [
            "ffmpeg", "-y",
            "-i", temp_ts,
            "-c", "copy",
            "-movflags", "+faststart",
            final_mp4
        ]
        
        try:
            subprocess.run(ffmpeg_cmd, check=True)
            logger.info(f"Successfully finalized: {final_mp4}")
            os.remove(temp_ts)
            db.insert_recording(
                streamer_id=streamer_id,
                filename=os.path.basename(final_mp4),
                file_path=final_mp4,
                title=clean_title,
                recorded_at=today,
                duration_seconds=get_duration_seconds(final_mp4),
                file_size_bytes=os.path.getsize(final_mp4)
            )
        except subprocess.CalledProcessError:
            logger.error(f"FFmpeg remux failed! Raw file preserved at {temp_ts}")
    else:
        logger.warning(f"No recording data generated for {username}.")