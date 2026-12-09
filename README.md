# 🎙️ BhashaLnk

**Speak in Kannada, English, or both. Watch every word appear in real time.**

BhashaLnk is a speech-to-text web app built for mixed-language speech. It transcribes Kannada + English as you talk, colour-codes each word by language, and saves every transcript in a SQL database with a full history dashboard.

🔗 **Live demo:** [https://bhashalnk.onrender.com](https://bhashalnk.onrender.com)

![BhashaLnk screenshot](screenshot.png)

---

## ✨ Features

- 🗣️ Real-time transcription of Kannada, English, or both in one sentence
- 🎨 Colour-coded word tiles: **Kannada = yellow**, **English = cyan**
- 📊 Live voice bars that move with your voice
- 💾 Every transcript saved in a SQL database
- 📝 History dashboard with **add, edit and delete** (full CRUD)

## 🛠️ Tech Stack

| Layer          | Technology                                         |
| -------------- | -------------------------------------------------- |
| Backend        | Python, FastAPI, WebSockets                        |
| Speech to text | Google Gemini API                                  |
| Database       | SQLAlchemy, SQLite (local) / PostgreSQL (deployed) |
| Frontend       | HTML, CSS, JavaScript                              |
| Hosting        | Render                                             |

## ⚙️ How It Works

```
Mic → WebSocket → FastAPI → Gemini → text back to browser → saved in database
```

- Audio is cut at natural pauses, so words are never split in half.
- Silence is ignored, so no made-up words appear.
- Each phrase is sent to Gemini with a Kannada + English instruction.

**Design decision:** Gemini Live often guessed Hindi or Telugu for Kannada speech. Sending pause-separated phrases with an explicit language instruction gave accurate results, at the cost of a short delay after each phrase.

## 🚀 Run Locally

```bash
python -m venv venv
venv\Scripts\activate          # Mac/Linux: source venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and add your free key from [Google AI Studio](https://aistudio.google.com/apikey):

```
GEMINI_API_KEY=your-key
TRANSCRIBE_MODEL=gemini-3.5-flash-lite
```

Start the app and open **http://localhost:8000**:

```bash
uvicorn main:app --reload
```

## 🔌 API

| Method    | Endpoint                | Purpose                    |
| --------- | ----------------------- | -------------------------- |
| GET       | `/api/transcripts`      | List transcripts           |
| POST      | `/api/transcripts`      | Add a transcript           |
| PUT       | `/api/transcripts/{id}` | Edit a transcript          |
| DELETE    | `/api/transcripts/{id}` | Delete a transcript        |
| WebSocket | `/ws`                   | Stream audio, receive text |

Interactive docs are available at `/docs`.

## ☁️ Deployment

Hosted on Render with a PostgreSQL database.
Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
Environment variables: `GEMINI_API_KEY`, `TRANSCRIBE_MODEL`, `DATABASE_URL`
