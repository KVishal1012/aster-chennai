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
"""
