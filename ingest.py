"""
ingest.py — Indexa os documentos Markdown da OutSystems no ChromaDB.

Uso:
    python ingest.py

Pré-requisitos (modelos Ollama):
    ollama pull nomic-embed-text    # modelo de embeddings (~274 MB)
    ollama pull mistral             # modelo de geração (usado no query.py)

Stack (100% local, sem API key):
  - ollama          → embeddings via nomic-embed-text
  - chromadb        → vector store persistido em ./chroma_db/
  - pyyaml          → extração do frontmatter YAML
  - requests        → chamadas HTTP ao Ollama
"""

import sys
import logging
from pathlib import Path

import yaml
import requests
import chromadb

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Configuração ──────────────────────────────────────────────────────────────
BASE_DIR        = Path(__file__).parent
DOCS_DIR        = BASE_DIR / "data_documentacao" / "src"
CHROMA_DIR      = BASE_DIR / "chroma_db"
COLLECTION_NAME = "outsystems_docs"

OLLAMA_URL      = "http://localhost:11434"
EMBED_MODEL     = "nomic-embed-text"   # modelo dedicado a embeddings

CHUNK_SIZE      = 800   # caracteres por chunk
CHUNK_OVERLAP   = 100   # sobreposição entre chunks
BATCH_SIZE      = 32    # documentos por chamada ao Ollama


# ── Funções auxiliares ────────────────────────────────────────────────────────

def check_ollama_model(model: str) -> bool:
    """Verifica se o modelo está disponível no Ollama local."""
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"].split(":")[0] for m in resp.json().get("models", [])]
        return model in models or model.split(":")[0] in models
    except requests.exceptions.ConnectionError:
        return None   # Ollama não está rodando
    except Exception:
        return False


def get_embeddings(texts: list) -> list:
    """Gera embeddings via Ollama (endpoint /api/embed)."""
    resp = requests.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": EMBED_MODEL, "input": texts},
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["embeddings"]


def extract_frontmatter(text: str):
    """Extrai frontmatter YAML e retorna (metadata_dict, corpo)."""
    if not text.startswith("---"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    try:
        raw = yaml.safe_load(parts[1]) or {}
        meta = {}
        for k, v in raw.items():
            if v is None:
                continue
            meta[str(k)] = ", ".join(str(i) for i in v) if isinstance(v, list) else str(v)
        return meta, parts[2].strip()
    except yaml.YAMLError:
        return {}, text


def chunk_text(text: str) -> list:
    """Divide o texto em chunks com sobreposição."""
    chunks, start = [], 0
    while start < len(text):
        chunk = text[start: start + CHUNK_SIZE].strip()
        if chunk:
            chunks.append(chunk)
        start += CHUNK_SIZE - CHUNK_OVERLAP
    return chunks


def load_documents(docs_dir: Path):
    """Lê todos os .md, extrai metadata e retorna chunks prontos para indexação."""
    md_files = list(docs_dir.rglob("*.md"))
    log.info(f"   {len(md_files)} arquivos .md encontrados.")

    all_ids, all_chunks, all_metadata = [], [], []
    chunk_id = 0

    for file_path in md_files:
        try:
            text = file_path.read_text(encoding="utf-8")
        except Exception as e:
            log.warning(f"Erro ao ler {file_path.name}: {e}")
            continue

        meta, body = extract_frontmatter(text)
        rel = file_path.relative_to(docs_dir)
        meta["file_path"] = str(rel)
        meta["section"]   = rel.parts[0] if rel.parts else "root"
        meta["filename"]  = file_path.name

        for i, chunk in enumerate(chunk_text(body)):
            all_ids.append(f"doc_{chunk_id}")
            all_chunks.append(chunk)
            all_metadata.append({**meta, "chunk_index": str(i)})
            chunk_id += 1

    return all_ids, all_chunks, all_metadata


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    # Verificar Ollama
    status = check_ollama_model(EMBED_MODEL)
    if status is None:
        log.error("Ollama não está rodando. Inicie com: ollama serve")
        sys.exit(1)
    if not status:
        log.error(f"Modelo '{EMBED_MODEL}' não encontrado.")
        log.error(f"Baixe com: ollama pull {EMBED_MODEL}")
        sys.exit(1)

    log.info(f"✅ Ollama OK — usando '{EMBED_MODEL}' para embeddings.")

    # Verificar diretório de docs
    if not DOCS_DIR.exists():
        log.error(f"Diretório não encontrado: {DOCS_DIR}")
        sys.exit(1)

    # Carregar e chunkar documentos
    log.info("📄 Carregando e processando documentos...")
    ids, chunks, metadata = load_documents(DOCS_DIR)
    log.info(f"   {len(chunks)} chunks gerados de {len(list(DOCS_DIR.rglob('*.md')))} arquivos.")

    # Inicializar ChromaDB
    log.info(f"💾 Inicializando ChromaDB em: {CHROMA_DIR}")
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    db = chromadb.PersistentClient(path=str(CHROMA_DIR))

    existing = [c.name for c in db.list_collections()]
    if COLLECTION_NAME in existing:
        log.info(f"   Coleção existente removida para re-indexação.")
        db.delete_collection(COLLECTION_NAME)

    collection = db.create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )

    # Gerar embeddings e indexar em batches
    log.info(f"⚙️  Indexando {len(chunks)} chunks via Ollama ({EMBED_MODEL})...")
    total_batches = (len(chunks) + BATCH_SIZE - 1) // BATCH_SIZE

    for batch_num, start in enumerate(range(0, len(chunks), BATCH_SIZE), 1):
        end = min(start + BATCH_SIZE, len(chunks))

        try:
            embeddings = get_embeddings(chunks[start:end])
        except requests.exceptions.RequestException as e:
            log.error(f"Erro ao gerar embeddings (batch {batch_num}): {e}")
            sys.exit(1)

        collection.add(
            ids=ids[start:end],
            embeddings=embeddings,
            documents=chunks[start:end],
            metadatas=metadata[start:end],
        )

        pct = int(batch_num / total_batches * 100)
        print(f"\r   Progresso: {pct}%  [{batch_num}/{total_batches} batches]", end="", flush=True)

    print()
    log.info(f"✅ Concluído! {collection.count()} chunks salvos em '{CHROMA_DIR}'.")
    log.info("   Execute agora: python query.py")


if __name__ == "__main__":
    main()
