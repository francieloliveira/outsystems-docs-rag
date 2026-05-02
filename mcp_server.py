"""
mcp_server.py — Servidor MCP que expõe a documentação OutSystems como ferramenta do Claude.

Como usar:
  1. Configure no Claude desktop (ver instruções abaixo)
  2. Reinicie o Claude
  3. O Claude passará a consultar os docs automaticamente

Configuração em ~/Library/Application Support/Claude/claude_desktop_config.json:
{
  "mcpServers": {
    "outsystems-docs": {
      "command": "/path/to/rag_outsystems/venv_mcp/bin/python3",
      "args": ["/path/to/rag_outsystems/mcp_server.py"]
    }
  }
}
"""

import sys
import json
import logging
from pathlib import Path

import requests
import chromadb
from mcp.server.fastmcp import FastMCP

# ── Logging para stderr (não interfere com stdio do MCP) ──────────────────────
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [MCP] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Configuração ──────────────────────────────────────────────────────────────
BASE_DIR         = Path(__file__).parent
CHROMA_DIR       = BASE_DIR / "chroma_db"
COLLECTION_NAME  = "outsystems_docs"

OLLAMA_URL       = "http://localhost:11434"
EMBED_MODEL      = "nomic-embed-text"
GENERATE_MODEL   = "mistral"

TOP_K            = 5
MAX_CONTEXT_CHARS = 6000

SYSTEM_PROMPT = (
    "Você é um assistente especialista em OutSystems Developer Cloud (ODC). "
    "Responda de forma clara e direta, baseando-se apenas no contexto fornecido. "
    "Se a resposta não estiver no contexto, diga que não encontrou informações "
    "suficientes nos documentos."
)

# ── Inicialização do servidor MCP ─────────────────────────────────────────────
mcp = FastMCP(
    name="outsystems-docs",
    instructions=(
        "Use esta ferramenta para consultar a documentação oficial da OutSystems "
        "Developer Cloud (ODC). Chame-a sempre que o usuário perguntar sobre "
        "OutSystems, ODC, Mentor, apps, entidades, lógica, integrações ou qualquer "
        "conceito relacionado à plataforma."
    ),
)

# ── Carregamento lazy do índice ───────────────────────────────────────────────
_collection = None

def get_collection():
    """Carrega o ChromaDB uma única vez (lazy loading)."""
    global _collection
    if _collection is not None:
        return _collection

    if not CHROMA_DIR.exists():
        raise RuntimeError(
            f"Índice não encontrado em {CHROMA_DIR}. "
            "Execute: python ingest.py"
        )

    db = chromadb.PersistentClient(path=str(CHROMA_DIR))
    existing = [c.name for c in db.list_collections()]

    if COLLECTION_NAME not in existing:
        raise RuntimeError(
            f"Coleção '{COLLECTION_NAME}' não existe. "
            "Execute: python ingest.py"
        )

    _collection = db.get_collection(COLLECTION_NAME)
    log.info(f"Índice carregado: {_collection.count()} chunks")
    return _collection


# ── Funções RAG ───────────────────────────────────────────────────────────────

def translate_to_english(question: str) -> str:
    """Traduz a pergunta para inglês via Ollama para melhorar a busca semântica
    (a documentação está em inglês, então buscar em inglês dá muito mais precisão)."""
    try:
        resp = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model":  GENERATE_MODEL,
                "system": "You are a translator. Translate the user's question to English. Reply with ONLY the translated question, nothing else.",
                "prompt": question,
                "stream": False,
                "options": {"temperature": 0.0, "num_ctx": 512},
            },
            timeout=30,
        )
        resp.raise_for_status()
        translated = resp.json().get("response", "").strip()
        log.info(f"Pergunta traduzida: {translated!r}")
        return translated if translated else question
    except Exception as e:
        log.warning(f"Tradução falhou, usando original: {e}")
        return question


