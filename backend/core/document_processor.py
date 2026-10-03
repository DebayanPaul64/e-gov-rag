import os
import json
import pdfplumber
from langchain_text_splitters import RecursiveCharacterTextSplitter

# Configuration paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
OUTPUT_FILE = os.path.join(DATA_DIR, 'processed_chunks.json')

def process_documents():
    print(f"Scanning directory: {DATA_DIR} for PDFs...")
    if not os.path.exists(DATA_DIR):
        print(f"Error: Could not find the data directory at {DATA_DIR}")
        return

    pdf_files = [f for f in os.listdir(DATA_DIR) if f.endswith('.pdf')]
    print(f"Found {len(pdf_files)} PDFs. Starting extraction...")
    
    # Configure our chunking strategy
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
        length_function=len,
        is_separator_regex=False,
    )
    
    all_chunks = []
    
    for filename in pdf_files:
        pdf_path = os.path.join(DATA_DIR, filename)
        print(f"Processing: {filename}")
        
        try:
            with pdfplumber.open(pdf_path) as pdf:
                for i, page in enumerate(pdf.pages):
                    page_num = i + 1
                    content = []
                    
                    # 1. Extract narrative text
                    text = page.extract_text()
                    if text:
                        content.append(text)
                    
                    # 2. Extract tabular matrices
                    tables = page.extract_tables()
                    for table in tables:
                        table_string = "\n".join([" | ".join([str(cell) if cell else "" for cell in row]) for row in table])
                        content.append(table_string)
                    
                    # 3. Chunk this specific page
                    page_text = "\n\n".join(content)
                    if page_text.strip():
                        chunks = text_splitter.split_text(page_text)
                        for chunk in chunks:
                            all_chunks.append({
                                "source": filename,
                                "page": page_num, # WE ARE NOW SAVING THE EXACT PAGE NUMBER!
                                "content": chunk
                            })
        except Exception as e:
            print(f"Error processing {pdf_path}: {e}")
                
    # Save to disk
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(all_chunks, f, ensure_ascii=False, indent=4)
        
    print(f"\nProcessing complete! Generated {len(all_chunks)} chunks.")
    print(f"Saved to {OUTPUT_FILE}")

if __name__ == "__main__":
    process_documents()