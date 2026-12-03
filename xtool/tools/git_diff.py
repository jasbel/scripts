#!/usr/bin/env python3
"""Genera un mensaje de commit Conventional Commits con IA a partir del diff staged.

Uso:
  xtool git-diff
  xtool git-diff --commit <id>
  xtool git-diff --commit-push
  xtool git-diff -y            # forma corta de --commit-push
  xtool git-diff --include-excluded   # incluye json, yaml, .gitignore, test.py
  xtool git-diff -a            # forma corta de --include-excluded

Requisitos:
  - Estar en un repo git con cambios staged (git add), o usar --commit <id>
  - TOKEN_AI en el .env del proyecto o del arsenal

Con --commit <id> se toma el diff de ese commit (git show) en lugar del diff
staged y se genera una descripción alternativa de sus cambios. El id admite
hash, HEAD~1, rama, etc. (todo lo que resuelva git).

El diff se limita a 1M de caracteres: se excluyen lockfiles, binarios y
generados y, si aun así supera el límite, se trunca por archivo dejando un
resumen de lo omitido.

Por defecto no se analizan *.json, *.yaml/*.yml, .gitignore ni test.py.
Con --include-excluded (o -a) se incluyen; útil cuando el staged solo toca
esos archivos. El filtrado de lockfiles, binarios y generados se mantiene,
salvo que deje el diff vacío (entonces se analiza todo).

Convención del equipo (ramas y commits en inglés, minúsculas, números y '-'):
  commit: <tipo>(<ámbito>): [<id>] <descripción>   ([<id>] solo si hay ID de tarea)
          tipos: feat|fix|security|refactor|perf|test|docs|build|ci|chore|style
          descripción en imperativo (add, fix, remove), empieza en minúscula,
          sin punto final y cabecera generada de 72 caracteres como máximo;
          con el prefijo [<id>] añadido, 72+8 como máximo (si se pasa, se
          recorta por palabras). Solo la cabecera va en inglés: de la tercera línea al final van bullets
          '* ' en español (voz pasiva), como antes.
  rama:   <tipo>/issue-<id>/<descripcion-corta>
          tipos: feature|fix|hotfix|refactor|security|docs|test|chore
          p. ej. fix/issue-45315/newsletter-spam-validation

Si la rama lleva el ID de la tarea la cabecera lo incluye entre corchetes
tras los dos puntos (fix(api): [45315] validate input, contando para el
límite de 72+8), el commit termina con 'Refs: #<id>' y se
sugiere el título del merge request ([FIX] #45315 - Validate ...). El ID se
saca también de ramas viejas que no siguen la convención: prefijo conocido
(feat-123, issue/45, hotfix-789, feature_1012, ...) o, si no, cualquier
número de 3+ dígitos como segmento (feature/login-45315, 45315-newsletter).

Se valida la rama actual: si no sigue la convención, es genérica (changes,
fixes, test, update...) o es protegida (production) se avisa y se propone
un nombre con el comando 'git branch -m' para renombrarla. Las ramas
principales (main, master, pre) no se validan.
Es solo un aviso: no bloquea el commit ni el push de -y.

Con --commit-push (o su forma corta -y), además de generar el mensaje se
commitea el diff staged
con él y se pushea: a su upstream si la rama ya lo tiene, o con
'git push -u origin <rama>' si es el primer push. Entre el commit y el
push se hace 'git pull --no-rebase --no-edit' para incorporar el trabajo
remoto y no pisar el de los compañeros (el pull va tras el commit porque
git se niega a mergear con cambios staged): si el merge sale limpio se
pushea, y solo si termina en conflicto NO se pushea — el commit queda en
local y el conflicto se resuelve a mano. Incompatible con --commit <id>
(ahí no hay staged que commitear).

El commit ganador se copia al portapapeles (solo sin --commit-push, cuando
aún hay que commitear a mano).

En --commit-push, si el flujo se corta antes del push (fallo del commit,
conflicto en el pull o push fallido), la descripción generada se copia
al portapapeles y se guarda además en .git/XTOOL_COMMIT.msg (la
'papelera'), para reutilizarla al resolver el conflicto sin regenerarla.
"""

import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from typing import Any, Dict, List, Optional, cast

from zai import ZaiClient

from xtool.env_local import load_env

load_env()


class ChatCompletionChunk:
  id: Optional[str] = None
  # choices: List[Choice]
  choices: List[Any]
  created: Optional[int] = None
  model: Optional[str] = None
  usage: Optional[Any] = None
  extra_json: Dict[str, Any]


client = ZaiClient(api_key=os.getenv("TOKEN_AI"), base_url="https://api.z.ai/api/coding/paas/v4/")

MODELS = [
  # Carrera en paralelo: se lanzan todos y gana el primero con respuesta válida
  "glm-5-turbo",
  "glm-5.3-flash",
]

PRICING_USD_PER_1M = {
  # ── Free tier
  "glm-4.5-flash": {"input": 0, "output": 0},
  "glm-4.7-flash": {"input": 0, "output": 0},
  "glm-4.6v-flash": {"input": 0, "output": 0},
  # ── Premium / Flagship
  "glm-5.1": {"input": 1.4, "output": 4.4},
  "glm-5": {"input": 1.0, "output": 3.2},
  "glm-5-turbo": {"input": 1.2, "output": 4.0},
  "glm-5v-turbo": {"input": 1.2, "output": 4.0},
  "glm-4.5-x": {"input": 2.2, "output": 8.9},
  # ── Mid-tier
  "glm-4.7": {"input": 0.6, "output": 2.2},
  "glm-4.6": {"input": 0.6, "output": 2.2},
  "glm-4.5": {"input": 0.6, "output": 2.2},
  "glm-4.5-airx": {"input": 1.1, "output": 4.5},
  # ── Budget
  "glm-4.5-air": {"input": 0.2, "output": 1.1},
  "glm-4.7-flashx": {"input": 0.07, "output": 0.4},
  "glm-4-32b": {"input": 0.1, "output": 0.1},
  # ── Vision / OCR
  "glm-4.6v": {"input": 0.3, "output": 0.9},
  "glm-4.5v": {"input": 0.6, "output": 1.8},
  "glm-ocr": {"input": 0.03, "output": 0.03},
  # ── Next level
  "glm-5.3-flash": {"input": 0.15, "output": 0.5},
  "glm-5.2": {"input": 1.4, "output": 4.4},
}

