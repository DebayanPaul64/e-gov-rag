import os
from sentence_transformers import SentenceTransformer
from google import genai
from google.genai import errors
from dotenv import load_dotenv
from core.database import SessionLocal
from core.models import DocumentChunk

# Load environment variables securely from the .env file
load_dotenv()

# Initialize the Gemini Client
client = genai.Client()

print("Loading Embedding Model...")
embedding_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")

def retrieve_context(query, top_k=3):
    """Retrieves relevant chunks using PostgreSQL vector similarity search."""
    # Convert query into a 384-dimensional vector
    query_embedding = embedding_model.encode([query])[0].tolist()
    
    db = SessionLocal()
    try:
        # Perform vector similarity search using pgvector's cosine_distance
        results = db.query(DocumentChunk).order_by(
            DocumentChunk.embedding.cosine_distance(query_embedding)
        ).limit(top_k).all()
        
        context_pieces = []
        sources = []
        for res in results:
            # Inject metadata directly into the text block so the LLM can read it
            piece = f"[Source: {res.source}, Page: {res.page}]\n{res.text}"
            context_pieces.append(piece)
            sources.append(f"{res.source} (Page {res.page})")
            
        return "\n\n".join(context_pieces), list(set(sources))
    finally:
        db.close()

def ask_government_assistant(query):
    """Generates an answer using Gemini, feeding it context from PostgreSQL."""
    context_text, sources = retrieve_context(query)
    
    print(f"\n--- RETRIEVED CONTEXT FROM POSTGRESQL ---\n{context_text}\n-----------------------------------------\n")
    
    prompt = f"""
    You are an official e-Gov AI Assistant. Answer the user's query using ONLY the provided context.
    If the answer is not in the context, say "I cannot find the answer in the official documents."
    
    CRITICAL INSTRUCTION: You MUST cite the specific source file and page number inline for every piece of information you provide, utilizing the metadata tags provided in the context (e.g., "According to scheme_document.pdf (Page 2)...").
    
    Context:
    {context_text}
    
    Query: {query}
    """
    
    try:
        response = client.models.generate_content(
            model='gemini-3.6-flash',
            contents=prompt,
        )
        return response.text, sources
    except errors.APIError as e:
        # Catch 503 overloads and other API errors gracefully
        return f"I apologize, but the AI model is currently experiencing high demand. Please try again in a few moments. (Google API Error: {e.code})", []
    except Exception as e:
        return f"An unexpected error occurred while contacting the AI: {str(e)}", []