import os
import asyncio
import urllib.parse
from sentence_transformers import SentenceTransformer
from google import genai
from google.genai import errors
from dotenv import load_dotenv
from core.database import SessionLocal
from core.models import DocumentChunk
from langdetect import detect, DetectorFactory

# Enforce deterministic language detection results
DetectorFactory.seed = 0

# Load environment variables securely from the .env file
load_dotenv()

# Initialize the Gemini Client
client = genai.Client()

print("Loading Embedding Model (Strict Offline Mode)...")
embedding_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2", local_files_only=True)

# Language code mapping for explicit LLM instructions
LANGUAGE_NAMES = {
    'en': 'English',
    'hi': 'Hindi',
    'bn': 'Bengali',
    'te': 'Telugu',
    'mr': 'Marathi',
    'ta': 'Tamil',
    'ur': 'Urdu',
    'gu': 'Gujarati',
    'kn': 'Kannada',
    'ml': 'Malayalam',
    'pa': 'Punjabi',
    'or': 'Odia',
    'as': 'Assamese',
    'es': 'Spanish',
}

def detect_language_name(text):
    """Detects the ISO language code and converts it to a human-readable language name."""
    try:
        lang_code = detect(text)
        return LANGUAGE_NAMES.get(lang_code, 'English')
    except Exception:
        return 'English'

async def translate_query_to_english(query, detected_lang_name):
    """Translates user query to English only if necessary."""
    if detected_lang_name == 'English':
        return query
        
    prompt = f"Translate the following text to English. Return ONLY the English translation, no other words.\n\nText: {query}"
    try:
        response = await client.aio.models.generate_content(
            model='gemini-3.5-flash-lite',
            contents=prompt,
        )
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
            safe_source = urllib.parse.quote(res.source)
            piece = f"--- DOCUMENT: {res.source} (Page {res.page}) | URL: {safe_source}#page={res.page} ---\n{res.text}\n"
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
    detected_lang_name = detect_language_name(query)
    english_query = await translate_query_to_english(query, detected_lang_name)
    context_text, sources = await retrieve_context(english_query, top_k=4)
    
    prompt = f"""
    You are an official e-Gov AI Assistant (YojnaAI). Answer the user's query using ONLY the provided context.
    If the answer is not in the context, say "I cannot find the answer in the official documents."
    
    CRITICAL LANGUAGE INSTRUCTION:
    You MUST write your entire response strictly in {detected_lang_name}. Do NOT use any other language (such as Spanish or French). Translate the provided English context accurately into {detected_lang_name}.
    
    CRITICAL INSTRUCTION FOR CITATIONS: 
    You MUST cite your sources inline for every claim. 
    Format your citations EXACTLY as clean, standard Markdown links using the provided DOCUMENT and URL metadata in the context.
    - The link text should be the DOCUMENT name and page.
    - The link URL should be the exact URL provided in the context header for that chunk.
    
    Correct Example: 
    "The funding pattern is 100% [dp-eng-23-24.pdf (Page 229)](dp-eng-23-24.pdf#page=229)."
    
    Context:
    {context_text}
    
    Original Query ({detected_lang_name}): {query}
    """
    
    async def resilient_stream_generator(max_retries=2):
        base_delay = 1
        for attempt in range(max_retries):
            try:
                stream = await client.aio.models.generate_content_stream(
                    #IMPORTANT: DO NOT SWITCH TO gemini-3.5-flash OR gemini-3.8-flash

                    # - gemini-3.8-flash — Too Slow: The model took approximately 4 minutes on average to generate a response, which is unacceptable for our product.

                    # - gemini-3.5-flash — Failed to Respond: The model consistently returned a 503 UNAVAILABLE error. This indicates a service availability issue that prevented requests from being processed successfully.

                    # We are currently using gemini-3.5-flash-lite because it delivers excellent response speed, taking approximately 1 second per response in our tests.

                    # IMPORTANT: Continue using gemini-3.5-flash-lite. Do not switch to either of the previous models unless explicitly instructed to do so.
                    model='gemini-3.5-flash-lite',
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
                    print(f"⚠️ API {e.code} Error. Retrying in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                    await asyncio.sleep(sleep_time)
                else:
                    raise e
            except Exception as e:
                raise e
    
    return resilient_stream_generator(), sources