VALID_TYPES = ["feat", "fix", "security", "refactor", "perf", "test", "docs", "build", "ci", "chore", "style"]
BRANCH_TYPES = ["feature", "fix", "hotfix", "refactor", "security", "docs", "test", "chore"]
# Ramas principales: no tienen que seguir la convención de nombre (no se avisa)
MAIN_BRANCHES = {"main", "master", "pre"}
PROTECTED_BRANCHES = {"production"}
GENERIC_WORDS = {"changes", "change", "fixes", "fix", "test", "tests", "update", "updates", "wip", "misc", "temp", "tmp", "final"}
# Tipo de commit -> tipo de rama sugerido
COMMIT_TO_BRANCH_TYPE = {
  "feat": "feature", "fix": "fix", "security": "security", "refactor": "refactor", "perf": "refactor",
  "test": "test", "docs": "docs", "build": "chore", "ci": "chore", "chore": "chore", "style": "chore",
}
# Límite de la cabecera que escribe el modelo (sin el prefijo [<id>])
HEADER_GEN_MAX = 72
# Límite de la cabecera final, tras añadir '[<id>] ' (8 caracteres con un ID de 5 dígitos)
HEADER_MAX = 72+8
# El ID de tarea opcional ([45315]) va tras los dos puntos y no forma parte de la descripción
HEADER_RE = re.compile(rf"^({'|'.join(VALID_TYPES)})\(([a-z0-9]+(?:[-/][a-z0-9]+)*)\): (?:\[\d+\] )?(\S.*)$")

SYSTEM_PROMPT = """
Genera un mensaje de commit Conventional Commits a partir del diff.

Responde únicamente con el commit, sin explicaciones, sin bloques de código ni comillas.

Formato:

<type>(<scope>): <description>

* <Descripción en español>.

Reglas de la PRIMERA LÍNEA (cabecera), SIEMPRE EN INGLÉS:
- type: feat|fix|security|refactor|perf|test|docs|build|ci|chore|style
- scope: módulo/área tocada, solo minúsculas, números y "-" (p. ej. mailchimp, api, git-diff).
- description: en inglés, modo imperativo (add, fix, remove, validate...), empieza en minúscula,
  sin punto final, sin acentos; la línea completa debe tener como máximo 72 caracteres.
  Sé específico; nunca "changes", "fixes", "update", "wip", "final" ni "fix bug".
  Ejemplo: fix(mailchimp): validate newsletter subscription requests

Reglas de la DESCRIPCIÓN (de la tercera línea al final), SIEMPRE EN ESPAÑOL:
- Deja una línea en blanco entre la cabecera y las descripciones.
- Una o más líneas (máximo 7) que empiezan con "* ", en español, voz pasiva ("Se + pretérito"),
  empiezan con mayúscula y terminan con punto. Explica qué problema había, la causa y la solución
  cuando aplique.

Reglas generales:
- Nunca incluyas nombres de personas, credenciales, emails ni datos de clientes.
- No añadas footers "Refs:", "Closes" ni "Fixes"; se agregan automáticamente.
- Describe un único cambio lógico; no inventes cambios, resume solo lo detectado en el diff.
- Ignora cambios de archivos .json, .yml y .gitignore.
"""


# Nivel de razonamiento del modelo: low | high | max (la API usa max por defecto)
MODEL_VARIANT = "low"

MAX_DIFF_CHARS = 1_000_000
MIN_CHUNK_CHARS = 5_000
TAIL_MAX_LINES = 40
MARKER_RESERVE = 256

GIT_DIFF_FLAGS = [
  "-U1",
  "--diff-algorithm=histogram",
  "--indent-heuristic",
  "--ignore-cr-at-eol",
  "--ignore-blank-lines",
  "--find-renames=50%",
  "--ignore-submodules=all",
  "--no-ext-diff",
  "--no-color",
]

ORIGINAL_EXCLUDES = [
  ":(exclude)*.yaml",
  ":(exclude)*.yml",
  ":(exclude)*.json",
  ":(exclude).gitignore",
  # ":(exclude)git_diff.ts",
  # ":(exclude)*/git_diff.ts",
  # ":(exclude)git_diff.py",
  # ":(exclude)*/git_diff.py",
  ":(exclude)test.py",
  ":(exclude)*/test.py",
]

# Rama según la convención: <tipo>/issue-<id>/<descripcion-corta>
BRANCH_RE = re.compile(rf"^({'|'.join(BRANCH_TYPES)})/issue-(\d+)/([a-z0-9]+(?:-[a-z0-9]+)*)$")
# Ramas viejas (no siguen la convención) de las que aún hay que sacar el ID de la tarea:
# 1) prefijo conocido + ID: feat-123, issue/45, hotfix-789, dev-101, feature_1012, fix/issue-77...
BRANCH_ID_RE = re.compile(
  r"^(?:feat|feature|issue|fix|bug|bugfix|hotfix|task|story|dev|pre|refactor|security|docs|test|chore)[/_-](?:issue[/_-]?)?#?(\d+)",
  re.I,
)
# 2) respaldo: cualquier número de 3+ dígitos como segmento de la rama
#    (feature/login-45315, 45315-newsletter, odoo/45315/fix-x, ...)
BRANCH_ID_FALLBACK_RE = re.compile(r"(?:^|[/_#-])(\d{3,})(?=$|[/_-])")

BASE_EXCLUDE_PATTERNS = [
  r"\.lock$",
  r"\.sum$",
  r"(^|/)vendor/",
  r"(^|/)target/",
  r"(^|/)out/",
  r"(^|/)\.next/",
  r"(^|/)\.nuxt/",
  r"(^|/)\.output/",
  r"(^|/)node_modules/",
  r"(^|/)__pycache__/",
  r"\.pyc$",
  r"\.min\.js$",
  r"\.min\.css$",
  r"\.map$",
  r"\.snap$",
  r"(^|/)__snapshots__/",
  r"_pb2\.py$",
  r"\.pb\.go$",
  r"\.generated\.",
  r"\.(png|jpe?g|gif|webp|ico|pdf|zip|woff2?|ttf|mp4)$",
  r"\.(csv|tsv|xlsx)$",
  r"(^|/)\.idea/",
  r"(^|/)\.vscode/",
  r"(^|/)\.DS_Store$",
  r"\.swp$",
]

ROUND1_EXCLUDE_PATTERNS = [r"\.md$", r"^package[^/]*\.json$", r"(^|/)build/", r"(^|/)dist/"]
CSS_EXCLUDE_PATTERN = r"\.css$"
SCSS_PATTERN = r"\.scss$"

BASE_EXCLUDE_RE = [re.compile(p) for p in BASE_EXCLUDE_PATTERNS]
ROUND1_EXCLUDE_RE = [re.compile(p) for p in ROUND1_EXCLUDE_PATTERNS]
CSS_EXCLUDE_RE = [re.compile(CSS_EXCLUDE_PATTERN)]
SCSS_RE = re.compile(SCSS_PATTERN)


