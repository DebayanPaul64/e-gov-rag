from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from core.query_engine import ask_government_assistant
from core.database import SessionLocal
from core.models import User
from passlib.context import CryptContext
import traceback
import os

app = FastAPI(title="e-Gov RAG API")

# Configure password hashing verifier
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Configure CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount the data directory for PDF viewing
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
app.mount("/pdfs", StaticFiles(directory=DATA_DIR), name="pdfs")

# --- Schemas ---
class ChatRequest(BaseModel):
    query: str

class ChatResponse(BaseModel):
    answer: str
    sources: list[str]

class LoginRequest(BaseModel):
    email: str
    password: str

# --- Endpoints ---
@app.post("/api/auth/verify")
def verify_user(request: LoginRequest):
    """Verifies user credentials against the PostgreSQL database."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == request.email).first()
        if not user:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        
        # Verify the hashed password
        if not pwd_context.verify(request.password, user.hashed_password):
            raise HTTPException(status_code=401, detail="Invalid credentials")
            
        # Return safe user data (never return the password hash)
        return {"id": str(user.id), "name": user.name, "email": user.email}
    finally:
        db.close()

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