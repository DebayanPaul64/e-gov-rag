import os
import time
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

def call_gemini_with_retry(prompt, max_retries=3):
    """Helper function to call Gemini with exponential backoff for 503s and 429s."""
    base_delay = 2 
    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model='gemini-3.6-flash',
                contents=prompt,
            )
            return response
        except errors.APIError as e:
            if e.code in [503, 429] and attempt < max_retries - 1:
                sleep_time = base_delay * (2 ** attempt)
                print(f"⚠️ Gemini API {e.code} Error. Retrying in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                time.sleep(sleep_time)
            else:
                raise e

def translate_query_to_english(query):
    """Translates user query to English to ensure high-accuracy vector retrieval."""
    prompt = f"Translate the following text to English. If it is already in English, return the exact same text. Return ONLY the English translation, no other words.\n\nText: {query}"
    try:
        response = call_gemini_with_retry(prompt, max_retries=3)
        return response.text.strip()
    except Exception as e:
        print(f"Translation failed: {e}")
        return query

def retrieve_context(query, top_k=4):
    """Retrieves relevant chunks using PostgreSQL vector similarity search."""
    query_embedding = embedding_model.encode([query])[0].tolist()
    
    db = SessionLocal()
    try:
        results = db.query(DocumentChunk).order_by(
            DocumentChunk.embedding.cosine_distance(query_embedding)
        ).limit(top_k).all()
        
        context_pieces = []
        sources = []
        for res in results:
            piece = f"[Source: {res.source}, Page: {res.page}]\n{res.text}"
            context_pieces.append(piece)
            sources.append(f"{res.source} (Page {res.page})")
            
        return "\n\n".join(context_pieces), list(set(sources))
    finally:
        db.close()

def ask_government_assistant_stream(query):
    """Generates a streaming answer using Gemini with resilient backoff retry handling."""
    english_query = translate_query_to_english(query)
    context_text, sources = retrieve_context(english_query, top_k=4)
    
    prompt = f"""
    You are an official e-Gov AI Assistant. Answer the user's query using ONLY the provided context.
    If the answer is not in the context, say "I cannot find the answer in the official documents."
    
    MULTILINGUAL INSTRUCTION: Detect the language of the user's ORIGINAL query. You MUST generate your final response entirely in the exact same language as the user's original query (e.g., if the query is in Hindi, respond in Hindi; if in Bengali, respond in Bengali). Translate the provided English context accurately into the user's language.
    
    CRITICAL INSTRUCTION: You MUST cite the specific source file and page number inline for every piece of information you provide, utilizing the metadata tags provided in the context (e.g., "According to scheme_document.pdf (Page 2)...").
    
    Context:
    {context_text}
    
    Original Query: {query}
    """
    
    def resilient_stream_generator(max_retries=4):
        base_delay = 2
        for attempt in range(max_retries):
            try:
                stream = client.models.generate_content_stream(
                    model='gemini-3.6-flash',
                    contents=prompt,
                )
                first_chunk_yielded = False
                for chunk in stream:
                    first_chunk_yielded = True
                    yield chunk
                return
            except errors.APIError as e:
                # Retry silently if 503 or 429 occurs before any content was sent
                if e.code in [503, 429] and not first_chunk_yielded and attempt < max_retries - 1:
                    sleep_time = base_delay * (2 ** attempt)
                    print(f"⚠️ Gemini Streaming {e.code} Error. Retrying connection in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                    time.sleep(sleep_time)
                else:
                    raise e
            except Exception as e:
                raise e

    return resilient_stream_generator(), sources