def _copy_windows(texto):
  ctypes = __import__("ctypes")
  from ctypes import wintypes

  CF_UNICODETEXT = 13
  GMEM_MOVEABLE = 0x0002

  kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
  user32 = ctypes.WinDLL("user32", use_last_error=True)

  kernel32.GlobalAlloc.restype = ctypes.c_void_p
  kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
  kernel32.GlobalLock.restype = ctypes.c_void_p
  kernel32.GlobalLock.argtypes = (ctypes.c_void_p,)
  kernel32.GlobalUnlock.argtypes = (ctypes.c_void_p,)
  kernel32.GlobalFree.restype = ctypes.c_void_p
  kernel32.GlobalFree.argtypes = (ctypes.c_void_p,)
  user32.SetClipboardData.restype = ctypes.c_void_p
  user32.SetClipboardData.argtypes = (wintypes.UINT, ctypes.c_void_p)

  data = ctypes.create_unicode_buffer(texto + "\0")
  size = ctypes.sizeof(data)

  h_global = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
  if not h_global:
    return False
  locked = kernel32.GlobalLock(h_global)
  if not locked:
    kernel32.GlobalFree(h_global)
    return False
  ctypes.memmove(locked, data, size)
  kernel32.GlobalUnlock(h_global)

  if not user32.OpenClipboard(None):
    kernel32.GlobalFree(h_global)
    return False
  try:
    user32.EmptyClipboard()
    if user32.SetClipboardData(CF_UNICODETEXT, h_global):
      return True
    kernel32.GlobalFree(h_global)
    return False
  finally:
    user32.CloseClipboard()


def copy_to_clipboard(texto):
  """Copia texto al portapapeles compatible con Ubuntu, macOS y Windows."""
  try:
    system = platform.system()
    submethod = ""

    if system == "Linux":
      if shutil.which("xclip"):
        subprocess.run(["xclip", "-selection", "clipboard"], input=texto.encode("utf-8"), check=True)
        submethod = "(xclip)"
      elif shutil.which("xsel"):
        subprocess.run(["xsel", "--clipboard", "--input"], input=texto.encode("utf-8"), check=True)
        submethod = "(xsel)"
      else:
        print("Error: No se encontró xclip ni xsel. Instala con: sudo apt install xclip")
    elif system == "Darwin":
      subprocess.run(["pbcopy"], input=texto.encode("utf-8"), check=True)
      submethod = "(pbcopy)"
    elif system == "Windows":
      if _copy_windows(texto):
        submethod = "(win32)"
      else:
        print("Error: No se pudo acceder al portapapeles de Windows")
    else:
      print(f"Error: Sistema operativo no soportado: {system}")

    if submethod:
      # output = f"Copiado a portapapeles {submethod}\n===========\n\n{texto}\n\n===========\n"
      output = f"Copiado a portapapeles {submethod}"
      print(output)

    return submethod or False

  except subprocess.CalledProcessError as e:
    print(f"Error al copiar al portapapeles: {e}")
    return False
  except Exception as e:
    print(f"Error inesperado: {e}")
    return False


def _clean_path(raw):
  p = raw.strip().strip('"')
  if p.startswith(("a/", "b/")):
    return p[2:]
  return p


def _chunk_path(lines):
  fallback = None
  for line in lines[:12]:
    s = line.rstrip("\n")
    if s.startswith("+++ "):
      p = _clean_path(s[4:])
      if p != "/dev/null":
        return p
    elif s.startswith("--- "):
      p = _clean_path(s[4:])
      if p != "/dev/null":
        fallback = p
    elif s.startswith("rename to "):
      fallback = s[10:].strip().strip('"')
  if fallback is None and lines:
    header = lines[0].rstrip("\n")
    if header.startswith("diff --git "):
      rest = header[11:]
      m = re.match(r'^"a/(.+)"\s+"b/(.+)"$', rest)
      if not m:
        m = re.match(r"^a/(.+) b/(.+)$", rest)
      if m:
        return m.group(2)
  return fallback


def _split_chunks(diff_text):
  chunks = []
  current = None
  for line in diff_text.splitlines(keepends=True):
    if line.startswith("diff --git "):
      if current:
        chunks.append(current)
      current = {"lines": [line], "text": "", "path": None}
    elif current is not None:
      current["lines"].append(line)
  if current:
    chunks.append(current)
  for c in chunks:
    c["text"] = "".join(c["lines"])
    c["path"] = _chunk_path(c["lines"])
  return chunks


def _match_any(path, regexes):
  return any(r.search(path) for r in regexes)


def _partition(chunks, regexes):
  keep, dropped = [], []
  for c in chunks:
    if c["path"] and _match_any(c["path"], regexes):
      dropped.append(c)
    else:
      keep.append(c)
  return keep, dropped


def _truncate_chunk(chunk, budget):
  used = 0
  out = []
  for i, line in enumerate(chunk["lines"]):
    if i > 0 and used + len(line) > budget:
      break
    out.append(line)
    used += len(line)
  omitted = len(chunk["text"]) - used
  if omitted > 0:
    out.append(f"\n[... diff truncado: {omitted} de {len(chunk['text'])} chars omitidos en {chunk['path'] or 'archivo'} ...]\n")
  return "".join(out), omitted


def _fit_chunks(chunks, budget):
  full, big = [], []
  total = 0
  for c in chunks:
    if total + len(c["text"]) <= budget:
      full.append(c)
      total += len(c["text"])
    else:
      big.append(c)
  truncated, omitted = [], []
  for c in big:
    avail = budget - total
    if avail < MIN_CHUNK_CHARS:
      omitted.append(c)
      continue
    text, om = _truncate_chunk(c, avail - MARKER_RESERVE)
    truncated.append({"path": c["path"], "omitted": om, "text": text, "kept": len(text), "total": len(c["text"])})
    total += len(text)
  return full, truncated, omitted


def _pathspec_excludes(include_excluded=False):
  return [] if include_excluded else ORIGINAL_EXCLUDES


def _compact_stats(paths, commit_id=None, include_excluded=False):
  if not paths:
    return []
  excludes = _pathspec_excludes(include_excluded)
  if commit_id:
    cmd = ["git", "show", "--format=", "--compact-summary", commit_id, "--", ".", *excludes]
  else:
    cmd = ["git", "diff", "--cached", "--compact-summary", "--", ".", *excludes]
  try:
    proc = subprocess.run(
      cmd,
      capture_output=True,
      text=True,
      encoding="utf-8",
      errors="replace",
    )
  except Exception:
    return []
  if proc.returncode != 0:
    return []
  stats = {}
  for line in proc.stdout.splitlines():
    if " | " not in line:
      continue
    raw = line.split(" | ")[0].strip()
    p = re.sub(r"\s*\([^)]*\)$", "", raw)
    stats[p] = line
  return [stats[p] for p in paths if p in stats]


def _build_tail(paths, commit_id=None, include_excluded=False):
  lines = _compact_stats([p for p in paths if p], commit_id, include_excluded)
  if not lines:
    return ""
  shown = lines[:TAIL_MAX_LINES]
  tail = "[Resumen de archivos excluidos o truncados del diff:]\n" + "\n".join(shown)
  if len(lines) > TAIL_MAX_LINES:
    tail += f"\n[+ {len(lines) - TAIL_MAX_LINES} archivos más]"
  return "\n" + tail + "\n"


