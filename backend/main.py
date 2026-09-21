from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from core.query_engine import ask_government_assistant
import traceback
import os

app = FastAPI(title="e-Gov RAG API")

# Configure CORSMiddleware to allow requests from the frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount the data directory so the frontend can access the PDFs directly
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
app.mount("/pdfs", StaticFiles(directory=DATA_DIR), name="pdfs")

class ChatRequest(BaseModel):
    query: str

class ChatResponse(BaseModel):
    answer: str
    sources: list[str]

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    try:
        answer, sources = ask_government_assistant(request.query)
        return ChatResponse(answer=answer, sources=sources)
    except Exception as e:
        print("\n=== BACKEND ERROR TRACEBACK ===")
        traceback.print_exc()
        print("===============================\n")
        raise HTTPException(status_code=500, detail=str(e))