from fastapi import APIRouter
from pydantic import BaseModel
from typing import List, Dict, Any
import os
from .calendly_integration import get_event_types
from ..agent.scheduling_agent import agent_turn

router = APIRouter()

class ChatIn(BaseModel):
    session_id: str
    text: str
    timezone: str = os.getenv("TIMEZONE", "Asia/Kolkata")

@router.post("/chat")
async def chat(inb: ChatIn):
    try:
        event_types = await get_event_types()
    except Exception as e:
        # Graceful fallback if Calendly credentials/permissions are invalid
        return {
            "reply": (
                "I couldn't reach Calendly to list appointment types. "
                "Please verify your CALENDLY_API_KEY and CALENDLY_USER_URL, then try again.\n\n"
                f"Details: {str(e)}"
            )
        }

    reply = await agent_turn(inb.session_id, inb.text, inb.timezone, event_types)
    return {"reply": reply}