def get_embedding(text: str) -> list:
    resp = requests.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": EMBED_MODEL, "input": [text]},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["embeddings"][0]


def retrieve(question: str) -> dict:
    collection = get_collection()
    # Traduz para inglês antes de gerar o embedding (docs estão em inglês)
    question_en = translate_to_english(question)
    embedding   = get_embedding(question_en)
    return collection.query(
        query_embeddings=[embedding],
        n_results=TOP_K,
        include=["documents", "metadatas", "distances"],
    )


def build_context(results: dict) -> str:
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
    prompt = (
        f"Contexto dos documentos OutSystems:\n\n{context}\n\n"
        f"Pergunta: {question}\n\nResposta:"
    )

    resp = requests.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model":  GENERATE_MODEL,
            "system": SYSTEM_PROMPT,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 4096},
        },
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json().get("response", "").strip()


def format_sources(results: dict) -> str:
    metas     = results["metadatas"][0]
    distances = results["distances"][0]
    seen, lines = set(), []

    for meta, dist in zip(metas, distances):
        path = meta.get("file_path", "desconhecido")
        if path in seen:
            continue
        seen.add(path)
        score   = round(1 - dist, 3)
        summary = meta.get("summary", "")
        line    = f"- `{path}` (relevância: {score})"
        if summary:
            line += f"\n  > {summary[:100]}"
        lines.append(line)

    return "\n".join(lines)


# ── Ferramentas MCP ───────────────────────────────────────────────────────────

@mcp.tool()
def search_outsystems_docs(question: str) -> str:
    """
    Busca na documentação oficial da OutSystems Developer Cloud (ODC)
    e retorna uma resposta gerada com base nos documentos mais relevantes.

    Use esta ferramenta para responder perguntas sobre:
    - Conceitos da plataforma OutSystems (entidades, lógica, UI, integrações)
    - Como usar o Mentor Web e Mentor Studio
    - Arquitetura, boas práticas e limitações do ODC
    - Procedimentos passo a passo da documentação oficial

    Args:
        question: Pergunta sobre OutSystems Developer Cloud

    Returns:
        Resposta baseada na documentação + fontes consultadas
    """
    log.info(f"Pergunta recebida: {question!r}")

    try:
        results = retrieve(question)
        context = build_context(results)
        answer  = generate_answer(context, question)
        sources = format_sources(results)

        return (
            f"{answer}\n\n"
            f"---\n"
            f"**Fontes consultadas:**\n{sources}"
        )

    except requests.exceptions.ConnectionError:
        return (
            "❌ Não foi possível conectar ao Ollama.\n"
            "Verifique se está rodando: `ollama serve`"
        )
    except RuntimeError as e:
        return f"❌ Erro de configuração: {e}"
    except Exception as e:
        log.error(f"Erro inesperado: {e}", exc_info=True)
        return f"❌ Erro ao consultar a documentação: {e}"


@mcp.tool()
def list_outsystems_sections() -> str:
    """
    Lista as seções disponíveis na documentação indexada da OutSystems.
    Útil para entender o escopo do conhecimento disponível.

    Returns:
        Lista das seções e quantidade de chunks indexados por seção
    """
    try:
        collection = get_collection()
        total      = collection.count()

        # Amostra para descobrir seções únicas
        sample = collection.get(limit=min(total, 500), include=["metadatas"])
        sections: dict = {}

        for meta in sample["metadatas"]:
            section = meta.get("section", "outros")
            sections[section] = sections.get(section, 0) + 1

        lines = [f"**Documentação OutSystems indexada** — {total} chunks totais\n"]
        for section, count in sorted(sections.items(), key=lambda x: -x[1]):
            lines.append(f"- `{section}` — {count} chunks")

        return "\n".join(lines)

    except RuntimeError as e:
        return f"❌ {e}"


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    log.info("Iniciando servidor MCP outsystems-docs...")
    mcp.run(transport="stdio")
