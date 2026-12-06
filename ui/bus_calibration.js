/**
 * ASTER Chennai — Road-Centerline Live Bus Calibrator & Polyline Animator
 *
 * Projects raw MTC GTFS-RT GPS coordinates onto Chennai road-snapped polylines,
 * filters off-road/depot/waterway outliers, enforces max road discrepancy <= 1e-3,
 * and animates transitions strictly along connected road polylines.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  }
  if (root && typeof root === 'object') {
    root.AsterBusCalibrator = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : typeof window !== 'undefined' ? window : this, function () {
  'use strict';

  const ROAD_NETWORK_URL =
    'https://api.reclaim.city/traffic/v1/chennai/speeds?when=typical&hour=9&min_buses=0&limit=15000';
  const MAX_DISCREPANCY_TOLERANCE = 1e-3;
  const ON_ROUTE_SNAP_GATE_M = 35;
  const UNASSIGNED_SNAP_GATE_M = 18;
  const CHENNAI_BOUNDS = Object.freeze({
    minLat: 12.5,
    maxLat: 13.6,
    minLon: 79.8,
    maxLon: 80.5,
  });
  const CELL_DEG = 0.005;
  const JUNCTION_QUANT = 1e5;
  const MAX_PATH_STRAIGHT_M = 1200;
  const MAX_PATH_LEN_M = 1600;
  const MAX_DIJKSTRA_POPS = 160;
  const M_PER_DEG_LAT = 111320;

  function mPerDegAtLat(lat) {
    return {
      latM: M_PER_DEG_LAT,
      lonM: M_PER_DEG_LAT * Math.cos((lat * Math.PI) / 180),
    };
  }

  function metricDistM(lon1, lat1, lon2, lat2) {
    const midLat = (lat1 + lat2) * 0.5;
    const { latM, lonM } = mPerDegAtLat(midLat);
    return Math.hypot((lon2 - lon1) * lonM, (lat2 - lat1) * latM);
  }

  function segmentBearingDeg(lon1, lat1, lon2, lat2) {
    const midLat = (lat1 + lat2) * 0.5;
    const { latM, lonM } = mPerDegAtLat(midLat);
    const dx = (lon2 - lon1) * lonM;
    const dy = (lat2 - lat1) * latM;
    if (Math.hypot(dx, dy) <= 1e-9) return 0;
    return ((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360;
  }

  function angleDiffDeg(a, b) {
    const d = Math.abs(a - b) % 360;
    return d > 180 ? 360 - d : d;
  }

  function quantKey(lon, lat) {
    return `${Math.round(lon * JUNCTION_QUANT)},${Math.round(lat * JUNCTION_QUANT)}`;
  }

  function cellKey(cx, cy) {
    return `${cx},${cy}`;
  }

  class RoadCalibrator {
    constructor() {
      this.polylines = [];
      this.seenIds = new Set();
      this.microSegs = [];
      this.grid = new Map();
      this.adj = new Map();
      this._fetchPromise = null;
      this._ready = false;
    }

    clear() {
      this.polylines = [];
      this.seenIds.clear();
      this.microSegs = [];
      this.grid.clear();
      this.adj.clear();
      this._fetchPromise = null;
      this._ready = false;
    }

    getStats() {
      return {
        ready: this._ready && this.microSegs.length > 0,
        roadCount: this.polylines.length,
        microSegCount: this.microSegs.length,
        junctionCount: this.adj.size,
      };
    }

    ingestGeoJson(fc) {
      if (!fc || !Array.isArray(fc.features)) return 0;
      let added = 0;
      for (let fi = 0; fi < fc.features.length; fi++) {
        const feat = fc.features[fi];
        if (!feat || !feat.geometry || feat.geometry.type !== 'LineString') continue;
        const rawCoords = feat.geometry.coordinates;
        if (!Array.isArray(rawCoords) || rawCoords.length < 2) continue;

        const cleanCoords = [];
        for (let i = 0; i < rawCoords.length; i++) {
          const pt = rawCoords[i];
          if (!Array.isArray(pt) || pt.length < 2) continue;
          const lon = Number(pt[0]);
          const lat = Number(pt[1]);
          if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
          if (cleanCoords.length > 0) {
            const prev = cleanCoords[cleanCoords.length - 1];
            if (Math.abs(lon - prev[0]) < 1e-9 && Math.abs(lat - prev[1]) < 1e-9) continue;
          }
          cleanCoords.push([lon, lat]);
        }
        if (cleanCoords.length < 2) continue;

        const props = feat.properties || {};
        const first = cleanCoords[0];
        const last = cleanCoords[cleanCoords.length - 1];
        const dedupId =
          props.id != null && String(props.id) !== ''
            ? String(props.id)
            : `${quantKey(first[0], first[1])}|${quantKey(last[0], last[1])}|${cleanCoords.length}`;
        if (this.seenIds.has(dedupId)) continue;
        this.seenIds.add(dedupId);

        const cumDistM = new Array(cleanCoords.length);
        cumDistM[0] = 0;
        for (let i = 0; i < cleanCoords.length - 1; i++) {
          const d = metricDistM(
            cleanCoords[i][0],
            cleanCoords[i][1],
            cleanCoords[i + 1][0],
            cleanCoords[i + 1][1]
          );
          cumDistM[i + 1] = cumDistM[i] + d;
        }
        const totalLenM = cumDistM[cleanCoords.length - 1];
        if (totalLenM <= 0.1) continue;

        const fromStop = String(props.from_stop || '').trim();
        const toStop = String(props.to_stop || '').trim();
        const corridorLabel =
          fromStop && toStop ? `${fromStop} → ${toStop}` : fromStop || toStop || '';
        const startNode = quantKey(first[0], first[1]);
        const endNode = quantKey(last[0], last[1]);

        const polyIdx = this.polylines.length;
        this.polylines.push({
          id: dedupId,
          coords: cleanCoords,
          cumDistM,
          totalLenM,
          fromStop,
          toStop,
          corridorLabel,
          startNode,
          endNode,
        });

        for (let i = 0; i < cleanCoords.length - 1; i++) {
          const lon1 = cleanCoords[i][0];
          const lat1 = cleanCoords[i][1];
          const lon2 = cleanCoords[i + 1][0];
          const lat2 = cleanCoords[i + 1][1];
          const segLenM = cumDistM[i + 1] - cumDistM[i];
          if (segLenM <= 1e-6) continue;
          const bearing = segmentBearingDeg(lon1, lat1, lon2, lat2);
          const segIdx = this.microSegs.length;
          this.microSegs.push({
            lon1,
            lat1,
            lon2,
            lat2,
            lenM: segLenM,
            bearing,
            polyIdx,
            ptIdx: i,
          });

          const cminX = Math.floor(Math.min(lon1, lon2) / CELL_DEG);
          const cmaxX = Math.floor(Math.max(lon1, lon2) / CELL_DEG);
          const cminY = Math.floor(Math.min(lat1, lat2) / CELL_DEG);
          const cmaxY = Math.floor(Math.max(lat1, lat2) / CELL_DEG);
          for (let cx = cminX; cx <= cmaxX; cx++) {
            for (let cy = cminY; cy <= cmaxY; cy++) {
              const k = cellKey(cx, cy);
              let bucket = this.grid.get(k);
              if (!bucket) {
                bucket = [];
                this.grid.set(k, bucket);
              }
              bucket.push(segIdx);
            }
          }
        }

        if (startNode !== endNode) {
          let fwdList = this.adj.get(startNode);
          if (!fwdList) {
            fwdList = [];
            this.adj.set(startNode, fwdList);
          }
          fwdList.push({ polyIdx, toNode: endNode, lenM: totalLenM, costM: totalLenM, forward: true });

          let revList = this.adj.get(endNode);
          if (!revList) {
            revList = [];
            this.adj.set(endNode, revList);
          }
          revList.push({
            polyIdx,
            toNode: startNode,
            lenM: totalLenM,
            costM: totalLenM * 1.15,
            forward: false,
          });
        }

        added++;
      }

      if (this.microSegs.length > 0) {
        this._ready = true;
      }
      return added;
    }

    async ensureReady(customUrl) {
      if (this._ready && this.microSegs.length > 0) {
        return this.getStats();
      }
      if (this._fetchPromise) {
        return this._fetchPromise;
      }
      const url = customUrl || ROAD_NETWORK_URL;
      this._fetchPromise = (async () => {
        try {
          if (typeof fetch !== 'function') {
            return this.getStats();
          }
          const resp = await fetch(url);
          if (!resp || !resp.ok) {
            throw new Error(`HTTP ${resp ? resp.status : 'err'}`);
          }
          const json = await resp.json();
          this.ingestGeoJson(json);
          return this.getStats();
        } catch (_) {
          this._fetchPromise = null;
          return { ...this.getStats(), ready: this._ready && this.microSegs.length > 0 };
        }
      })();
      return this._fetchPromise;
    }

    projectToMicroSeg(lon, lat, seg) {
      const { latM, lonM } = mPerDegAtLat(lat);
      const dx = (seg.lon2 - seg.lon1) * lonM;
      const dy = (seg.lat2 - seg.lat1) * latM;
      const px = (lon - seg.lon1) * lonM;
      const py = (lat - seg.lat1) * latM;
      const l2 = dx * dx + dy * dy;
      const t = l2 <= 1e-12 ? 0 : Math.max(0, Math.min(1, (px * dx + py * dy) / l2));
      const slon = seg.lon1 + t * (seg.lon2 - seg.lon1);
      const slat = seg.lat1 + t * (seg.lat2 - seg.lat1);
      const ex = (lon - slon) * lonM;
      const ey = (lat - slat) * latM;
      const distM = Math.hypot(ex, ey);
      const distDeg = Math.hypot(lon - slon, lat - slat);
      return { lon: slon, lat: slat, t, distM, distDeg };
    }

    calibrateVehicle(input) {
      const lat = Number(input && input.lat);
      const lon = Number(input && input.lon);
      const rawBearing = input && input.bearing != null ? Number(input.bearing) : null;
      const routeId = input && input.routeId ? String(input.routeId).trim() : '';

      if (!Number.isFinite(lat) || !Number.isFinite(lon) || (lat === 0 && lon === 0)) {
        return { calibrated: false, reason: 'invalid_coords', rawOffsetM: Infinity, rawOffsetDeg: Infinity };
      }
      if (
        lat < CHENNAI_BOUNDS.minLat ||
        lat > CHENNAI_BOUNDS.maxLat ||
        lon < CHENNAI_BOUNDS.minLon ||
        lon > CHENNAI_BOUNDS.maxLon
      ) {
        return { calibrated: false, reason: 'out_of_bounds', rawOffsetM: Infinity, rawOffsetDeg: Infinity };
      }
      if (!this.microSegs.length) {
        return { calibrated: false, reason: 'no_road_network', rawOffsetM: Infinity, rawOffsetDeg: Infinity };
      }

      const hasValidBearing = rawBearing != null && Number.isFinite(rawBearing) && rawBearing > 0;
      const cx = Math.floor(lon / CELL_DEG);
      const cy = Math.floor(lat / CELL_DEG);

      let best = null;
      let bestScore = Infinity;

      for (let dcx = -1; dcx <= 1; dcx++) {
        for (let dcy = -1; dcy <= 1; dcy++) {
          const bucket = this.grid.get(cellKey(cx + dcx, cy + dcy));
          if (!bucket) continue;
          for (let i = 0; i < bucket.length; i++) {
            const seg = this.microSegs[bucket[i]];
            const proj = this.projectToMicroSeg(lon, lat, seg);
            const headingPenM = hasValidBearing ? (angleDiffDeg(rawBearing, seg.bearing) / 180) * 12 : 0;
            const score = proj.distM + headingPenM;
            if (score < bestScore) {
              bestScore = score;
              best = { seg, proj };
            }
          }
        }
      }

      const maxGateM = routeId ? ON_ROUTE_SNAP_GATE_M : UNASSIGNED_SNAP_GATE_M;
      if (!best || best.proj.distM > maxGateM) {
        return {
          calibrated: false,
          reason: 'off_road',
          rawOffsetM: best ? best.proj.distM : Infinity,
          rawOffsetDeg: best ? best.proj.distDeg : Infinity,
        };
      }

      const verify = this.projectToMicroSeg(best.proj.lon, best.proj.lat, best.seg);
      if (verify.distM > MAX_DISCREPANCY_TOLERANCE || verify.distDeg > MAX_DISCREPANCY_TOLERANCE) {
        return {
          calibrated: false,
          reason: 'discrepancy_exceeded',
          rawOffsetM: best.proj.distM,
          rawOffsetDeg: best.proj.distDeg,
          roadDiscrepancyM: verify.distM,
          roadDiscrepancyDeg: verify.distDeg,
        };
      }

      const poly = this.polylines[best.seg.polyIdx];
      let alignedBearing = best.seg.bearing;
      if (hasValidBearing && angleDiffDeg(rawBearing, best.seg.bearing) > 135) {
        alignedBearing = (best.seg.bearing + 180) % 360;
      }
      const distAlongPolyM = poly.cumDistM[best.seg.ptIdx] + best.proj.t * best.seg.lenM;

      return {
        calibrated: true,
        lat: best.proj.lat,
        lon: best.proj.lon,
        bearing: Math.round(alignedBearing),
        rawLat: lat,
        rawLon: lon,
        rawOffsetM: best.proj.distM,
        rawOffsetDeg: best.proj.distDeg,
        roadDiscrepancyM: verify.distM,
        roadDiscrepancyDeg: verify.distDeg,
        polyIdx: best.seg.polyIdx,
        ptIdx: best.seg.ptIdx,
        segT: best.proj.t,
        distAlongPolyM,
        corridorLabel: poly.corridorLabel,
      };
    }

    _pushPoint(pts, lon, lat) {
      if (pts.length > 0) {
        const last = pts[pts.length - 1];
        if (metricDistM(last.lon, last.lat, lon, lat) < 0.05) return;
      }
      pts.push({ lon, lat, bearing: 0, cumM: 0 });
    }

    _slicePolyCoords(pts, polyIdx, fromPtIdx, fromT, toPtIdx, toT, forward) {
      const poly = this.polylines[polyIdx];
      const coords = poly.coords;
      const fromSeg = coords[fromPtIdx];
      const fromNext = coords[fromPtIdx + 1];
      const startLon = fromSeg[0] + fromT * (fromNext[0] - fromSeg[0]);
      const startLat = fromSeg[1] + fromT * (fromNext[1] - fromSeg[1]);
      const toSeg = coords[toPtIdx];
      const toNext = coords[toPtIdx + 1];
      const endLon = toSeg[0] + toT * (toNext[0] - toSeg[0]);
      const endLat = toSeg[1] + toT * (toNext[1] - toSeg[1]);

      this._pushPoint(pts, startLon, startLat);
      if (forward) {
        for (let k = fromPtIdx + 1; k <= toPtIdx; k++) {
          this._pushPoint(pts, coords[k][0], coords[k][1]);
        }
      } else {
        for (let k = fromPtIdx; k >= toPtIdx + 1; k--) {
          this._pushPoint(pts, coords[k][0], coords[k][1]);
        }
      }
      this._pushPoint(pts, endLon, endLat);
    }

    _appendWholePoly(pts, polyIdx, forward) {
      const coords = this.polylines[polyIdx].coords;
      if (forward) {
        for (let k = 0; k < coords.length; k++) {
          this._pushPoint(pts, coords[k][0], coords[k][1]);
        }
      } else {
        for (let k = coords.length - 1; k >= 0; k--) {
          this._pushPoint(pts, coords[k][0], coords[k][1]);
        }
      }
    }

    _finalizePath(pts, fallbackBearing) {
      if (!pts || !pts.length) return null;
      pts[0].cumM = 0;
      for (let i = 0; i < pts.length - 1; i++) {
        const d = metricDistM(pts[i].lon, pts[i].lat, pts[i + 1].lon, pts[i + 1].lat);
        pts[i + 1].cumM = pts[i].cumM + d;
        pts[i].bearing = segmentBearingDeg(pts[i].lon, pts[i].lat, pts[i + 1].lon, pts[i + 1].lat);
      }
      if (pts.length >= 2) {
        pts[pts.length - 1].bearing = pts[pts.length - 2].bearing;
      } else {
        pts[0].bearing = fallbackBearing || 0;
      }
      if (pts[pts.length - 1].cumM > MAX_PATH_LEN_M) {
        return null;
      }
      return pts;
    }

    buildRoadPath(prevCal, nextCal) {
      if (!prevCal || !nextCal || !prevCal.calibrated || !nextCal.calibrated) {
        return null;
      }
      const straightM = metricDistM(prevCal.lon, prevCal.lat, nextCal.lon, nextCal.lat);
      if (straightM < 0.5) {
        return [{ lon: nextCal.lon, lat: nextCal.lat, bearing: nextCal.bearing, cumM: 0 }];
      }
      if (straightM > MAX_PATH_STRAIGHT_M) {
        return null;
      }

      const pts = [];
      if (prevCal.polyIdx === nextCal.polyIdx) {
        const forward = nextCal.distAlongPolyM >= prevCal.distAlongPolyM;
        this._slicePolyCoords(
          pts,
          prevCal.polyIdx,
          prevCal.ptIdx,
          prevCal.segT,
          nextCal.ptIdx,
          nextCal.segT,
          forward
        );
        return this._finalizePath(pts, nextCal.bearing);
      }

      const prevPoly = this.polylines[prevCal.polyIdx];
      const nextPoly = this.polylines[nextCal.polyIdx];
      if (!prevPoly || !nextPoly) return null;

      // Seed bounded Dijkstra from both endpoints of prevCal's polyline.
      const distMap = new Map();
      const parentMap = new Map(); // node -> { prevNode, polyIdx, forward } or { initToEnd: boolean }
      const heap = [];

      const seeds = [
        {
          node: prevPoly.endNode,
          cost: prevPoly.totalLenM - prevCal.distAlongPolyM,
          len: prevPoly.totalLenM - prevCal.distAlongPolyM,
          initForward: true,
        },
        {
          node: prevPoly.startNode,
          cost: prevCal.distAlongPolyM * 1.15,
          len: prevCal.distAlongPolyM,
          initForward: false,
        },
      ];

      for (const s of seeds) {
        if (s.len > MAX_PATH_LEN_M) continue;
        const prevBest = distMap.get(s.node);
        if (!prevBest || s.cost < prevBest.cost) {
          distMap.set(s.node, { cost: s.cost, len: s.len });
          parentMap.set(s.node, { init: true, initForward: s.initForward });
          heap.push({ node: s.node, cost: s.cost, len: s.len });
        }
      }

      const targetOptions = [
        {
          node: nextPoly.startNode,
          tailCost: nextCal.distAlongPolyM,
          tailLen: nextCal.distAlongPolyM,
          endForward: true,
        },
        {
          node: nextPoly.endNode,
          tailCost: (nextPoly.totalLenM - nextCal.distAlongPolyM) * 1.15,
          tailLen: nextPoly.totalLenM - nextCal.distAlongPolyM,
          endForward: false,
        },
      ];

      let bestGoalCost = Infinity;
      let bestGoalTarget = null;
      let pops = 0;

      while (heap.length > 0 && pops < MAX_DIJKSTRA_POPS) {
        // Extract minimum-cost node (small bounded heap <= ~200 entries).
        let minIdx = 0;
        for (let i = 1; i < heap.length; i++) {
          if (heap[i].cost < heap[minIdx].cost) minIdx = i;
        }
        const cur = heap[minIdx];
        heap[minIdx] = heap[heap.length - 1];
        heap.pop();

        const rec = distMap.get(cur.node);
        if (!rec || cur.cost > rec.cost + 1e-6) continue;
        if (cur.cost >= bestGoalCost) break;
        pops++;

        for (const tgt of targetOptions) {
          if (cur.node === tgt.node) {
            const totalCost = cur.cost + tgt.tailCost;
            const totalLen = cur.len + tgt.tailLen;
            if (totalLen <= MAX_PATH_LEN_M && totalCost < bestGoalCost) {
              bestGoalCost = totalCost;
              bestGoalTarget = tgt;
            }
          }
        }

        const neighbors = this.adj.get(cur.node);
        if (!neighbors) continue;
        for (let i = 0; i < neighbors.length; i++) {
          const edge = neighbors[i];
          if (edge.polyIdx === prevCal.polyIdx) continue;
          const nextCost = cur.cost + edge.costM;
          const nextLen = cur.len + edge.lenM;
          if (nextLen > MAX_PATH_LEN_M || nextCost >= bestGoalCost) continue;
          const existing = distMap.get(edge.toNode);
          if (!existing || nextCost < existing.cost) {
            distMap.set(edge.toNode, { cost: nextCost, len: nextLen });
            parentMap.set(edge.toNode, {
              init: false,
              prevNode: cur.node,
              polyIdx: edge.polyIdx,
              forward: edge.forward,
            });
            heap.push({ node: edge.toNode, cost: nextCost, len: nextLen });
          }
        }
      }

      if (!bestGoalTarget) {
        return null;
      }

      // Backtrack edges from bestGoalTarget.node to the initial seed on prevPoly.
      const edges = [];
      let cursor = bestGoalTarget.node;
      let seedInfo = null;
      while (cursor != null) {
        const p = parentMap.get(cursor);
        if (!p) return null;
        if (p.init) {
          seedInfo = p;
          break;
        }
        edges.push(p);
        cursor = p.prevNode;
      }
      if (!seedInfo) return null;
      edges.reverse();

      // 1. Slice prevCal -> exit junction of prevPoly
      if (seedInfo.initForward) {
        const lastIdx = prevPoly.coords.length - 2;
        this._slicePolyCoords(pts, prevCal.polyIdx, prevCal.ptIdx, prevCal.segT, lastIdx, 1, true);
      } else {
        this._slicePolyCoords(pts, prevCal.polyIdx, prevCal.ptIdx, prevCal.segT, 0, 0, false);
      }

      // 2. Intermediate connected polylines
      for (let i = 0; i < edges.length; i++) {
        this._appendWholePoly(pts, edges[i].polyIdx, edges[i].forward);
      }

      // 3. Slice entry junction of nextPoly -> nextCal
      if (bestGoalTarget.endForward) {
        this._slicePolyCoords(pts, nextCal.polyIdx, 0, 0, nextCal.ptIdx, nextCal.segT, true);
      } else {
        const lastIdx = nextPoly.coords.length - 2;
        this._slicePolyCoords(pts, nextCal.polyIdx, lastIdx, 1, nextCal.ptIdx, nextCal.segT, false);
      }

      return this._finalizePath(pts, nextCal.bearing);
    }

    samplePath(path, u) {
      if (!Array.isArray(path) || path.length === 0) return null;
      if (path.length === 1) {
        return {
          lon: path[0].lon,
          lat: path[0].lat,
          bearing: path[0].bearing || 0,
          roadDiscrepancyM: 0,
        };
      }
      const clampedU = Math.max(0, Math.min(1, Number.isFinite(u) ? u : 1));
      const totalM = path[path.length - 1].cumM;
      if (totalM <= 1e-6) {
        const end = path[path.length - 1];
        return { lon: end.lon, lat: end.lat, bearing: end.bearing || 0, roadDiscrepancyM: 0 };
      }
      const targetM = clampedU * totalM;
      for (let i = 0; i < path.length - 1; i++) {
        const a = path[i];
        const b = path[i + 1];
        if (targetM <= b.cumM || i === path.length - 2) {
          const span = b.cumM - a.cumM;
          const t = span <= 1e-9 ? 1 : Math.max(0, Math.min(1, (targetM - a.cumM) / span));
          return {
            lon: a.lon + (b.lon - a.lon) * t,
            lat: a.lat + (b.lat - a.lat) * t,
            bearing: a.bearing,
            roadDiscrepancyM: 0,
          };
        }
      }
      const last = path[path.length - 1];
      return { lon: last.lon, lat: last.lat, bearing: last.bearing || 0, roadDiscrepancyM: 0 };
    }

    _calibrateWithGate(lon, lat, gateM) {
      if (!this.microSegs.length) return null;
      const cx = Math.floor(lon / CELL_DEG);
      const cy = Math.floor(lat / CELL_DEG);
      let best = null;
      let bestDist = Infinity;
      for (let dcx = -1; dcx <= 1; dcx++) {
        for (let dcy = -1; dcy <= 1; dcy++) {
          const bucket = this.grid.get(cellKey(cx + dcx, cy + dcy));
          if (!bucket) continue;
          for (let i = 0; i < bucket.length; i++) {
            const seg = this.microSegs[bucket[i]];
            const proj = this.projectToMicroSeg(lon, lat, seg);
            if (proj.distM < bestDist) {
              bestDist = proj.distM;
              best = { seg, proj };
            }
          }
        }
      }
      if (!best || bestDist > gateM) return null;
      const poly = this.polylines[best.seg.polyIdx];
      return {
        calibrated: true,
        lat: best.proj.lat,
        lon: best.proj.lon,
        bearing: Math.round(best.seg.bearing),
        polyIdx: best.seg.polyIdx,
        ptIdx: best.seg.ptIdx,
        segT: best.proj.t,
        distAlongPolyM: poly.cumDistM[best.seg.ptIdx] + best.proj.t * best.seg.lenM,
      };
    }

    projectPointToPolyline(lon, lat, coords, cumM) {
      if (!Array.isArray(coords) || coords.length < 2) return null;
      let best = null;
      let bestDist = Infinity;
      for (let i = 0; i < coords.length - 1; i++) {
        const a = coords[i];
        const b = coords[i + 1];
        const proj = this.projectToMicroSeg(lon, lat, { lon1: a[0], lat1: a[1], lon2: b[0], lat2: b[1] });
        if (proj.distM < bestDist) {
          bestDist = proj.distM;
          const segSpan = (cumM[i + 1] || 0) - (cumM[i] || 0);
          best = {
            distM: proj.distM,
            lon: proj.lon,
            lat: proj.lat,
            chainageM: (cumM[i] || 0) + proj.t * segSpan,
          };
        }
      }
      return best;
    }

    buildRouteCorridor(orderedStops) {
      if (!Array.isArray(orderedStops) || !orderedStops.length) return null;
      const stopStates = [];
      for (const st of orderedStops) {
        const lat = Number(st && st.lat);
        const lon = Number(st && st.lon);
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
        const calStop = this._calibrateWithGate(lon, lat, 60);
        stopStates.push({
          id: String(st.id || ''),
          name: String(st.name || st.id || 'Stop'),
          rawLat: lat,
          rawLon: lon,
          lat: calStop ? calStop.lat : lat,
          lon: calStop ? calStop.lon : lon,
          cal: calStop,
        });
      }
      if (!stopStates.length) return null;

      const coords = [];
      const appendCoord = (lon, lat) => {
        if (coords.length > 0) {
          const prev = coords[coords.length - 1];
          if (metricDistM(prev[0], prev[1], lon, lat) < 0.25) return;
        }
        coords.push([lon, lat]);
      };

      const stopChainages = [0];
      appendCoord(stopStates[0].lon, stopStates[0].lat);
      let runningM = 0;

      for (let i = 0; i < stopStates.length - 1; i++) {
        const a = stopStates[i];
        const b = stopStates[i + 1];
        const roadPath = a.cal && b.cal ? this.buildRoadPath(a.cal, b.cal) : null;
        if (roadPath && roadPath.length >= 2) {
          for (let k = 0; k < roadPath.length; k++) {
            const p = roadPath[k];
            const last = coords[coords.length - 1];
            runningM += metricDistM(last[0], last[1], p.lon, p.lat);
            appendCoord(p.lon, p.lat);
          }
        } else {
          const last = coords[coords.length - 1];
          runningM += metricDistM(last[0], last[1], b.lon, b.lat);
          appendCoord(b.lon, b.lat);
        }
        stopChainages.push(runningM);
      }

      const cumM = new Array(coords.length);
      cumM[0] = 0;
      for (let i = 0; i < coords.length - 1; i++) {
        cumM[i + 1] = cumM[i] + metricDistM(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1]);
      }
      const totalLenM = cumM.length ? cumM[cumM.length - 1] : 0;

      const stopsOut = stopStates.map((s, idx) => ({
        id: s.id,
        name: s.name,
        lat: s.lat,
        lon: s.lon,
        chainageM: stopChainages[idx] != null ? stopChainages[idx] : 0,
      }));

      return { coords, cumM, totalLenM, stops: stopsOut };
    }

    analyzeRouteBunching(corridor, buses, bunchThresholdM = 400) {
      const list = Array.isArray(buses) ? buses.filter((b) => b && Number.isFinite(Number(b.lat)) && Number.isFinite(Number(b.lon))) : [];
      const corridorKm = corridor && corridor.totalLenM > 0 ? corridor.totalLenM / 1000 : 0;
      if (list.length < 2) {
        return {
          busCount: list.length,
          corridorKm,
          avgGapKm: null,
          minGapM: null,
          bunchedPairs: [],
          statusText:
            list.length === 1
              ? `1 live bus${corridorKm > 0 ? ` along ${corridorKm.toFixed(1)} km route` : ''}`
              : '0 live buses right now',
        };
      }

      const hasLine = corridor && Array.isArray(corridor.coords) && corridor.coords.length >= 2;
      const bunchedPairs = [];
      let gapsM = [];

      if (hasLine) {
        const projected = list
          .map((b) => {
            const pr = this.projectPointToPolyline(Number(b.lon), Number(b.lat), corridor.coords, corridor.cumM);
            return {
              ...b,
              chainageM: pr ? pr.chainageM : 0,
            };
          })
          .sort((a, b) => a.chainageM - b.chainageM);

        for (let i = 0; i < projected.length - 1; i++) {
          const a = projected[i];
          const b = projected[i + 1];
          const gapM = Math.max(0, b.chainageM - a.chainageM);
          gapsM.push(gapM);
          if (gapM <= bunchThresholdM) {
            bunchedPairs.push({
              a: a.vehId || 'Bus A',
              b: b.vehId || 'Bus B',
              gapM: Math.round(gapM),
              lat: (Number(a.lat) + Number(b.lat)) * 0.5,
              lon: (Number(a.lon) + Number(b.lon)) * 0.5,
            });
          }
        }
      } else {
        for (let i = 0; i < list.length; i++) {
          for (let j = i + 1; j < list.length; j++) {
            const dM = metricDistM(Number(list[i].lon), Number(list[i].lat), Number(list[j].lon), Number(list[j].lat));
            gapsM.push(dM);
            if (dM <= bunchThresholdM) {
              bunchedPairs.push({
                a: list[i].vehId || 'Bus A',
                b: list[j].vehId || 'Bus B',
                gapM: Math.round(dM),
                lat: (Number(list[i].lat) + Number(list[j].lat)) * 0.5,
                lon: (Number(list[i].lon) + Number(list[j].lon)) * 0.5,
              });
            }
          }
        }
      }

      const minGapM = gapsM.length ? Math.round(Math.min(...gapsM)) : null;
      const avgGapKm = gapsM.length ? gapsM.reduce((s, v) => s + v, 0) / gapsM.length / 1000 : null;
      const bunchNote = bunchedPairs.length
        ? `⚠ ${bunchedPairs.length} bunched pair${bunchedPairs.length === 1 ? '' : 's'} (≤${bunchThresholdM}m)`
        : '✓ Evenly spaced';
      const spacingTxt = avgGapKm != null ? `avg gap ${avgGapKm.toFixed(1)} km · ` : '';
      return {
        busCount: list.length,
        corridorKm,
        avgGapKm,
        minGapM,
        bunchedPairs,
        statusText: `${list.length} buses · ${spacingTxt}${bunchNote}`,
      };
    }

    estimateStopArrivals(stop, corridor, stopChainageM, buses) {
      if (!stop || !Array.isArray(buses) || !buses.length) return [];
      const hasLine = corridor && Array.isArray(corridor.coords) && corridor.coords.length >= 2 && Number.isFinite(stopChainageM);
      const out = [];
      for (const b of buses) {
        const lat = Number(b && b.lat);
        const lon = Number(b && b.lon);
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
        let distM = metricDistM(Number(stop.lon), Number(stop.lat), lon, lat);
        if (hasLine) {
          const pr = this.projectPointToPolyline(lon, lat, corridor.coords, corridor.cumM);
          if (pr) {
            distM = Math.max(distM, Math.abs(pr.chainageM - stopChainageM));
          }
        }
        const etaMin = Math.max(1, Math.round(distM / 300)); // ~18 km/h urban MTC bus pace
        out.push({
          vehId: String(b.vehId || 'MTC'),
          routeId: String(b.routeId || ''),
          distM: Math.round(distM),
          etaMin,
          etaIst: b.etaIst ? String(b.etaIst) : '',
          delayMin: b.delayMin != null ? Number(b.delayMin) : null,
        });
      }
      out.sort((a, b) => a.distM - b.distM);
      return out.slice(0, 4);
    }
  }

  function createCalibrator() {
    return new RoadCalibrator();
  }

  const defaultInstance = new RoadCalibrator();

  return {
    RoadCalibrator,
    createCalibrator,
    CONSTANTS: Object.freeze({
      ROAD_NETWORK_URL,
      MAX_DISCREPANCY_TOLERANCE,
      ON_ROUTE_SNAP_GATE_M,
      UNASSIGNED_SNAP_GATE_M,
      CHENNAI_BOUNDS,
      CELL_DEG,
      JUNCTION_QUANT,
      MAX_PATH_STRAIGHT_M,
      MAX_PATH_LEN_M,
      MAX_DIJKSTRA_POPS,
    }),
    clear: () => defaultInstance.clear(),
    getStats: () => defaultInstance.getStats(),
    ingestGeoJson: (fc) => defaultInstance.ingestGeoJson(fc),
    ensureReady: (url) => defaultInstance.ensureReady(url),
    projectToMicroSeg: (lon, lat, seg) => defaultInstance.projectToMicroSeg(lon, lat, seg),
    calibrateVehicle: (input) => defaultInstance.calibrateVehicle(input),
    buildRoadPath: (prevCal, nextCal) => defaultInstance.buildRoadPath(prevCal, nextCal),
    samplePath: (path, u) => defaultInstance.samplePath(path, u),
    projectPointToPolyline: (lon, lat, coords, cumM) => defaultInstance.projectPointToPolyline(lon, lat, coords, cumM),
    buildRouteCorridor: (orderedStops) => defaultInstance.buildRouteCorridor(orderedStops),
    analyzeRouteBunching: (corridor, buses, bunchThresholdM) => defaultInstance.analyzeRouteBunching(corridor, buses, bunchThresholdM),
    estimateStopArrivals: (stop, corridor, stopChainageM, buses) => defaultInstance.estimateStopArrivals(stop, corridor, stopChainageM, buses),
  };
});
