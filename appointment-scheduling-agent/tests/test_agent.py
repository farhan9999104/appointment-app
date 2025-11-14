import pytest
import asyncio
from backend.agent.scheduling_agent import agent_turn

@pytest.mark.asyncio
async def test_needs_phase_flow():
    event_types = [{"name":"General Consultation (30m)","uri":"https://api.calendly.com/event_types/ET-123"}]
    r1 = await agent_turn("t1", "I have headaches", "Asia/Kolkata", event_types)
    assert "General Consultation" in r1
