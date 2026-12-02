# Redimensionado RGBA8 con filtro Lanczos3 separable (SIMD + multihilo).
#
# Uso: resize <in.rgba> <w0> <h0> <out.rgba> <w1> <h1> [repeticiones]
#
# Entrada/salida: píxeles RGBA de 8 bits crudos (como `magick ... rgba:-`).
# Trabaja en float32 con alfa premultiplicado y en el espacio de color tal
# cual viene (sRGB, igual que `magick -resize`). Imprime en stdout
# `kernel_ms=<min>` (solo el cómputo, sin E/S) para el benchmark.

from std.sys import argv
from std.time import perf_counter_ns
from std.math import floor, ceil, sin, pi
from std.memory import unsafe_memcpy
from std.memory.alloc import unsafe_alloc
from std.runtime import parallelism_level
# En Mojo 1.2 `parallelize` ya no está en std (se movió al paquete MAX), así
# que se usa directamente TaskGroup, el sustrato privado sobre el que se
# construye; puede cambiar entre versiones de Mojo.
from std.runtime._asyncrt import TaskGroup

comptime F32Ptr = Pointer[Float32, MutUntrackedOrigin]
comptime I32Ptr = Pointer[Int32, MutUntrackedOrigin]
comptime U8Ptr = Pointer[UInt8, MutUntrackedOrigin]
comptime LANCZOS_A = 3.0


def lanczos3(x: Float64) -> Float64:
  if x == 0.0:
    return 1.0
  if x <= -LANCZOS_A or x >= LANCZOS_A:
    return 0.0
  var px = pi * x
  return LANCZOS_A * sin(px) * sin(px / LANCZOS_A) / (px * px)


struct Weights(Movable):
  """Pesos precalculados de un eje: por cada salida, inicio + n taps."""
  var start: I32Ptr
  var count: I32Ptr
  var w: F32Ptr
  var taps: Int  # máximo de taps por salida (stride de w)
  var n_out: Int

  def __init__(out self, n_in: Int, n_out: Int):
    var scale = Float64(n_in) / Float64(n_out)
    var fscale = scale if scale > 1.0 else 1.0
    var support = LANCZOS_A * fscale
    self.taps = Int(ceil(support)) * 2 + 1
    self.n_out = n_out
    self.start = unsafe_alloc[Int32](n_out)
    self.count = unsafe_alloc[Int32](n_out)
    self.w = unsafe_alloc[Float32](n_out * self.taps)
    for o in range(n_out):
      var center = (Float64(o) + 0.5) * scale
      var lo = Int(floor(center - support + 0.5))
      var hi = Int(floor(center + support + 0.5))
      if lo < 0:
        lo = 0
      if hi > n_in:
        hi = n_in
      var n = hi - lo
      if n > self.taps:
        n = self.taps
      var total = 0.0
      for k in range(n):
        var v = lanczos3((Float64(lo + k) - center + 0.5) / fscale)
        self.w[unsafe_offset=o * self.taps + k] = Float32(v)
        total += v
      if total != 0.0:
        for k in range(n):
          self.w[unsafe_offset=o * self.taps + k] = Float32(Float64(self.w[unsafe_offset=o * self.taps + k]) / total)
      self.start[unsafe_offset=o] = Int32(lo)
      self.count[unsafe_offset=o] = Int32(n)

  def __deinit__(deinit self):
    self.start.unsafe_free()
    self.count.unsafe_free()
    self.w.unsafe_free()


# ── Pasadas (cada una procesa un rango de filas [r0, r1)) ───────────────────

def to_float_rows(src: U8Ptr, dst: F32Ptr, w: Int, r0: Int, r1: Int):
  """RGBA u8 → float32 con alfa premultiplicado."""
  comptime inv = Float32(1.0 / 255.0)
  for i in range(r0 * w, r1 * w):
    var p = src.unsafe_offset(i * 4).unsafe_load[width=4]().cast[DType.float32]()
    var a = p[3] * inv
    dst.unsafe_offset(i * 4).unsafe_store(0, SIMD[DType.float32, 4](p[0] * a, p[1] * a, p[2] * a, p[3]))


def horiz_rows(src: F32Ptr, w0: Int, dst: F32Ptr, w1: Int,
               wx_start: I32Ptr, wx_count: I32Ptr, wx: F32Ptr, taps: Int,
               r0: Int, r1: Int):
  """Filtro horizontal: una SIMD de 4 canales por píxel."""
  for y in range(r0, r1):
    var row = src.unsafe_offset(y * w0 * 4)
    var out = dst.unsafe_offset(y * w1 * 4)
    for x in range(w1):
      var s = Int(wx_start[unsafe_offset=x])
      var n = Int(wx_count[unsafe_offset=x])
      var ws = wx.unsafe_offset(x * taps)
      var acc = SIMD[DType.float32, 4](0)
      for k in range(n):
        acc += ws[unsafe_offset=k] * row.unsafe_offset((s + k) * 4).unsafe_load[width=4]()
      out.unsafe_offset(x * 4).unsafe_store(0, acc)


