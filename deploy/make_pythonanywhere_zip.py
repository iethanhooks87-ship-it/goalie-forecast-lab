"""Build the file you upload to PythonAnywhere.

    python deploy/make_pythonanywhere_zip.py          -> goalie_site_upload.zip (whole website + database)

Run it from the project folder on your own computer, after `fit_model` has finished.
It leaves out what the website doesn't need: raw downloads, saved model files, git history and caches.
"""
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "goalie_site_upload.zip"
SKIP_DIRS = {".git", "__pycache__", "staticfiles", "raw", "model", "deploy_out", ".venv", "venv", "env"}
SKIP_FILES = {OUT.name, ".DS_Store"}
SKIP_SUFFIXES = {".pyc", ".log", ".zip", ".nc"}


def main():
    db = ROOT / "db.sqlite3"
    if not db.exists():
        sys.exit("No db.sqlite3 found. Run fetch_data, load_contracts and fit_model first.")
    con = sqlite3.connect(db)
    runs = con.execute("select count(*) from goalies_modelrun where label='main' and is_current=1").fetchone()[0]
    con.close()
    if not runs:
        sys.exit("The database has no finished model run. Run `python manage.py fit_model` first.")

    n = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(ROOT.rglob("*")):
            rel = p.relative_to(ROOT)
            if p.is_dir() or any(part in SKIP_DIRS for part in rel.parts[:-1]):
                continue
            if p.name in SKIP_FILES or p.suffix in SKIP_SUFFIXES or rel.parts[0] == "docs":
                continue
            z.write(p, Path("goalie_platform") / rel)
            n += 1
    print(f"Made {OUT.name}: {n} files, {OUT.stat().st_size / 1e6:.1f} MB. Upload it on PythonAnywhere's Files tab.")


if __name__ == "__main__":
    main()
