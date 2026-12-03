# YojnaAI (`e-gov-rag`)

**Citizen-Centric Government Scheme Advisor** — A Retrieval-Augmented Generation (RAG) system for verifiable, multilingual access to official Indian Government welfare schemes.

## Key Features
- **Grounded Scheme Guidance**: Structured answers strictly from official Indian Government PDFs.
- **Instant Source Verification**: Clickable `[1]` superscript citations open the exact cited PDF page in a split-screen viewer.
- **Multilingual Access**: Query and receive answers in English, Hindi (`हिंदी`), Bengali (`বাংলা`), and more.
- **Hybrid Search + Reranking**: `pgvector` dense retrieval + PostgreSQL GIN full-text search (RRF), refined by Cross-Encoder reranking (`ms-marco-MiniLM-L-6-v2`).
- **High Availability**: Automatic **Gemini → Groq** fallback prevents rate-limit downtime.
- **Persistent History & Auth**: NextAuth authentication with saved, renameable, and editable conversations.

## Tech Stack
- **Frontend**: Next.js 16 (App Router), Tailwind CSS, NextAuth, `react-markdown`, `react-pdf`
- **Backend**: FastAPI, Python, `sentence-transformers` (`paraphrase-multilingual-MiniLM-L12-v2`, `ms-marco-MiniLM-L-6-v2`)
- **Database**: PostgreSQL 16 + `pgvector` (HNSW + GIN FTS indexes)
- **LLMs**: Google Gemini (`gemini-3.5-flash-lite`) with Groq fallback (`openai/gpt-oss-120b`)
- **Infrastructure**: Docker & Docker Compose

## Quick Start (Docker)
1. Clone the repository: `git clone https://github.com/DebayanPaul64/e-gov-rag.git && cd e-gov-rag`
2. Create a `.env` file in the root directory with your API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `NEXTAUTH_SECRET`).
3. Run `docker compose up -d` and open `http://localhost:3000`.
