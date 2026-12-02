#!/usr/bin/env python3
"""Extrae las imágenes base64 incrustadas en un Markdown a archivos con rutas relativas.

Cada `data:image/...;base64,...` se guarda como archivo (por defecto en
<nombre>/img/ junto al .md) y en el Markdown se reemplaza por su ruta
relativa. Útil con exportaciones de Google Docs, que pesan MB por las
imágenes embebidas.

Formatos soportados:
  Referencia:  [image1]: <data:image/png;base64,....>
  En línea:    ![alt](data:image/png;base64,....)

El nombre del archivo sale del id de la referencia o del alt (slug); si no
hay, image<N>. Por defecto sobrescribe el .md y deja un respaldo .md.bak.

Uso:
  xtool md-images <archivo.md>... [opciones]
  xtool md-images docs/analisis.md            # → docs/analisis/img/image1.png …
  xtool md-images docs/analisis.md --dry-run  # solo muestra qué haría

Opciones:
  --out <dir>      Carpeta de imágenes (default: <nombre>/img junto al .md)
  --output <md>    Escribe el Markdown resultante en otro archivo
                   (default: sobrescribe el original).
                   --out y --output solo con un único archivo.
  --no-backup      No crear <archivo>.md.bak al sobrescribir
  --dry-run        Solo muestra qué haría, sin escribir nada
"""

import base64
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path

EXT_BY_MIME = {
  "png": "png",
  "jpeg": "jpg",
  "jpg": "jpg",
  "gif": "gif",
  "webp": "webp",
  "svg+xml": "svg",
  "bmp": "bmp",
  "avif": "avif",
}

# [id]: <data:...> o [id]: data:...  (con título opcional "...")
REF_RE = re.compile(
  r'^(\s*\[([^\]]+)\]:\s*)<?data:image/([\w.+-]+);base64,([A-Za-z0-9+/=\s]+?)>?(\s*(?:"[^"]*")?\s*)$',
  re.MULTILINE,
)
# ![alt](data:...)
INLINE_RE = re.compile(
  r'!\[([^\]]*)\]\(\s*<?data:image/([\w.+-]+);base64,([A-Za-z0-9+/=\s]+?)>?\s*\)'
)


def slug(s):
  s = unicodedata.normalize("NFD", s)
  s = "".join(c for c in s if not unicodedata.combining(c)).lower()
  return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60]


def rel(path, start=None):
  r = os.path.relpath(path, start or Path.cwd())
  return Path(r).as_posix()


def kb(n):
  return f"{n / 1024:.1f} KB"


def process(input_path, out_dir, output, backup, dry_run):
  if not input_path.is_file():
    print(f"✗ No existe: {input_path}")
    return False

  md_out = output.resolve() if output else input_path
  img_dir = (out_dir.resolve() if out_dir else input_path.parent / input_path.stem / "img")

  src = input_path.read_text(encoding="utf-8")
  used = set()
  files = []
  inline_count = 0

  def unique_name(base, ext):
    candidate = f"{base}.{ext}"
    n = 2
    while candidate in used:
      candidate = f"{base}-{n}.{ext}"
      n += 1
    used.add(candidate)
    return candidate

  def save(mime, b64, hint):
    ext = EXT_BY_MIME.get(mime.lower(), "bin")
    name = unique_name(slug(hint) or f"image{len(files) + 1}", ext)
    abs_path = img_dir / name
    data = base64.b64decode(re.sub(r"\s+", "", b64))
    files.append((abs_path, data))
    link = rel(abs_path, md_out.parent)
    return link if link.startswith(".") else f"./{link}"

  def ref_sub(m):
    prefix, ident, mime, b64, tail = m.groups()
    return f"{prefix}{save(mime, b64, ident)}{tail}"

  def inline_sub(m):
    nonlocal inline_count
    inline_count += 1
    alt, mime, b64 = m.groups()
    return f"![{alt}]({save(mime, b64, alt or f'inline{inline_count}')})"

  out = REF_RE.sub(ref_sub, src)
  out = INLINE_RE.sub(inline_sub, out)

  print(f"── {rel(input_path)}")
  if not files:
    print("  No se encontraron imágenes base64. Nada que hacer.")
    return True

  print(f"  Imágenes encontradas: {len(files)}")
  print(f"  Carpeta de imágenes:  {rel(img_dir)}")
  print(f"  Markdown: {kb(len(src.encode()))} → {kb(len(out.encode()))}")

  if dry_run:
    for abs_path, _ in files:
      print(f"    (dry-run) {rel(abs_path)}")
    return True

  img_dir.mkdir(parents=True, exist_ok=True)
  for abs_path, data in files:
    abs_path.write_bytes(data)

  if md_out == input_path and backup:
    bak = input_path.with_name(input_path.name + ".bak")
    shutil.copyfile(input_path, bak)
    print(f"  Respaldo: {rel(bak)}")
  md_out.write_text(out, encoding="utf-8")
  print(f"  ✓ Escrito: {rel(md_out)}")
  return True


def main(argv=None):
  argv = sys.argv[1:] if argv is None else list(argv)
  out_dir = output = None
  backup, dry_run = True, False
  inputs = []

  i = 0
  while i < len(argv):
    a = argv[i]
    if a in ("-h", "--help"):
      print(__doc__.strip())
      return 0
    if a in ("--out", "--output"):
      if i + 1 >= len(argv):
        print(f"✗ {a} requiere un valor")
        return 1
      if a == "--out":
        out_dir = Path(argv[i + 1])
      else:
        output = Path(argv[i + 1])
      i += 2
      continue
    if a == "--no-backup":
      backup = False
    elif a == "--dry-run":
      dry_run = True
    elif a.startswith("-"):
      print(f"✗ Opción desconocida: {a}")
      return 1
    else:
      inputs.append(Path(a).resolve())
    i += 1

  if not inputs:
    print(__doc__.strip())
    return 1
  if (output or out_dir) and len(inputs) > 1:
    print("✗ --out/--output solo se pueden usar con un único archivo")
    return 1

  exit_code = 0
  for path in inputs:
    try:
      if not process(path, out_dir, output, backup, dry_run):
        exit_code = 1
    except (OSError, ValueError) as e:
      print(f"✗ {path.name}: {e}")
      exit_code = 1
  return exit_code


if __name__ == "__main__":
  sys.exit(main())
