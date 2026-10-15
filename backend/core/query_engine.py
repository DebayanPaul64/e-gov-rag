import os
import asyncio
import urllib.parse
from sqlalchemy import text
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

def detect_language_name(text_input):
    """Detects the ISO language code and converts it to a human-readable language name."""
    try:
        lang_code = detect(text_input)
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
    """Synchronous database retrieval using Hybrid Search (pgvector + FTS) via RRF."""
    query_embedding = embedding_model.encode([query])[0].tolist()
    
    db = SessionLocal()
    try:
        # Execute Hybrid Search entirely within PostgreSQL using Reciprocal Rank Fusion (k=60)
        sql_query = text("""
            WITH semantic_search AS (
                SELECT id, text, source, page, 
                       RANK() OVER (ORDER BY embedding <=> :embedding) AS rank
                FROM document_chunks
                ORDER BY embedding <=> :embedding
                LIMIT 20
            ), keyword_search AS (
                SELECT id, text, source, page, 
                       RANK() OVER (ORDER BY ts_rank_cd(to_tsvector('english', text), plain_query) DESC) AS rank
                FROM document_chunks, plainto_tsquery('english', :query) plain_query
                WHERE to_tsvector('english', text) @@ plain_query
                ORDER BY ts_rank_cd(to_tsvector('english', text), plain_query) DESC
                LIMIT 20
            )
            SELECT 
                COALESCE(semantic_search.id, keyword_search.id) AS id,
                COALESCE(semantic_search.text, keyword_search.text) AS text,
                COALESCE(semantic_search.source, keyword_search.source) AS source,
                COALESCE(semantic_search.page, keyword_search.page) AS page,
                COALESCE(1.0 / (60 + semantic_search.rank), 0.0) + 
                COALESCE(1.0 / (60 + keyword_search.rank), 0.0) AS score
            FROM semantic_search 
            FULL OUTER JOIN keyword_search ON semantic_search.id = keyword_search.id
            ORDER BY score DESC
            LIMIT :top_k
        """)
        
        # pgvector natively casts stringified arrays to vector type
        results = db.execute(sql_query, {
            "embedding": str(query_embedding), 
            "query": query, 
            "top_k": top_k
        }).fetchall()
        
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

async def rewrite_query(original_query, history, detected_lang_name):
    """Rewrites follow-up questions into standalone search queries using conversation history."""
    if not history:
        print("[*] No conversation history found. Skipping query rewrite.")
        return original_query
        
    history_text = "\n".join([f"{msg['role'].capitalize()}: {msg['content']}" for msg in history])
    
    prompt = f"""
    Given the following conversation history, rewrite the user's latest query into a single, standalone search query. 
    You MUST replace vague pronouns (like "its", "it", "this scheme", "they") with the exact entity or scheme name discussed in the history.
    
    Conversation History:
    {history_text}
    
    Latest Query: {original_query}
    
    CRITICAL INSTRUCTION:
    Output ONLY the rewritten standalone search query in {detected_lang_name}. Do NOT add explanations, introductory text, or quotes.
    """
    
    try:
        response = await client.aio.models.generate_content(
            model='gemini-3.5-flash-lite',
            contents=prompt,
        )
        rewritten = response.text.strip()
        print(f"[*] QUERY REWRITE SUCCESS: '{original_query}' -> '{rewritten}'")
        return rewritten
    except Exception as e:
        print(f"⚠️ Query rewrite failed, falling back to original: {e}")
        return original_query

async def filter_context_chunks(search_query, context_text):
    """Uses Gemini to rapidly filter out irrelevant document chunks before final generation."""
    if not context_text.strip():
        return context_text
        
    prompt = f"""
    You are a strict relevance filter for an enterprise RAG system.
    Below is a list of retrieved document chunks and a specific user query.
    Some chunks may be irrelevant to the specific query (e.g., they might discuss exclusion criteria when the user asked for inclusion criteria, or a different scheme entirely). 
    
    Your task:
    1. Read the user query carefully.
    2. Read each document chunk.
    3. KEEP only the chunks that contain information directly answering or related to the user query.
    4. DISCARD any chunks that are completely irrelevant to the query.
    
    CRITICAL INSTRUCTION: 
    Output ONLY the exact text of the relevant chunks (including their DOCUMENT and URL headers). Do NOT modify or summarize the content of the chunks. Do NOT answer the query. 
    If none of the chunks are relevant, output "NO_RELEVANT_CONTEXT".
    
    User Query: {search_query}
    
    Retrieved Chunks:
    {context_text}
    """
    
    try:
        response = await client.aio.models.generate_content(
            model='gemini-3.5-flash-lite',
            contents=prompt,
        )
        filtered_text = response.text.strip()
        if filtered_text == "NO_RELEVANT_CONTEXT":
            print("[*] Re-ranker discarded all chunks.")
            return ""
            
        # Quick logging to see how much noise was removed
        original_len = len(context_text)
        filtered_len = len(filtered_text)
        print(f"[*] Context Filtered: Reduced context size from {original_len} to {filtered_len} characters.")
        
        return filtered_text
    except Exception as e:
        print(f"⚠️ Context filtering failed, falling back to raw context: {e}")
        return context_text

async def ask_government_assistant_stream(query, history=None):
    """Generates a streaming answer using Gemini fully asynchronously with context filtering."""
    if history is None:
        history = []
        
    detected_lang_name = detect_language_name(query)
    
    # 1. Contextualize the query based on past chat messages
    search_query = await rewrite_query(query, history, detected_lang_name)
    
    # 2. Translate the standalone search query to English for the database
    english_search_query = await translate_query_to_english(search_query, detected_lang_name)
    
    # 3. Retrieve a WIDER context (top_k=15) using the Hybrid Search engine
    raw_context_text, sources = await retrieve_context(english_search_query, top_k=15)
    
    # 4. NEW: Filter the raw context to keep only highly relevant chunks
    filtered_context_text = await filter_context_chunks(english_search_query, raw_context_text)
    
    # 5. Final Generation Prompt
    prompt = f"""
    You are an official e-Gov AI Assistant (YojnaAI). Answer the user's query using ONLY the provided context.
    If the answer is not in the context, say "I cannot find the answer in the official documents."
    
    CRITICAL LANGUAGE INSTRUCTION:
    You MUST write your entire response strictly in {detected_lang_name}. Do NOT use any other language. Translate the provided English context accurately into {detected_lang_name}.
    
    CRITICAL INSTRUCTION FOR CITATIONS (STRICT MARKDOWN REQUIRED): 
    You MUST cite your sources inline for every claim. 
    You MUST format citations EXACTLY as clean, standard Markdown links using the DOCUMENT and URL metadata.
    
    Format: [DOCUMENT_NAME (Page X)](URL)
    
    ✅ CORRECT Example: Farmers receive 6000 rupees [FAQONAGRICULTURESCHEMES.pdf (Page 18)](FAQONAGRICULTURESCHEMES.pdf).
    ❌ INCORRECT Example: Farmers receive 6000 rupees (FAQONAGRICULTURESCHEMES.pdf Page 18).
    ❌ INCORRECT Example: Farmers receive 6000 rupees [FAQONAGRICULTURESCHEMES.pdf (Page 18)].
    
    Do NOT wrap the Markdown links in extra parentheses. Do NOT omit the (URL) part.
    
    Context:
    {filtered_context_text}
    
    Resolved Query ({detected_lang_name}): {search_query}
    """
    
    async def resilient_stream_generator(max_retries=2):
        base_delay = 1
        for attempt in range(max_retries):
            try:
                stream = await client.aio.models.generate_content_stream(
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