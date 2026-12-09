"""BhashaLnk - real-time Kannada + English speech to text.
Browser mic -> this server (websocket) -> Gemini -> text back to browser -> saved in SQL.
"""
import io
import os
import wave
from array import array
from datetime import datetime

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, Integer, Text, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()

# ---------- Database (SQLAlchemy: SQLite locally, PostgreSQL when deployed) ----------
db_url = os.getenv("DATABASE_URL", "sqlite:///boli.db").replace("postgres://", "postgresql://")
engine = create_engine(db_url)
Session = sessionmaker(bind=engine)
Base = declarative_base()


class Transcript(Base):
    __tablename__ = "transcripts"
    id = Column(Integer, primary_key=True)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {"id": self.id, "text": self.text, "created_at": self.created_at.isoformat() + "Z"}


Base.metadata.create_all(engine)

# ---------- App ----------
app = FastAPI()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
MODEL = os.getenv("TRANSCRIBE_MODEL", "gemini-2.5-flash")


class TranscriptIn(BaseModel):
    text: str


# ---------- CRUD ----------
@app.get("/api/transcripts")
def list_transcripts():
    with Session() as db:
        rows = db.query(Transcript).order_by(Transcript.id.desc()).all()
        return [r.to_dict() for r in rows]


@app.post("/api/transcripts")
def create_transcript(body: TranscriptIn):
    with Session() as db:
        row = Transcript(text=body.text)
        db.add(row)
        db.commit()
        return row.to_dict()


@app.put("/api/transcripts/{item_id}")
def update_transcript(item_id: int, body: TranscriptIn):
    with Session() as db:
        row = db.get(Transcript, item_id)
        if not row:
            raise HTTPException(404, "Not found")
        row.text = body.text
        db.commit()
        return row.to_dict()


@app.delete("/api/transcripts/{item_id}")
def delete_transcript(item_id: int):
    with Session() as db:
        row = db.get(Transcript, item_id)
        if not row:
            raise HTTPException(404, "Not found")
        db.delete(row)
        db.commit()
        return {"deleted": item_id}


# ---------- Real-time transcription ----------
# Audio arrives in small pieces. Every ~4 seconds we send the piece to Gemini with a clear
# instruction: "Kannada + English only". This stops it from guessing Hindi/Telugu.
SPEECH_LEVEL = 400            # louder than this = someone is talking (raise it if noise gets picked up)
PAUSE_CHUNKS = 3              # about 0.8 seconds of quiet ends a phrase
MAX_SEGMENT = 16000 * 2 * 12  # never hold more than 12 seconds in one go


def loudness(pcm_bytes):
    """How loud is this piece of audio? (0 = silence)"""
    samples = array("h", pcm_bytes)
    return (sum(x * x for x in samples) / max(len(samples), 1)) ** 0.5

PROMPT = (
    "Transcribe this audio exactly as spoken. The speaker mixes Kannada and English. "
    "Write Kannada words in Kannada script (ಕನ್ನಡ) and English words in English letters. "
    "Never use Hindi, Telugu or any other script. Do not add any word that was not spoken. "
    "Output only the transcript. If there is only silence or noise, output nothing."
)


def to_wav(pcm_bytes):
    """Wrap raw microphone audio in a WAV header so Gemini can read it."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(pcm_bytes)
    return buffer.getvalue()


async def transcribe(pcm_bytes):
    audio = types.Part.from_bytes(data=to_wav(pcm_bytes), mime_type="audio/wav")
    reply = await client.aio.models.generate_content(model=MODEL, contents=[PROMPT, audio])
    return (reply.text or "").strip()


@app.websocket("/ws")
async def live_transcribe(ws: WebSocket):
    await ws.accept()
    pieces = []        # all the text we got
    segment = b""      # the phrase being spoken right now
    before = b""       # the quiet piece just before speech starts (so first word is not cut)
    talking = False    # has the person started speaking?
    quiet = 0          # how many quiet pieces in a row

    async def process(audio_bytes):
        text = await transcribe(audio_bytes)
        if text:
            pieces.append(text)
            await ws.send_json({"text": text + " "})

    try:
        while True:
            msg = await ws.receive()
            if msg.get("bytes"):
                data = msg["bytes"]
                if loudness(data) > SPEECH_LEVEL:
                    segment = segment + data if talking else before + data
                    talking, quiet = True, 0
                elif talking:
                    segment += data
                    quiet += 1
                else:
                    before = data
                # A pause means the phrase is finished: send it
                if talking and (quiet >= PAUSE_CHUNKS or len(segment) >= MAX_SEGMENT):
                    await process(segment)
                    segment, talking, quiet = b"", False, 0
            elif msg.get("text") == "stop" or msg["type"] == "websocket.disconnect":
                break
        if talking and len(segment) > 16000:  # last phrase, if you stopped mid-sentence
            await process(segment)
    except Exception as error:
        try:
            await ws.send_json({"error": str(error)})
        except Exception:
            pass

    # Save whatever we heard
    full_text = " ".join(pieces).strip()
    if full_text:
        with Session() as db:
            row = Transcript(text=full_text)
            db.add(row)
            db.commit()
            try:
                await ws.send_json({"saved": row.id})
            except Exception:
                pass


@app.get("/")
def home():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")
