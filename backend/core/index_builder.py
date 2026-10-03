import os
import json
import pickle
import numpy as np
from sentence_transformers import SentenceTransformer
from rank_bm25 import BM25Okapi

# Configuration paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
CHUNKS_FILE = os.path.join(DATA_DIR, 'processed_chunks.json')
VECTOR_DB_FILE = os.path.join(DATA_DIR, 'vector_db.pkl')
BM25_INDEX_FILE = os.path.join(DATA_DIR, 'bm25_index.pkl')

def build_indexes():
    print("Loading processed chunks...")
    with open(CHUNKS_FILE, 'r', encoding='utf-8') as f:
        chunks = json.load(f)

    documents = [chunk['content'] for chunk in chunks]
    # WE ARE NOW ADDING THE PAGE NUMBER TO THE METADATA DATABASE
    metadatas = [{"source": chunk['source'], "page": chunk.get('page', 1)} for chunk in chunks]

    print("Initializing Multilingual Embedding Model...")
    model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")

    print(f"Generating embeddings for {len(documents)} chunks...")
    print("This may take a few minutes. Running on CPU...")
    embeddings = model.encode(documents, show_progress_bar=True)

    print("Saving Vector Database...")
    vector_db = {
        "embeddings": embeddings,
        "documents": documents,
        "metadatas": metadatas
    }
    with open(VECTOR_DB_FILE, 'wb') as f:
        pickle.dump(vector_db, f)

    print("\nBuilding Sparse BM25 Index for Keyword Search...")
    tokenized_corpus = [doc.lower().split() for doc in documents]
    bm25 = BM25Okapi(tokenized_corpus)
    
    with open(BM25_INDEX_FILE, 'wb') as f:
        pickle.dump(bm25, f)

    print("BM25 Index saved successfully.")
    print("\n✅ Indexing Complete! Vector DB is updated with Page Numbers.")

if __name__ == "__main__":
    build_indexes()