from typing import Dict, Any
from ..api.calendly_integration import create_booking

async def book(event_type_uuid: str, start_time_iso: str, patient: Dict[str,str], reason: str, timezone: str):
    return await create_booking(
        event_type_uuid=event_type_uuid,
        invitee_email=patient["email"],
        invitee_name=patient["name"],
        start_time_iso=start_time_iso,
        timezone=timezone,
        questions={"Reason for visit": reason or "N/A", "Phone": patient.get("phone","")}
    )
