# outsystems-docs-rag

RAG (Retrieval-Augmented Generation) local sobre a documentação oficial da OutSystems Developer Cloud (ODC), com integração nativa ao Claude via servidor MCP.

## Como funciona

```
764 arquivos .md  →  nomic-embed-text (Ollama)  →  ChromaDB
                                                        ↓
        Pergunta  →  busca semântica  →  Mistral (Ollama)  →  Resposta
```

Tudo roda **localmente**, sem API key nem custos.

## Pré-requisitos

- Python 3.9+ (para ingest/query) e Python 3.10+ (para o servidor MCP)
- [Ollama](https://ollama.com) instalado e rodando

```bash
ollama pull nomic-embed-text   # embeddings
ollama pull mistral            # geração de respostas
```

## Instalação

```bash
git clone https://github.com/SEU_USUARIO/outsystems-docs-rag
cd outsystems-docs-rag

# Criar ambiente virtual
python3 -m venv venv
source venv/bin/activate

# Instalar dependências
pip install -r requirements.txt
```

## Uso

### 1. Indexar os documentos (só precisa rodar uma vez)

```bash
python ingest.py
```

Lê todos os arquivos `.md` em `data_documentacao/src/`, gera embeddings via Ollama e salva no ChromaDB local (`chroma_db/`). Leva alguns minutos na primeira execução.

### 2. Fazer perguntas no terminal

```bash
# Modo interativo
python query.py

# Pergunta direta
python query.py "Como funciona o Mentor Studio?"
```

### 3. Integração com Claude (servidor MCP)

Configure o servidor MCP para que o Claude possa consultar a documentação automaticamente durante conversas:

```bash
python setup_mcp.py
```

Reinicie o Claude desktop. A partir daí, o Claude terá acesso às ferramentas:
- **`search_outsystems_docs`** — busca e responde perguntas com base nos docs
- **`list_outsystems_sections`** — lista as seções indexadas

## Estrutura do projeto

```
outsystems-docs-rag/
├── ingest.py            # Indexa os docs no ChromaDB
├── query.py             # Interface de perguntas no terminal
├── mcp_server.py        # Servidor MCP para o Claude
├── setup_mcp.py         # Configura o MCP no Claude desktop
├── requirements.txt     # Dependências Python
└── data_documentacao/   # Documentação OutSystems (CC BY-NC-ND 4.0)
    └── src/             # 764 arquivos Markdown
```

## Stack

| Componente | Tecnologia |
|---|---|
| Embeddings | `nomic-embed-text` via Ollama |
| Vector store | ChromaDB (persistido localmente) |
| LLM | `mistral` via Ollama |
| Servidor MCP | `mcp` (FastMCP) |

## Manter documentação atualizada

A OutSystems publica atualizações frequentes em [outsystems/docs-odc](https://github.com/outsystems/docs-odc). Use o script `update.py` para sincronizar:

```bash
# Verificar se há atualizações (sem baixar)
python update.py --check-only

# Baixar atualizações e re-indexar (quando houver mudanças)
python update.py

# Forçar re-indexação mesmo sem mudanças
python update.py --force
```

O script salva o hash do último commit sincronizado em `.sync_state` e só re-indexa quando há commits novos, evitando trabalho desnecessário.

## Créditos

A documentação em `data_documentacao/` é originária do repositório [outsystems/docs-odc](https://github.com/outsystems/docs-odc) e está licenciada sob [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/).
