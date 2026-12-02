"""Historial de ramas destino de git-pick, por repo (SQLite).

Vive en el directorio de estado del usuario (XDG_STATE_HOME, default
~/.local/state) como xtool/xtool.db. La clave es la raíz del repo
('git rev-parse --show-toplevel'), así cada repo/clon tiene su propio
último destino.
"""

import os
import sqlite3
from contextlib import closing
from pathlib import Path


def db_path() -> Path:
  base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
  return Path(base) / "xtool" / "xtool.db"


def _conectar() -> sqlite3.Connection:
  path = db_path()
  path.parent.mkdir(parents=True, exist_ok=True)
  con = sqlite3.connect(path)
  con.execute(
    """CREATE TABLE IF NOT EXISTS pick_destinos (
         repo     TEXT NOT NULL,
         rama     TEXT NOT NULL,
         usos     INTEGER NOT NULL DEFAULT 1,
         usado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now', 'localtime')),
         PRIMARY KEY (repo, rama)
       )"""
  )
  return con


def registrar(repo: Path, rama: str) -> None:
  """Marca 'rama' como el último destino usado en 'repo'."""
  with closing(_conectar()) as con, con:
    con.execute(
      """INSERT INTO pick_destinos (repo, rama) VALUES (?, ?)
         ON CONFLICT (repo, rama) DO UPDATE
           SET usos = usos + 1, usado_en = strftime('%Y-%m-%d %H:%M:%f', 'now', 'localtime')""",
      (str(repo), rama),
    )


def historial(repo: Path, limite: int = 5) -> list[tuple[str, str, int]]:
  """[(rama, usado_en, usos)] del repo, el más reciente primero."""
  try:
    with closing(_conectar()) as con:
      return con.execute(
        "SELECT rama, usado_en, usos FROM pick_destinos WHERE repo = ? ORDER BY usado_en DESC LIMIT ?",
        (str(repo), limite),
      ).fetchall()
  except sqlite3.Error:
    return []


def olvidar(repo: Path, rama: str) -> bool:
  with closing(_conectar()) as con, con:
    return con.execute("DELETE FROM pick_destinos WHERE repo = ? AND rama = ?", (str(repo), rama)).rowcount > 0
