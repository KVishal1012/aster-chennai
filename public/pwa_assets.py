"""Zero-dependency PWA PNG icon and service worker generators for ASTER Public."""

from __future__ import annotations

import json
import math
import struct
import zlib


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _blend(dst: tuple[int, int, int, int], src: tuple[int, int, int, int], alpha: float) -> tuple[int, int, int, int]:
    if alpha <= 0.0:
        return dst
    a = min(1.0, max(0.0, alpha))
    inv = 1.0 - a
    return (
        int(round(src[0] * a + dst[0] * inv)),
        int(round(src[1] * a + dst[1] * inv)),
        int(round(src[2] * a + dst[2] * inv)),
        max(dst[3], int(round(src[3] * a + dst[3] * inv))),
    )


def _dist_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    vx, vy = x2 - x1, y2 - y1
    wx, wy = px - x1, py - y1
    c1 = vx * wx + vy * wy
    if c1 <= 0.0:
        return math.hypot(px - x1, py - y1)
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        return math.hypot(px - x2, py - y2)
    t = c1 / c2
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def render_aster_icon_png(size: int) -> bytes:
    """Render a crisp RGBA PNG matching the ASTER SVG emblem using stdlib only."""
    if size <= 0:
        raise ValueError(f"Icon size must be positive, got {size}")
    scale = size / 128.0
    bg_start = (15, 23, 42)   # #0f172a
    bg_end = (3, 105, 161)    # #0369a1
    cyan = (56, 189, 248, 255)      # #38bdf8
    emerald = (52, 211, 153, 255)   # #34d399
    amber = (251, 191, 36, 255)     # #fbbf24

    corner_r = 28.0 * scale
    cx, cy = 64.0 * scale, 60.0 * scale
    ring_r = 28.0 * scale
    ring_half_w = 3.6 * scale
    cross_arm = 32.0 * scale
    cross_half_w = 3.0 * scale
    dot_r = 9.5 * scale
    aa = max(1.0, 0.85 * scale)

    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type 0 (None)
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            # Rounded-square signed distance
            dx = max(abs(px - size * 0.5) - (size * 0.5 - corner_r), 0.0)
            dy = max(abs(py - size * 0.5) - (size * 0.5 - corner_r), 0.0)
            sd_rect = math.hypot(dx, dy) - corner_r
            if sd_rect >= aa:
                rows.extend((0, 0, 0, 0))
                continue

            t = (px + py) / (2.0 * size)
            r = int(round(bg_start[0] + (bg_end[0] - bg_start[0]) * t))
            g = int(round(bg_start[1] + (bg_end[1] - bg_start[1]) * t))
            b = int(round(bg_start[2] + (bg_end[2] - bg_start[2]) * t))
            bg_alpha = 1.0 if sd_rect <= -aa else max(0.0, min(1.0, 0.5 - sd_rect / (2.0 * aa)))
            pix = (r, g, b, int(round(255 * bg_alpha)))

            # Cyan ring
            d_ring = abs(math.hypot(px - cx, py - cy) - ring_r) - ring_half_w
            if d_ring < aa:
                a_ring = 1.0 if d_ring <= -aa else max(0.0, min(1.0, 0.5 - d_ring / (2.0 * aa)))
                pix = _blend(pix, cyan, a_ring)

            # Emerald transit cross
            d_v = _dist_segment(px, py, cx, cy - cross_arm, cx, cy + cross_arm) - cross_half_w
            d_h = _dist_segment(px, py, cx - cross_arm, cy, cx + cross_arm, cy) - cross_half_w
            d_cross = min(d_v, d_h)
            if d_cross < aa:
                a_cross = 1.0 if d_cross <= -aa else max(0.0, min(1.0, 0.5 - d_cross / (2.0 * aa)))
                pix = _blend(pix, emerald, a_cross)

            # Amber hub dot
            d_dot = math.hypot(px - cx, py - cy) - dot_r
            if d_dot < aa:
                a_dot = 1.0 if d_dot <= -aa else max(0.0, min(1.0, 0.5 - d_dot / (2.0 * aa)))
                pix = _blend(pix, amber, a_dot)

            rows.extend(pix)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


_FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "·": ("00000", "00000", "00000", "00100", "00000", "00000", "00000"),
    "%": ("11001", "11010", "00010", "00100", "01000", "01011", "10011"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "<": ("00010", "00100", "01000", "10000", "01000", "00100", "00010"),
    ">": ("01000", "00100", "00010", "00001", "00010", "00100", "01000"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    "/": ("00001", "00010", "00100", "00100", "01000", "10000", "00000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def _color_for_pct_rgb(pct: float) -> tuple[int, int, int]:
    if pct >= 90.0:
        return (16, 185, 129)
    if pct >= 75.0:
        return (6, 182, 212)
    if pct >= 55.0:
        return (245, 158, 11)
    if pct >= 35.0:
        return (249, 115, 22)
    return (225, 29, 72)


def _draw_text(
    buf: bytearray,
    w: int,
    h: int,
    x0: int,
    y0: int,
    text: str,
    scale: int,
    rgb: tuple[int, int, int],
) -> None:
    r, g, b = rgb
    cursor_x = x0
    step = 6 * scale
    for ch in text.upper():
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for gy, row_str in enumerate(glyph):
            for gx, bit in enumerate(row_str):
                if bit != "1":
                    continue
                px_start = cursor_x + gx * scale
                py_start = y0 + gy * scale
                for py in range(max(0, py_start), min(h, py_start + scale)):
                    base = (py * w + px_start) * 3
                    for px in range(max(0, px_start), min(w, px_start + scale)):
                        idx = (py * w + px) * 3
                        buf[idx] = r
                        buf[idx + 1] = g
                        buf[idx + 2] = b
        cursor_x += step


def _draw_line(
    buf: bytearray,
    w: int,
    h: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    rgb: tuple[int, int, int],
) -> None:
    r, g, b = rgb
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    while True:
        if 0 <= x0 < w and 0 <= y0 < h:
            idx = (y0 * w + x0) * 3
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def _fill_polygon(
    buf: bytearray,
    w: int,
    h: int,
    pts: list[tuple[float, float]],
    rgb: tuple[int, int, int],
    border_rgb: tuple[int, int, int],
) -> None:
    if len(pts) < 3:
        return
    min_y = max(0, int(math.floor(min(p[1] for p in pts))))
    max_y = min(h - 1, int(math.ceil(max(p[1] for p in pts))))
    r, g, b = rgb
    n = len(pts)
    for py in range(min_y, max_y + 1):
        scan_y = py + 0.5
        xs: list[float] = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if (y1 <= scan_y < y2) or (y2 <= scan_y < y1):
                xs.append(x1 + (scan_y - y1) * (x2 - x1) / (y2 - y1))
        if len(xs) < 2:
            continue
        xs.sort()
        row_off = py * w * 3
        for k in range(0, len(xs) - 1, 2):
            sx = max(0, int(math.ceil(xs[k] - 0.5)))
            ex = min(w - 1, int(math.floor(xs[k + 1] - 0.5)))
            for px in range(sx, ex + 1):
                idx = row_off + px * 3
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        _draw_line(buf, w, h, int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)), border_rgb)


def render_og_preview_png(
    wards: list[dict[str, object]] | None = None,
    width: int = 1200,
    height: int = 630,
) -> bytes:
    """Render a 1200x630 OpenGraph / Twitter card PNG with Chennai's 200-ward map using stdlib only."""
    w2 = max(160, width // 2)
    h2 = max(90, height // 2)
    buf = bytearray(w2 * h2 * 3)

    # Background gradient + subtle grid
    c0 = (8, 15, 30)
    c1 = (7, 42, 74)
    for y in range(h2):
        ty = y / max(1, h2 - 1)
        row_off = y * w2 * 3
        grid_y = (y % 28) == 0
        for x in range(w2):
            tx = x / max(1, w2 - 1)
            t = 0.55 * tx + 0.45 * ty
            r = int(c0[0] + (c1[0] - c0[0]) * t)
            g = int(c0[1] + (c1[1] - c0[1]) * t)
            b = int(c0[2] + (c1[2] - c0[2]) * t)
            if grid_y or (x % 28) == 0:
                r = min(255, r + 5)
                g = min(255, g + 8)
                b = min(255, b + 12)
            idx = row_off + x * 3
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b

    # Top accent hairline
    for x in range(w2):
        ratio = x / max(1, w2 - 1)
        rgb = (56, 189, 248) if ratio < 0.5 else (16, 185, 129)
        for py in (0, 1):
            idx = (py * w2 + x) * 3
            buf[idx], buf[idx + 1], buf[idx + 2] = rgb

    # Left circular ASTER emblem
    ecx, ecy = 48, 52
    for py in range(max(0, ecy - 26), min(h2, ecy + 27)):
        for px in range(max(0, ecx - 26), min(w2, ecx + 27)):
            dist = math.hypot(px - ecx, py - ecy)
            idx = (py * w2 + px) * 3
            if dist <= 22.0:
                buf[idx], buf[idx + 1], buf[idx + 2] = (12, 34, 62)
            if 13.5 <= dist <= 17.5:
                buf[idx], buf[idx + 1], buf[idx + 2] = (56, 189, 248)
            if (abs(px - ecx) <= 2 and abs(py - ecy) <= 18) or (abs(py - ecy) <= 2 and abs(px - ecx) <= 18):
                buf[idx], buf[idx + 1], buf[idx + 2] = (52, 211, 153)
            if dist <= 5.0:
                buf[idx], buf[idx + 1], buf[idx + 2] = (251, 191, 36)

    # Left column typography
    _draw_text(buf, w2, h2, 82, 36, "ARUGIL", 3, (248, 250, 252))
    _draw_text(buf, w2, h2, 82, 60, "CHENNAI TRANSIT", 2, (56, 189, 248))

    _draw_text(buf, w2, h2, 28, 108, "200-WARD TRANSIT", 2, (248, 250, 252))
    _draw_text(buf, w2, h2, 28, 128, "WALK-ACCESS EXPLORER", 2, (248, 250, 252))

    _draw_text(buf, w2, h2, 28, 166, "FREQUENT BUSES · METRO · MRTS · SUBURBAN", 1, (203, 213, 225))
    _draw_text(buf, w2, h2, 28, 182, "LIVE MTC BUS GPS · CORRIDOR BOTTLENECKS", 1, (148, 163, 184))
    _draw_text(buf, w2, h2, 28, 198, "EPSG:32644 METRIC · POWERED BY ASTER", 1, (148, 163, 184))

    # 5-tier swatch strip
    _draw_text(buf, w2, h2, 28, 244, "FREQUENT ACCESS TIERS:", 1, (203, 213, 225))
    swatches = [
        ((225, 29, 72), "<35%"),
        ((249, 115, 22), "35-54%"),
        ((245, 158, 11), "55-74%"),
        ((6, 182, 212), "75-89%"),
        ((16, 185, 129), "90%+"),
    ]
    for si, (col, lbl) in enumerate(swatches):
        bx = 28 + si * 56
        by = 258
        for py in range(by, by + 10):
            for px in range(bx, bx + 48):
                idx = (py * w2 + px) * 3
                buf[idx], buf[idx + 1], buf[idx + 2] = col
        _draw_text(buf, w2, h2, bx, by + 14, lbl, 1, (203, 213, 225))

    # Right-hand choropleth panel
    panel_x0, panel_y0, panel_x1, panel_y1 = 336, 18, 580, 296
    for py in range(panel_y0, panel_y1):
        for px in range(panel_x0, panel_x1):
            idx = (py * w2 + px) * 3
            if py in (panel_y0, panel_y1 - 1) or px in (panel_x0, panel_x1 - 1):
                buf[idx], buf[idx + 1], buf[idx + 2] = (56, 189, 248)
            else:
                buf[idx], buf[idx + 1], buf[idx + 2] = (11, 22, 42)

    ward_rings: list[tuple[list[list[tuple[float, float]]], tuple[int, int, int]]] = []
    min_lon, min_lat = float("inf"), float("inf")
    max_lon, max_lat = float("-inf"), float("-inf")
    for ward in wards or []:
        if not isinstance(ward, dict):
            continue
        geom = ward.get("geometry")
        if not isinstance(geom, dict):
            continue
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if not coords:
            continue
        raw_rings = [coords[0]] if gtype == "Polygon" else [poly[0] for poly in coords if poly]
        rings_ll: list[list[tuple[float, float]]] = []
        for ring in raw_rings:
            pts: list[tuple[float, float]] = []
            for pt in ring:
                if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                    continue
                lon, lat = float(pt[0]), float(pt[1])
                if lon < min_lon:
                    min_lon = lon
                if lon > max_lon:
                    max_lon = lon
                if lat < min_lat:
                    min_lat = lat
                if lat > max_lat:
                    max_lat = lat
                pts.append((lon, lat))
            if len(pts) >= 3:
                rings_ll.append(pts)
        metrics = ward.get("metrics") or {}
        mode_map = metrics.get("all_including_expired") or metrics.get("active_only") or {}
        cell = (mode_map.get("weekday_am") or {}).get("800") or {}
        freq_pct = float(cell.get("frequent_service_area_pct", 0.0) or 0.0)
        if rings_ll:
            ward_rings.append((rings_ll, _color_for_pct_rgb(freq_pct)))

    if ward_rings and max_lon > min_lon and max_lat > min_lat:
        pad = 12.0
        cos_lat = math.cos(math.radians(0.5 * (min_lat + max_lat)))
        span_x = (max_lon - min_lon) * cos_lat
        span_y = max_lat - min_lat
        avail_w = (panel_x1 - panel_x0) - 2 * pad
        avail_h = (panel_y1 - panel_y0) - 2 * pad
        scale = min(avail_w / max(span_x, 1e-6), avail_h / max(span_y, 1e-6))
        draw_w = span_x * scale
        draw_h = span_y * scale
        ox = panel_x0 + ((panel_x1 - panel_x0) - draw_w) * 0.5
        oy = panel_y0 + ((panel_y1 - panel_y0) - draw_h) * 0.5
        for rings_ll, fill_rgb in ward_rings:
            for ring in rings_ll:
                proj = [
                    (ox + (lon - min_lon) * cos_lat * scale, oy + (max_lat - lat) * scale)
                    for lon, lat in ring
                ]
                _fill_polygon(buf, w2, h2, proj, fill_rgb, (15, 23, 42))

    # Upscale 2x into final RGB PNG rows
    out_w = w2 * 2
    out_h = h2 * 2
    rows = bytearray()
    for y in range(h2):
        row = bytearray(1 + out_w * 3)
        row[0] = 0
        src_off = y * w2 * 3
        for x in range(w2):
            si = src_off + x * 3
            r, g, b = buf[si], buf[si + 1], buf[si + 2]
            di = 1 + x * 6
            row[di], row[di + 1], row[di + 2] = r, g, b
            row[di + 3], row[di + 4], row[di + 5] = r, g, b
        rows.extend(row)
        rows.extend(row)

    ihdr = struct.pack(">IIBBBBB", out_w, out_h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def render_service_worker_js(cache_version: str, precache_urls: list[str]) -> str:
    """Generate a root-scoped offline shell + data-public service worker."""
    cache_name = f"aster-chennai-{cache_version}"
    urls_json = json.dumps(precache_urls, indent=2)
    return f"""const CACHE_NAME = {json.dumps(cache_name)};
const PRECACHE_URLS = {urls_json};

self.addEventListener("install", (event) => {{
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE_URLS)).catch(() => null)
  );
  self.skipWaiting();
}});

self.addEventListener("activate", (event) => {{
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k.startsWith("aster-chennai-") && k !== CACHE_NAME)
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
}});

self.addEventListener("fetch", (event) => {{
  const req = event.request;
  if (!req || req.method !== "GET") return;
  let url;
  try {{
    url = new URL(req.url);
  }} catch (_) {{
    return;
  }}
  if (url.origin !== self.location.origin) return;

  if (req.mode === "navigate") {{
    event.respondWith(
      fetch(req)
        .then((resp) => {{
          if (resp && resp.ok) {{
            const copy = resp.clone();
            caches.open(CACHE_NAME).then((c) => c.put("./index.html", copy)).catch(() => null);
          }}
          return resp;
        }})
        .catch(() => caches.match("./index.html"))
    );
    return;
  }}

  if (url.pathname.includes("/data-public/")) {{
    event.respondWith(
      caches.open(CACHE_NAME).then((cache) =>
        cache.match(req).then((cached) => {{
          const net = fetch(req)
            .then((resp) => {{
              if (resp && resp.ok) cache.put(req, resp.clone()).catch(() => null);
              return resp;
            }})
            .catch(() => cached);
          return cached || net;
        }})
      )
    );
    return;
  }}

  if (url.pathname.includes("/assets/")) {{
    event.respondWith(
      caches.open(CACHE_NAME).then((cache) =>
        cache.match(req).then((cached) => {{
          if (cached) return cached;
          return fetch(req).then((resp) => {{
            if (resp && resp.ok) cache.put(req, resp.clone()).catch(() => null);
            return resp;
          }});
        }})
      )
    );
  }}
}});

self.addEventListener("push", (event) => {{
  let data = {{ title: "Arugil · Chennai Transit", body: "Commute corridor update", url: "/" }};
  try {{
    if (event.data) {{
      const parsed = event.data.json();
      if (parsed && typeof parsed === "object") {{
        data = {{ ...data, ...parsed }};
      }}
    }}
  }} catch (_) {{
    try {{
      const txt = event.data ? event.data.text() : "";
      if (txt) data.body = txt;
    }} catch (_) {{}}
  }}
  event.waitUntil(
    self.registration.showNotification(String(data.title || "Arugil"), {{
      body: String(data.body || ""),
      icon: "./assets/icon-192.png",
      badge: "./assets/icon-192.png",
      tag: data.tag ? String(data.tag) : "arugil-commute",
      data: {{ url: String(data.url || "/") }},
    }})
  );
}});

self.addEventListener("notificationclick", (event) => {{
  event.notification.close();
  const targetUrl = (event.notification && event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    self.clients.matchAll({{ type: "window", includeUncontrolled: true }}).then((clients) => {{
      for (const client of clients) {{
        if ("focus" in client) {{
          if ("navigate" in client && targetUrl) {{
            client.navigate(targetUrl).catch(() => null);
          }}
          return client.focus();
        }}
      }}
      if (self.clients.openWindow) return self.clients.openWindow(targetUrl);
      return null;
    }})
  );
}});
"""
