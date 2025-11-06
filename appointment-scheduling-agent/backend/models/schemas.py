from pydantic import BaseModel, EmailStr
from typing import Optional, List, Literal

AppointmentType = Literal["general", "followup", "physical", "specialist"]

APPT_DURATIONS = {
    "general": 30,
    "followup": 15,
    "physical": 45,
    "specialist": 60,
}

class Patient(BaseModel):
    name: str
    email: EmailStr
    phone: str

class BookingRequest(BaseModel):
    appointment_type: AppointmentType
    date: str
    preferred_time: Optional[str] = None
    reason: Optional[str] = None
    patient: Optional[Patient] = None
    timezone: str = "Asia/Kolkata"

class BookingResponse(BaseModel):
    booking_id: str
    status: str
    confirmation_code: Optional[str] = None
    details: dict

class ChatMessage(BaseModel):
    role: Literal["user","assistant","system"] = "user"
    content: str

class ChatTurn(BaseModel):
    messages: List[ChatMessage]
    session_id: Optional[str] = None
