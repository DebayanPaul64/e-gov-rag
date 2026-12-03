from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse
from core.query_engine import ask_government_assistant_stream
from core.database import SessionLocal, engine, Base
from core.models import User, Conversation, Message
from passlib.context import CryptContext
from typing import Optional, List
import traceback
import json
import asyncio
import os

app = FastAPI(title="e-Gov RAG API")

@app.on_event("startup")
def startup_event():
    print("Server startup complete. Database assumed ready.")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
@app.get("/pdfs/{filename:path}")
@app.head("/pdfs/{filename:path}")
async def serve_pdf(filename: str):
    import urllib.parse
    from fastapi.responses import FileResponse

    # Clean incoming filename
    candidates = [
        os.path.join(DATA_DIR, filename),
        os.path.join(DATA_DIR, urllib.parse.unquote(filename)),
        os.path.join(DATA_DIR, filename.replace(" ", "%20")),
        os.path.join(DATA_DIR, urllib.parse.quote(filename, safe="")),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return FileResponse(c, media_type="application/pdf")
    raise HTTPException(status_code=404, detail="Document not found on server")

class ChatRequest(BaseModel):
    query: str
    user_email: str 
    conversation_id: Optional[int] = None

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


class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str

@app.post("/api/auth/register")
def register_user(request: RegisterRequest):
    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.email == request.email.strip()).first()
        if existing:
            raise HTTPException(status_code=400, detail="Email already registered")
        hashed_pw = pwd_context.hash(request.password)
        new_user = User(
            name=request.name.strip(),
            email=request.email.strip(),
            hashed_password=hashed_pw
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        return {"id": str(new_user.id), "name": new_user.name, "email": new_user.email}
    finally:
        db.close()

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

@app.post("/api/chat")
async def chat_stream_endpoint(request: ChatRequest):
    db = SessionLocal()
    try:
        is_guest = not request.user_email or request.user_email == "guest@yojna.local"
        conv_id = None
        formatted_history = []
        if not is_guest:
            # 1. Authorize User
            user = db.query(User).filter(User.email == request.user_email).first()
            if not user:
                raise HTTPException(status_code=404, detail="User not found in database")

            # 2. Get or Create Conversation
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

            # 3. Fetch past messages BEFORE adding the current message
            past_messages = db.query(Message).filter(
                Message.conversation_id == conversation.id
            ).order_by(Message.id.asc()).all()
        
            # Take the last 6 messages to build conversational history
            formatted_history = [{"role": m.role, "content": m.content} for m in past_messages[-6:]]
            print(f"[*] Memory Check: Found {len(formatted_history)} past messages for Chat ID {conversation.id}")

            # 4. Save Current User Message
            user_message = Message(
                conversation_id=conversation.id,
                role="user",
                content=request.query
            )
            db.add(user_message)
            db.commit()

            # EXTRACT ID HERE: Save the integer ID so the detached ORM object isn't needed during the stream
            conv_id = conversation.id

        # 5. Fetch Stream Generator
        stream_generator, sources = await ask_government_assistant_stream(request.query, formatted_history)
        sources_str = ",".join(sources) if sources else ""
        
        async def event_stream():
            # Use conv_id instead of conversation.id
            meta = {"type": "metadata", "conversation_id": conv_id}
            yield f"data: {json.dumps(meta)}\n\n"
            
            full_response = ""
            try:
                async for chunk in stream_generator:
                    if chunk.text:
                        full_response += chunk.text
                        data = {"type": "content", "text": chunk.text}
                        yield f"data: {json.dumps(data)}\n\n"
            except Exception as e:
                user_friendly_err = "I apologize, but the AI service is currently experiencing exceptionally high demand."
                print(f"⚠️ Streaming error: {e}")
                yield f"data: {json.dumps({'type': 'content', 'text': f' {user_friendly_err}'})}\n\n"
                full_response += f" {user_friendly_err}"
                
            sources_meta = {"type": "sources", "sources": sources}
            yield f"data: {json.dumps(sources_meta)}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            
            # Save assistant message using a fresh session to prevent database locks
            if conv_id is not None:
                save_db = SessionLocal()
                try:
                    assistant_message = Message(
                        conversation_id=conv_id,
                        role="assistant",
                        content=full_response,
                        sources=sources_str
                    )
                    save_db.add(assistant_message)
                    save_db.commit()
                finally:
                    save_db.close()

        return StreamingResponse(event_stream(), media_type="text/event-stream")
    finally:
        db.close()

@app.get("/api/conversations", response_model=List[ConversationItem])
def get_conversations(user_email: str):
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

@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, user_email: str):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == user_email).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
            
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id, 
            Conversation.user_id == user.id
        ).first()
        
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
            
        db.delete(conversation)
        db.commit()
        return {"message": "Conversation deleted successfully"}
    finally:
        db.close()

class RenameConversationRequest(BaseModel):
    title: str
    user_email: str

@app.patch("/api/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, request: RenameConversationRequest):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == request.user_email).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
            
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id, 
            Conversation.user_id == user.id
        ).first()
        
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
            
        conversation.title = request.title.strip()
        db.commit()
        return {"message": "Conversation renamed successfully", "title": conversation.title}
    finally:
        db.close()