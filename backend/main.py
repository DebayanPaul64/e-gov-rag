import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

# Load environment variables securely
load_dotenv()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load ML models and indexes once at startup
    print("Starting up: Loading ML models and data indexes...")
    from core import query_engine
    app.state.query_engine = query_engine
    print("Models loaded successfully!")
    yield
    print("Shutting down: Cleaning up resources...")

app = FastAPI(title="e-Gov RAG API", lifespan=lifespan)

# Allow Next.js frontend to communicate with this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    query: str
    conversation_id: str | None = None

class ChatResponse(BaseModel):
    answer: str
    sources: list[str] = []

@app.get("/")
async def root():
    return {"status": "Backend is running"}

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    try:
        # Call the Gemini generation function from our core module
        answer = app.state.query_engine.ask_government_assistant(request.query)
        
        return ChatResponse(
            answer=answer,
            sources=[] # We will extract real sources in a future refinement
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))