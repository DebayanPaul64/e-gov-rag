import os
import re
import json
import pdfplumber
from langchain_text_splitters import RecursiveCharacterTextSplitter

# Configuration paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'data')
OUTPUT_FILE = os.path.join(DATA_DIR, 'processed_chunks.json')

MAX_CHUNK_SIZE = 1200
MIN_CHUNK_SIZE = 200
MAX_TABLE_SIZE = 1800

HEADING_RE = re.compile(
    r'^(?:'
    r'(?:Chapter|Section|Part|Annexure|Schedule|Article)\s+[IVXLCDM\dA-Z]+\b.*|'
    r'\d+(?:\.\d+)*\.?\s+[A-Z\u0900-\u097F\u0980-\u09FF].{2,80}|'
    r'[A-Z][A-Z\s\d\-/&:,]{3,80}|'
    r'.{3,60}:$'
    r')$'
)

LIST_ITEM_RE = re.compile(
    r'^\s*(?:[\u2022\u25cf\-\*]|\(\d+\)|\([a-zA-Z]\)|\d+[\.\)]|[a-zA-Z][\.\)])\s+'
)

FALLBACK_SPLITTER = RecursiveCharacterTextSplitter(
    chunk_size=MAX_CHUNK_SIZE,
    chunk_overlap=150,
    separators=["\n\n", "\n", "। ", ". ", " ", ""],
    length_function=len,
)


def is_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 100:
        return False
    if LIST_ITEM_RE.match(stripped):
        return False
    return bool(HEADING_RE.match(stripped))


def split_oversized_block(text: str, active_heading: str) -> list[str]:
    if len(text) <= MAX_CHUNK_SIZE:
        return [text]
    sub_chunks = FALLBACK_SPLITTER.split_text(text)
    if active_heading:
        contextualized = []
        for idx, sc in enumerate(sub_chunks):
            if idx > 0 and not sc.startswith(active_heading):
                contextualized.append(f"[Section: {active_heading}]\n{sc}")
            else:
                contextualized.append(sc)
        return contextualized
    return sub_chunks


def semantic_chunk_text(text: str) -> list[str]:
    """Split narrative page text along headings, lists, and paragraphs."""
    lines = text.splitlines()
    blocks = []
    current_lines = []
    current_heading = ""
    in_list = False

    def flush_block():
        if current_lines:
            block_text = "\n".join(current_lines).strip()
            if block_text:
                blocks.append((current_heading, block_text))
            current_lines.clear()

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if not in_list:
                flush_block()
            continue

        if is_heading(stripped):
            flush_block()
            current_heading = stripped
            current_lines.append(stripped)
            in_list = False
        elif LIST_ITEM_RE.match(stripped):
            in_list = True
            current_lines.append(stripped)
        else:
            if in_list:
                # End of list; start a new paragraph block
                flush_block()
                in_list = False
            current_lines.append(stripped)

    flush_block()

    # Merge small blocks into neighbors and split oversized blocks
    chunks = []
    buffer = ""
    buffer_heading = ""

    for heading, block_text in blocks:
        if not buffer:
            buffer = block_text
            buffer_heading = heading
            continue

        if len(buffer) + len(block_text) + 2 <= MAX_CHUNK_SIZE and (
            len(buffer) < MIN_CHUNK_SIZE or heading == buffer_heading
        ):
            buffer = f"{buffer}\n\n{block_text}"
        else:
            chunks.extend(split_oversized_block(buffer, buffer_heading))
            buffer = block_text
            buffer_heading = heading

    if buffer:
        chunks.extend(split_oversized_block(buffer, buffer_heading))

    return chunks


def chunk_table(table: list) -> list[str]:
    """Format a pdfplumber table and keep it intact (or split by rows with header)."""
    rows = [" | ".join([str(cell).strip() if cell else "" for cell in row]) for row in table]
    rows = [r for r in rows if r.replace("|", "").strip()]
    if not rows:
        return []

    full_table = "\n".join(rows)
    if len(full_table) <= MAX_TABLE_SIZE:
        return [full_table]

    header = rows[0]
    chunks = []
    current = [header]
    current_len = len(header)

    for row in rows[1:]:
        if current_len + len(row) + 1 > MAX_TABLE_SIZE and len(current) > 1:
            chunks.append("\n".join(current))
            current = [header, row]
            current_len = len(header) + len(row) + 1
        else:
            current.append(row)
            current_len += len(row) + 1

    if len(current) > 1 or not chunks:
        chunks.append("\n".join(current))
    return chunks


def process_documents():
    print(f"Scanning directory: {DATA_DIR} for PDFs...")
    if not os.path.exists(DATA_DIR):
        print(f"Error: Could not find the data directory at {DATA_DIR}")
        return

    pdf_files = [f for f in os.listdir(DATA_DIR) if f.endswith('.pdf')]
    print(f"Found {len(pdf_files)} PDFs. Starting semantic extraction...")

    all_chunks = []

    for filename in pdf_files:
        pdf_path = os.path.join(DATA_DIR, filename)
        print(f"Processing: {filename}")

        try:
            with pdfplumber.open(pdf_path) as pdf:
                for i, page in enumerate(pdf.pages):
                    page_num = i + 1

                    # 1. Extract and semantically chunk narrative text
                    text = page.extract_text()
                    if text and text.strip():
                        for chunk in semantic_chunk_text(text):
                            all_chunks.append({
                                "source": filename,
                                "page": page_num,
                                "content": chunk
                            })

                    # 2. Extract and preserve tabular matrices
                    tables = page.extract_tables()
                    for table in tables:
                        for table_chunk in chunk_table(table):
                            all_chunks.append({
                                "source": filename,
                                "page": page_num,
                                "content": table_chunk
                            })
        except Exception as e:
            print(f"Error processing {pdf_path}: {e}")

    # Save to disk
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(all_chunks, f, ensure_ascii=False, indent=4)

    print(f"\nProcessing complete! Generated {len(all_chunks)} semantic chunks.")
    print(f"Saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    process_documents()
