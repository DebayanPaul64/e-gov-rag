import os
import pickle
import numpy as np
from sentence_transformers import SentenceTransformer
from google import genai
from dotenv import load_dotenv

# Load environment variables securely from the .env file
load_dotenv()

# Configuration paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
VECTOR_DB_FILE = os.path.join(DATA_DIR, 'vector_db.pkl')
BM25_INDEX_FILE = os.path.join(DATA_DIR, 'bm25_index.pkl')

# Initialize the Gemini Client
# It automatically detects GEMINI_API_KEY from the environment
client = genai.Client()

print("Loading Search Indexes and Embedding Model (This takes a few seconds)...")

try:
    with open(VECTOR_DB_FILE, 'rb') as f:
        vector_db = pickle.load(f)
    with open(BM25_INDEX_FILE, 'rb') as f:
        bm25 = pickle.load(f)
except FileNotFoundError:
    print("Error: Index files not found. Please run index_builder.py first.")
    exit()

embedding_model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")

def retrieve_context(query, top_k=3):
    """Retrieves relevant chunks using Hybrid Search (Vector + BM25)."""
    query_embedding = embedding_model.encode([query])[0]
    embeddings = vector_db['embeddings']
    
    similarities = np.dot(embeddings, query_embedding) / (
        np.linalg.norm(embeddings, axis=1) * np.linalg.norm(query_embedding)
    )
    vector_top_indices = np.argsort(similarities)[::-1][:top_k]
    
    tokenized_query = query.lower().split()
    bm25_scores = bm25.get_scores(tokenized_query)
    bm25_top_indices = np.argsort(bm25_scores)[::-1][:top_k]
    
    combined_indices = list(set(vector_top_indices).union(set(bm25_top_indices)))
    
    retrieved_docs = []
    for idx in combined_indices:
        doc = vector_db['documents'][idx]
        source = vector_db['metadatas'][idx]['source']
        page = vector_db['metadatas'][idx]['page'] # FETCHING PAGE NUMBER
        # PASSING PAGE NUMBER TO THE LLM
        retrieved_docs.append(f"[Source: {source}, Page: {page}]\n{doc}")
        
    return "\n\n---\n\n".join(retrieved_docs)

def ask_government_assistant(query):
    """Generates an answer using Gemini, bound strictly by guardrails."""
    context = retrieve_context(query)
    
    prompt = f"""
    You are an official Government Scheme Advisor AI. Your goal is to help citizens understand government policies.
    
    Context information is below. Note that each block of context has a [Source] and [Page] tag.
    ---------------------
    {context}
    ---------------------
    
    Instructions:
    1. Answer the user's question based strictly on the provided Context information.
    2. If the user's question is completely unrelated to government schemes, refuse to answer by stating: "I am a Government Scheme Advisor. I can only answer questions related to official government policies and schemes based on the provided documents."
    3. Do not hallucinate or make up information.
    4. CRITICAL: Whenever you provide facts, you MUST cite the exact Source Document and the EXACT Page Number provided in the context tags. Format your citations like this: (Source: document_name.pdf, Page: X).
    
    User Question: {query}
    """
    
    try:
        response = client.models.generate_content(
            model='gemini-3.5-flash',
            contents=prompt,
        )
        return response.text
    except Exception as e:
        return f"An error occurred while contacting the LLM: {e}"

if __name__ == "__main__":
    print("\n✅ System Ready!")
    print("Type 'quit' or 'exit' at any time to stop.")
    
    while True:
        user_input = input("\nCitizen Query: ")
        if user_input.lower() in ['quit', 'exit']:
            print("Shutting down advisor. Goodbye!")
            break
        
        if not user_input.strip():
            continue
            
        print("\nSearching government databases and generating response...")
        answer = ask_government_assistant(user_input)
        
        print("\n" + "="*50)
        print("ADVISOR RESPONSE:")
        print("="*50)
        print(answer)
        print("="*50)