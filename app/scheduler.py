import os
import re
import threading
import logging
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
import streamlink

from app import db
from app.capture_engine import capture_and_package_stream, get_duration_seconds

logger = logging.getLogger("ArchivistScheduler")
scheduler = BackgroundScheduler()

# Active capture threads tracker
active_captures = set()

# How long a soft-deleted recording is kept before permanent removal
PURGE_AFTER_HOURS = 24

def check_twitch_live_status_via_streamlink(username: str) -> dict:
    """
    Uses Streamlink directly to check if a channel is live and retrieve metadata.
    Does not rely on brittle custom GQL queries.
    """
    session = streamlink.Streamlink()
    
    # Inject OAuth token if configured (FR-2.2)
    oauth_token = db.get_setting("oauth_token")
    if oauth_token:
        session.set_option("http-headers", f"Authorization=OAuth {oauth_token}")

    channel_url = f"https://twitch.tv/{username}"
    
    try:
        # Resolve the plugin so we can read metadata off the instance
        resolved = session.resolve_url(channel_url)
        if len(resolved) == 3:
            plugin_name, plugin_class, resolved_url = resolved
        else:
            plugin_class, resolved_url = resolved
        plugin = plugin_class(session, resolved_url)

        # If streamlink returns streams (e.g. 720p, best, worst), channel is live
        streams = plugin.streams()
        if streams:
            try:
                title = plugin.get_title() or "Live Stream"
            except Exception:
                title = "Live Stream"
            return {"is_live": True, "title": title}

    except streamlink.NoPluginError:
        logger.error(f"Streamlink could not find a plugin for URL: {channel_url}")
    except Exception as e:
        logger.debug(f"Streamlink status check for {username}: {e}")

    return {"is_live": False, "title": ""}

def is_within_schedule_window(streamer_id: int) -> bool:
    """Checks if current time falls within any configured window for this streamer."""
    now = datetime.now()
    current_day = now.weekday()  # 0=Monday, 6=Sunday
    current_time_str = now.strftime("%H:%M")

    schedules = db.get_schedules_for_streamer(streamer_id)
    for sched in schedules:
        if sched["day_of_week"] == current_day:
            if sched["start_time"] <= current_time_str <= sched["end_time"]:
                return True
    return False

def run_recording_worker(streamer_id: int, username: str, title: str):
    """Executes the capture pipeline in a dedicated background thread."""
    active_captures.add(username)
    db.update_streamer_status(username, "Recording", title)
    
    try:
        # Executes Streamlink + FFmpeg remuxing pipeline
        capture_and_package_stream(streamer_id, username, title)
    finally:
        # Reset override flag and status upon completion (FR-1.3)
        db.toggle_record_next(streamer_id, False)
        db.update_streamer_status(username, "Offline", "")
        active_captures.remove(username)

def poll_streamers_job():
    """Main polling job executed by APScheduler every 60s."""
    streamers = db.get_all_streamers()
    
    for s in streamers:
        username = s["username"]
        streamer_id = s["id"]
        
        # Skip if already actively recording
        if username in active_captures:
            continue

        # Streamlink-based live check
        live_info = check_twitch_live_status_via_streamlink(username)
        
        if live_info and live_info["is_live"]:
            should_record = False
            
            # Check 1: Record Next Override Flag
            if s["record_next"] == 1:
                should_record = True
                logger.info(f"Triggering recording for {username} via 'Record Next' override.")
            
            # Check 2: Schedule Window Matching
            elif is_within_schedule_window(streamer_id):
                should_record = True
                logger.info(f"Triggering recording for {username} via Schedule Window.")

            if should_record:
                thread = threading.Thread(
                    target=run_recording_worker,
                    args=(streamer_id, username, live_info["title"]),
                    daemon=True
                )
                thread.start()
        else:
            db.update_streamer_status(username, "Offline", "")

def backfill_recordings():
    """Scans the recordings directory once and indexes any .mp4 files not yet in the DB."""
    try:
        records_root = os.getenv("RECORDINGS_DIR", "/recordings")
        streamers = {s["username"]: s["id"] for s in db.get_all_streamers()}
        known = {db.get_recording(r["id"])["file_path"] for r in db.get_all_recordings()}
    except Exception as e:
        logger.error(f"Backfill setup failed: {e}")
        return

    if not os.path.isdir(records_root):
        return

    # Regex matching the capture engine's naming scheme: YYYY-MM-DD_<title>.mp4
    pattern = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)\.mp4$")

    for username in os.listdir(records_root):
        streamer_id = streamers.get(username.lower())
        if streamer_id is None:
            continue

        user_dir = os.path.join(records_root, username)
        if not os.path.isdir(user_dir):
            continue

        for filename in sorted(os.listdir(user_dir)):
            match = pattern.match(filename)
            if not match:
                continue

            file_path = os.path.join(user_dir, filename)
            if file_path in known or not os.path.isfile(file_path):
                continue

            recorded_at, title = match.group(1), match.group(2)
            db.insert_recording(
                streamer_id=streamer_id,
                filename=filename,
                file_path=file_path,
                title=title,
                recorded_at=recorded_at,
                duration_seconds=get_duration_seconds(file_path),
                file_size_bytes=os.path.getsize(file_path)
            )
            logger.info(f"Backfilled recording: {file_path}")

def purge_deleted_recordings_job():
    """Permanently removes recordings soft-deleted more than PURGE_AFTER_HOURS ago."""
    try:
        expired = db.get_expired_soft_deleted_recordings(PURGE_AFTER_HOURS)
    except Exception as e:
        logger.error(f"Purge query failed: {e}")
        return

    for rec in expired:
        try:
            if os.path.isfile(rec["file_path"]):
                os.remove(rec["file_path"])
        except OSError as e:
            logger.error(f"Could not remove file {rec['file_path']}: {e}")
            continue
        db.hard_delete_recording(rec["id"])
        logger.info(f"Permanently deleted recording: {rec['file_path']}")

def start_scheduler():
    db.init_db()
    # Index any pre-existing recordings without blocking startup
    threading.Thread(target=backfill_recordings, daemon=True).start()
    # Poll every 60 seconds (FR-2.1)
    scheduler.add_job(poll_streamers_job, 'interval', seconds=60, id='poll_job')
    # Purge soft-deleted recordings hourly, starting immediately
    scheduler.add_job(
        purge_deleted_recordings_job,
        'interval',
        hours=1,
        id='purge_job',
        next_run_time=datetime.now()
    )
    scheduler.start()