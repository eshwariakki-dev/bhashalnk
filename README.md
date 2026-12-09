# BhashaLnk

Real-time Kannada + English speech-to-text web app.
Python (FastAPI) + Gemini Live + SQL database (SQLite locally, PostgreSQL when deployed).

## Run locally
1. `python -m venv venv`
2. Activate: `venv\Scripts\activate` (Windows) or `source venv/bin/activate` (Mac/Linux)
3. `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY` and `GEMINI_MODEL`
5. `uvicorn main:app --reload`
6. Open http://localhost:8000

## How it works
Browser mic -> websocket `/ws` -> Gemini Live -> text streamed back -> saved in the `transcripts` table.
CRUD API: `GET/POST /api/transcripts`, `PUT/DELETE /api/transcripts/{id}` (docs at `/docs`).

## Deploy (Render)
Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
Environment variables: `GEMINI_API_KEY`, `GEMINI_MODEL`, `DATABASE_URL` (PostgreSQL).
