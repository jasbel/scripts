#!/usr/bin/env python3
"""Cherry-pick de commits a otra rama y push, sin salir de la rama actual.

Uso:
  xtool git-pick [--out] <rama_destino> [commit|rango ...] [opciones]
  xtool pick feature/issue-43088/print-web-budget            # HEAD actual
  xtool pick --out feature/issue-43088/print-web-budget      # equivalente
  xtool pick feature/x a1b2c3d e4f5g6h                       # varios commits
  xtool pick feature/x HEAD~3..HEAD                          # un rango

  xtool pick                                                 # destino inferido

Origen por defecto: la rama actual y su commit actual (HEAD). Se aceptan
varios commits y rangos 'A..B' (se aplican en orden cronológico).

Destino inferido (sin argumentos): cada destino usado se guarda por repo
(raíz de 'git rev-parse --show-toplevel') en un SQLite en
~/.local/state/xtool/xtool.db (respeta XDG_STATE_HOME). Con solo
'xtool pick' se muestra el último destino de ese repo y su historial:
  [Enter]  acepta el último
  1..N     elige uno del historial
  <texto>  usa otra rama escrita ahí mismo (queda como nuevo último)
  q        cancela
Si el repo no tiene historial, se pide la rama. Con -y se acepta el
inferido sin preguntar. Para pasar commits sin escribir la rama, usa
'--out' explícito o '-': 'xtool pick - HEAD~2..HEAD' infiere el destino.

Cómo funciona (sin tocar tu directorio de trabajo ni cambiar de rama):
  1. 'git fetch <remoto> <rama_destino>'.
  2. Crea un worktree temporal con la rama destino ('git worktree add').
     Si la rama solo existe en el remoto, se crea local con tracking.
     Si la rama ya está en checkout en otro worktree, se usa ese (debe
     estar limpio) y no se elimina al terminar.
  3. Si el remoto va por delante, avanza la rama con fast-forward. Si
     local y remoto divergieron, aborta sin tocar nada.
  4. 'git cherry-pick' de cada commit. Los que ya están en la rama destino
     (mismo commit o mismo patch-id) se omiten.
  5. 'git push <remoto> <rama_destino>' (con -u si no tenía upstream).
  6. Elimina el worktree temporal.

Si hay conflicto en el cherry-pick, el worktree se DEJA para resolverlo a
mano y se imprimen los pasos (resolver, 'git cherry-pick --continue',
push, 'git worktree remove').

Opciones:
  --out <rama>       rama destino (alternativa al primer argumento posicional)
  --no-push          aplica los commits en la rama local pero no pushea
  -r, --remote <r>   remoto a usar (default: origin)
  -x                 añade "(cherry picked from commit ...)" al mensaje
  -y, --yes          acepta el destino inferido sin preguntar
  --history          muestra el historial de destinos de este repo
  --forget <rama>    quita una rama del historial de este repo
"""

import shutil
import sys
import tempfile
from pathlib import Path

from xtool.common.git_transport import out, run
from xtool.common.pick_state import db_path, historial, olvidar, registrar


def _imprimir_historial(hist) -> None:
  for n, (rama, usado_en, usos) in enumerate(hist, 1):
    marca = "  ← último" if n == 1 else ""
    print(f"    {n}) {rama}   ({usado_en[:16]}, {usos} uso(s)){marca}")


def _elegir_rama(repo: Path, auto: bool) -> str | None:
  """Infiere el destino del historial del repo, preguntando si hace falta."""
  hist = historial(repo)
  interactivo = sys.stdin.isatty()
  try:
    if not hist:
      if not interactivo:
        print("ERROR: sin destinos previos en este repo; pasa la rama (o --out <rama>).")
        return None
      rama = input("Sin destinos previos en este repo. Rama destino: ").strip()
      return rama or None

    ultima = hist[0][0]
    if auto:
      print(f"==> Destino inferido (último usado en este repo): {ultima}")
      return ultima
    if not interactivo:
      print(f"ERROR: destino inferido '{ultima}' sin confirmar (no hay terminal). Usa -y o --out <rama>.")
      return None

    print(f"==> Último destino inferido en este repo: {ultima}")
    if len(hist) > 1:
      print("    Historial:")
      _imprimir_historial(hist)
    resp = input("    [Enter] aceptar · número del historial · otra rama · q cancela: ").strip()
  except (EOFError, KeyboardInterrupt):
    print()
    return None

  if not resp:
    return ultima
  if resp.lower() in ("q", "quit", "salir"):
    return None
  if resp.isdigit():
    if 1 <= int(resp) <= len(hist):
      return hist[int(resp) - 1][0]
    print(f"ERROR: número fuera de rango (1-{len(hist)}).")
    return None
  return resp


