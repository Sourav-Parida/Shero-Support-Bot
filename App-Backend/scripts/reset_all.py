"""Remove the local SQLite database and Chroma FAQ store so they can be initialized from scratch."""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from shero_backend.config.settings import CHROMA_DIR, DATABASE_PATH


def reset_all(db_path=DATABASE_PATH, chroma_dir=CHROMA_DIR):
    """Remove the app database and Chroma FAQ store."""
    db_path = Path(db_path)
    paths = [db_path]
    for suffix in ("-wal", "-shm", "-journal"):
        paths.append(Path(f"{db_path}{suffix}"))
    removed_db = False
    for path in paths:
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        print(f"Removed {path}")
        removed_db = True
    if not removed_db:
        print(f"Database does not exist: {db_path}")

    chroma_path = Path(chroma_dir)
    if chroma_path.exists():
        shutil.rmtree(chroma_path)
        print(f"Removed {chroma_path}")
    else:
        print(f"Chroma directory does not exist: {chroma_path}")

    print("Reset complete. Run ingest_all.py to reload seed data and initialize the schema.")


if __name__ == "__main__":
    reset_all()
