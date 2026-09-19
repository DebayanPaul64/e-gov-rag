import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Phase 2 TODO: Load paraphrase-multilingual-MiniLM-L12-v2, BM25, and Vector DB
    # Phase 2 TODO: Initialize Google Gemini API Client
    print("Starting up: Ready to load ML models...")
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
    # Phase 2 TODO: Call query_engine.py logic here
    return ChatResponse(
        answer=f"Received: {request.query}. RAG integration pending.",
        sources=[]
    )