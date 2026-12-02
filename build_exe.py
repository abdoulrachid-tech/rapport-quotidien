"""Construit l'exécutable : python build_exe.py
Windows -> dist/RapportQuotidien/RapportQuotidien.exe (dossier à copier tel quel) ; Linux/Mac -> binaire équivalent.
Prérequis : pip install -r requirements-build.txt (PyInstaller)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEP = os.pathsep  # ';' sous Windows, ':' ailleurs
NAME = "RapportQuotidien"


def main() -> None:
    cmd = [sys.executable, "-m", "PyInstaller", "launcher.py", "--name", NAME, "--noconfirm", "--clean", "--onedir",
           "--recursive-copy-metadata", "streamlit", "--collect-all", "streamlit", "--collect-all", "plotly",
           "--collect-data", "reportlab", "--collect-submodules", "google.genai", "--collect-data", "matplotlib",
           "--add-data", f"app.py{SEP}.", "--add-data", f"config.yaml{SEP}.",
           "--add-data", f"src/generation/prompts{SEP}src/generation/prompts",
           "--add-data", f"src/export/templates{SEP}src/export/templates",
           "--hidden-import", "src.history", "--hidden-import", "src.storage.db", "--hidden-import", "sqlite3"]
    subprocess.run(cmd, cwd=ROOT, check=True)
    dist = ROOT / "dist" / NAME
    # Fichiers modifiables à côté de l'exécutable (lus par src/config.py via ROOT)
    for f in ("config.yaml", ".env.example", "README.md", "Rapport_quotidien.bat", "Planifier_rapport_quotidien.bat"):
        shutil.copy(ROOT / f, dist / f)
    if not (dist / ".env").exists():
        shutil.copy(ROOT / ".env.example", dist / ".env")
    shutil.copytree(ROOT / "docs", dist / "docs", dirs_exist_ok=True)
    shutil.copytree(ROOT / ".streamlit", dist / ".streamlit", dirs_exist_ok=True)  # thème clair lisible
    for d in ("data/raw", "data/references", "reports", "logs"):
        (dist / d).mkdir(parents=True, exist_ok=True)
    (dist / "LISEZMOI.txt").write_text(
        "1. Renseignez .env (GITHUB_TOKEN, GEMINI_API_KEY, ANON_SALT) : facultatif pour la démo hors-ligne.\n"
        f"2. Double-cliquez sur {NAME}.exe : l'interface s'ouvre dans le navigateur (http://localhost:8501).\n"
        "3. Rapports : dossier reports/ ; historique de toutes les exécutions et des notes : data/historique.db.\n"
        "4. Rapport automatique chaque matin : double-cliquez sur Planifier_rapport_quotidien.bat.\n"
        f"Ligne de commande (cmd, dans ce dossier) : {NAME}.exe --help\n"
        f"  {NAME}.exe run --days 7 --mode both | {NAME}.exe hist runs | {NAME}.exe eval --rate A | {NAME}.exe progres\n",
        encoding="utf-8")
    print(f"\nExécutable prêt : {dist}")


if __name__ == "__main__":
    main()