def _fmt_size(n):
  if n >= 1_048_576:
    return f"{n / 1_048_576:.2f} MB"
  if n >= 1024:
    return f"{n / 1024:.1f} KB"
  return f"{n} B"


def _fmt_thousands(n):
  return f"{n:,}".replace(",", ".")


def _add_stage(stages, label, before, after, files_before, files_after, dropped, truncated=None):
  stages.append({
    "label": label,
    "before": before,
    "after": after,
    "files_before": files_before,
    "files_after": files_after,
    "dropped": [(c["path"], len(c["text"])) for c in dropped],
    "truncated": truncated or [],
  })


def get_git_diff(commit_id=None, include_excluded=False):
  """Obtiene el diff a analizar: del commit dado (git show) o del staged."""
  meta = {
    "error": None,
    "empty_reason": None,
    "original_chars": 0,
    "command": "",
    "raw_files": 0,
    "rounds": [],
    "retry": False,
    "excluded_files": [],
    "truncated_files": [],
    "omitted_files": [],
    "stages": [],
    "tail_chars": 0,
  }
  excludes = _pathspec_excludes(include_excluded)
  if commit_id:
    # --format= suprime el mensaje original: solo interesa el diff
    cmd = ["git", "show", "--format=", *GIT_DIFF_FLAGS, commit_id, "--", ".", *excludes]
  else:
    cmd = ["git", "diff", "--cached", *GIT_DIFF_FLAGS, "--", ".", *excludes]
  meta["command"] = " ".join(cmd)
  try:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
  except Exception as e:
    meta["error"] = f"No se pudo ejecutar git: {e}"
    return None, meta

  if proc.returncode != 0:
    meta["error"] = f"git diff falló ({proc.returncode}): {proc.stderr.strip()}"
    return None, meta

  raw = proc.stdout
  meta["original_chars"] = len(raw)

  if not raw.strip():
    if commit_id:
      check = subprocess.run(
        ["git", "show", "--format=", "--name-only", commit_id],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
      )
      meta["empty_reason"] = "all_excluded" if (check.returncode == 0 and check.stdout.strip()) else "empty_commit"
    else:
      check = subprocess.run(["git", "diff", "--cached", "--name-only"], capture_output=True, text=True, encoding="utf-8", errors="replace")
      meta["empty_reason"] = "all_excluded" if (check.returncode == 0 and check.stdout.strip()) else "no_staged"
    return None, meta

  chunks = _split_chunks(raw)
  meta["raw_files"] = len(chunks)
  stages = []

  keep, dropped = _partition(chunks, BASE_EXCLUDE_RE)
  meta["excluded_files"] = [c["path"] for c in dropped]
  total = sum(len(c["text"]) for c in keep)
  _add_stage(stages, "base: lockfiles, binarios, generados, build, IDE/OS", meta["original_chars"], total, len(chunks), len(keep), dropped)
  rounds = []

  if keep and total > MAX_DIFF_CHARS:
    kept1, drop1 = _partition(keep, ROUND1_EXCLUDE_RE)
    if kept1:
      rounds.append(1)
      after1 = sum(len(c["text"]) for c in kept1)
      _add_stage(stages, "ronda 1: *.md, package*.json, build/, dist/", total, after1, len(keep), len(kept1), drop1)
      meta["excluded_files"] += [c["path"] for c in drop1]
      keep = kept1
      total = after1
      if total > MAX_DIFF_CHARS and any(c["path"] and SCSS_RE.search(c["path"]) for c in keep):
        kept2, drop2 = _partition(keep, CSS_EXCLUDE_RE)
        if kept2:
          rounds.append(2)
          after2 = sum(len(c["text"]) for c in kept2)
          _add_stage(stages, "ronda 2: *.css (cambios .scss detectados)", total, after2, len(keep), len(kept2), drop2)
          meta["excluded_files"] += [c["path"] for c in drop2]
          keep = kept2
          total = after2

  if not keep:
    meta["retry"] = True
    meta["excluded_files"] = []
    keep = chunks
    total = sum(len(c["text"]) for c in chunks)
    _add_stage(stages, "reintento: exclusiones desactivadas (el filtrado eliminó todos los archivos)", meta["original_chars"], total, len(chunks), len(chunks), [])

  if total > MAX_DIFF_CHARS:
    rounds.append(3)
    pre_tail = _build_tail(meta["excluded_files"], commit_id, include_excluded)
    full, truncated, omitted = _fit_chunks(keep, MAX_DIFF_CHARS - len(pre_tail) - MARKER_RESERVE)
    body = sum(len(c["text"]) for c in full) + sum(len(t["text"]) for t in truncated)
    _add_stage(
      stages,
      "ronda 3: truncado por archivo",
      total,
      body,
      len(keep),
      len(full) + len(truncated),
      omitted,
      truncated=[{"path": t["path"], "kept": t["kept"], "total": t["total"], "omitted": t["omitted"]} for t in truncated],
    )
  else:
    full, truncated, omitted = keep, [], []

  meta["rounds"] = rounds
  meta["truncated_files"] = [{"path": t["path"], "omitted": t["omitted"], "kept": t["kept"], "total": t["total"]} for t in truncated]
  meta["omitted_files"] = [c["path"] for c in omitted]

  tail = ""
  tail_paths = list(meta["excluded_files"]) + list(meta["omitted_files"]) + [t["path"] for t in truncated]
  if tail_paths:
    tail = _build_tail(tail_paths, commit_id, include_excluded)

  final = "".join([c["text"] for c in full] + [t["text"] for t in truncated]) + tail
  while len(final) > MAX_DIFF_CHARS and "\n" in tail:
    tail = tail[: tail.rfind("\n")]
    final = "".join([c["text"] for c in full] + [t["text"] for t in truncated]) + tail
  meta["tail_chars"] = len(tail)
  meta["stages"] = stages

  return final, meta


def parse_response(respuesta):
  match = re.search(r"^\s*-{3}RESUMEN-{3}\s*$", respuesta, re.MULTILINE)
  if not match:
    return respuesta.strip(), ""
  commit = respuesta[: match.start()].strip()
  summary = respuesta[match.end() :].strip()
  return commit, summary


def issue_id_de_rama(rama):
  """Devuelve el ID de la tarea de la rama (fix/issue-45315/..., feat-123, ...) o None."""
  if not rama:
    return None
  m = BRANCH_RE.match(rama)
  if m:
    return m.group(2)
  m = BRANCH_ID_RE.match(rama)
  if m:
    return m.group(1)
  # El respaldo no aplica a ramas de release ni a números que son fechas (2024-01)
  if re.match(r"^(?:release|releases|version|v\d)", rama, re.I):
    return None
  for m in BRANCH_ID_FALLBACK_RE.finditer(rama):
    if not re.match(r"(?:19|20)\d{2}[-_]\d{2}", rama[m.start(1):]):
      return m.group(1)
  return None


