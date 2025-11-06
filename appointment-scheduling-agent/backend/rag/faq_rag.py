from .vector_store import search_faq

def answer_faq(query: str) -> str:
    hits = search_faq(query, k=3)
    if not hits:
        return "I’m not fully sure. For the most accurate info, please call the clinic."
    bullets = [f"- {h.get('q')}: {h.get('a')}" for h in hits]
    return "Here’s what I found:\n" + "\n".join(bullets)