def _ref_existe(ref: str, cwd: Path) -> bool:
  return run("git", "show-ref", "--verify", "--quiet", ref, cwd=cwd, check=False).returncode == 0


def _worktree_de_rama(rama: str, cwd: Path) -> Path | None:
  """Ruta del worktree que ya tiene la rama en checkout, si existe."""
  ruta = None
  for linea in out("git", "worktree", "list", "--porcelain", cwd=cwd).splitlines():
    if linea.startswith("worktree "):
      ruta = Path(linea[len("worktree "):])
    elif linea == f"branch refs/heads/{rama}" and ruta and ruta.is_dir():
      return ruta
  return None


def _expandir_commits(revs: list[str], cwd: Path) -> list[str] | None:
  """Convierte commits/rangos en una lista de SHAs completos (orden cronológico)."""
  shas: list[str] = []
  for rev in revs:
    if ".." in rev:
      lista = run("git", "rev-list", "--reverse", "--no-merges", rev, cwd=cwd, check=False)
      if lista.returncode != 0:
        print(f"ERROR: rango inválido: {rev}")
        return None
      nuevos = lista.stdout.split()
      if not nuevos:
        print(f"AVISO: el rango {rev} no contiene commits")
      shas.extend(nuevos)
    else:
      sha = out("git", "rev-parse", "--verify", "-q", f"{rev}^{{commit}}", cwd=cwd).strip()
      if not sha:
        print(f"ERROR: el commit '{rev}' no existe")
        return None
      if run("git", "rev-parse", "--verify", "-q", f"{sha}^2", cwd=cwd, check=False).returncode == 0:
        print(f"ERROR: {rev} es un merge commit; git-pick no los soporta")
        return None
      shas.append(sha)
  # Sin duplicados, conservando el orden
  return list(dict.fromkeys(shas))


def _ya_aplicado(sha: str, wt: Path) -> bool:
  """True si el commit (o un patch equivalente) ya está en el HEAD del worktree."""
  if run("git", "merge-base", "--is-ancestor", sha, "HEAD", cwd=wt, check=False).returncode == 0:
    return True
  # 'git cherry' marca con '-' los commits cuyo patch-id ya existe en HEAD
  return out("git", "cherry", "HEAD", sha, f"{sha}^", cwd=wt).strip().startswith("-")


def _oneline(sha: str, cwd: Path) -> str:
  return out("git", "log", "-1", "--format=%h %s", sha, cwd=cwd).strip()


