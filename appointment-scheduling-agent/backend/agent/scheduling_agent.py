import os, re
from functools import lru_cache
from typing import Dict, Any, List, Optional
from openai import OpenAI
from dotenv import load_dotenv
from pathlib import Path
from datetime import datetime, timedelta
from ..rag.faq_rag import answer_faq
from ..tools.availability_tool import find_slots, explain_slot_reason
from ..tools.booking_tool import book
from ..models.schemas import APPT_DURATIONS

# Load .env before initializing client - try multiple locations
env_paths = []
file_path = Path(__file__).resolve()

if len(list(file_path.parents)) > 2:
    env_paths.append(file_path.parents[2] / ".env")
if len(list(file_path.parents)) > 3:
    env_paths.append(file_path.parents[3] / "appointment-scheduling-agent" / ".env")
env_paths.append(Path(".env"))

for env_path in env_paths:
    if env_path.exists():
        load_dotenv(env_path, override=True)
        break
else:
    load_dotenv(override=True)

@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not found in environment. Please set it in your .env.")
    return OpenAI(api_key=api_key)

MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")  # reserved for future NLU/NLG

# naive memory store (swap to Redis/DB in prod)
SESSIONS: Dict[str, Dict[str, Any]] = {}

APPT_MAP = {
    "general": "General Consultation",
    "followup": "Follow-up",
    "physical": "Physical Exam",
    "specialist": "Specialist Consultation",
}

def _is_faq(text: str) -> bool:
    t = text.lower()
    keys = ["insurance","parking","hours","location","policy","covid","billing","payment","address"]
    return any(k in t for k in keys)

def _extract_preference(text: str) -> Optional[str]:
    t = text.lower()
    if "morning" in t: return "morning"
    if "afternoon" in t: return "afternoon"
    if "evening" in t or "late" in t: return "evening"
    return None

def _parse_date(text: str) -> Optional[str]:
    """Parse natural language dates to YYYY-MM-DD format"""
    t = text.lower().strip()
    today = datetime.now().date()
    
    # Check for exact YYYY-MM-DD format first
    m = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if m:
        return m.group(0)
    
    # Handle natural language dates
    if "asap" in t or "as soon as possible" in t:
        # Return next available weekday (skip weekends)
        date = today + timedelta(days=1)
        while date.weekday() >= 5:  # Saturday = 5, Sunday = 6
            date += timedelta(days=1)
        return date.isoformat()
    
    if "today" in t:
        return today.isoformat()
    
    if "tomorrow" in t:
        return (today + timedelta(days=1)).isoformat()
    
    # Handle "this week" / "next week"
    if "this week" in t:
        # Find next weekday
        date = today + timedelta(days=1)
        while date.weekday() >= 5:
            date += timedelta(days=1)
        # Make sure it's within this week (next 7 days)
        if (date - today).days <= 7:
            return date.isoformat()
    
    if "next week" in t:
        # Find Monday of next week
        days_until_monday = (7 - today.weekday()) % 7
        if days_until_monday == 0:
            days_until_monday = 7
        return (today + timedelta(days=days_until_monday)).isoformat()
    
    # Try to parse relative days
    day_match = re.search(r"(\d+)\s*(day|days)", t)
    if day_match:
        days = int(day_match.group(1))
        return (today + timedelta(days=days)).isoformat()
    
    # Try common date formats
    # MM/DD/YYYY or DD/MM/YYYY
    date_match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if date_match:
        month, day, year = date_match.groups()
        try:
            return datetime(int(year), int(month), int(day)).date().isoformat()
        except:
            pass
    
    # Try YYYY/MM/DD
    date_match = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", text)
    if date_match:
        year, month, day = date_match.groups()
        try:
            return datetime(int(year), int(month), int(day)).date().isoformat()
        except:
            pass
    
    return None

def _pick_event_type(user_reason: str) -> str:
    t = user_reason.lower()
    if "follow" in t: return "followup"
    if "physical" in t: return "physical"
    if any(x in t for x in ["special","cardio","derma","neuro"]): return "specialist"
    return "general"

def get_session(sid: str) -> Dict[str, Any]:
    if sid not in SESSIONS:
        SESSIONS[sid] = {"phase": "needs", "data": {}}
    return SESSIONS[sid]