def normalizar_commit(commit):
  """Ajusta detalles mecánicos de la salida del modelo a la convención.

  Quita bloques de código y footers Refs/Closes/Fixes (se añaden aparte),
  pone en minúscula el inicio de la descripción y elimina el punto final
  de la cabecera.
  """
  text = re.sub(r"^```[a-z]*\s*|\s*```$", "", commit.strip()).strip()
  lines = [li.rstrip() for li in text.split("\n")]
  lines = [li for li in lines if not re.match(r"^(Refs|Closes|Fixes):\s*#", li, re.I)]
  if lines:
    header = lines[0].strip().rstrip(".")
    m = re.match(r"^([^:]+:\s*)(.*)$", header)
    if m and m.group(2)[:1].isupper() and not m.group(2)[:2].isupper():
      header = m.group(1) + m.group(2)[0].lower() + m.group(2)[1:]
    lines[0] = header
  return "\n".join(lines).strip()


def add_refs(commit, issue_id):
  """Si hay ID de tarea, lo pone como '[<id>]' en la cabecera y añade el footer 'Refs: #<id>'.

  fix(api): validate input -> fix(api): [45315] validate input
  """
  if not issue_id:
    return commit
  header, sep, resto = commit.partition("\n")
  if not re.search(r"^[^:]+:\s*\[\d+\]", header):
    header = re.sub(r"^([^:]+:)\s*", lambda m: f"{m.group(1)} [{issue_id}] ", header, count=1)
  return f"{header}{sep}{resto}\n\nRefs: #{issue_id}"


def limite_cabecera(issue_id):
  """Máximo de la cabecera final: 72+8 si lleva '[<id>]', 72 si no."""
  return HEADER_MAX if issue_id else HEADER_GEN_MAX


def recortar_cabecera(commit, maximo=HEADER_GEN_MAX):
  """Garantiza que la cabecera no supere 'maximo': recorta la descripción por palabras."""
  header, sep, resto = commit.partition("\n")
  if len(header) <= maximo:
    return commit
  corte = header[: maximo + 1]
  # Se corta en el último espacio que no rompa el prefijo '<tipo>(<ámbito>): [id]'
  inicio = len(re.match(r"^[^:]+:\s*(?:\[\d+\]\s*)?", header).group(0)) if re.match(r"^[^:]+:", header) else 0
  pos = corte.rfind(" ")
  nuevo = corte[:pos] if pos > inicio else header[:maximo]
  nuevo = re.sub(r"[\s,;:.-]+$", "", nuevo)
  print(f"Aviso: la cabecera tenía {len(header)} caracteres; se recortó a {len(nuevo)} (máximo {maximo})")
  return f"{nuevo}{sep}{resto}"


def errores_cabecera(header, maximo=HEADER_GEN_MAX):
  """Lista de incumplimientos de la convención en la cabecera del commit."""
  errores = []
  m = HEADER_RE.match(header)
  if not m:
    errores.append("no sigue '<tipo>(<ámbito>): <descripción>' con un tipo válido")
    return errores
  desc = m.group(3)
  if len(header) > maximo:
    errores.append(f"la cabecera tiene {len(header)} caracteres (máximo {maximo})")
  if desc[:1].isupper():
    errores.append("la descripción debe empezar en minúscula")
  if desc.endswith("."):
    errores.append("la descripción no debe terminar en punto")
  if not header.isascii():
    errores.append("contiene caracteres no ASCII (acentos, eñes...)")
  if desc.strip().lower() in {"wip", "final", "fix bug", "changes", "fixes", "update", "test"}:
    errores.append("descripción genérica")
  return errores


def _slug(texto, max_palabras=4):
  """Convierte un texto a kebab-case ASCII (para sugerir nombres de rama)."""
  ascii_txt = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
  stop = {"a", "an", "the", "to", "for", "of", "and", "in", "on", "with", "from", "by", "when", "into"}
  palabras = [w for w in re.split(r"[^a-z0-9]+", ascii_txt) if w and w not in stop]
  return "-".join(palabras[:max_palabras])


def sugerir_rama(commit, issue_id):
  """Propone '<tipo>/issue-<id>/<descripcion-corta>' a partir del commit generado."""
  m = HEADER_RE.match(commit.split("\n", 1)[0].strip())
  tipo = COMMIT_TO_BRANCH_TYPE.get(m.group(1), "chore") if m else "chore"
  desc = _slug(m.group(3)) if m else ""
  return f"{tipo}/issue-{issue_id or '<id>'}/{desc or '<descripcion-corta>'}"


def avisos_rama(rama):
  """Devuelve la lista de avisos sobre el nombre de la rama (vacía si cumple)."""
  if not rama or rama in MAIN_BRANCHES:
    return []
  if rama in PROTECTED_BRANCHES:
    return [f"'{rama}' es una rama protegida: no se deben hacer commits directos en ella"]
  m = BRANCH_RE.match(rama)
  if not m:
    return [f"'{rama}' no sigue el formato <tipo>/issue-<id>/<descripcion-corta> (tipos: {'|'.join(BRANCH_TYPES)})"]
  palabras = m.group(3).split("-")
  if all(p in GENERIC_WORDS or p.isdigit() for p in palabras):
    return [f"la descripción '{m.group(3)}' de la rama es genérica; indica para qué sirve"]
  return []


_COLOR = None


def _usar_color():
  """True si la salida admite colores ANSI (TTY y sin NO_COLOR)."""
  global _COLOR
  if _COLOR is None:
    _COLOR = bool(sys.stdout.isatty() and not os.environ.get("NO_COLOR"))
    if _COLOR and platform.system() == "Windows":
      os.system("")  # activa las secuencias ANSI en la consola clásica de Windows
  return _COLOR


def _estilo(texto, *codigos):
  """Envuelve el texto en códigos ANSI (1=negrita, 2=tenue, 31=rojo, 33=amarillo, 36=cian...)."""
  if not codigos or not _usar_color():
    return texto
  return f"\033[{';'.join(str(c) for c in codigos)}m{texto}\033[0m"


