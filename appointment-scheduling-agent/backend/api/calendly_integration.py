import os
import httpx
from typing import Dict, Any, List, Optional
from dotenv import load_dotenv
from pathlib import Path

# Load .env before reading environment variables - try multiple locations
env_paths = [
    Path(__file__).resolve().parents[2] / ".env",  # appointment-scheduling-agent/.env
    Path(__file__).resolve().parents[3] / "appointment-scheduling-agent" / ".env",  # parent/appointment-scheduling-agent/.env
    Path(".env"),  # current directory
]
for env_path in env_paths:
    if env_path.exists():
        load_dotenv(env_path)
        break
else:
    # Fallback: try loading from current directory
    load_dotenv()

CALENDLY_API_KEY = os.getenv("CALENDLY_API_KEY")
CALENDLY_USER_URL = os.getenv("CALENDLY_USER_URL")
CALENDLY_MOCK = os.getenv("CALENDLY_MOCK", "false").lower() in ("1","true","yes","on")

BASE = "https://api.calendly.com"

HEADERS = {
    "Authorization": f"Bearer {CALENDLY_API_KEY}",
    "Content-Type": "application/json",
}

async def get_event_types() -> List[Dict[str, Any]]:
    if CALENDLY_MOCK:
        # Minimal mock list resembling Calendly response
        return [
            {"name": "General Consultation (30 mins)", "uri": "https://api.calendly.com/event_types/mock-general"},
            {"name": "Follow-up (15 mins)", "uri": "https://api.calendly.com/event_types/mock-followup"},
            {"name": "Physical Exam (45 mins)", "uri": "https://api.calendly.com/event_types/mock-physical"},
            {"name": "Specialist Consultation (30 mins)", "uri": "https://api.calendly.com/event_types/mock-specialist"},
        ]
    url = f"{BASE}/event_types"
    params = {"user": CALENDLY_USER_URL, "active": "true", "count": 50}
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(url, headers=HEADERS, params=params)
        r.raise_for_status()
        return r.json().get("collection", [])

async def get_available_times(event_type_uuid: str, start_date: str, end_date: str, timezone: str) -> Dict[str, Any]:
    if CALENDLY_MOCK:
        # Return a few ISO start times within the requested window
        from datetime import datetime, timedelta
        d = datetime.fromisoformat(start_date)
        slots = [
            (d + timedelta(days=1, hours=9)).isoformat(timespec="minutes"),
            (d + timedelta(days=1, hours=14)).isoformat(timespec="minutes"),
            (d + timedelta(days=2, hours=11)).isoformat(timespec="minutes"),
            (d + timedelta(days=2, hours=17)).isoformat(timespec="minutes"),
            (d + timedelta(days=3, hours=10)).isoformat(timespec="minutes"),
        ]
        return {"available_start_times": slots}
    url = f"{BASE}/event_types/{event_type_uuid}/available_times"
    params = {
        "start_time": f"{start_date}T00:00:00Z",
        "end_time": f"{end_date}T23:59:59Z",
        "timezone": timezone,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(url, headers=HEADERS, params=params)
        r.raise_for_status()
        return r.json()

async def create_booking(event_type_uuid: str, invitee_email: str, invitee_name: str,
                         start_time_iso: str, timezone: str, questions: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    if CALENDLY_MOCK:
        return {
            "booking_id": "MOCK-BOOKING-12345",
            "resource": {
                "name": f"Mock booking for {invitee_name}",
                "uri": f"https://api.calendly.com/scheduled_events/mock-{event_type_uuid}"
            },
            "start_time": start_time_iso,
            "timezone": timezone,
        }
    # NOTE: On some plans, /scheduled_events may be restricted.
    # If you get a 403, switch to Scheduling Links flow:
    # 1) POST /scheduling_links  2) surface booking_url to user
    url = f"{BASE}/scheduled_events"
    payload = {
        "event_type": f"{BASE}/event_types/{event_type_uuid}",
        "start_time": start_time_iso,
        "timezone": timezone,
        "invitees": [{"email": invitee_email, "name": invitee_name}],
        "questions_and_answers": [{"question": k, "answer": v} for k, v in (questions or {}).items()],
    }
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(url, headers=HEADERS, json=payload)
        r.raise_for_status()
        return r.json()
