import threading
import logging
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
import streamlink

from app import db
from app.capture_engine import capture_and_package_stream

logger = logging.getLogger("ArchivistScheduler")
scheduler = BackgroundScheduler()

# Active capture threads tracker
active_captures = set()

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
        # Resolve available streams for the channel URL
        streams = session.streams(channel_url)
        
        # If streamlink returns streams (e.g. 720p, best, worst), channel is live
        if streams:
            # Extract metadata title if available
            title = "Live Stream"
            plugin = session.resolve_url(channel_url)[0]
            if hasattr(plugin, "get_author") or hasattr(plugin, "get_title"):
                try:
                    title = plugin.get_title() or "Live Stream"
                except Exception:
                    pass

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
        capture_and_package_stream(username, title)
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

def start_scheduler():
    db.init_db()
    # Poll every 60 seconds (FR-2.1)
    scheduler.add_job(poll_streamers_job, 'interval', seconds=60, id='poll_job')
    scheduler.start()