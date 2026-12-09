
"""BhashaLnk - real-time Kannada + English speech to text.
Browser mic -> server (websocket) -> Gemini -> text -> SQL.
"""

import io
import os
import wave
import logging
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

logger = logging.getLogger(__name__)

# ---------- Database ----------
db_url = os.getenv(
    "DATABASE_URL", "sqlite:///boli.db"
).replace("postgres://", "postgresql://")

engine = create_engine(db_url)
Session = sessionmaker(bind=engine)
Base = declarative_base()


class Transcript(Base):
    __tablename__ = "transcripts"

    id = Column(Integer, primary_key=True)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "text": self.text,
            "created_at": self.created_at.isoformat() + "Z",
        }


Base.metadata.create_all(engine)

# ---------- App ----------
app = FastAPI()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

MODEL = os.getenv(
    "TRANSCRIBE_MODEL", "gemini-2.5-flash"
)


class TranscriptIn(BaseModel):
    text: str


def validate_transcript(text):
    text = text.strip()

    if not text:
        raise HTTPException(
            status_code=400,
            detail="Transcript cannot be empty."
        )

    return text


# ---------- CRUD ----------
@app.get("/api/transcripts")
def list_transcripts():
    with Session() as db:
        rows = (
            db.query(Transcript)
            .order_by(Transcript.id.desc())
            .all()
        )

        return [r.to_dict() for r in rows]


@app.post("/api/transcripts")
def create_transcript(body: TranscriptIn):
    text = validate_transcript(body.text)

    with Session() as db:
        row = Transcript(text=text)

        db.add(row)
        db.commit()

        return row.to_dict()


@app.put("/api/transcripts/{item_id}")
def update_transcript(item_id: int, body: TranscriptIn):
    with Session() as db:
        row = db.get(Transcript, item_id)

        if not row:
            raise HTTPException(404, "Not found")

        row.text = validate_transcript(body.text)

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
SPEECH_LEVEL = 400
PAUSE_CHUNKS = 3
MAX_SEGMENT = 16000 * 2 * 12


def loudness(pcm_bytes):
    """Calculate the loudness of microphone audio."""

    if not pcm_bytes or len(pcm_bytes) % 2 != 0:
        return 0

    samples = array("h", pcm_bytes)

    return (
        sum(x * x for x in samples)
        / max(len(samples), 1)
    ) ** 0.5


PROMPT = (
    "Transcribe this audio exactly as spoken. "
    "The speaker mixes Kannada and English. "
    "Write Kannada words in Kannada script (ಕನ್ನಡ) "
    "and English words in English letters. "
    "Never use Hindi, Telugu or any other script. "
    "Do not add any word that was not spoken. "
    "Output only the transcript. "
    "If there is only silence or noise, output nothing."
)


def to_wav(pcm_bytes):
    """Convert raw microphone audio into WAV format."""

    buffer = io.BytesIO()

    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(pcm_bytes)

    return buffer.getvalue()


async def transcribe(pcm_bytes):
    if not pcm_bytes:
        return ""

    audio = types.Part.from_bytes(
        data=to_wav(pcm_bytes),
        mime_type="audio/wav"
    )

    reply = await client.aio.models.generate_content(
        model=MODEL,
        contents=[PROMPT, audio]
    )

    return (reply.text or "").strip()


@app.websocket("/ws")
async def live_transcribe(ws: WebSocket):
    await ws.accept()

    pieces = []
    segment = b""
    before = b""
    talking = False
    quiet = 0
    disconnected = False

    async def process(audio_bytes, send_result=True):
        try:
            text = await transcribe(audio_bytes)

            if text:
                pieces.append(text)

                if send_result:
                    await ws.send_json({
                        "text": text + " "
                    })

        except Exception:
            logger.exception("Transcription failed")

            if send_result:
                try:
                    await ws.send_json({
                        "error": (
                            "Unable to transcribe audio. "
                            "Please try again."
                        )
                    })
                except Exception:
                    pass

    try:
        while True:
            msg = await ws.receive()

            if msg["type"] == "websocket.disconnect":
                disconnected = True
                break

            if msg.get("text") == "stop":
                break

            if msg.get("bytes"):
                data = msg["bytes"]

                # Ignore malformed PCM audio chunks.
                if len(data) % 2 != 0:
                    continue

                if loudness(data) > SPEECH_LEVEL:
                    segment = (
                        segment + data
                        if talking
                        else before + data
                    )

                    talking = True
                    quiet = 0

                elif talking:
                    segment += data
                    quiet += 1

                else:
                    before = data

                if talking and (
                    quiet >= PAUSE_CHUNKS
                    or len(segment) >= MAX_SEGMENT
                ):
                    await process(segment)

                    segment = b""
                    before = b""
                    talking = False
                    quiet = 0

        # Process remaining speech when recording stops.
        if talking and segment:
            await process(
                segment,
                send_result=not disconnected
            )

    except Exception:
        logger.exception("WebSocket processing failed")

        try:
            await ws.send_json({
                "error": "Recording interrupted. Please try again."
            })
        except Exception:
            pass

    # Save successfully transcribed speech.
    full_text = " ".join(pieces).strip()

    if full_text:
        try:
            with Session() as db:
                row = Transcript(text=full_text)

                db.add(row)
                db.commit()

                saved_id = row.id

            if not disconnected:
                await ws.send_json({"saved": saved_id})

        except Exception:
            logger.exception("Transcript saving failed")

            if not disconnected:
                try:
                    await ws.send_json({
                        "error": "Unable to save the transcript."
                    })
                except Exception:
                    pass


@app.get("/")
def home():
    return FileResponse("static/index.html")


app.mount(
    "/static",
    StaticFiles(directory="static"),
    name="static"
)
