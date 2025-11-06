 # backend/main.py

from pathlib import Path
from dotenv import load_dotenv
import os
from fastapi import FastAPI

# ✅ Load .env file from the project root (one folder above /backend)
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

# Import the rest of your project modules
from .api.chat import router as chat_router
from .rag.vector_store import load_faq


def create_app():
    app = FastAPI(title="Medical Appointment Scheduling Agent")

    # Try loading FAQ vectors once
    try:
        load_faq()
    except Exception as e:
        # Avoid non-ASCII characters to prevent UnicodeEncodeError on some Windows consoles
        print("FAQ load warning:", e)

    # Add chat API routes
    app.include_router(chat_router, prefix="/api")

    return app


# Initialize the app
app = create_app()


# Run the FastAPI app when this file is executed
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
