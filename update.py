"""
update.py — Sincroniza a documentação OutSystems e re-indexa o ChromaDB.

Uso:
    python update.py              # verifica e atualiza se houver mudanças
    python update.py --force      # força re-indexação mesmo sem mudanças
    python update.py --check-only # só verifica se há atualizações, não baixa

O script:
  1. Consulta a GitHub API para ver o commit mais recente de outsystems/docs-odc
  2. Compara com o hash salvo em .sync_state
  3. Se houver mudanças, baixa o repositório atualizado
  4. Re-indexa o ChromaDB via ingest.py
"""

import argparse
import json
import subprocess
import sys
import shutil
from datetime import datetime, timezone
from pathlib import Path

import requests

# ── Configuração ──────────────────────────────────────────────────────────────
BASE_DIR       = Path(__file__).parent
DOCS_DIR       = BASE_DIR / "data_documentacao"
SYNC_STATE     = BASE_DIR / ".sync_state"        # guarda o último commit sincronizado
INGEST_SCRIPT  = BASE_DIR / "ingest.py"

GITHUB_REPO    = "outsystems/docs-odc"
GITHUB_API     = f"https://api.github.com/repos/{GITHUB_REPO}/commits/main"
GITHUB_CLONE   = f"https://github.com/{GITHUB_REPO}.git"

HEADERS = {"Accept": "application/vnd.github.v3+json"}   # sem token (repo público)


# ── Helpers ───────────────────────────────────────────────────────────────────

def log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"{ts}  {msg}")


def load_sync_state() -> dict:
    if SYNC_STATE.exists():
        try:
            return json.loads(SYNC_STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_sync_state(commit_sha: str, commit_date: str) -> None:
    state = {
        "last_commit_sha":  commit_sha,
        "last_commit_date": commit_date,
        "synced_at":        datetime.now(timezone.utc).isoformat(),
    }
    SYNC_STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def get_latest_commit() -> tuple:
    """Retorna (sha, date, message) do commit mais recente no repo da OutSystems."""
    log("🔍 Verificando último commit em outsystems/docs-odc...")
    try:
        resp = requests.get(GITHUB_API, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data    = resp.json()
        sha     = data["sha"]
        date    = data["commit"]["committer"]["date"]
        message = data["commit"]["message"].split("\n")[0][:80]
        return sha, date, message
    except requests.exceptions.ConnectionError:
        log("❌ Sem conexão com a internet.")
        sys.exit(1)
    except requests.exceptions.HTTPError as e:
        log(f"❌ Erro na GitHub API: {e}")
        sys.exit(1)


def download_docs() -> None:
    """Baixa o repo outsystems/docs-odc substituindo data_documentacao/."""
    log("📥 Baixando documentação atualizada...")

    tmp_dir = BASE_DIR / "_docs_tmp"

    # Remover diretório temporário se existir
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)

    try:
        subprocess.run(
            ["git", "clone", "--depth=1", "--quiet", GITHUB_CLONE, str(tmp_dir)],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        log(f"❌ Erro ao clonar: {e.stderr.strip()}")
        sys.exit(1)

    # Substituir data_documentacao/ pelo conteúdo novo
    log("🔄 Substituindo data_documentacao/...")
    if DOCS_DIR.exists():
        shutil.rmtree(DOCS_DIR)

    # Mover o conteúdo do clone (ignorando a pasta .git)
    tmp_dir.rename(DOCS_DIR)

    # Remover o .git interno para manter data_documentacao como pasta simples
    git_dir = DOCS_DIR / ".git"
    if git_dir.exists():
        shutil.rmtree(git_dir)

    # Contar arquivos
    md_count = len(list(DOCS_DIR.rglob("*.md")))
    log(f"✅ Download concluído: {md_count} arquivos .md")


def run_ingest() -> None:
    """Executa ingest.py para re-indexar o ChromaDB."""
    log("⚙️  Iniciando re-indexação...")

    # Usar o mesmo Python que está rodando este script
    python = sys.executable

    result = subprocess.run(
        [python, str(INGEST_SCRIPT)],
        cwd=str(BASE_DIR),
    )

    if result.returncode != 0:
        log("❌ ingest.py falhou. Verifique os logs acima.")
        sys.exit(1)

    log("✅ Re-indexação concluída.")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Atualiza docs OutSystems e re-indexa.")
    parser.add_argument("--force",      action="store_true", help="Força re-indexação mesmo sem mudanças")
    parser.add_argument("--check-only", action="store_true", help="Só verifica, não baixa nem indexa")
    args = parser.parse_args()

    print("\n" + "=" * 55)
    print("  🔄 OutSystems Docs — Verificação de Atualizações")
    print("=" * 55 + "\n")

    # Estado atual
    state      = load_sync_state()
    last_sha   = state.get("last_commit_sha", "")
    last_date  = state.get("last_commit_date", "nunca")
    synced_at  = state.get("synced_at", "nunca")

    log(f"📌 Última sync:   {synced_at}")
    log(f"📌 Último commit: {last_date[:10] if last_date != 'nunca' else 'nunca'}")
    print()

    # Verificar último commit remoto
    latest_sha, latest_date, latest_msg = get_latest_commit()
    log(f"🌐 Commit remoto: {latest_date[:10]}  —  {latest_msg}")

    has_updates = latest_sha != last_sha

    if not has_updates and not args.force:
        log("\n✅ Documentação já está atualizada. Nada a fazer.")
        print()
        return

    if has_updates:
        log(f"\n🆕 Novo(s) commit(s) detectado(s)!")
    elif args.force:
        log("\n⚡ --force ativo: re-indexando mesmo sem mudanças.")

    if args.check_only:
        log("   (--check-only: encerrando sem baixar)")
        print()
        return

    print()

    # Baixar e re-indexar
    download_docs()
    print()
    run_ingest()

    # Salvar novo estado
    save_sync_state(latest_sha, latest_date)

    print()
    print("=" * 55)
    print("  ✅ Sync concluído com sucesso!")
    print(f"     Commit: {latest_sha[:12]}  ({latest_date[:10]})")
    print("=" * 55 + "\n")


if __name__ == "__main__":
    main()