def mostrar_avisos_rama(rama, avisos, commit, issue_id):
  """Imprime los avisos de rama con la propuesta de renombrado."""
  if not avisos:
    return
  sugerida = sugerir_rama(commit, issue_id)
  protegida = rama in PROTECTED_BRANCHES
  # Rojo si es rama protegida (más grave), amarillo en el resto
  color = 31 if protegida else 33
  ancho = 64
  barra = _estilo("│", color)
  titulo = " ⚠  AVISO: LA RAMA NO CUMPLE LA CONVENCIÓN DEL EQUIPO "

  print()
  print(_estilo("╭─" + titulo + "─" * max(ancho - len(titulo) - 2, 0), color, 1))
  print(barra)
  for a in avisos:
    print(f"{barra}  {_estilo('✗', color, 1)} {a}")
  print(barra)
  print(f"{barra}  {_estilo('Rama actual:     ', 2)} {_estilo(rama, color)}")
  print(f"{barra}  {_estilo('Nombre propuesto:', 2)} {_estilo(sugerida, 32, 1)}")
  if protegida:
    print(f"{barra}  {_estilo('Crea una rama:   ', 2)} {_estilo(f'git switch -c {sugerida}', 36, 1)}")
    print(f"{barra}  {_estilo('(desde la base y trabaja ahí)', 2)}")
  else:
    print(f"{barra}  {_estilo('Renómbrala con:  ', 2)} {_estilo(f'git branch -m {sugerida}', 36, 1)}")
    if upstream_actual():
      print(barra)
      print(f"{barra}  {_estilo('Ya está en remoto: tras renombrar, publica la nueva y borra la antigua si procede:', 2)}")
      print(f"{barra}  {_estilo('                  ', 2)} {_estilo(f'git push -u origin {sugerida}', 36, 1)}")
  if "<id>" in sugerida:
    print(barra)
    print(f"{barra}  {_estilo('💡 Sustituye', 1)} {_estilo('<id>', 35, 1)} {_estilo('por el ID de la tarea de Odoo', 1)}")
  print(barra)
  print(_estilo("╰" + "─" * (ancho - 1), color, 1))
  print()


def titulo_mr(commit, issue_id):
  """Título sugerido para el merge request: [FIX] #45315 - Validate ..."""
  m = HEADER_RE.match(commit.split("\n", 1)[0].strip())
  if not m or not issue_id:
    return None
  desc = m.group(3)
  return f"[{m.group(1).upper()}] #{issue_id} - {desc[:1].upper()}{desc[1:]}"


def score_quality(output):
  """Porcentaje de reglas de la convención que cumple el commit y detalle de checks."""
  text = output.strip()
  if not text:
    return 0.0, [{"name": "output no vacío", "pass": False}]
  lines = text.split("\n")
  header = lines[0]
  errores = errores_cabecera(header)
  checks = [{"name": f"cabecera: {e}", "pass": False} for e in errores] or [{"name": "cabecera válida", "pass": True}]
  checks.append({"name": "línea en blanco tras la cabecera", "pass": len(lines) > 1 and lines[1].strip() == ""})
  bullets = [li for li in lines[2:] if li.startswith("* ")]
  voz = re.compile(r"\b(?:Se|Fue|Fueron)\s+\w", re.I)
  checks.append({"name": "tiene bullets '* '", "pass": len(bullets) >= 1})
  checks.append({"name": "≤ 7 bullets", "pass": len(bullets) <= 7})
  checks.append({"name": "bullets en español (voz pasiva)", "pass": bool(bullets) and all(voz.search(b) for b in bullets)})
  checks.append({"name": "bullets terminan con punto", "pass": bool(bullets) and all(b.rstrip().endswith(".") for b in bullets)})
  checks.append({"name": "sin separadores ===", "pass": not re.search(r"={3,}", text)})
  passed = sum(1 for c in checks if c["pass"])
  return passed / len(checks), checks


def analizer_changes(diff, model, system_prompt):
  t_start = time.perf_counter()
  t_first_token = None
  prompt_tokens = 0
  completion_tokens = 0
  reasoning_tokens = 0

  try:
    stream = client.chat.completions.create(
      model=model,
      messages=[
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Analiza y Crea el git commit siguiendo **Conventional Commits**:\n\n{diff}"},
      ],
      stream=True,
      thinking={"type": "disabled"},
      extra_body={"stream_options": {"include_usage": True}, "variant": MODEL_VARIANT},
    )

    respuesta = ""
    for chunk in stream:
      chunk = cast(ChatCompletionChunk, chunk)
      if chunk.choices and chunk.choices[0].delta.content:
        if t_first_token is None:
          t_first_token = time.perf_counter()
        content = chunk.choices[0].delta.content
        respuesta += content
      if chunk.usage:
        prompt_tokens = chunk.usage.prompt_tokens or 0
        completion_tokens = chunk.usage.completion_tokens or 0
        details = getattr(chunk.usage, "completion_tokens_details", None)
        if details:
          reasoning_tokens = getattr(details, "reasoning_tokens", 0) or 0

    total_ms = (time.perf_counter() - t_start) * 1000

    return {
      "model": model,
      "first_token_ms": (t_first_token - t_start) * 1000 if t_first_token else None,
      "total_ms": total_ms,
      "output": respuesta,
      "prompt_tokens": prompt_tokens,
      "completion_tokens": completion_tokens,
      "reasoning_tokens": reasoning_tokens,
    }
  except Exception as e:
    total_ms = (time.perf_counter() - t_start) * 1000
    msg = str(e)
    print(f"Error ({model}): {msg}")
    return {
      "model": model,
      "first_token_ms": None,
      "total_ms": total_ms,
      "output": "",
      "prompt_tokens": 0,
      "completion_tokens": 0,
      "reasoning_tokens": 0,
      "error": msg,
    }

def carrera_modelos(diff, system_prompt):
  """Lanza todos los MODELS en paralelo y devuelve el primer resultado con salida válida."""
  if len(MODELS) == 1:
    return analizer_changes(diff, MODELS[0], system_prompt)
  cola = queue.Queue()

  def _worker(model):
    cola.put(analizer_changes(diff, model, system_prompt))

  hilos = [threading.Thread(target=_worker, args=(m,), daemon=True) for m in MODELS]
  for h in hilos:
    h.start()
  # Gana el primero cuya cabecera cumple la convención; si ninguno, el primero no vacío
  respaldo = None
  for _ in range(len(MODELS)):
    r = cola.get()
    out = normalizar_commit(r.get("output", ""))
    if not out:
      continue
    if not errores_cabecera(out.split("\n", 1)[0]):
      return r
    respaldo = respaldo or r
  return respaldo


def parse_args(args):
  """Parsea argv del comando. Devuelve (opts, error); opts=None para --help."""
  opts = {"commit": None, "commit_push": False, "include_excluded": False}
  i = 0
  while i < len(args):
    a = args[i]
    if a in ("-h", "--help"):
      return None, None
    if a == "--with-types":
      # Obsoleto: el ámbito ya va siempre en la cabecera <tipo>(<ámbito>)
      print("Aviso: --with-types está obsoleto; el ámbito ya va en la cabecera <tipo>(<ámbito>)")
      i += 1
      continue
    if a in ("--commit-push", "-y"):
      opts["commit_push"] = True
      i += 1
      continue
    if a in ("--include-excluded", "-a"):
      opts["include_excluded"] = True
      i += 1
      continue
    if a == "--commit":
      if i + 1 >= len(args):
        return None, "--commit requiere el ID del commit"
      opts["commit"] = args[i + 1]
      i += 2
      continue
    if a.startswith("--commit="):
      opts["commit"] = a.split("=", 1)[1]
      i += 1
      continue
    return None, f"argumento no reconocido: {a}"
  if opts["commit_push"] and opts["commit"]:
    return None, "--commit-push commitea el diff staged; es incompatible con --commit <id>"
  return opts, None