async def agent_turn(session_id: str, user_text: str, timezone: str, event_types: List[Dict[str,Any]]):
    s = get_session(session_id)

    # FAQ branch (context switch friendly)
    if _is_faq(user_text):
        faq_ans = answer_faq(user_text)
        extra = "" if s["phase"] == "needs" else "\n\nWould you like to continue booking where we left off?"
        return faq_ans + extra

    # Scheduling flow
    if s["phase"] == "needs":
        reason = user_text.strip()
        appt_type = _pick_event_type(reason)
        s["data"].update({"reason": reason, "appointment_type": appt_type})
        
        # Map appointment type to Calendly event type
        target = appt_type
        name_hint = APPT_MAP[target]
        et = next((e for e in event_types if name_hint.lower() in e.get("name","" ).lower()), None)
        if not et:
            return "I couldn't find a matching Calendly event type. Please check your Calendly setup names (they should include the appointment type)."
        s["data"]["event_type_uuid"] = et["uri"].split("/")[-1]
        
        # Check availability for the next 4 weeks
        today = datetime.now().date()
        start_date = today.isoformat()
        end_date = (today + timedelta(days=28)).isoformat()  # Check next 4 weeks
        
        # Search for available slots
        slots = await find_slots(s["data"]["event_type_uuid"], start_date, end_date, timezone)
        
        if not slots:
            s["phase"] = "no_slots"
            return (f"For {reason}, a {APPT_MAP[appt_type]} ({APPT_DURATIONS[appt_type]} minutes) is appropriate.\n\n"
                   f"⚠️ Unfortunately, I don't see any available appointment dates in the next 4 weeks.\n\n"
                   f"Would you like to:\n"
                   f"- Check availability for a specific date range\n"
                   f"- Be notified when slots become available\n"
                   f"- Try a different appointment type")
        
        # Group slots by date for better presentation
        slots_by_date = {}
        for slot in slots[:20]:  # Limit to first 20 slots
            slot_date = slot[:10]  # Extract date part (YYYY-MM-DD)
            if slot_date not in slots_by_date:
                slots_by_date[slot_date] = []
            slots_by_date[slot_date].append(slot)
        
        # Format available dates with day names
        available_dates = sorted(list(slots_by_date.keys()))[:10]  # Show up to 10 dates, sorted
        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        dates_list = []
        for date_str in available_dates:
            try:
                date_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
                day_name = day_names[date_obj.weekday()]
                dates_list.append(f"- {date_str} ({day_name})")
            except:
                dates_list.append(f"- {date_str}")
        dates_list = "\n".join(dates_list)
        total_slots = len(slots)
        
        s["phase"] = "prefs"
        return (f"For {reason}, a {APPT_MAP[appt_type]} ({APPT_DURATIONS[appt_type]} minutes) is appropriate.\n\n"
               f"✅ I found {total_slots} available appointment slot(s) in the next 4 weeks.\n\n"
               f"Available dates:\n{dates_list}\n\n"
               f"Please choose a date from above, or provide your preferred date. "
               f"You can also specify your time preference (morning/afternoon/evening).")

    if s["phase"] == "no_slots":
        # Handle responses when no slots were found
        # User can provide a new date, change preference, or ask to try other days
        user_lower = user_text.lower()
        
        # Check if user wants to try other days or expand search
        if any(phrase in user_lower for phrase in ["try other days", "check other days", "wider range", "expand search", "any available", "different date", "yes", "sure", "ok"]):
            # Expand search to a much wider range
            if "date" in s["data"]:
                d = datetime.strptime(s["data"]["date"], "%Y-%m-%d").date()
            else:
                d = datetime.now().date() + timedelta(days=1)
            pref = s["data"].get("preference", "afternoon")
            wider_start = (d - timedelta(days=14)).isoformat()
            wider_end = (d + timedelta(days=30)).isoformat()
            if "event_type_uuid" in s["data"]:
                wider_slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
                if wider_slots:
                    def matches_pref(iso):
                        hour = int(iso[11:13])
                        if pref == "morning": return 8 <= hour < 12
                        if pref == "afternoon": return 12 <= hour < 17
                        if pref == "evening": return 17 <= hour < 20
                        return True
                    picks = [s for s in wider_slots if matches_pref(s)]
                    picks = picks[:5] or wider_slots[:5]
                    s["data"]["suggestions"] = picks
                    s["phase"] = "pick"
                    s["data"]["retry_count"] = 0
                    why = explain_slot_reason(pref)
                    pretty = "\n".join([f"- {p}" for p in picks])
                    return f"I searched an even wider range and found these times:\n{pretty}\n{why}\nWhich one works for you?"
                else:
                    return "I've searched extensively (up to 30 days ahead) but still don't see availability. Could you provide a specific date that works for you?"
        
        # Check if user provided a new date
        new_date = _parse_date(user_text)
        if new_date:
            # User provided a new date, go back to prefs phase and process it
            s["phase"] = "prefs"
            s["data"]["retry_count"] = 0
            s["data"]["date"] = new_date
            new_pref = _extract_preference(user_text) or s["data"].get("preference", "afternoon")
            s["data"]["preference"] = new_pref
            # Re-process with new date (will go through prefs phase logic)
            d = datetime.strptime(new_date, "%Y-%m-%d").date()
            start = (d - timedelta(days=1)).isoformat()
            end = (d + timedelta(days=2)).isoformat()
            if "event_type_uuid" in s["data"]:
                slots = await find_slots(s["data"]["event_type_uuid"], start, end, timezone)
                if not slots:
                    wider_start = (d - timedelta(days=7)).isoformat()
                    wider_end = (d + timedelta(days=14)).isoformat()
                    wider_slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
                    if wider_slots:
                        def matches_pref(iso):
                            hour = int(iso[11:13])
                            if new_pref == "morning": return 8 <= hour < 12
                            if new_pref == "afternoon": return 12 <= hour < 17
                            if new_pref == "evening": return 17 <= hour < 20
                            return True
                        picks = [s for s in wider_slots if matches_pref(s)]
                        picks = picks[:5] or wider_slots[:5]
                        s["data"]["suggestions"] = picks
                        s["phase"] = "pick"
                        why = explain_slot_reason(new_pref)
                        pretty = "\n".join([f"- {p}" for p in picks])
                        return f"For the new date {new_date}, I found these times:\n{pretty}\n{why}\nWhich one works for you?"
                    else:
                        s["phase"] = "no_slots"
                        return f"I don't see availability for {new_date} either. Would you like to try another date?"
                else:
                    def matches_pref(iso):
                        hour = int(iso[11:13])
                        if new_pref == "morning": return 8 <= hour < 12
                        if new_pref == "afternoon": return 12 <= hour < 17
                        if new_pref == "evening": return 17 <= hour < 20
                        return True
                    picks = [s for s in slots if matches_pref(s)]
                    picks = picks[:5] or slots[:5]
                    s["data"]["suggestions"] = picks
                    s["phase"] = "pick"
                    why = explain_slot_reason(new_pref)
                    pretty = "\n".join([f"- {p}" for p in picks])
                    return f"Great! For {new_date}, I found these times:\n{pretty}\n{why}\nWhich one works for you?"
        
        # Check if user wants to change time preference
        new_pref = _extract_preference(user_text)
        if new_pref and new_pref != s["data"].get("preference"):
            s["data"]["preference"] = new_pref
            if "date" in s["data"] and "event_type_uuid" in s["data"]:
                d = datetime.strptime(s["data"]["date"], "%Y-%m-%d").date()
                wider_start = (d - timedelta(days=7)).isoformat()
                wider_end = (d + timedelta(days=14)).isoformat()
                slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
                if slots:
                    def matches_pref(iso):
                        hour = int(iso[11:13])
                        if new_pref == "morning": return 8 <= hour < 12
                        if new_pref == "afternoon": return 12 <= hour < 17
                        if new_pref == "evening": return 17 <= hour < 20
                        return True
                    picks = [s for s in slots if matches_pref(s)]
                    picks = picks[:5] or slots[:5]
                    s["data"]["suggestions"] = picks
                    s["phase"] = "pick"
                    s["data"]["retry_count"] = 0
                    why = explain_slot_reason(new_pref)
                    pretty = "\n".join([f"- {p}" for p in picks])
                    return f"Searching with {new_pref} preference, I found:\n{pretty}\n{why}\nWhich one works for you?"
        
        # If user just responds without providing new info, acknowledge and ask for specific action
        # Make sure we suggest specific dates to prevent loop
        if "date" in s["data"]:
            current_date = s["data"]["date"]
            try:
                d = datetime.strptime(current_date, "%Y-%m-%d").date()
                tomorrow = (d + timedelta(days=1)).isoformat()
                next_week = (d + timedelta(days=7)).isoformat()
                return (f"I understand. To find an appointment, please provide a different date:\n\n"
                       f"Suggested dates:\n"
                       f"- {tomorrow} (tomorrow)\n"
                       f"- {next_week} (next week)\n"
                       f"- Or any other date (e.g., '2025-11-20', 'next month', 'in 2 weeks')\n\n"
                       f"You can also change time preference: morning, afternoon, or evening")
            except:
                pass
        
        return ("I understand. To help you find an appointment, please:\n"
               "- Provide a new date (e.g., '2025-11-15', 'next week', 'tomorrow')\n"
               "- Or specify a time preference (morning/afternoon/evening)\n"
               "- Or say 'try other days' to search a wider range")

    if s["phase"] == "prefs":
        # SAFEGUARD: If we're in prefs but don't have event_type_uuid, we need to check availability first
        # This handles old sessions or cases where the needs phase didn't complete properly
        if "event_type_uuid" not in s["data"] and "appointment_type" in s["data"]:
            # We have appointment type but no event_type_uuid - need to set it up and check availability
            target = s["data"]["appointment_type"]
            name_hint = APPT_MAP[target]
            et = next((e for e in event_types if name_hint.lower() in e.get("name","" ).lower()), None)
            if not et:
                return "I couldn't find a matching Calendly event type. Please check your Calendly setup names (they should include the appointment type)."
            s["data"]["event_type_uuid"] = et["uri"].split("/")[-1]
            
            # Check availability for the next 4 weeks
            today = datetime.now().date()
            start_date = today.isoformat()
            end_date = (today + timedelta(days=28)).isoformat()
            slots = await find_slots(s["data"]["event_type_uuid"], start_date, end_date, timezone)
            
            if not slots:
                s["phase"] = "no_slots"
                reason = s["data"].get("reason", "your appointment")
                appt_type = s["data"]["appointment_type"]
                return (f"For {reason}, a {APPT_MAP[appt_type]} ({APPT_DURATIONS[appt_type]} minutes) is appropriate.\n\n"
                       f"⚠️ Unfortunately, I don't see any available appointment dates in the next 4 weeks.\n\n"
                       f"Would you like to:\n"
                       f"- Check availability for a specific date range\n"
                       f"- Be notified when slots become available\n"
                       f"- Try a different appointment type")
            
            # Group slots by date
            slots_by_date = {}
            for slot in slots[:20]:
                slot_date = slot[:10]
                if slot_date not in slots_by_date:
                    slots_by_date[slot_date] = []
                slots_by_date[slot_date].append(slot)
            
            # Format available dates
            available_dates = sorted(list(slots_by_date.keys()))[:10]
            day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            dates_list = []
            for date_str in available_dates:
                try:
                    date_obj = datetime.strptime(date_str, "%Y-%m-%d").date()
                    day_name = day_names[date_obj.weekday()]
                    dates_list.append(f"- {date_str} ({day_name})")
                except:
                    dates_list.append(f"- {date_str}")
            dates_list = "\n".join(dates_list)
            total_slots = len(slots)
            
            reason = s["data"].get("reason", "your appointment")
            appt_type = s["data"]["appointment_type"]
            return (f"For {reason}, a {APPT_MAP[appt_type]} ({APPT_DURATIONS[appt_type]} minutes) is appropriate.\n\n"
                   f"✅ I found {total_slots} available appointment slot(s) in the next 4 weeks.\n\n"
                   f"Available dates:\n{dates_list}\n\n"
                   f"Please choose a date from above, or provide your preferred date. "
                   f"You can also specify your time preference (morning/afternoon/evening).")
        
        # FIRST: Check if user provided a date (including ASAP) - process it immediately
        user_lower = user_text.lower().strip()
        immediate_date = _parse_date(user_text)
        
        # Special handling for ASAP - parse it immediately
        if not immediate_date and ("asap" in user_lower or "as soon as possible" in user_lower):
            today = datetime.now().date()
            immediate_date = today + timedelta(days=1)
            while immediate_date.weekday() >= 5:  # Skip weekends
                immediate_date += timedelta(days=1)
            immediate_date = immediate_date.isoformat()
        
        # Handle affirmative responses like "yes", "ok", "sure" - treat as ASAP or use existing date
        if not immediate_date and any(word in user_lower for word in ["yes", "ok", "okay", "sure", "fine", "alright", "go ahead", "proceed"]):
            # User is agreeing - if we have a date, use it; otherwise treat as ASAP
            if "date" in s["data"]:
                # Use existing date
                immediate_date = s["data"]["date"]
            else:
                # Treat as ASAP
                today = datetime.now().date()
                immediate_date = today + timedelta(days=1)
                while immediate_date.weekday() >= 5:  # Skip weekends
                    immediate_date += timedelta(days=1)
                immediate_date = immediate_date.isoformat()
        
        # If user provided a date (including ASAP), process it immediately
        if immediate_date:
            # Reset retry count for new date
            s["data"]["retry_count"] = 0
            pref = _extract_preference(user_text) or s["data"].get("preference", "afternoon")
            s["data"].update({"preference": pref, "date": immediate_date})
            
            # Map our appointment type -> Calendly event type UUID (if not already set)
            if "event_type_uuid" not in s["data"]:
                target = s["data"]["appointment_type"]
                name_hint = APPT_MAP[target]
                et = next((e for e in event_types if name_hint.lower() in e.get("name","" ).lower()), None)
                if not et:
                    return "I couldn't find a matching Calendly event type. Please check your Calendly setup names (they should include the appointment type)."
                s["data"]["event_type_uuid"] = et["uri"].split("/")[-1]
            
            # Search for slots
            d = datetime.strptime(immediate_date, "%Y-%m-%d").date()
            start = (d - timedelta(days=1)).isoformat()
            end = (d + timedelta(days=2)).isoformat()
            slots = await find_slots(s["data"]["event_type_uuid"], start, end, timezone)
            
            if not slots:
                # Automatically expand search
                wider_start = (d - timedelta(days=7)).isoformat()
                wider_end = (d + timedelta(days=14)).isoformat()
                wider_slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
                
                if wider_slots:
                    def matches_pref(iso):
                        hour = int(iso[11:13])
                        if pref == "morning": return 8 <= hour < 12
                        if pref == "afternoon": return 12 <= hour < 17
                        if pref == "evening": return 17 <= hour < 20
                        return True
                    picks = [s for s in wider_slots if matches_pref(s)]
                    picks = picks[:5] or wider_slots[:5]
                    if picks:
                        s["data"]["suggestions"] = picks
                        s["phase"] = "pick"
                        why = explain_slot_reason(pref)
                        pretty = "\n".join([f"- {p}" for p in picks])
                        return f"I didn't find slots in that exact window, but I expanded the search and found these times:\n{pretty}\n{why}\nWhich one works for you?"
                
                # No slots found even in wider range
                s["data"]["retry_count"] = 1
                s["phase"] = "no_slots"
                tomorrow = (d + timedelta(days=1)).isoformat()
                next_week = (d + timedelta(days=7)).isoformat()
                return (f"I don't see availability for {immediate_date}. Please choose a different date.\n\n"
                       f"Suggested dates:\n"
                       f"- {tomorrow} (tomorrow)\n"
                       f"- {next_week} (next week)\n"
                       f"- Or provide any other date (e.g., '2025-11-20' or 'next month')\n\n"
                       f"You can also try a different time preference (morning/afternoon/evening).")
            else:
                # Found slots!
                def matches_pref(iso):
                    hour = int(iso[11:13])
                    if pref == "morning": return 8 <= hour < 12
                    if pref == "afternoon": return 12 <= hour < 17
                    if pref == "evening": return 17 <= hour < 20
                    return True
                picks = [s for s in slots if matches_pref(s)]
                picks = picks[:5] or slots[:5]
                s["data"]["suggestions"] = picks
                s["phase"] = "pick"
                why = explain_slot_reason(pref)
                pretty = "\n".join([f"- {p}" for p in picks])
                return f"I can offer these times:\n{pretty}\n{why}\nWhich one works for you?"
        
        # IMPORTANT: If we're in prefs but have already searched and found no slots,
        # we should be in "no_slots" phase. Double-check and redirect if needed.
        if "date" in s["data"] and s["data"].get("retry_count", 0) > 0 and "event_type_uuid" in s["data"]:
            # We've already processed this date and found no slots
            # Check if user is providing a new date or just responding
            new_date = _parse_date(user_text)
            if not new_date:
                # User didn't provide a new date, they're probably responding to "no slots" message
                # Redirect to no_slots phase handling
                s["phase"] = "no_slots"
                # Fall through to no_slots handler below (we'll add a check)
        
        # If we already have a date and user is just responding (not providing new date), 
        # check if they want to change preference or try other days
        if "date" in s["data"] and s["data"].get("retry_count", 0) > 0:
            # User already provided a date, check if they want to modify preference or try other days
            user_lower = user_text.lower()
            if any(phrase in user_lower for phrase in ["try other days", "check other days", "wider range", "expand search", "any available", "different date"]):
                # They want to try other days - expand search
                d = datetime.strptime(s["data"]["date"], "%Y-%m-%d").date()
                pref = s["data"].get("preference", "afternoon")
                wider_start = (d - timedelta(days=7)).isoformat()
                wider_end = (d + timedelta(days=14)).isoformat()
                if "event_type_uuid" in s["data"]:
                    wider_slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
                    if wider_slots:
                        def matches_pref(iso):
                            hour = int(iso[11:13])
                            if pref == "morning": return 8 <= hour < 12
                            if pref == "afternoon": return 12 <= hour < 17
                            if pref == "evening": return 17 <= hour < 20
                            return True
                        picks = [s for s in wider_slots if matches_pref(s)]
                        picks = picks[:5] or wider_slots[:5]
                        s["data"]["suggestions"] = picks
                        s["phase"] = "pick"
                        s["data"]["retry_count"] = 0
                        why = explain_slot_reason(pref)
                        pretty = "\n".join([f"- {p}" for p in picks])
                        return f"I searched a wider range and found these times:\n{pretty}\n{why}\nWhich one works for you?"
            
            # Check if they're just changing time preference
            new_pref = _extract_preference(user_text)
            if new_pref and new_pref != s["data"].get("preference"):
                # User wants different time preference, re-search with new preference
                s["data"]["preference"] = new_pref
                d = datetime.strptime(s["data"]["date"], "%Y-%m-%d").date()
                start = (d - timedelta(days=1)).isoformat()
                end = (d + timedelta(days=2)).isoformat()
                if "event_type_uuid" in s["data"]:
                    slots = await find_slots(s["data"]["event_type_uuid"], start, end, timezone)
                    if slots:
                        def matches_pref(iso):
                            hour = int(iso[11:13])
                            if new_pref == "morning": return 8 <= hour < 12
                            if new_pref == "afternoon": return 12 <= hour < 17
                            if new_pref == "evening": return 17 <= hour < 20
                            return True
                        picks = [s for s in slots if matches_pref(s)]
                        picks = picks[:5] or slots[:5]
                        s["data"]["suggestions"] = picks
                        s["phase"] = "pick"
                        s["data"]["retry_count"] = 0
                        why = explain_slot_reason(new_pref)
                        pretty = "\n".join([f"- {p}" for p in picks])
                        return f"Searching with {new_pref} preference, I found:\n{pretty}\n{why}\nWhich one works for you?"
        
        # Check if user wants to try other days or expand search
        user_lower = user_text.lower()
        if any(phrase in user_lower for phrase in ["try other days", "check other days", "wider range", "expand search", "any available"]):
            # Reset retry count and expand search window
            if "date" in s["data"]:
                d = datetime.strptime(s["data"]["date"], "%Y-%m-%d").date()
            else:
                d = datetime.now().date() + timedelta(days=1)
            pref = s["data"].get("preference", "afternoon")
            wider_start = (d - timedelta(days=7)).isoformat()
            wider_end = (d + timedelta(days=14)).isoformat()
            slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
            if slots:
                def matches_pref(iso):
                    hour = int(iso[11:13])
                    if pref == "morning": return 8 <= hour < 12
                    if pref == "afternoon": return 12 <= hour < 17
                    if pref == "evening": return 17 <= hour < 20
                    return True
                picks = [s for s in slots if matches_pref(s)]
                picks = picks[:5] or slots[:5]
                s["data"]["suggestions"] = picks
                s["phase"] = "pick"
                why = explain_slot_reason(pref)
                pretty = "\n".join([f"- {p}" for p in picks])
                return f"I searched a wider range and found these times:\n{pretty}\n{why}\nWhich one works for you?"
            else:
                return "I've searched a wider range but still don't see availability. Could you provide a specific date you'd prefer?"
        
        # Parse date FIRST - this is critical for "ASAP" and other natural language dates
        date = _parse_date(user_text)
        pref = _extract_preference(user_text) or s["data"].get("preference", "afternoon")
        user_lower = user_text.lower().strip()
        
        # Handle affirmative responses like "yes", "ok", "sure" - treat as ASAP or use existing date
        if not date and any(word in user_lower for word in ["yes", "ok", "okay", "sure", "fine", "alright", "go ahead", "proceed"]):
            # User is agreeing - if we have a date, use it; otherwise treat as ASAP
            if "date" in s["data"]:
                # Use existing date
                date = s["data"]["date"]
            else:
                # Treat as ASAP
                today = datetime.now().date()
                date = today + timedelta(days=1)
                while date.weekday() >= 5:  # Skip weekends
                    date += timedelta(days=1)
                date = date.isoformat()
        
        # If we already have a date and user didn't provide a new one, 
        # don't ask for date again - they might be responding to our message
        if not date:
            # Double-check: maybe user said "ASAP" but it wasn't parsed
            if "asap" in user_lower or "as soon as possible" in user_lower:
                # Force parse ASAP
                today = datetime.now().date()
                date = today + timedelta(days=1)
                while date.weekday() >= 5:  # Skip weekends
                    date += timedelta(days=1)
                date = date.isoformat()
            
            if not date:
                if "date" in s["data"] and s["data"].get("retry_count", 0) > 0:
                    # We already have a date, user is probably responding to our "no slots" message
                    # Don't ask for date again, just acknowledge and suggest alternatives
                    existing_date = s["data"]["date"]
                    return (f"I understand you're looking for availability. For the date {existing_date}, "
                           f"I've already searched and didn't find slots. Would you like to:\n"
                           f"- Try a different date\n"
                           f"- Change time preference (morning/afternoon/evening)\n"
                           f"- Or I can search a wider date range")
                
                # Reset retry count if user is providing new input
                if "retry_count" in s["data"]:
                    s["data"]["retry_count"] = 0
                return ("Could you share a specific date? You can use formats like:\n"
                       "- YYYY-MM-DD (e.g., 2025-11-07)\n"
                       "- Natural language (e.g., 'tomorrow', 'next week', 'ASAP')\n"
                       "- Relative dates (e.g., 'in 3 days')\n"
                       "- Common formats (e.g., 11/07/2025)\n"
                       "- Or just say 'yes' or 'ASAP' for the earliest available")
        # Reset retry count when user provides a new date
        previous_date = s["data"].get("date")
        if previous_date != date:
            s["data"]["retry_count"] = 0
        s["data"].update({"preference": pref, "date": date})

        # Map our appointment type -> Calendly event type UUID
        target = s["data"]["appointment_type"]
        name_hint = APPT_MAP[target]
        et = next((e for e in event_types if name_hint.lower() in e.get("name","" ).lower()), None)
        if not et:
            return "I couldn't find a matching Calendly event type. Please check your Calendly setup names (they should include the appointment type)."
        s["data"]["event_type_uuid"] = et["uri"].split("/")[-1]
        
        # Check if this is the same date as before (user might be retrying)
        if previous_date == date and s["data"].get("retry_count", 0) > 0:
            # User provided the same date again, expand search automatically
            d = datetime.strptime(date, "%Y-%m-%d").date()
            wider_start = (d - timedelta(days=7)).isoformat()
            wider_end = (d + timedelta(days=14)).isoformat()
            wider_slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
            if wider_slots:
                def matches_pref(iso):
                    hour = int(iso[11:13])
                    if pref == "morning": return 8 <= hour < 12
                    if pref == "afternoon": return 12 <= hour < 17
                    if pref == "evening": return 17 <= hour < 20
                    return True
                picks = [s for s in wider_slots if matches_pref(s)]
                picks = picks[:5] or wider_slots[:5]
                s["data"]["suggestions"] = picks
                s["phase"] = "pick"
                s["data"]["retry_count"] = 0
                why = explain_slot_reason(pref)
                pretty = "\n".join([f"- {p}" for p in picks])
                return f"I expanded the search and found these times:\n{pretty}\n{why}\nWhich one works for you?"

        # Parse the date string (YYYY-MM-DD format)
        d = datetime.strptime(date, "%Y-%m-%d").date()
        start = (d - timedelta(days=1)).isoformat()
        end = (d + timedelta(days=2)).isoformat()

        slots = await find_slots(s["data"]["event_type_uuid"], start, end, timezone)
        if not slots:
            # If user wants to try different time preference, update it
            new_pref = _extract_preference(user_text)
            if new_pref and new_pref != pref:
                s["data"]["preference"] = new_pref
                pref = new_pref
            
            # Automatically expand search on first attempt - don't make user wait
            wider_start = (d - timedelta(days=7)).isoformat()
            wider_end = (d + timedelta(days=14)).isoformat()
            wider_slots = await find_slots(s["data"]["event_type_uuid"], wider_start, wider_end, timezone)
            
            if wider_slots:
                def matches_pref(iso):
                    hour = int(iso[11:13])
                    if pref == "morning": return 8 <= hour < 12
                    if pref == "afternoon": return 12 <= hour < 17
                    if pref == "evening": return 17 <= hour < 20
                    return True
                picks = [s for s in wider_slots if matches_pref(s)]
                picks = picks[:5] or wider_slots[:5]
                if picks:
                    s["data"]["suggestions"] = picks
                    s["phase"] = "pick"
                    s["data"]["retry_count"] = 0
                    why = explain_slot_reason(pref)
                    pretty = "\n".join([f"- {p}" for p in picks])
                    return f"I didn't find slots in that exact window, but I expanded the search and found these times:\n{pretty}\n{why}\nWhich one works for you?"
            
            # If still no slots even in wider range, change phase to handle alternatives
            s["data"]["retry_count"] = s["data"].get("retry_count", 0) + 1
            s["phase"] = "no_slots"  # Change phase to prevent loop - CRITICAL
            if s["data"]["retry_count"] >= 2:
                # After multiple attempts, suggest specific alternatives
                next_week = (d + timedelta(days=7)).isoformat()
                next_month = (d + timedelta(days=30)).isoformat()
                return (f"I've searched extensively but don't see availability around {date}. "
                       f"Please choose a different date:\n"
                       f"- Try {next_week} (next week)\n"
                       f"- Try {next_month} (next month)\n"
                       f"- Or provide any other date that works for you\n\n"
                       f"You can also change your time preference (morning/afternoon/evening).")
            else:
                # Suggest specific alternative dates
                tomorrow = (d + timedelta(days=1)).isoformat()
                next_week = (d + timedelta(days=7)).isoformat()
                return (f"I don't see availability for {date}. Please choose a different date.\n\n"
                       f"Suggested dates:\n"
                       f"- {tomorrow} (tomorrow)\n"
                       f"- {next_week} (next week)\n"
                       f"- Or provide any other date (e.g., '2025-11-20' or 'next month')\n\n"
                       f"You can also try a different time preference (morning/afternoon/evening).")

        def matches_pref(iso):
            hour = int(iso[11:13])
            if pref == "morning": return 8 <= hour < 12
            if pref == "afternoon": return 12 <= hour < 17
            if pref == "evening": return 17 <= hour < 20
            return True

        picks = [s for s in slots if matches_pref(s)]
        picks = picks[:5] or slots[:5]
        s["data"]["suggestions"] = picks
        s["phase"] = "pick"
        why = explain_slot_reason(pref)
        pretty = "\n".join([f"- {p}" for p in picks])
        return f"I can offer these times:\n{pretty}\n{why}\nWhich one works for you?"

    if s["phase"] == "pick":
        # Check if user wants to change the date instead
        new_date = _parse_date(user_text)
        if new_date:
            # User provided a new date, go back to prefs phase
            s["phase"] = "prefs"
            s["data"]["date"] = new_date
            new_pref = _extract_preference(user_text) or s["data"].get("preference", "afternoon")
            s["data"]["preference"] = new_pref
            # Re-run the slot finding logic
            d = datetime.strptime(new_date, "%Y-%m-%d").date()
            start = (d - timedelta(days=1)).isoformat()
            end = (d + timedelta(days=2)).isoformat()
            slots = await find_slots(s["data"]["event_type_uuid"], start, end, timezone)
            if not slots:
                return ("I don't see availability for that date either. Would you like to try a different date or time preference?")
            def matches_pref(iso):
                hour = int(iso[11:13])
                if new_pref == "morning": return 8 <= hour < 12
                if new_pref == "afternoon": return 12 <= hour < 17
                if new_pref == "evening": return 17 <= hour < 20
                return True
            picks = [s for s in slots if matches_pref(s)]
            picks = picks[:5] or slots[:5]
            s["data"]["suggestions"] = picks
            s["phase"] = "pick"
            why = explain_slot_reason(new_pref)
            pretty = "\n".join([f"- {p}" for p in picks])
            return f"I can offer these times for the new date:\n{pretty}\n{why}\nWhich one works for you?"
        
        # Check if user is selecting from suggestions by number or partial match
        user_lower = user_text.lower().strip()
        if "suggestions" in s["data"]:
            # Try to match user input to one of the suggested times
            for suggestion in s["data"]["suggestions"]:
                # Check if user typed part of the time (e.g., "10:00" or "2025-12-02T10")
                if user_lower in suggestion.lower() or suggestion.lower() in user_lower:
                    chosen = suggestion
                    s["data"]["chosen_start_iso"] = chosen
                    s["phase"] = "confirm"
                    return ("Great! Before I confirm, please share:\n- Full name\n- Phone number\n- Email\n"
                            "You can send as: Name | Phone | Email")
            
            # Check if user selected by number (e.g., "1", "first", "option 1")
            num_match = re.search(r"\d+", user_text)
            if num_match:
                idx = int(num_match.group()) - 1
                if 0 <= idx < len(s["data"]["suggestions"]):
                    chosen = s["data"]["suggestions"][idx]
                    s["data"]["chosen_start_iso"] = chosen
                    s["phase"] = "confirm"
                    return ("Great! Before I confirm, please share:\n- Full name\n- Phone number\n- Email\n"
                            "You can send as: Name | Phone | Email")
        
        # Check for ISO datetime format (full or partial)
        m = re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", user_text)
        if not m:
            # Try to find partial datetime and match to suggestions
            date_match = re.search(r"\d{4}-\d{2}-\d{2}", user_text)
            time_match = re.search(r"\d{2}:\d{2}", user_text)
            if date_match and time_match and "suggestions" in s["data"]:
                partial = f"{date_match.group()}T{time_match.group()}"
                for suggestion in s["data"]["suggestions"]:
                    if partial in suggestion:
                        chosen = suggestion
                        s["data"]["chosen_start_iso"] = chosen
                        s["phase"] = "confirm"
                        return ("Great! Before I confirm, please share:\n- Full name\n- Phone number\n- Email\n"
                                "You can send as: Name | Phone | Email")
            
            # Check if user is asking to see options again or wants different times
            if any(word in user_lower for word in ["show", "options", "times", "slots", "again", "list"]):
                if "suggestions" in s["data"]:
                    pretty = "\n".join([f"{i+1}. {p}" for i, p in enumerate(s["data"]["suggestions"])])
                    return f"Here are the available times again:\n{pretty}\n\nPlease select one by:\n- Typing the number (e.g., '1' or 'first')\n- Or typing the full time (e.g., '2025-12-02T10:00')\n- Or typing part of the time (e.g., '10:00')"
            return ("Please select a time from the options above. You can:\n"
                   "- Type the number (e.g., '1' for the first option)\n"
                   "- Type the full time (e.g., '2025-12-02T10:00')\n"
                   "- Or type part of the time (e.g., '10:00')\n\n"
                   "Or say 'show options' to see the times again.")
        chosen = m.group(0)
        # Ensure chosen time is in the suggestions
        if "suggestions" in s["data"] and chosen not in s["data"]["suggestions"]:
            # Try to find closest match
            for suggestion in s["data"]["suggestions"]:
                if chosen[:16] in suggestion[:16]:  # Match date and hour
                    chosen = suggestion
                    break
        
        s["data"]["chosen_start_iso"] = chosen
        s["phase"] = "confirm"
        return ("Great! Before I confirm, please share:\n- Full name\n- Phone number\n- Email\n"
                "You can send as: Name | Phone | Email")

    if s["phase"] == "confirm":
        # Try to extract name, phone, email from various formats
        parts = [x.strip() for x in re.split(r"[|,\n]", user_text)]
        # Filter out empty parts
        parts = [p for p in parts if p]
        
        if len(parts) >= 3:
            name, phone, email = parts[0], parts[1], parts[2]
        elif len(parts) == 2:
            # Maybe name and email, or name and phone
            if "@" in parts[1]:
                name, email = parts[0], parts[1]
                phone = "N/A"
            else:
                name, phone = parts[0], parts[1]
                email = "N/A"
        elif len(parts) == 1:
            # Try to extract email from the text
            email_match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', user_text)
            phone_match = re.search(r'\b\d{10,}\b|\b\+?\d{1,3}[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b', user_text)
            
            if email_match and phone_match:
                email = email_match.group()
                phone = phone_match.group()
                # Name is everything else
                name = user_text.replace(email, "").replace(phone, "").strip()
                if not name:
                    name = "Guest"
            elif email_match:
                email = email_match.group()
                name = user_text.replace(email, "").strip()
                phone = "N/A"
            else:
                return ("Please provide your details in one of these formats:\n"
                       "- Name | Phone | Email (e.g., 'John Doe | 1234567890 | john@example.com')\n"
                       "- Or just type: Name, Phone, Email separated by commas")
        
        # Validate email format
        if "@" not in email or "." not in email.split("@")[1]:
            return f"Please provide a valid email address. You provided: {email}"
        
        s["data"]["patient"] = {"name": name, "phone": phone, "email": email}
        s["phase"] = "book"
        return (f"Confirming appointment:\n"
               f"- Type: {APPT_MAP[s['data']['appointment_type']]}\n"
               f"- Date & Time: {s['data']['chosen_start_iso']}\n"
               f"- Patient: {name}\n"
               f"- Phone: {phone}\n"
               f"- Email: {email}\n"
               f"- Reason: {s['data']['reason']}\n\n"
               f"Type 'confirm', 'yes', or 'book' to finalize the appointment.\n"
               f"Type 'change' or 'cancel' to start over.")

    if s["phase"] == "book":
        user_lower = user_text.lower().strip()
        if any(word in user_lower for word in ["confirm", "yes", "book", "ok", "proceed", "finalize"]):
            try:
                res = await book(
                    s["data"]["event_type_uuid"],
                    s["data"]["chosen_start_iso"],
                    s["data"]["patient"],
                    s["data"]["reason"],
                    timezone
                )
                s["phase"] = "done"
                code = (res.get("resource", {}).get("name") or
                        res.get("resource", {}).get("uri", "").split("/")[-1] or
                        res.get("booking_id", "CONFIRMED"))
                return (f"✅ All set! Your appointment is confirmed.\n\n"
                       f"Reference: {code}\n"
                       f"Date & Time: {s['data']['chosen_start_iso']}\n"
                       f"Patient: {s['data']['patient']['name']}\n\n"
                       f"Anything else I can help with?")
            except Exception as e:
                s["phase"] = "book"
                return (f"I encountered an error while booking: {str(e)}\n"
                       f"Please try again or contact support. You can also type 'change' to start over.")
        elif any(word in user_lower for word in ["change", "cancel", "no", "back"]):
            s["phase"] = "prefs"
            s["data"].pop("patient", None)
            s["data"].pop("chosen_start_iso", None)
            return "No problem—what date/time would you prefer instead?"
        else:
            return ("Please confirm your appointment by typing:\n"
                   "- 'confirm' or 'yes' to book\n"
                   "- 'change' or 'cancel' to start over")

    return "How can I help you with scheduling today?"
