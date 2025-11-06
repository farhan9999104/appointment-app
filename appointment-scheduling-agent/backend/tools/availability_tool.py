from typing import List, Dict, Any
from ..api.calendly_integration import get_available_times
from ..models.schemas import APPT_DURATIONS

async def find_slots(event_type_uuid: str, start_date: str, end_date: str, timezone: str) -> List[str]:
    data = await get_available_times(event_type_uuid, start_date, end_date, timezone)
    # Normalize. If your plan returns a different structure, map it here.
    slots = data.get("available_times", [])
    # Expecting a list of ISO start times as strings.
    return slots

def explain_slot_reason(preference: str) -> str:
    if preference in ("morning","afternoon","evening"):
        return f"These times match your {preference} preference."
    return "These times best match your date and appointment type."