def resolver_commit(commit_id):
  """Valida que el commit exista en este repo y devuelve '<hash> <asunto>' o None."""
  try:
    proc = subprocess.run(
      ["git", "show", "-s", "--format=%h %s", commit_id],
      capture_output=True,
      text=True,
      encoding="utf-8",
      errors="replace",
    )
  except Exception:
    return None
  if proc.returncode != 0:
    return None
  return proc.stdout.strip() or None


USAGE = "Uso: xtool git-diff [--commit <id>] [--commit-push | -y] [--include-excluded | -a]"


def hacer_commit(mensaje):
  """Commitea el diff staged con el mensaje generado (git commit -F).

  Devuelve el oneline del commit creado o None si falló.
  """
  fd, ruta = tempfile.mkstemp(prefix="xtool_commit_", suffix=".msg")
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
      f.write(mensaje + "\n")
    proc = subprocess.run(
      ["git", "commit", "-F", ruta],
      capture_output=True,
      text=True,
      encoding="utf-8",
      errors="replace",
    )
  finally:
    os.unlink(ruta)
  if proc.returncode != 0:
    print("Error: no se pudo commitear:")
    print((proc.stderr.strip() or proc.stdout.strip())[:1000])
    return None
  log = subprocess.run(
    ["git", "log", "-1", "--oneline"],
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
  )
  oneline = log.stdout.strip()
  print(f"Commit creado: {oneline}")
  return oneline or True


def guardar_papelera(mensaje):
  """Guarda el mensaje en .git/XTOOL_COMMIT.msg como respaldo (la 'papelera').

  .git no se versiona, así que el archivo no ensucia el worktree ni puede
  commitearse por accidente. Devuelve la ruta escrita o None si falló.
  """
  try:
    proc = subprocess.run(
      ["git", "rev-parse", "--git-dir"],
      capture_output=True,
      text=True,
      encoding="utf-8",
      errors="replace",
      timeout=10,
    )
    if proc.returncode != 0:
      print("Aviso: no se pudo localizar .git para guardar la descripción")
      return None
    ruta = os.path.join(proc.stdout.strip(), "XTOOL_COMMIT.msg")
    with open(ruta, "w", encoding="utf-8") as f:
      f.write(mensaje + "\n")
    print(f"Descripción guardada en {ruta}")
    return ruta
  except Exception as e:
    print(f"Aviso: no se pudo guardar la descripción: {e}")
    return None


def conservar_descripcion(mensaje):
  """Conserva la descripción cuando el flujo de -y se corta antes del push.

  La copia al portapapeles y la guarda en .git/XTOOL_COMMIT.msg: puede que
  el commit no llegara a crearse (fallo) o que el conflicto obligue a
  commitear a mano después, y así no hay que regenerar la descripción.
  """
  copiado = copy_to_clipboard(mensaje)
  ruta = guardar_papelera(mensaje)
  if not copiado and not ruta:
    print("Error: no se pudo conservar la descripción (sin portapapeles ni .git)")


def rama_actual():
  """Devuelve la rama activa o None (HEAD detached o error de git)."""
  try:
    proc = subprocess.run(
      ["git", "branch", "--show-current"],
      capture_output=True,
      text=True,
      encoding="utf-8",
      errors="replace",
      timeout=10,
    )
  except Exception:
    return None
  return proc.stdout.strip() if proc.returncode == 0 else None


def upstream_actual():
  """Devuelve el upstream de la rama activa ('origin/main') o None si no tiene."""
  try:
    proc = subprocess.run(
      ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
      capture_output=True,
      text=True,
      encoding="utf-8",
      errors="replace",
      timeout=10,
    )
  except Exception:
    return None
  return proc.stdout.strip() if proc.returncode == 0 else None


def hacer_push():
  """Pushea la rama activa: a su upstream, o -u origin en el primer push.

  Devuelve True si el push terminó bien.
  """
  rama = rama_actual()
  if not rama:
    print("Error: no se pudo determinar la rama activa (¿HEAD detached?); no se pushea")
    return False
  upstream = upstream_actual()
  if upstream:
    print(f"Push: git push ({upstream})")
    cmd = ["git", "push"]
  else:
    print(f"Push: git push -u origin {rama} (la rama no tiene upstream)")
    cmd = ["git", "push", "-u", "origin", rama]
  proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
  if proc.returncode != 0:
    print("Error: no se pudo pushear:")
    print((proc.stderr.strip() or proc.stdout.strip())[:1000])
    print("    El commit ya está creado localmente; resuelve y reintenta el push")
    return False
  print(f"Pusheado a {upstream or f'origin/{rama}'}")
  return True


def hacer_pull():
  """Hace 'git pull --no-rebase --no-edit' tras commitear, antes del push.

  Va DESPUÉS del commit (índice limpio): git se niega a mergear si hay
  cambios staged, así que es el único punto donde el merge puede correr de
  verdad. Con --no-rebase se fuerza merge (no rebase) y con --no-edit el
  merge commit se crea sin abrir editor. El merge o auto-resuelve limpio o
  termina en conflicto; nunca pisa silenciosamente el trabajo remoto.

  Devuelve True si se puede pushear (pull ok, ya actualizado, o rama sin
  upstream); False si falló (conflicto de merge, error de red, ...).
  """
  upstream = upstream_actual()
  if not upstream:
    print("Pull: omitido (la rama no tiene upstream, no hay nada que actualizar)")
    return True
  print(f"Pull: git pull --no-rebase --no-edit ({upstream})")
  proc = subprocess.run(
    ["git", "pull", "--no-rebase", "--no-edit"],
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
  )
  if proc.returncode != 0:
    print("Error: el pull falló, no se pushea:")
    # stderr trae el fetch; el detalle del conflicto (CONFLICT ...) va en stdout
    for parte in (proc.stderr.strip(), proc.stdout.strip()):
      if parte:
        print(parte[:1000])
    return False
  claves = [li.strip() for li in proc.stdout.splitlines() if re.search(r"Already up to date|Fast-forward|Merge made by", li)]
  print(f"Pull: {claves[0]}" if claves else "Pull: actualizado")
  return True


