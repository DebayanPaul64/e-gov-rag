import os
import re
import json
import time
import asyncio
import httpx
import urllib.parse
from sqlalchemy import text
from sentence_transformers import SentenceTransformer, CrossEncoder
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
try:
    embedding_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2", local_files_only=True)
except Exception:
    print("Embedding model not found in local cache. Downloading...")
    embedding_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2", local_files_only=False)

print("Loading Cross-Encoder Model...")
reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")

# Language code mapping for explicit LLM instructions
LANGUAGE_NAMES = {
    'en': 'English', 'hi': 'Hindi', 'bn': 'Bengali', 'te': 'Telugu',
    'mr': 'Marathi', 'ta': 'Tamil', 'ur': 'Urdu', 'gu': 'Gujarati',
    'kn': 'Kannada', 'ml': 'Malayalam', 'pa': 'Punjabi', 'or': 'Odia',
    'as': 'Assamese',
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
        
    start_time = time.time()
    prompt = f"Translate the following text to English. Return ONLY the English translation, no other words.\n\nText: {query}"
    try:
        response = await client.aio.models.generate_content(
            model='gemini-3.5-flash-lite',
            contents=prompt,
        )
        print(f"[Timer] Query translation took {time.time() - start_time:.4f}s")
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
            
        return context_pieces, list(set(sources))
    finally:
        db.close()

async def retrieve_context(query, top_k=30):
    """Retrieves relevant chunks via a background thread to keep the event loop free."""
    start_time = time.time()
    result = await asyncio.to_thread(_sync_retrieve_context, query, top_k)
    print(f"[Timer] Database retrieval (top_k={top_k}) took {time.time() - start_time:.4f}s")
    return result

async def rewrite_query(original_query, history, detected_lang_name, max_retries=3):
    """Rewrites follow-up questions into standalone search queries using conversation history, with retries."""
    if not history:
        print("[*] No conversation history found. Skipping query rewrite.")
        return original_query
        
    start_time = time.time()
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
    
    base_delay = 1
    for attempt in range(max_retries):
        try:
            response = await client.aio.models.generate_content(
                model='gemini-3.5-flash-lite',
                contents=prompt,
            )
            rewritten = response.text.strip()
            print(f"[*] QUERY REWRITE SUCCESS: '{original_query}' -> '{rewritten}'")
            print(f"[Timer] Query rewrite took {time.time() - start_time:.4f}s")
            return rewritten
        except errors.APIError as e:
            if e.code in [503, 429] and attempt < max_retries - 1:
                sleep_time = base_delay * (2 ** attempt)
                print(f"⚠️ Rewrite API {e.code} Error. Retrying in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                await asyncio.sleep(sleep_time)
            else:
                print(f"⚠️ Query rewrite failed after retries: {e}")
                return original_query
        except Exception as e:
            print(f"⚠️ Query rewrite failed: {e}")
            return original_query

async def filter_context_chunks(search_query, chunks_list, top_k_to_keep=10):
    """Uses a local Cross-Encoder to rapidly score and filter a list of document chunks."""
    if not chunks_list:
        return ""
        
    start_time = time.time()
    print(f"[*] Re-ranker evaluating {len(chunks_list)} distinct document chunks...")

    # Prepare pairs for the Cross-Encoder
    model_inputs = [[search_query, chunk] for chunk in chunks_list]
    
    # Calculate scores on CPU asynchronously
    scores = reranker.predict(model_inputs)
    
    # Sort chunks by score in descending order
    scored_chunks = sorted(zip(scores, chunks_list), key=lambda x: x[0], reverse=True)
    
    # Take top k chunks
    best_chunks = [chunk for score, chunk in scored_chunks[:top_k_to_keep]]
    
    print(f"[*] Re-ranker selected top {len(best_chunks)} chunks out of {len(chunks_list)} candidates.")
    print(f"[Timer] Cross-Encoder re-ranking took {time.time() - start_time:.4f}s")
    
    return "\n\n".join(best_chunks)

async def stream_groq_fallback(prompt: str):
    """Streams a fallback response from Groq when Gemini is rate-limited or unavailable."""
    groq_api_key = os.getenv("GROQ_API_KEY")
    if not groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not set for fallback.")

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {groq_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "temperature": 0.2,
    }

    async with httpx.AsyncClient(timeout=60.0) as http_client:
        async with http_client.stream("POST", url, headers=headers, json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data_str = line[len("data: "):].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                    delta = data["choices"][0]["delta"].get("content", "")
                    if delta:
                        yield delta
                except Exception:
                    continue


def repair_citations(text: str, citation_pattern) -> str:
    """Repairs both multi-citation brackets [a (Page 1), b (Page 2)] and single [a (Page 1)] citations."""
    multi_pattern = re.compile(r'\[([^\]]*?\(Page\s*[\d\-]+\)\s*,\s*[^\]]*?\(Page\s*[\d\-]+\)[^\]]*)\](?!\()')
    def split_multi(match):
        parts = [p.strip() for p in match.group(1).split(',')]
        repaired = []
        for p in parts:
            m = re.match(r'^(.+?)\s*\(Page\s*([\d\-]+)\)$', p)
            if m:
                repaired.append(f"[{m.group(1)} (Page {m.group(2)})]({m.group(1)})")
            else:
                repaired.append(p)
        return ", ".join(repaired)
    text = multi_pattern.sub(split_multi, text)
    text = re.sub(r'\|\s+\|', '|\n|', text)
    # Fix [Doc1 (Page X)](Doc1, Doc2 (Page Y))
    broken_paren = re.compile(r'\[([^\]]+?\(Page\s*[\d\-]+\))\]\(([^)]+?,\s*[^)]+?\(Page\s*[\d\-]+\))\)')
    def fix_broken_paren(m):
        first = m.group(1).strip()
        first_url = first.split(' (Page')[0].strip()
        rest = m.group(2).split(',', 1)[1].strip()
        rest_m = re.match(r'^(.+?)\s*\(Page\s*([\d\-]+)\)$', rest)
        if rest_m:
            return f"[{first}]({first_url}), [{rest_m.group(1)} (Page {rest_m.group(2)})]({rest_m.group(1)})"
        return f"[{first}]({first_url})"
    text = broken_paren.sub(fix_broken_paren, text)
    text = citation_pattern.sub(r'[\1 (Page \2)](\1)', text)
    text = re.sub(r'\s+([.,;:])', r'\1', text)
    return text


class MockChunk:
    """A lightweight wrapper to maintain compatibility with FastAPI stream processors that expect object.text"""
    def __init__(self, text):
        self.text = text

async def ask_government_assistant_stream(query, history=None):
    """Generates a streaming answer using Gemini fully asynchronously with context filtering and regex repair."""
    request_start_time = time.time()
    
    if history is None:
        history = []
        
    detected_lang_name = detect_language_name(query)
    
    search_query = await rewrite_query(query, history, detected_lang_name)
    english_search_query = await translate_query_to_english(search_query, detected_lang_name)
    
    raw_chunks_list, sources = await retrieve_context(english_search_query, top_k=30)
    filtered_context_text = await filter_context_chunks(english_search_query, raw_chunks_list, top_k_to_keep=10)
    
    prep_time = time.time() - request_start_time
    print(f"[Timer] Total prep time before LLM stream: {prep_time:.4f}s")
    
    # Format a brief history string for the final LLM as a backup context filter
    history_context = ""
    if history:
        history_context = "Previous Conversation Context:\n" + "\n".join([f"{msg['role'].capitalize()}: {msg['content']}" for msg in history[-2:]])
    
    prompt = f"""
    You are an official e-Gov AI Assistant (YojnaAI). Answer the user's query using ONLY the provided Document Context.
    If the specific scheme or question is not found in the official documents, explain clearly in {detected_lang_name} that this scheme is not available in the indexed central government records (note that state-specific schemes might not be included), and suggest related central schemes if applicable.
    
    {history_context}
    
    CRITICAL FILTERING INSTRUCTION: 
    If the user's query contains pronouns (like "it", "they", "this", "these") or refers to previous topics (like "the first one", "earlier"), use the 'Previous Conversation Context' to resolve exactly who, what, or which scheme they are asking about. Ignore any documents in the context that do not directly match this specific entity, topic, or demographic.
    
    CRITICAL LANGUAGE & COMPLETENESS INSTRUCTION:
    1. You MUST write your entire response strictly in {detected_lang_name}. Do NOT use English unless quoting exact scheme names or PDF filenames.
    2. Provide a DETAILED, THOROUGH, and WELL-STRUCTURED answer in {detected_lang_name}. Do NOT summarize or shorten the information.
    3. Include all relevant sections from the context using clean Markdown formatting:
       - When listing multiple schemes, format each scheme title as a numbered `###` heading (e.g., `### 1. Scheme Name`, `### 2. Scheme Name`). For a single scheme, use `### Scheme Name` WITHOUT `1.`.
       - Always use clean bullet points with inline bold labels (e.g., `* **Key Objectives / Purpose:** ...`) consistently across all schemes—do NOT put the bold label on its own line. Reserve tables only for genuine multi-row comparison data. Reserve tables only for genuine multi-row comparison data.
       - Keep introductory paragraphs short (2-3 sentences max) with blank lines between paragraphs.
       - Format numbers and currency with standard commas (e.g., `₹1,400`, `₹42,000`, `90,560`), never spaces.
       - Avoid italicizing long clauses.
       - **Key Objectives / Purpose** (मुख्य उद्देश्य / উদ্দেশ্য)
       - **Financial & Welfare Benefits** (वित्तीय लाभ / আর্থিক সুবিধা)
       - **Eligibility Criteria & Beneficiary Definition** (पात्रता / যোগ্যতার মানদণ্ড)
       - **Application / Important Details** if available.
    
    CRITICAL INSTRUCTION FOR CITATIONS (HIERARCHICAL & STRICT MARKDOWN REQUIRED):
    Follow a hierarchical, source-grouped citation approach to eliminate redundant citations:
    1. Parent-level citations: If all information under a parent heading (e.g., `### 1. Scheme Name`) comes from the same source, place a SINGLE citation alongside the parent heading (e.g., `### 1. Scheme Name [Doc.pdf (Page X)](Doc.pdf)`). Do NOT repeat the same citation on every bullet point or paragraph beneath it.
    2. Subtopic / lower-level citations: If different subtopics or bullet points under a parent heading come from different sources, place the relevant citation on those specific subtopics/bullets instead of the parent heading.
    3. Inline citations: Avoid repeating citations within running paragraphs; only use inline citations for isolated facts or claims that require separate source attribution.
    4. Consolidate consecutive pages: When information comes from consecutive pages of the same document, use a page range (e.g., `[Doc.pdf (Page 222-224)](Doc.pdf)`).
    5. Avoid ambiguity: Never move a citation to a higher-level heading unless it supports all content beneath it.

    Example of CORRECT hierarchical citation (DO THIS):
    ### 1. Sarva Shiksha Abhiyan [Doc.pdf (Page 12)](Doc.pdf)
    * **Key Objectives / Purpose:** To provide infrastructure facilities...
    * **Financial & Welfare Benefits:** Financial provisions are made...

    Example of INCORRECT redundant citation (NEVER DO THIS):
    ### 1. Sarva Shiksha Abhiyan [Doc.pdf (Page 12)](Doc.pdf)
    * **Key Objectives / Purpose:** To provide infrastructure facilities... [Doc.pdf (Page 12)](Doc.pdf)
    * **Financial & Welfare Benefits:** Financial provisions are made... [Doc.pdf (Page 12)](Doc.pdf)
    If the user asks for a tabular format, output ONLY the table (do NOT repeat a bulleted list above it) and keep it to 3-4 compact columns.
    You MUST format citations EXACTLY as clean, standard Markdown links using the DOCUMENT and URL metadata. Keep the document name and page number intact.
    
    Format: [DOCUMENT_NAME (Page X)](URL)
    
    Correct Example: [FAQONAGRICULTURESCHEMES.pdf (Page 18)](FAQONAGRICULTURESCHEMES.pdf)
    
    Do NOT wrap the Markdown links in extra parentheses. Do NOT omit the (URL) part.
    
    Document Context:
    {filtered_context_text}
    
    Resolved Query ({detected_lang_name}): {search_query}
    """
    
    async def resilient_stream_generator(max_retries=3):
        base_delay = 1
        # Regex matches [Filename.pdf (Page X)] that is NOT followed by an opening parenthesis
        # We capture the Filename (\1) and Page Number (\2) to rebuild the full Markdown link
        citation_pattern = re.compile(r'\[([^\]]+?)\s*\(Page\s*([\d\-]+)\)\](?!\()')
        
        for attempt in range(max_retries):
            try:
                stream_start_time = time.time()
                stream = await client.aio.models.generate_content_stream(
                    model='gemini-3.5-flash-lite',
                    contents=prompt,
                )
                
                first_chunk_yielded = False
                buffer = ""
                
                async for chunk in stream:
                    if chunk.text:
                        buffer += chunk.text
                        
                        if not first_chunk_yielded:
                            ttft = time.time() - stream_start_time
                            print(f"[Timer] Time to First Token (TTFT): {ttft:.4f}s")
                            first_chunk_yielded = True
                        
                        # Keep the last 50 chars in the buffer so we don't accidentally run regex on a half-finished citation
                        if len(buffer) > 150:
                            process_text = buffer[:-150]
                            buffer = buffer[-150:]
                            
                            # Repair broken markdown on the fly
                            fixed_text = repair_citations(process_text, citation_pattern)
                            yield MockChunk(fixed_text)
                
                # Flush and repair any remaining text in the buffer at the end of the stream
                if buffer:
                    fixed_text = repair_citations(buffer, citation_pattern)
                    yield MockChunk(fixed_text)
                
                total_time = time.time() - request_start_time
                print(f"[Timer] Total end-to-end request time: {total_time:.4f}s")
                return
            except errors.APIError as e:
                if e.code in [503, 429] and not first_chunk_yielded and attempt < max_retries - 1:
                    sleep_time = base_delay * (2 ** attempt)
                    print(f"⚠️ Stream API {e.code} Error. Retrying in {sleep_time}s (Attempt {attempt + 1}/{max_retries})...")
                    await asyncio.sleep(sleep_time)
                elif e.code in [503, 429] and os.getenv("GROQ_API_KEY"):
                    print("⚠️ Gemini unavailable. Switching to Groq (openai/gpt-oss-120b) fallback...")
                    if first_chunk_yielded:
                        yield MockChunk("\n\n---\n\n")
                    buffer = ""
                    async for text_chunk in stream_groq_fallback(prompt):
                        buffer += text_chunk
                        if len(buffer) > 150:
                            process_text = buffer[:-150]
                            buffer = buffer[-150:]
                            fixed_text = repair_citations(process_text, citation_pattern)
                            yield MockChunk(fixed_text)
                    if buffer:
                        fixed_text = repair_citations(buffer, citation_pattern)
                        yield MockChunk(fixed_text)
                    return
                else:
                    raise e
            except Exception as e:
                raise e
    
    return resilient_stream_generator(), sources