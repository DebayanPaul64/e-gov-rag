from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from core.query_engine import ask_government_assistant
from core.database import SessionLocal, engine, Base
from core.models import User, Conversation, Message
from passlib.context import CryptContext
from typing import Optional, List
import traceback
import os

app = FastAPI(title="e-Gov RAG API")

# Automatically create tables on startup if they don't exist
@app.on_event("startup")
def startup_event():
    Base.metadata.create_all(bind=engine)
    print("Database tables verified/created successfully.")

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
    user_email: str 
    conversation_id: Optional[int] = None

class ChatResponse(BaseModel):
    answer: str
    sources: list[str]
    conversation_id: int

class LoginRequest(BaseModel):
    email: str
    password: str

class ConversationItem(BaseModel):
    id: int
    title: str

class MessageItem(BaseModel):
    role: str
    content: str
    sources: Optional[str] = None

# --- Endpoints ---
@app.post("/api/auth/verify")
def verify_user(request: LoginRequest):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == request.email).first()
        if not user or not pwd_context.verify(request.password, user.hashed_password):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        return {"id": str(user.id), "name": user.name, "email": user.email}
    finally:
        db.close()

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == request.user_email).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found in database")

        if request.conversation_id:
            conversation = db.query(Conversation).filter(
                Conversation.id == request.conversation_id,
                Conversation.user_id == user.id
            ).first()
            if not conversation:
                raise HTTPException(status_code=404, detail="Conversation not found")
        else:
            new_title = request.query[:40] + "..." if len(request.query) > 40 else request.query
            conversation = Conversation(user_id=user.id, title=new_title)
            db.add(conversation)
            db.commit()
            db.refresh(conversation)

        user_message = Message(
            conversation_id=conversation.id,
            role="user",
            content=request.query
        )
        db.add(user_message)
        db.commit()

        answer, sources = ask_government_assistant(request.query)

        assistant_message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=answer,
            sources=",".join(sources) if sources else ""
        )
        db.add(assistant_message)
        db.commit()

        return ChatResponse(
            answer=answer, 
            sources=sources, 
            conversation_id=conversation.id
        )
    except Exception as e:
        print("\n=== BACKEND ERROR TRACEBACK ===")
        traceback.print_exc()
        print("===============================\n")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()

@app.get("/api/conversations", response_model=List[ConversationItem])
def get_conversations(user_email: str):
    """Fetch all conversations for a specific user."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == user_email).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        conversations = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.created_at.desc()).all()
        return [{"id": c.id, "title": c.title} for c in conversations]
    finally:
        db.close()

@app.get("/api/conversations/{conversation_id}/messages", response_model=List[MessageItem])
def get_conversation_messages(conversation_id: int, user_email: str):
    """Fetch all messages for a specific conversation thread."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == user_email).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
            
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.user_id == user.id).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
            
        messages = db.query(Message).filter(Message.conversation_id == conversation_id).order_by(Message.created_at.asc()).all()
        return [{"role": m.role, "content": m.content, "sources": m.sources} for m in messages]
    finally:
        db.close()