def commit_y_push(mensaje):
  """Commitea el staged con el mensaje generado, integra el remoto y pushea.

  Orden: commit → 'git pull --no-rebase' → push. El pull va tras el commit
  porque git se niega a mergear con cambios staged; si el merge sale limpio
  (fast-forward o merge commit) se pushea, y solo si termina en conflicto
  NO se pushea: el commit queda a salvo en local y se resuelve a mano.
  Ante cualquier corte (commit fallido, conflicto, push fallido) la
  descripción generada se conserva en portapapeles y .git/XTOOL_COMMIT.msg.
  True si todo fue bien.
  """
  if hacer_commit(mensaje) is None:
    # El commit no llegó a crearse: la descripción solo existe en esta salida
    print("No se pushea.")
    conservar_descripcion(mensaje)
    return False
  if not hacer_pull():
    print("No se pushea. El commit quedó a salvo en local; tras resolver el conflicto:")
    print("  git add <archivos> && git commit && git push   (o 'git merge --abort' para descartar el merge)")
    # El commit local ya lleva la descripción; se conserva para el commit del merge
    conservar_descripcion(mensaje)
    return False
  if not hacer_push():
    conservar_descripcion(mensaje)
    return False
  return True


def main(argv=None):
  start_time = time.perf_counter()

  opts, err = parse_args(list(sys.argv[1:] if argv is None else argv))
  if err:
    print(f"Error: {err}")
    print(USAGE)
    return 1
  if opts is None:
    print(__doc__.strip())
    return 0
  commit_id = opts["commit"]
  commit_push = opts["commit_push"]
  include_excluded = opts["include_excluded"]
  system_prompt = SYSTEM_PROMPT

  if commit_id:
    info = resolver_commit(commit_id)
    if info is None:
      print(f"Error: no se encontró el commit '{commit_id}' en este repo")
      return 1
    print(f"Analizando commit: {info}")

  diff, meta = get_git_diff(commit_id, include_excluded)

  if diff is None:
    if meta["error"]:
      print(f"Error al obtener git diff: {meta['error']}")
    elif meta["empty_reason"] == "all_excluded":
      print("Solo hay cambios en archivos excluidos (json, lockfiles, generados). No hay nada para analizar")
      print("Usa --include-excluded (o -a) para incluirlos")
    elif meta["empty_reason"] == "empty_commit":
      print(f"El commit '{commit_id}' no tiene cambios que analizar (¿merge o commit vacío?)")
    else:
      print("No hay cambios pendientes en git")
    return 1

  n_files = meta["raw_files"]
  resumen = f"Diff: {n_files} {'archivo' if n_files == 1 else 'archivos'} · {_fmt_size(len(diff))} · {_fmt_thousands(len(diff))} caracteres"
  if meta["excluded_files"]:
    resumen += f" · {len(meta['excluded_files'])} excluidos"
  if meta["truncated_files"]:
    resumen += f" · {len(meta['truncated_files'])} truncados"
  if meta["omitted_files"]:
    resumen += f" · {len(meta['omitted_files'])} omitidos"
  print(resumen)

  rama = rama_actual()
  issue_id = issue_id_de_rama(rama)
  if issue_id:
    print(f"Rama con ID de tarea: se añadirá '[{issue_id}]' a la cabecera y 'Refs: #{issue_id}' al commit")
    # El prefijo '[<id>] ' lo añade el script después y tiene sus +8 aparte (límite final 72+8)
    system_prompt += (
      f"\nLa cabecera llevará además el prefijo '[{issue_id}] ' tras '): ' (se añade automáticamente, no lo escribas): "
      f"no lo cuentes: la cabecera que escribes debe tener como máximo {HEADER_GEN_MAX} caracteres.\n"
    )
  # La rama solo se valida al generar un commit nuevo (no con --commit <id>)
  avisos = [] if commit_id else avisos_rama(rama)
  if avisos:
    print(f"Aviso: la rama '{rama}' no cumple la convención (propuesta al final)")

  ganador = carrera_modelos(diff, system_prompt)
  results = [ganador] if ganador else []

  # print("\n\n========== RESUMEN COMPARATIVO ==========")

  scored = []
  for r in results:
    if r.get("error"):
      continue
    price = PRICING_USD_PER_1M.get(r["model"], {"input": 0, "output": 0})
    cost = (r["prompt_tokens"] * price["input"] + r["completion_tokens"] * price["output"]) / 1_000_000
    quality, checks = score_quality(normalizar_commit(r["output"]))
    scored.append({**r, "cost": cost, "quality": quality, "checks": checks})

  # header = "Modelo".ljust(16) + " | " + "1er token".rjust(9) + " | " + "Total".rjust(8) + " | " + "Tokens i/o".rjust(14) + " | " + "Costo".rjust(8) + " | " + "Calidad".rjust(7) + " | " + "Score".rjust(6)
  # print(header)
  # print("-" * 85)

  # max_time = max((s["total_ms"] for s in scored), default=1) or 1
  # max_cost = max((s["cost"] for s in scored), default=0.0001) or 0.0001

  # for s in scored:
  #   t_score = 1 - s["total_ms"] / max_time
  #   c_score = 1 - s["cost"] / max_cost
  #   s["combined"] = t_score * 0.25 + c_score * 0.25 + s["quality"] * 0.5

  # scored.sort(key=lambda s: s["combined"], reverse=True)

  # for s in scored:
  #   first = "N/A" if s["first_token_ms"] is None else f"{s['first_token_ms'] / 1000:.2f}s"
  #   print(
  #     s["model"].ljust(16)
  #     + " | "
  #     + first.rjust(9)
  #     + " | "
  #     + f"{s['total_ms'] / 1000:.2f}s".rjust(8)
  #     + " | "
  #     + f"{s['prompt_tokens']}/{s['completion_tokens']}".rjust(14)
  #     + " | "
  #     + f"${s['cost']:.5f}".rjust(8)
  #     + " | "
  #     + f"{s['quality'] * 100:.0f}%".rjust(7)
  #     + " | "
  #     + f"{s['combined'] * 100:.0f}".rjust(6),
  #   )




  if not scored:
    print("Error: ningún modelo generó commit")
    return_code = 1
  else:
    best = scored[0]
    commit, summary = parse_response(best["output"])
    # Generado: máx. 72 sin el ID; final con '[<id>] ' añadido: máx. 72+8
    commit = recortar_cabecera(normalizar_commit(commit), HEADER_GEN_MAX)
    commit = recortar_cabecera(add_refs(commit, issue_id), limite_cabecera(issue_id))
    print(f"\n{commit}\n")
    errores = errores_cabecera(commit.split("\n", 1)[0], limite_cabecera(issue_id))
    if errores:
      print("Aviso: el commit generado no cumple la convención: " + "; ".join(errores))
    mostrar_avisos_rama(rama, avisos, commit, issue_id)
    mr = titulo_mr(commit, issue_id)
    if mr:
      print(f"Título MR sugerido: {mr}")
    if commit_push:
      return_code = 0 if commit_y_push(commit) else 1
    else:
      copy_to_clipboard(commit)
      return_code = 0

  elapsed = time.perf_counter() - start_time
  print(f"Total: {elapsed:.2f}s")
  return return_code


if __name__ == "__main__":
  sys.exit(main())

# python3 scripts/git_diff.py
