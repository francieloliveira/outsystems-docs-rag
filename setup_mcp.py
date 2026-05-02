"""
setup_mcp.py — Cria venv compatível e configura o servidor MCP no Claude.

Uso:
    python3 setup_mcp.py

O que faz:
  1. Localiza Python 3.10+ disponível no sistema
  2. Cria venv_mcp/ com esse Python
  3. Instala mcp, chromadb e requests
  4. Atualiza claude_desktop_config.json
  5. Instrui a reiniciar o Claude
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

# ── Caminhos ──────────────────────────────────────────────────────────────────
HOME          = Path.home()
PROJECT_DIR   = Path(__file__).parent
VENV_MCP      = PROJECT_DIR / "venv_mcp"
MCP_SERVER    = PROJECT_DIR / "mcp_server.py"
CLAUDE_CONFIG = HOME / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
SERVER_NAME   = "outsystems-docs"

# Pacotes necessários no venv_mcp (mínimo possível)
PACKAGES = ["mcp", "chromadb", "requests", "pyyaml"]

# Python 3.10+ candidatos (em ordem de preferência)
PYTHON_CANDIDATES = [
    "python3.13", "python3.12", "python3.11", "python3.10",
    "/opt/homebrew/bin/python3.13",
    "/opt/homebrew/bin/python3.12",
    "/opt/homebrew/bin/python3.11",
    "/opt/homebrew/bin/python3.10",
]


def find_python310():
    """Localiza o primeiro Python 3.10+ disponível no sistema."""
    for candidate in PYTHON_CANDIDATES:
        python = shutil.which(candidate) or (Path(candidate).exists() and candidate)
        if not python:
            continue
        try:
            out = subprocess.check_output(
                [python, "-c", "import sys; print(sys.version_info[:2])"],
                stderr=subprocess.DEVNULL, text=True
            ).strip()
            major, minor = eval(out)
            if major == 3 and minor >= 10:
                print(f"   ✅ Encontrado: {python} (Python {major}.{minor})")
                return str(python)
        except Exception:
            continue
    return None


def create_venv(python: str) -> Path:
    """Cria o venv_mcp com o Python informado."""
    if VENV_MCP.exists():
        print(f"   ♻️  venv_mcp já existe — recriando...")
        shutil.rmtree(VENV_MCP)

    subprocess.check_call([python, "-m", "venv", str(VENV_MCP)])
    print(f"   ✅ venv criado em: {VENV_MCP}")

    pip = VENV_MCP / "bin" / "pip"
    return pip


def install_packages(pip: Path) -> None:
    """Instala os pacotes necessários no venv_mcp."""
    print(f"   Instalando: {', '.join(PACKAGES)}")
    subprocess.check_call(
        [str(pip), "install", "--quiet", "--upgrade", "pip"] + PACKAGES
    )
    print(f"   ✅ Pacotes instalados.")


def update_claude_config(python_path: str) -> None:
    """Atualiza o claude_desktop_config.json com o novo servidor MCP."""
    CLAUDE_CONFIG.parent.mkdir(parents=True, exist_ok=True)

    config = {}
    if CLAUDE_CONFIG.exists():
        try:
            config = json.loads(CLAUDE_CONFIG.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print("   ⚠️  Config com JSON inválido — criando do zero.")

    config.setdefault("mcpServers", {})[SERVER_NAME] = {
        "command": python_path,
        "args": [str(MCP_SERVER)],
        "env": {}
    }

    CLAUDE_CONFIG.write_text(
        json.dumps(config, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )
    print(f"   ✅ claude_desktop_config.json atualizado.")


def main():
    print("\n🔧 Setup do servidor MCP — outsystems-docs\n")

    # 1. Localizar Python 3.10+
    print("1️⃣  Procurando Python 3.10+ no sistema...")
    python = find_python310()
    if not python:
        print("\n❌ Nenhum Python 3.10+ encontrado.")
        print("   Instale com: brew install python@3.11")
        sys.exit(1)

    # 2. Criar venv_mcp
    print("\n2️⃣  Criando ambiente virtual venv_mcp...")
    pip = create_venv(python)

    # 3. Instalar pacotes
    print("\n3️⃣  Instalando dependências MCP...")
    install_packages(pip)

    # 4. Configurar Claude
    venv_python = str(VENV_MCP / "bin" / "python3")
    print("\n4️⃣  Configurando Claude desktop...")
    update_claude_config(venv_python)

    # 5. Instruções finais
    print("\n" + "━" * 52)
    print("✅  TUDO PRONTO!\n")
    print("🔄  Reinicie o Claude desktop agora.")
    print("    Após reiniciar, procure o ícone 🔌 na interface.")
    print("\n📋  Ferramentas disponíveis no Claude:")
    print("    • search_outsystems_docs")
    print("    • list_outsystems_sections")
    print("━" * 52 + "\n")


if __name__ == "__main__":
    main()
