"""
query.py — Interface de perguntas sobre a documentação OutSystems.

Uso:
    python query.py                         # modo interativo
    python query.py "Como criar um app?"    # pergunta direta

Pré-requisitos:
    ollama serve                  # Ollama rodando
    ollama pull nomic-embed-text  # modelo de embeddings
    ollama pull mistral           # modelo de geração
    python ingest.py              # índice criado
"""

import sys
import logging
from pathlib import Path

import requests
import chromadb

# ── Logging silencioso no modo interativo ─────────────────────────────────────
logging.basicConfig(level=logging.WARNING)

# ── Configuração ──────────────────────────────────────────────────────────────
BASE_DIR         = Path(__file__).parent
CHROMA_DIR       = BASE_DIR / "chroma_db"
COLLECTION_NAME  = "outsystems_docs"

OLLAMA_URL       = "http://localhost:11434"
EMBED_MODEL      = "nomic-embed-text"
GENERATE_MODEL   = "mistral"

TOP_K            = 5      # chunks recuperados por pergunta
MAX_CONTEXT_CHARS = 6000  # limite de contexto enviado ao LLM

SYSTEM_PROMPT = (
    "Você é um assistente especialista em OutSystems Developer Cloud (ODC). "
    "Responda SEMPRE em português, de forma clara e direta. "
    "Baseie-se apenas no contexto fornecido. Se a resposta não estiver no contexto, "
    "diga honestamente que não encontrou informações suficientes nos documentos."
)


# ── Funções de RAG ────────────────────────────────────────────────────────────

def check_ollama() -> bool:
    """Verifica se o Ollama está acessível."""
    try:
        requests.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        return True
    except requests.exceptions.ConnectionError:
        return False


def get_embedding(text: str) -> list:
    """Gera embedding para uma string via Ollama."""
    resp = requests.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": EMBED_MODEL, "input": [text]},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["embeddings"][0]


def retrieve(collection, question: str) -> dict:
    """Busca os chunks mais relevantes para a pergunta."""
    embedding = get_embedding(question)
    return collection.query(
        query_embeddings=[embedding],
        n_results=TOP_K,
        include=["documents", "metadatas", "distances"],
    )


def build_context(results: dict) -> str:
    """Monta o bloco de contexto a partir dos chunks recuperados."""
    docs  = results["documents"][0]
    metas = results["metadatas"][0]
    parts, total = [], 0

    for doc, meta in zip(docs, metas):
        section  = meta.get("section", "")
        filepath = meta.get("file_path", "")
        block    = f"[{section} / {filepath}]\n{doc}"

        if total + len(block) > MAX_CONTEXT_CHARS:
            break

        parts.append(block)
        total += len(block)

    return "\n\n---\n\n".join(parts)


def generate_answer(context: str, question: str) -> str:
    """Envia o prompt ao Ollama e retorna a resposta gerada."""
    prompt = (
        f"Contexto dos documentos OutSystems:\n\n{context}\n\n"
        f"Pergunta: {question}\n\n"
        f"Resposta:"
    )

    try:
        resp = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model":  GENERATE_MODEL,
                "system": SYSTEM_PROMPT,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.2,
                    "num_ctx":     4096,
                },
            },
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json().get("response", "").strip()

    except requests.exceptions.ConnectionError:
        return (
            "❌ Ollama não está acessível.\n"
            "   Inicie com: ollama serve"
        )
    except requests.exceptions.Timeout:
        return "❌ Timeout. O modelo demorou demais para responder."
    except Exception as e:
        return f"❌ Erro: {e}"


def print_sources(results: dict) -> None:
    """Exibe as fontes com score de relevância."""
    metas     = results["metadatas"][0]
    distances = results["distances"][0]

    print("\n📚 Fontes consultadas:")
    seen = set()
    for meta, dist in zip(metas, distances):
        path = meta.get("file_path", "desconhecido")
        if path in seen:
            continue
        seen.add(path)

        score   = round(1 - dist, 3)
        summary = meta.get("summary", "")[:80]
        print(f"   • {path}  (relevância: {score})")
        if summary:
            print(f"     ↳ {summary}")


def ask(collection, question: str) -> None:
    """Pipeline RAG completo para uma pergunta."""
    print(f"\n🔍 Pergunta: {question}")
    print("⏳ Buscando e gerando resposta...\n")

    results = retrieve(collection, question)
    context = build_context(results)
    answer  = generate_answer(context, question)

    print("💬 Resposta:")
    print("─" * 60)
    print(answer)
    print("─" * 60)
    print_sources(results)


# ── Interface ─────────────────────────────────────────────────────────────────

def load_collection():
    """Carrega a collection do ChromaDB."""
    if not CHROMA_DIR.exists():
        print("❌ Índice não encontrado. Execute: python ingest.py")
        sys.exit(1)

    db       = chromadb.PersistentClient(path=str(CHROMA_DIR))
    existing = [c.name for c in db.list_collections()]

    if COLLECTION_NAME not in existing:
        print(f"❌ Coleção '{COLLECTION_NAME}' não existe. Execute: python ingest.py")
        sys.exit(1)

    return db.get_collection(COLLECTION_NAME)


def interactive_loop(collection) -> None:
    print("\n" + "=" * 60)
    print("  🤖 RAG OutSystems — Mistral via Ollama")
    print("  Digite 'sair' ou Ctrl+C para encerrar.")
    print("=" * 60)

    while True:
        try:
            question = input("\n❓ Pergunta: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n\nAté logo!")
            break

        if not question:
            continue
        if question.lower() in ("sair", "exit", "quit", "q"):
            print("Até logo!")
            break

        ask(collection, question)


def main() -> None:
    # Verificar Ollama
    if not check_ollama():
        print("❌ Ollama não está rodando. Execute: ollama serve")
        sys.exit(1)

    print("⏳ Carregando índice...", end=" ", flush=True)
    collection = load_collection()
    print(f"✅  ({collection.count()} chunks indexados)")

    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
        ask(collection, question)
    else:
        interactive_loop(collection)


if __name__ == "__main__":
    main()
