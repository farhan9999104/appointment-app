import os
from functools import lru_cache
from openai import OpenAI
from dotenv import load_dotenv
from pathlib import Path

# Load .env before initializing client - try multiple locations
env_paths = []
file_path = Path(__file__).resolve()

# Try appointment-scheduling-agent/.env (2 levels up from backend/rag/)
if len(list(file_path.parents)) > 2:
    env_paths.append(file_path.parents[2] / ".env")

# Try parent/appointment-scheduling-agent/.env (3 levels up, then into subdirectory)
if len(list(file_path.parents)) > 3:
    env_paths.append(file_path.parents[3] / "appointment-scheduling-agent" / ".env")

# Try current directory
env_paths.append(Path(".env"))

for env_path in env_paths:
    if env_path.exists():
        load_dotenv(env_path, override=True)
        break
else:
    # Fallback: try loading from current directory
    load_dotenv(override=True)

MODEL = os.getenv("LLM_EMBED_MODEL", "text-embedding-3-small")

@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not found in environment. Please set it in your .env.")
    return OpenAI(api_key=api_key)

def embed_texts(texts):
    client = get_openai_client()
    resp = client.embeddings.create(model=MODEL, input=texts)
    return [d.embedding for d in resp.data]
