# Medical Appointment Scheduling Agent

An AI-powered appointment scheduling system with a React frontend and FastAPI backend, integrated with Calendly for appointment management.

## Features

- 🤖 AI-powered chat interface for booking appointments
- 📅 Automatic availability checking
- 🔍 RAG (Retrieval-Augmented Generation) for FAQ answering
- 📱 Modern, responsive UI
- 🔄 Real-time slot availability
- ✅ Natural language date parsing (ASAP, tomorrow, next week, etc.)

## Tech Stack

### Backend
- FastAPI - Web framework
- OpenAI - LLM integration
- ChromaDB - Vector database for RAG
- Calendly API - Appointment management
- Python 3.8+

### Frontend
- React 18
- Vite - Build tool
- Modern CSS with gradients

## Setup

### Prerequisites
- Python 3.8 or higher
- Node.js 16+ and npm
- Calendly account with API access
- OpenAI API key

### Backend Setup

1. Navigate to the project directory:
```bash
cd appointment-scheduling-agent
```

2. Create a virtual environment:
```bash
python -m venv venv
```

3. Activate the virtual environment:
```bash
# Windows
venv\Scripts\activate

# Linux/Mac
source venv/bin/activate
```

4. Install dependencies:
```bash
pip install -r requirements.txt
```

5. Create a `.env` file in the project root:
```env
OPENAI_API_KEY=your_openai_api_key_here
CALENDLY_API_KEY=your_calendly_api_key_here
CALENDLY_USER_URL=your_calendly_user_url_here
TIMEZONE=Asia/Kolkata
CALENDLY_MOCK=false
```

6. Run the backend:
```bash
python -m backend.main
```

The backend will run on `http://localhost:8000`

### Frontend Setup

1. Navigate to the frontend directory:
```bash
cd frontend
```

2. Install dependencies:
```bash
npm install
```

3. Run the development server:
```bash
npm run dev
```

The frontend will run on `http://localhost:5173`

## Usage

1. Start both backend and frontend servers
2. Open `http://localhost:5173` in your browser
3. Chat with the AI assistant to book appointments
4. The system will:
   - Check availability automatically
   - Show available dates
   - Help you select a time slot
   - Complete the booking process

## API Documentation

Once the backend is running, visit `http://localhost:8000/docs` for interactive API documentation.

## Project Structure

```
appointment-scheduling-agent/
├── backend/
│   ├── agent/          # AI agent logic
│   ├── api/            # API routes
│   ├── models/         # Data models
│   ├── rag/            # RAG components
│   ├── tools/          # Agent tools
│   └── main.py         # FastAPI app
├── frontend/
│   ├── src/
│   │   ├── App.jsx     # Main component
│   │   └── components/ # React components
│   └── vite.config.js  # Vite config
├── data/               # Data files
└── requirements.txt    # Python dependencies
```

## License

MIT