def vert_rows(src: F32Ptr, dst: U8Ptr, w1: Int,
              wy_start: I32Ptr, wy_count: I32Ptr, wy: F32Ptr, taps: Int,
              r0: Int, r1: Int):
  """Filtro vertical vectorizado: 4 píxeles (16 floats) por SIMD, y salida u8."""
  comptime V = 16
  var nf = w1 * 4
  var tmp = unsafe_alloc[Float32](nf)
  for y in range(r0, r1):
    var s = Int(wy_start[unsafe_offset=y])
    var n = Int(wy_count[unsafe_offset=y])
    var ws = wy.unsafe_offset(y * taps)
    var i = 0
    while i + V <= nf:
      var acc = SIMD[DType.float32, V](0)
      for k in range(n):
        acc += ws[unsafe_offset=k] * src.unsafe_offset((s + k) * nf + i).unsafe_load[width=V]()
      tmp.unsafe_offset(i).unsafe_store(0, acc)
      i += V
    while i < nf:
      var acc1 = Float32(0)
      for k in range(n):
        acc1 += ws[unsafe_offset=k] * src[unsafe_offset=(s + k) * nf + i]
      tmp[unsafe_offset=i] = acc1
      i += 1
    # Despremultiplicar, recortar y redondear a u8.
    var out = dst.unsafe_offset(y * nf)
    for x in range(w1):
      var p = tmp.unsafe_offset(x * 4).unsafe_load[width=4]()
      var a = p[3]
      if a < 0.0:
        a = 0.0
      if a > 255.0:
        a = 255.0
      var f = Float32(255.0) / a if a > 0.0 else Float32(0.0)
      var rgb = SIMD[DType.float32, 4](p[0] * f, p[1] * f, p[2] * f, a)
      if a == 0.0:
        rgb = SIMD[DType.float32, 4](0)
      rgb = rgb.clamp(0.0, 255.0) + 0.5
      out.unsafe_offset(x * 4).unsafe_store(0, rgb.cast[DType.uint8]())
  tmp.unsafe_free()


# ── Paralelismo: un task por banda de filas (std.runtime, sin MAX) ─────────

__async def task_to_float(src: U8Ptr, dst: F32Ptr, w: Int, r0: Int, r1: Int):
  to_float_rows(src, dst, w, r0, r1)


__async def task_horiz(src: F32Ptr, w0: Int, dst: F32Ptr, w1: Int,
                       a: I32Ptr, b: I32Ptr, c: F32Ptr, taps: Int,
                       r0: Int, r1: Int):
  horiz_rows(src, w0, dst, w1, a, b, c, taps, r0, r1)


__async def task_vert(src: F32Ptr, dst: U8Ptr, w1: Int,
                      a: I32Ptr, b: I32Ptr, c: F32Ptr, taps: Int,
                      r0: Int, r1: Int):
  vert_rows(src, dst, w1, a, b, c, taps, r0, r1)


def band(rows: Int, parts: Int, i: Int) -> Tuple[Int, Int]:
  var q = rows // parts
  var r = rows % parts
  var a = i * q + (i if i < r else r)
  return (a, a + q + (1 if i < r else 0))


def resize(src: U8Ptr, w0: Int, h0: Int, dst: U8Ptr, w1: Int, h1: Int,
           wx: Weights, wy: Weights, workers: Int):
  var fin = unsafe_alloc[Float32](w0 * h0 * 4)
  var mid = unsafe_alloc[Float32](w1 * h0 * 4)

  var p = workers if workers < h0 else h0
  var g1 = TaskGroup()
  for i in range(p):
    var b = band(h0, p, i)
    g1.create_task(task_to_float(src, fin, w0, b[0], b[1]))
  g1.wait()

  var g2 = TaskGroup()
  for i in range(p):
    var b = band(h0, p, i)
    g2.create_task(task_horiz(fin, w0, mid, w1, wx.start, wx.count, wx.w, wx.taps, b[0], b[1]))
  g2.wait()

  var q = workers if workers < h1 else h1
  var g3 = TaskGroup()
  for i in range(q):
    var b = band(h1, q, i)
    g3.create_task(task_vert(mid, dst, w1, wy.start, wy.count, wy.w, wy.taps, b[0], b[1]))
  g3.wait()

  fin.unsafe_free()
  mid.unsafe_free()


def main() raises:
  var args = argv()
  if len(args) < 7:
    print("uso: resize <in.rgba> <w0> <h0> <out.rgba> <w1> <h1> [repeticiones]")
    raise Error("argumentos insuficientes")
  var w0 = atol(args[2])
  var h0 = atol(args[3])
  var w1 = atol(args[5])
  var h1 = atol(args[6])
  var reps = atol(args[7]) if len(args) > 7 else 1

  var data: List[UInt8]
  with open(args[1], "r") as f:
    data = f.read_bytes()
  if len(data) != w0 * h0 * 4:
    raise Error("tamaño de entrada no coincide con w0*h0*4")

  var src = unsafe_alloc[UInt8](w0 * h0 * 4)
  unsafe_memcpy(dest=src, src=data.unsafe_ptr(), count=len(data))
  var dst = unsafe_alloc[UInt8](w1 * h1 * 4)
  var workers = parallelism_level()

  var best = Int.MAX
  for _ in range(reps):
    var t0 = perf_counter_ns()
    var wx = Weights(w0, w1)
    var wy = Weights(h0, h1)
    resize(src, w0, h0, dst, w1, h1, wx, wy, workers)
    var dt = perf_counter_ns() - t0
    if dt < best:
      best = dt

  with open(args[4], "w") as f:
    f.write_bytes(Span[UInt8, MutUntrackedOrigin](unsafe_ptr=dst, length=w1 * h1 * 4))
  print("kernel_ms=" + String(Float64(best) / 1e6) + " threads=" + String(workers))
  src.unsafe_free()
  dst.unsafe_free()