def main(argv=None):
  argv = list(sys.argv[1:]) if argv is None else list(argv)

  if argv and argv[0] in ("-h", "--help"):
    print(__doc__)
    return 0

  rama = None
  remoto = "origin"
  push = True
  marcar_x = False
  auto = False
  ver_historial = False
  olvidar_rama = None
  inferir = False  # '-' como rama: inferir destino y tratar el resto como commits
  revs: list[str] = []

  i = 0
  while i < len(argv):
    a = argv[i]
    if a in ("--out", "-r", "--remote", "--forget"):
      if i + 1 >= len(argv):
        print(f"ERROR: {a} requiere un valor")
        return 1
      if a == "--out":
        rama = argv[i + 1]
      elif a == "--forget":
        olvidar_rama = argv[i + 1]
      else:
        remoto = argv[i + 1]
      i += 2
      continue
    if a.startswith("--out="):
      rama = a.split("=", 1)[1]
    elif a == "--no-push":
      push = False
    elif a == "-x":
      marcar_x = True
    elif a in ("-y", "--yes"):
      auto = True
    elif a == "--history":
      ver_historial = True
    elif a == "-" and rama is None and not inferir:
      inferir = True
    elif a.startswith("-"):
      print(f"ERROR: opción desconocida: {a}")
      return 1
    elif rama is None and not inferir:
      rama = a
    else:
      revs.append(a)
    i += 1

  top = run("git", "rev-parse", "--show-toplevel", check=False)
  if top.returncode != 0:
    print("ERROR: el directorio actual no es un repo git.")
    return 1
  repo = Path(top.stdout.strip())

  if ver_historial:
    hist = historial(repo, limite=50)
    print(f"Destinos de git-pick en {repo}  ({db_path()}):")
    if hist:
      _imprimir_historial(hist)
    else:
      print("    (vacío)")
    return 0
  if olvidar_rama:
    if olvidar(repo, olvidar_rama):
      print(f"==> '{olvidar_rama}' quitada del historial de este repo.")
      return 0
    print(f"'{olvidar_rama}' no estaba en el historial de este repo.")
    return 1

  if not rama:
    rama = _elegir_rama(repo, auto)
    if not rama:
      print("Cancelado.")
      return 1

  actual = out("git", "branch", "--show-current", cwd=repo).strip()
  if actual == rama:
    print(f"ERROR: ya estás en '{rama}'; usa 'git cherry-pick' directamente.")
    return 1

  shas = _expandir_commits(revs or ["HEAD"], repo)
  if shas is None:
    return 1
  if not shas:
    print("Nada que aplicar.")
    return 0

  origen_txt = f"rama '{actual}'" if actual else "HEAD (detached)"
  print(f"==> Origen: {origen_txt}")
  for sha in shas:
    print(f"      {_oneline(sha, repo)}")
  print(f"==> Destino: {rama} (remoto: {remoto})")

  # --- Fetch de la rama destino ---
  ref_local = f"refs/heads/{rama}"
  ref_remota = f"refs/remotes/{remoto}/{rama}"
  fetch = run("git", "fetch", "--quiet", remoto, f"+{ref_local}:{ref_remota}", cwd=repo, check=False)
  if fetch.returncode != 0 and not _ref_existe(ref_local, repo):
    print(f"ERROR: no se pudo traer '{rama}' de '{remoto}' y no existe localmente.")
    print(f"  {fetch.stderr.strip()}")
    return 1
  hay_local = _ref_existe(ref_local, repo)
  hay_remota = fetch.returncode == 0 and _ref_existe(ref_remota, repo)
  if fetch.returncode != 0:
    print(f"AVISO: '{rama}' no existe en '{remoto}' (o falló el fetch); se usará la rama local.")
  # La rama existe: queda como último destino de este repo
  try:
    registrar(repo, rama)
  except Exception as e:
    print(f"AVISO: no se pudo guardar el destino en el historial ({e}).")

  # --- Worktree: reutilizar uno existente o crear uno temporal ---
  wt = _worktree_de_rama(rama, repo)
  temporal = wt is None
  if wt:
    print(f"==> La rama ya está en checkout en: {wt}")
    if out("git", "status", "--porcelain", "--untracked-files=no", cwd=wt).strip():
      print("ERROR: ese worktree tiene cambios sin commitear; límpialo primero.")
      return 1
  else:
    wt = Path(tempfile.mkdtemp(prefix="xtool-pick-"))
    if hay_local:
      add = run("git", "worktree", "add", "--quiet", str(wt), rama, cwd=repo, check=False)
    else:
      add = run("git", "worktree", "add", "--quiet", "--track", "-b", rama, str(wt), f"{remoto}/{rama}", cwd=repo, check=False)
    if add.returncode != 0:
      shutil.rmtree(wt, ignore_errors=True)
      print(f"ERROR: no se pudo crear el worktree:\n  {add.stderr.strip()}")
      return 1
    print(f"==> Worktree temporal: {wt}")

  def limpiar():
    if temporal:
      run("git", "worktree", "remove", "--force", str(wt), cwd=repo, check=False)
      shutil.rmtree(wt, ignore_errors=True)

  # --- Sincronizar con el remoto (solo fast-forward) ---
  if hay_remota:
    atras, adelante = out("git", "rev-list", "--left-right", "--count", f"{remoto}/{rama}...HEAD", cwd=wt).split()
    atras, adelante = int(atras), int(adelante)
    if atras and adelante:
      print(f"ERROR: '{rama}' local y '{remoto}/{rama}' divergieron ({adelante} local / {atras} remoto).")
      print("  Resuélvelo a mano (rebase/merge) y vuelve a intentarlo.")
      limpiar()
      return 1
    if atras:
      run("git", "merge", "--ff-only", "--quiet", f"{remoto}/{rama}", cwd=wt)
      print(f"==> Fast-forward a {remoto}/{rama} ({atras} commit(s)).")
    if adelante:
      print(f"AVISO: la rama local ya tenía {adelante} commit(s) sin pushear; también se pushearán.")

  # --- Cherry-pick ---
  aplicados = 0
  cp_base = ["git", "cherry-pick"] + (["-x"] if marcar_x else [])
  for sha in shas:
    linea = _oneline(sha, repo)
    if _ya_aplicado(sha, wt):
      print(f"  = ya estaba en {rama}: {linea}")
      continue
    cp = run(*cp_base, sha, cwd=wt, check=False)
    if cp.returncode == 0:
      aplicados += 1
      print(f"  + aplicado: {linea}")
      continue
    # Commit que queda vacío en el destino: se omite
    if not out("git", "status", "--porcelain", "--untracked-files=no", cwd=wt).strip():
      run("git", "cherry-pick", "--skip", cwd=wt, check=False)
      print(f"  = vacío en {rama}, omitido: {linea}")
      continue
    # Conflicto real: se deja el worktree para resolverlo
    print(f"  ! CONFLICTO en: {linea}")
    for f in out("git", "diff", "--name-only", "--diff-filter=U", cwd=wt).split():
      print(f"      {f}")
    print("\nResuélvelo a mano en el worktree:")
    print(f"  cd {wt}")
    print("  # edita los archivos, luego:")
    print("  git add <archivos> && git cherry-pick --continue")
    pendientes = shas[shas.index(sha) + 1:]
    if pendientes:
      print(f"  git cherry-pick {' '.join(s[:10] for s in pendientes)}   # commits pendientes")
    print(f"  git push {remoto} {rama}")
    print("  cd - && git worktree remove " + str(wt))
    print("(para abortar: git cherry-pick --abort, y luego quita el worktree)")
    return 1

  # --- Push ---
  if hay_remota:
    pendientes_push = int(out("git", "rev-list", "--count", f"{remoto}/{rama}..HEAD", cwd=wt).strip() or 0)
  else:
    pendientes_push = aplicados

  if not pendientes_push:
    print(f"==> Nada nuevo: '{rama}' ya contiene esos cambios.")
    limpiar()
    return 0

  if push:
    tiene_upstream = run("git", "rev-parse", "--abbrev-ref", "@{u}", cwd=wt, check=False).returncode == 0
    args = ["git", "push"] + ([] if tiene_upstream else ["-u"]) + [remoto, rama]
    print(f"==> {' '.join(args)}")
    res = run(*args, cwd=wt, check=False)
    if res.returncode != 0:
      print(f"ERROR en push:\n{res.stderr.strip()}")
      print(f"Los commits quedaron en la rama local '{rama}'. Reintenta: git push {remoto} {rama}")
      limpiar()
      return 1
    print(f"==> Pusheado. {aplicados} commit(s) nuevos en {remoto}/{rama}.")
  else:
    print(f"==> --no-push: {aplicados} commit(s) aplicados en la rama local '{rama}'.")
    print(f"    Para pushear: git push {remoto} {rama}")

  print(out("git", "log", "--oneline", "-5", rama, cwd=repo).rstrip())
  limpiar()
  return 0


if __name__ == "__main__":
  sys.exit(main())
