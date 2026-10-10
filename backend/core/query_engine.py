import os
import asyncio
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

print("Loading Embedding Model (Strict Offline Mode)...")
# FIX: Hardcode the library to strictly read from your local cache, bypassing any network checks.
embedding_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2", local_files_only=True)

async def call_gemini_with_retry(prompt, max_retries=3):
    """Helper function to call Gemini asynchronously with exponential backoff."""
    base_delay = 2 
    for attempt in range(max_retries):
        try:
            response = await client.aio.models.generate_content(
                model='gemini-3.8-flash',
                contents=prompt,
            )
            return response
        except errors.APIError as e:
            if e.code in [503, 429] and attempt < max_retries - 1:
                sleep_time = base_delay * (2 ** attempt)
                print(f"⚠️ Gemini API {e.code} Error. Retrying in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                await asyncio.sleep(sleep_time)
            else:
                raise e

async def translate_query_to_english(query):
    """Translates user query to English asynchronously."""
    prompt = f"Translate the following text to English. If it is already in English, return the exact same text. Return ONLY the English translation, no other words.\n\nText: {query}"
    try:
        response = await call_gemini_with_retry(prompt, max_retries=3)
        return response.text.strip()
    except Exception as e:
        print(f"Translation failed: {e}")
        return query

def _sync_retrieve_context(query, top_k):
    """Synchronous database retrieval to be safely offloaded to a background thread."""
    query_embedding = embedding_model.encode([query])[0].tolist()
    
    db = SessionLocal()
    try:
        results = db.query(DocumentChunk).order_by(
            DocumentChunk.embedding.cosine_distance(query_embedding)
        ).limit(top_k).all()
        
        context_pieces = []
        sources = []
        for res in results:
            piece = f"\n{res.text}"
            context_pieces.append(piece)
            sources.append(f"{res.source} (Page {res.page})")
            
        return "\n\n".join(context_pieces), list(set(sources))
    finally:
        db.close()

async def retrieve_context(query, top_k=4):
    """Retrieves relevant chunks via a background thread to keep the event loop free."""
    return await asyncio.to_thread(_sync_retrieve_context, query, top_k)

async def ask_government_assistant_stream(query):
    """Generates a streaming answer using Gemini fully asynchronously."""
    english_query = await translate_query_to_english(query)
    context_text, sources = await retrieve_context(english_query, top_k=4)
    
    prompt = f"""
    You are an official e-Gov AI Assistant. Answer the user's query using ONLY the provided context.
    If the answer is not in the context, say "I cannot find the answer in the official documents."
    
    MULTILINGUAL INSTRUCTION: Detect the language of the user's ORIGINAL query. You MUST generate your final response entirely in the exact same language as the user's original query (e.g., if the query is in Hindi, respond in Hindi; if in Bengali, respond in Bengali). Translate the provided English context accurately into the user's language.
    
    CRITICAL INSTRUCTION FOR CITATIONS: 
    You MUST cite your sources inline for every claim. 
    Format your citations EXACTLY as clean, standard Markdown links. 
    - The link text should be the document name and page.
    - The link URL should be the document name appended with #page=NUMBER.
    
    Correct Example: 
    "The funding pattern is 100% [dp-eng-23-24.pdf (Page 229)](dp-eng-23-24.pdf#page=229)."
    
    Incorrect Examples (DO NOT DO THIS):
    "[[dp-eng-23-24.pdf (Page 229)](...)]" (Do not use double brackets)
    "[dp-eng-23-24.pdf (Page 229)](...)]" (Do not leave trailing brackets)
    
    Context:
    {context_text}
    
    Original Query: {query}
    """
    
    async def resilient_stream_generator(max_retries=4):
        base_delay = 2
        for attempt in range(max_retries):
            try:
                stream = await client.aio.models.generate_content_stream(
                    model='gemini-3.8-flash',
                    contents=prompt,
                )
                first_chunk_yielded = False
                async for chunk in stream:
                    first_chunk_yielded = True
                    yield chunk
                return
            except errors.APIError as e:
                if e.code in [503, 429] and not first_chunk_yielded and attempt < max_retries - 1:
                    sleep_time = base_delay * (2 ** attempt)
                    print(f"⚠️ Gemini Streaming {e.code} Error. Retrying connection in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                    await asyncio.sleep(sleep_time)
                else:
                    raise e
            except Exception as e:
                raise e
    
    return resilient_stream_generator(), sources