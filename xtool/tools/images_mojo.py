"""(Experimental) Como `xtool images`, pero el redimensionado lo hace un kernel en Mojo.

Alternativa a `xtool images` para experimentar con Mojo: ImageMagick
decodifica la imagen a RGBA crudo de 8 bits, un binario Mojo la redimensiona
(Lanczos3 separable, SIMD y multihilo, alfa premultiplicado, en sRGB igual que
`magick -resize`) y ImageMagick la vuelve a codificar; luego terminan los
mismos optimizadores que `images` (jpegoptim, pngquant, oxipng, cwebp).

Las salidas llevan -mojo antes de -opt (foto.jpg → foto-2x-mojo-opt.jpg) para
poder compararlas lado a lado con las de `xtool images` (foto-2x-opt.jpg).
La original nunca se modifica.

El binario Mojo se compila solo la primera vez (y cuando cambia la fuente
xtool/mojo/images/resize.mojo) y queda en ~/.cache/xtool/mojo/. Requiere el
compilador `mojo` en el PATH:
  uv tool install mojo --with-executables-from mojo-compiler

Siempre hace falta un escalado (--2x, --1.5x, --scale, -w o -H): sin
redimensionar no hay trabajo para Mojo (usa `xtool images`).
Limitaciones: no soporta SVG (se saltan con aviso), --info ni --lossless;
la salida es siempre de 8 bits por canal y solo se toma el primer frame.

Uso:
  xtool images-mojo --2x <archivo|directorio>...
  xtool images-mojo -w 800 fotos/           # 800 de ancho, alto proporcional
  xtool images-mojo --bench -w 1000 foto.jpg  # Mojo vs ImageMagick, sin escribir

Flags:
  --2x, --1.5x     Escalar 200% / 150%
  --scale N        Escala arbitraria (ej. --scale 0.5)
  -w, --width N    Ancho final en px; el alto se calcula proporcional
  -H, --height N   Alto final en px; el ancho se calcula proporcional
                   (con ambos: encaja dentro de NxM sin deformar)
  -q, --quality N  Calidad JPG/WebP, default 82 (en PNG acota pngquant)
  --to-webp        Convertir la salida a WebP (foto.jpg → foto-2x-mojo-opt.webp)
  --force          Sobrescribir salidas existentes
  --dry            Solo listar qué se haría, sin escribir nada
  --yes            No pedir confirmaciones (ni para instalar herramientas)
  --bench          No escribe nada: mide el redimensionado de Mojo contra
                   `magick -filter Lanczos -resize` sobre la misma entrada
                   cruda (mínimo de N repeticiones) y compara la calidad (PSNR)
  --reps N         Repeticiones del benchmark (default 5)
  --               Trata el resto de argumentos como rutas

Ejemplos:
  xtool images-mojo --2x --force header.png
  xtool images-mojo --to-webp -q 80 -w 1200 banner.jpg
  xtool images-mojo --bench --2x foto.jpg
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MOJO_SRC = Path(__file__).resolve().parent.parent / "mojo" / "images" / "resize.mojo"
MOJO_HINT = "uv tool install mojo --with-executables-from mojo-compiler"


def _cache_dir():
  base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
  return Path(base) / "xtool" / "mojo"


def _parse(argv, img):
  """Extrae los flags propios (--bench, --reps) y delega el resto a images."""
  bench, reps, rest = False, 5, []
  i = 0
  while i < len(argv):
    a = argv[i]
    if a == "--":
      rest += argv[i:]
      break
    if a == "--bench":
      bench = True
    elif a == "--reps":
      i += 1
      try:
        reps = int(argv[i]) if i < len(argv) else 0
      except ValueError:
        reps = 0
      if reps < 1:
        raise ValueError("--reps requiere un entero positivo (ej. --reps 5)")
    elif a in ("--info", "--lossless"):
      raise ValueError(f"{a} no está soportado en images-mojo (usa xtool images {a})")
    else:
      rest.append(a)
    i += 1
  opts, paths = img._parse(rest)
  if not (opts["scale"] or opts["width"] or opts["height"]):
    raise ValueError("Falta un escalado (--2x, --1.5x, --scale N, -w N o -H N): "
                     "sin redimensionar no hay trabajo para Mojo (usa xtool images)")
  opts["bench"], opts["reps"] = bench, reps
  return opts, paths


def _dst_for(src: Path, opts, img):
  ext = ".webp" if opts["to_webp"] else src.suffix.lower()
  return src.with_name(f"{src.stem}{img._size_tag(opts)}-mojo-opt{ext}")


# ── Binario Mojo ─────────────────────────────────────────────────────────────

def _ensure_binary():
  """Ruta al binario compilado; lo (re)compila si falta o la fuente es más nueva."""
  binary = _cache_dir() / "resize"
  if binary.is_file() and binary.stat().st_mtime >= MOJO_SRC.stat().st_mtime:
    return binary
  mojo = shutil.which("mojo")
  if not mojo:
    print("✗ No se encontró el compilador de Mojo (`mojo`) en el PATH.")
    print(f"  Instálalo en espacio de usuario: {MOJO_HINT}")
    print("  (o con pixi: https://mojolang.org/docs/manual/install)")
    return None
  binary.parent.mkdir(parents=True, exist_ok=True)
  print("→ Compilando el kernel Mojo (solo la primera vez)...", flush=True)
  t0 = time.perf_counter()
  tmp = binary.with_name("resize.tmp")
  r = subprocess.run([mojo, "build", "-O3", str(MOJO_SRC), "-o", str(tmp)],
                     capture_output=True, text=True)
  if r.returncode != 0 or not tmp.is_file():
    print("✗ Falló la compilación de Mojo:")
    print((r.stderr or r.stdout).strip())
    return None
  tmp.replace(binary)
  print(f"  listo en {time.perf_counter() - t0:.1f}s → {binary}")
  return binary


def _mojo_resize(binary, raw_in, size, raw_out, target, reps=1):
  """Ejecuta el kernel. Devuelve (ms del kernel, ms del proceso completo)."""
  cmd = [str(binary), str(raw_in), str(size[0]), str(size[1]),
         str(raw_out), str(target[0]), str(target[1]), str(reps)]
  t0 = time.perf_counter()
  r = subprocess.run(cmd, capture_output=True, text=True)
  wall = (time.perf_counter() - t0) * 1000
  m = re.search(r"kernel_ms=([0-9.]+)", r.stdout)
  if r.returncode != 0 or not m:
    detail = (r.stderr or r.stdout or "").strip().splitlines()
    raise RuntimeError("kernel Mojo: " + (detail[-1] if detail else f"exit {r.returncode}"))
  return float(m.group(1)), wall


# ── Pipeline ─────────────────────────────────────────────────────────────────

def _probe(src, img):
  """(ancho, alto, tiene_alfa) del primer frame."""
  r = subprocess.run([img._TOOLS["magick"], "identify", "-format", "%w %h %A\n",
                      str(src)], capture_output=True, text=True)
  try:
    w, h, a = r.stdout.split()[:3]
    return int(w), int(h), a.lower() not in ("false", "undefined")
  except ValueError:
    raise RuntimeError("no se pudieron leer las dimensiones")


def _decode(src, raw, img):
  img._run_tool([img._TOOLS["magick"], f"{src}[0]", "-depth", "8", f"rgba:{raw}"])


def _encode(raw, size, alpha, out, img, extra=()):
  args = [img._TOOLS["magick"], "-size", f"{size[0]}x{size[1]}", "-depth", "8",
          f"rgba:{raw}"]
  if not alpha:
    args += ["-alpha", "off"]
  img._run_tool([*args, "-strip", *extra, str(out)])


def _process(src, dst, opts, binary, tmp, img):
  w, h, alpha = _probe(src, img)
  target = img._target_size((w, h), opts)
  raw_in, raw_out = Path(tmp) / "in.rgba", Path(tmp) / "out.rgba"
  _decode(src, raw_in, img)
  kernel_ms, _ = _mojo_resize(binary, raw_in, (w, h), raw_out, target)
  plain = img._no_resize(opts)  # ya está al tamaño final
  ext = src.suffix.lower()
  if opts["to_webp"] or ext == ".webp":
    png = Path(tmp) / "resized.png"
    _encode(raw_out, target, alpha, png, img)
    img._optimize_webp(png, dst, plain, tmp)
  elif ext in (".jpg", ".jpeg"):
    jpg = Path(tmp) / "resized.jpg"
    _encode(raw_out, target, False, jpg, img, ("-quality", str(opts["quality"])))
    img._optimize_jpg(jpg, dst, plain)
  else:
    png = Path(tmp) / "resized.png"
    _encode(raw_out, target, alpha, png, img)
    img._optimize_png(png, dst, plain, tmp)
  return target, kernel_ms


# ── Benchmark ────────────────────────────────────────────────────────────────

def _best_ms(cmd, reps):
  best = float("inf")
  for _ in range(reps):
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True)
    best = min(best, (time.perf_counter() - t0) * 1000)
    if r.returncode != 0:
      raise RuntimeError((r.stderr or "").strip() or f"exit {r.returncode}")
  return best


def _psnr(a, b, img):
  r = subprocess.run([img._TOOLS["magick"], "compare", "-metric", "PSNR",
                      str(a), str(b), "null:"], capture_output=True, text=True)
  m = re.match(r"\s*([0-9.]+|inf)", r.stderr or r.stdout or "")
  return m.group(1) if m else "?"


def _bench(src, opts, binary, tmp, img):
  w, h, _ = _probe(src, img)
  target = img._target_size((w, h), opts)
  raw_in, raw_out = Path(tmp) / "in.rgba", Path(tmp) / "out.rgba"
  _decode(src, raw_in, img)
  reps = opts["reps"]
  magick = img._TOOLS["magick"]
  rgba_in = ["-size", f"{w}x{h}", "-depth", "8", f"rgba:{raw_in}"]
  geom = f"{target[0]}x{target[1]}!"

  kernel_ms, _ = _mojo_resize(binary, raw_in, (w, h), raw_out, target, reps)
  proc_ms = min(_mojo_resize(binary, raw_in, (w, h), raw_out, target)[1]
                for _ in range(reps))
  # ImageMagick: leer+redimensionar menos solo leer (aísla el -resize).
  base_ms = _best_ms([magick, *rgba_in, "null:"], reps)
  im_full = _best_ms([magick, *rgba_in, "-filter", "Lanczos", "-resize", geom,
                      "null:"], reps)
  im_ms = max(im_full - base_ms, 0.001)

  im_raw = Path(tmp) / "im.rgba"
  img._run_tool([magick, *rgba_in, "-filter", "Lanczos", "-resize", geom,
                 "-depth", "8", f"rgba:{im_raw}"])
  pngs = []
  for name, raw in (("mojo", raw_out), ("im", im_raw)):
    png = Path(tmp) / f"bench-{name}.png"
    _encode(raw, target, True, png, img)
    pngs.append(png)
  psnr = _psnr(*pngs, img)

  rel = os.path.normpath(src)
  print(f"{rel}  {w}×{h} → {target[0]}×{target[1]}  (Lanczos3, mínimo de {reps})")
  print(f"  Mojo kernel:            {kernel_ms:8.1f} ms  (solo cómputo, sin E/S)")
  print(f"  Mojo proceso completo:  {proc_ms:8.1f} ms  (lanzar + leer/escribir RGBA crudo)")
  print(f"  ImageMagick -resize:    {im_ms:8.1f} ms  ({im_full:.1f} ms total − "
        f"{base_ms:.1f} ms solo lectura)")
  print(f"  → kernel Mojo {im_ms / kernel_ms:.1f}× · proceso Mojo "
        f"{im_ms / proc_ms:.1f}× respecto a ImageMagick")
  print(f"  Calidad: PSNR Mojo vs ImageMagick Lanczos = {psnr} dB"
        " (>40 dB: indistinguible a simple vista)")


# ── Main ─────────────────────────────────────────────────────────────────────

def main(argv=None):
  argv = sys.argv[1:] if argv is None else list(argv)
  from xtool.tools import images as img  # solo define funciones: sin efectos

  try:
    opts, paths = _parse(argv, img)
  except ValueError as e:
    print(f"✗ {e}")
    print("Uso: xtool images-mojo (--2x|--1.5x|--scale N|-w N|-H N) [-q N] [--to-webp]")
    print("                       [--bench [--reps N]] [--dry] [--force] [--yes]"
          " <archivo|directorio>...")
    return 1

  errors = []
  scan_mode = not paths
  if scan_mode:
    files = img._scan_images(Path.cwd())
  else:
    files, errors = img._collect(paths)
    for e in errors:
      print(f"✗ {e}")
  svgs = [f for f in files if img._is_svg(f)]
  for f in svgs:
    print(f"– {os.path.normpath(f)}: SVG no soportado en images-mojo (usa xtool images)")
  files = [f for f in files if not img._is_svg(f)]
  if not files:
    print("No hay imágenes raster (jpg, png, webp) que procesar.")
    return 1
  if scan_mode:
    print(f"Imágenes encontradas en {Path.cwd()}:")
    for f in files:
      print(f"  {os.path.normpath(f)} ({img._fmt_size(f.stat().st_size)})")

  if opts["bench"]:
    if not img._ensure_tools(["magick"], opts["yes"]):
      return 1
    binary = _ensure_binary()
    if not binary:
      return 1
    failed = False
    with tempfile.TemporaryDirectory(prefix="xtool-images-mojo-") as tmp:
      for i, src in enumerate(files):
        if i:
          print()
        try:
          _bench(src, opts, binary, tmp, img)
        except (RuntimeError, OSError) as e:
          print(f"✗ {os.path.normpath(src)}: {e}")
          failed = True
    return 1 if failed or errors else 0

  work, seen_dst = [], set()
  for src in files:
    dst = _dst_for(src, opts, img)
    key = str(dst.resolve())
    if key in seen_dst:
      print(f"✗ {os.path.normpath(src)}: colisión de destino con otra imagen ({dst.name})")
      errors.append(dst.name)
    elif dst.exists() and not opts["force"]:
      print(f"– {os.path.normpath(src)} → {dst.name}: ya existe (usar --force)")
    else:
      seen_dst.add(key)
      work.append((src, dst))

  if opts["dry"]:
    if work:
      print("\n--dry: se crearían:")
      for src, dst in work:
        print(f"  {os.path.normpath(src)} → {os.path.normpath(dst)}")
    else:
      print("Nada que hacer.")
    return 1 if errors else 0

  if not work:
    print("Nada que hacer.")
    return 1 if errors else 0

  if scan_mode and not opts["yes"] and not img._ask(f"\n¿Procesar {len(work)} imágenes?"):
    print("Cancelado.")
    return 1

  if not img._ensure_tools(img._needed_binaries([s for s, _ in work], opts), opts["yes"]):
    return 1
  binary = _ensure_binary()
  if not binary:
    return 1

  done, failed, total_kernel = 0, [], 0.0
  total_in = total_out = 0
  with tempfile.TemporaryDirectory(prefix="xtool-images-mojo-") as tmp:
    for src, dst in work:
      rel = os.path.normpath(src)
      try:
        (tw, th), kernel_ms = _process(src, dst, opts, binary, tmp, img)
        size_in, size_out = src.stat().st_size, dst.stat().st_size
        total_in, total_out = total_in + size_in, total_out + size_out
        total_kernel += kernel_ms
        pct = (1 - size_out / size_in) * 100 if size_in else 0.0
        sign = "-" if pct >= 0 else "+"
        print(f"✓ {rel} → {os.path.normpath(dst)}  ({tw}×{th}, "
              f"{img._fmt_size(size_in)} → {img._fmt_size(size_out)}, "
              f"{sign}{abs(pct):.0f}%, Mojo {kernel_ms:.1f} ms)")
        done += 1
      except (RuntimeError, OSError) as e:
        print(f"✗ {rel}: {e}")
        failed.append(rel)

  summary = f"\n✓ {done} procesada(s)"
  if total_in:
    pct = (1 - total_out / total_in) * 100
    summary += (f" · {img._fmt_size(total_in)} → {img._fmt_size(total_out)}"
                f" ({'-' if pct >= 0 else '+'}{abs(pct):.0f}%)")
  summary += f" · {total_kernel:.1f} ms en el kernel Mojo"
  print(summary)
  if failed:
    print(f"✗ {len(failed)} con error")
  return 1 if failed or errors else 0


if __name__ == "__main__":
  sys.exit(main())
