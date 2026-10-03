import os
import json
import pickle
from sqlalchemy import text
from core.database import engine, SessionLocal, Base
from core.models import DocumentChunk

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
VECTOR_DB_FILE = os.path.join(DATA_DIR, "vector_db.pkl")
CHUNKS_FILE = os.path.join(DATA_DIR, "processed_chunks.json")

def migrate():
    print("Connecting to PostgreSQL and ensuring vector extension exists...")
    with engine.connect() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        conn.commit()

    print("Creating database tables if not present...")
    Base.metadata.create_all(bind=engine)

    print("Loading chunks and embeddings from disk...")
    with open(CHUNKS_FILE, "r", encoding="utf-8") as f:
        chunks = json.load(f)

    with open(VECTOR_DB_FILE, "rb") as f:
        vector_data = pickle.load(f)

    embeddings = vector_data["embeddings"]

    db = SessionLocal()
    try:
        print("Clearing previously inserted rows...")
        db.execute(text("TRUNCATE TABLE document_chunks RESTART IDENTITY;"))
        db.commit()

        print(f"Migrating {len(chunks)} chunks with sanitized text into PostgreSQL...")
        batch_size = 500
        records = []
        for i, chunk in enumerate(chunks):
            # Extract and sanitize text to remove PostgreSQL-incompatible null bytes
            raw_text = chunk.get("content", chunk.get("text", ""))
            chunk_text = raw_text.replace('\x00', '') if isinstance(raw_text, str) else str(raw_text)
            
            raw_source = chunk.get("source", "unknown")
            source = raw_source.replace('\x00', '') if isinstance(raw_source, str) else str(raw_source)
            
            page = chunk.get("page", 1)

            record = DocumentChunk(
                text=chunk_text,
                source=source,
                page=page,
                embedding=embeddings[i].tolist() if hasattr(embeddings[i], "tolist") else list(embeddings[i])
            )
            records.append(record)

            if len(records) >= batch_size:
                db.bulk_save_objects(records)
                db.commit()
                records = []
                print(f"Inserted {i + 1}/{len(chunks)} records...")

        if records:
            db.bulk_save_objects(records)
            db.commit()
            print(f"Inserted all {len(chunks)} records.")

        print("Building/verifying HNSW vector index and full-text GIN index...")
        with engine.connect() as conn:
            conn.execute(text("""
                CREATE INDEX IF NOT EXISTS document_chunks_embedding_hnsw_idx 
                ON document_chunks USING hnsw (embedding vector_cosine_ops);
            """))
            conn.execute(text("""
                CREATE INDEX IF NOT EXISTS document_chunks_text_fts_idx 
                ON document_chunks USING gin (to_tsvector('english', text));
            """))
            conn.commit()

        print("Migration complete! Database is populated with chunk text and embeddings.")
    finally:
        db.close()

if __name__ == "__main__":
    migrate()