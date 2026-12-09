/* ASTER Chennai — Photorealistic 3D City & Transit Twin Map (window.AsterMap3D) */
(function (global) {
  'use strict';

  const MAPLIBRE_JS_URL = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js';
  const MAPLIBRE_CSS_URL = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css';
  const ESRI_SAT_TILES = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
  const OSM_STREET_TILES = [
    'https://a.tile.openstreetmap.org/{z}/{x}/{y}.png',
    'https://b.tile.openstreetmap.org/{z}/{x}/{y}.png',
    'https://c.tile.openstreetmap.org/{z}/{x}/{y}.png',
  ];
  const OPENFREEMAP_URL = 'https://tiles.openfreemap.org/planet';
  const LIVE_TRAFFIC_API = 'https://api.reclaim.city/traffic/v1/chennai';
  const LIVE_TRAFFIC_POLL_MS = 60000;
  const LIVE_MTC_VP_URL = 'https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json';
  const LIVE_MTC_TU_URL = 'https://maps.reclaim.city/mapsv2/rt/trip_updates.json';
  const LIVE_BUSES_POLL_MS = 15000;

  const DEFAULT_CAMERA = {
    center: [80.2755, 13.0825],
    zoom: 15.6,
    pitch: 65,
    bearing: 18,
  };

  const CAMERA_PRESETS = {
    chennai: { label: 'Chennai', center: [80.2207, 13.025], zoom: 12.2, pitch: 58, bearing: -24 },
    central: { label: 'Central', center: [80.2755, 13.0825], zoom: 15.4, pitch: 64, bearing: 18 },
    t_nagar: { label: 'T. Nagar', center: [80.2341, 13.0418], zoom: 15.5, pitch: 64, bearing: -22 },
    guindy: { label: 'Guindy', center: [80.2125, 13.0086], zoom: 15.3, pitch: 63, bearing: -18 },
    st_thomas_mount: { label: 'St. Thomas Mount', center: [80.1994, 12.9951], zoom: 15.3, pitch: 64, bearing: -35 },
    velachery: { label: 'Velachery', center: [80.2206, 12.9792], zoom: 15.2, pitch: 62, bearing: -30 },
    omr: { label: 'OMR', center: [80.2272, 12.9012], zoom: 15.2, pitch: 63, bearing: -12 },
  };

  const PRESET_ALIASES = {
    '': 'central',
    all: 'chennai',
    default: 'central',
    'st-thomas-mount': 'st_thomas_mount',
    stm: 'st_thomas_mount',
    'central-guindy-alandur': 'guindy',
    chennai_central: 'central',
    mas: 'central',
    tnagar: 't_nagar',
    't-nagar': 't_nagar',
    'south-velachery-mrts': 'velachery',
    'omr-sholinganallur': 'omr',
    'north-chennai-tondiarpet': { center: [80.289, 13.126], zoom: 15.2, pitch: 62, bearing: -20 },
    'west-ambattur-porur': { center: [80.156, 13.081], zoom: 15.2, pitch: 62, bearing: 15 },
  };

  const HUD_PRESET_ORDER = ['central', 't_nagar', 'guindy', 'st_thomas_mount', 'velachery', 'omr', 'chennai'];

  const LIGHTING_CONFIGS = {
    golden: {
      sky: {
        'sky-color': '#273b69',
        'sky-horizon-blend': 0.55,
        'horizon-color': '#ffbe7b',
        'horizon-fog-blend': 0.72,
        'fog-color': '#f59e0b',
        'fog-ground-blend': 0.22,
        'atmosphere-blend': 0.85,
      },
      light: {
        anchor: 'viewport',
        color: '#ffdfa8',
        intensity: 0.72,
        position: [1.4, 225, 74],
      },
      raster: { max: 0.96, min: 0.0, sat: 0.14, contrast: 0.06 },
      buildingBase: '#c8b6a2',
      buildingMid: '#ead6bf',
      buildingTop: '#fef08a',
      wardOpacity: 0.78,
      flatWardOpacity: 0.24,
      wardEdgeColor: '#fef3c7',
      wardEdgeOpacity: 0.55,
      wardEdgeWidth: 1.1,
      corridorGlowOpacity: 0.35,
      corridorGlowWidth: 8,
    },
    day: {
      sky: {
        'sky-color': '#38bdf8',
        'sky-horizon-blend': 0.5,
        'horizon-color': '#e0f2fe',
        'horizon-fog-blend': 0.6,
        'fog-color': '#f0f9ff',
        'fog-ground-blend': 0.15,
        'atmosphere-blend': 0.75,
      },
      light: {
        anchor: 'viewport',
        color: '#ffffff',
        intensity: 0.52,
        position: [1.15, 165, 22],
      },
      raster: { max: 1.0, min: 0.0, sat: 0.0, contrast: 0.02 },
      buildingBase: '#cbd5e1',
      buildingMid: '#e2e8f0',
      buildingTop: '#bae6fd',
      wardOpacity: 0.74,
      flatWardOpacity: 0.24,
      wardEdgeColor: '#0f172a',
      wardEdgeOpacity: 0.45,
      wardEdgeWidth: 1.0,
      corridorGlowOpacity: 0.22,
      corridorGlowWidth: 6,
    },
    night: {
      sky: {
        'sky-color': '#030712',
        'sky-horizon-blend': 0.4,
        'horizon-color': '#0f172a',
        'horizon-fog-blend': 0.75,
        'fog-color': '#0b132b',
        'fog-ground-blend': 0.3,
        'atmosphere-blend': 0.9,
      },
      light: {
        anchor: 'viewport',
        color: '#60a5fa',
        intensity: 0.44,
        position: [1.2, 45, 35],
      },
      raster: { max: 0.42, min: 0.02, sat: -0.35, contrast: 0.18 },
      buildingBase: '#1e293b',
      buildingMid: '#334155',
      buildingTop: '#38bdf8',
      wardOpacity: 0.82,
      flatWardOpacity: 0.24,
      wardEdgeColor: '#38bdf8',
      wardEdgeOpacity: 0.88,
      wardEdgeWidth: 1.6,
      corridorGlowOpacity: 0.72,
      corridorGlowWidth: 13,
    },
  };

  const OPERATOR_COLORS = {
    MTC: '#2563eb',
    CMRL_P1: '#9333ea',
    CMRL_P2: '#e11d48',
    SRR: '#059669',
    MRTS: '#d97706',
    PLANNED: '#f59e0b',
    FEEDER: '#22d3ee',
  };

  const VALID_METRICS = new Set(['gap', 'frequent', 'population', 'flat']);
  const VALID_LIGHTING = new Set(['golden', 'day', 'night']);

  let maplibrePromise = null;

  const state = {
    mounted: false,
    destroyed: false,
    ready: false,
    containerEl: null,
    shellEl: null,
    stageEl: null,
    mapEl: null,
    fallbackEl: null,
    loadingEl: null,
    map: null,
    popup: null,
    edition: 'public',
    onWardClick: null,
    lighting: 'golden',
    metric: 'flat',
    basemap: 'satellite',
    buildingsEnabled: true,
    liveTrafficEnabled: false,
    liveTrafficTimer: null,
    liveTrafficStatus: '',
    liveTrafficAlertsList: [],
    liveTrafficAlertIdx: 0,
    liveBusesEnabled: false,
    liveBusesTimer: null,
    liveBusesStatus: '',
    busRouteFilter: '',
    liveBusMatchedCount: 0,
    liveBusMovingCount: 0,
    liveBusFilteredCount: 0,
    liveBusUpdatedTime: '',
    liveBusTracks: new Map(),
    liveBusRaf: 0,
    liveBusLastFrame: 0,
    selectedRouteMeta: null,
    selectedRouteToken: 0,
    followBusId: null,
    followBusLabel: '',
    activePreset: 'central',
    selectedWardNo: null,
    pendingData: null,
    pendingPreset: null,
    hudRefs: {},
  };

  function escHtml(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function hasWebGL() {
    try {
      const canvas = document.createElement('canvas');
      return Boolean(
        global.WebGLRenderingContext &&
          (canvas.getContext('webgl2') ||
            canvas.getContext('webgl') ||
            canvas.getContext('experimental-webgl'))
      );
    } catch (_) {
      return false;
    }
  }

  function ensureMapLibreLoaded() {
    if (global.maplibregl) return Promise.resolve(global.maplibregl);
    if (maplibrePromise) return maplibrePromise;

    maplibrePromise = new Promise((resolve, reject) => {
      try {
        if (!document.querySelector(`link[href="${MAPLIBRE_CSS_URL}"]`)) {
          const link = document.createElement('link');
          link.rel = 'stylesheet';
          link.href = MAPLIBRE_CSS_URL;
          document.head.appendChild(link);
        }

        const existing = document.querySelector(`script[src="${MAPLIBRE_JS_URL}"]`);
        if (existing) {
          if (global.maplibregl) {
            resolve(global.maplibregl);
            return;
          }
          existing.addEventListener('load', () => {
            if (global.maplibregl) resolve(global.maplibregl);
            else reject(new Error('MapLibre GL failed to initialize'));
          });
          existing.addEventListener('error', () => reject(new Error('MapLibre GL CDN unavailable')));
          return;
        }

        const script = document.createElement('script');
        script.src = MAPLIBRE_JS_URL;
        script.async = true;
        const timer = setTimeout(() => {
          reject(new Error('MapLibre GL load timeout'));
        }, 15000);

        script.onload = () => {
          clearTimeout(timer);
          if (global.maplibregl) resolve(global.maplibregl);
          else reject(new Error('MapLibre GL script loaded without global.maplibregl'));
        };
        script.onerror = () => {
          clearTimeout(timer);
          reject(new Error('MapLibre GL CDN unavailable'));
        };
        document.head.appendChild(script);
      } catch (err) {
        reject(err);
      }
    }).catch((err) => {
      maplibrePromise = null;
      throw err;
    });

    return maplibrePromise;
  }

  function sanitizeMetric(metric) {
    const m = VALID_METRICS.has(metric) ? metric : 'flat';
    if (m === 'population' && state.edition !== 'lab') return 'flat';
    return m;
  }

  function sanitizeLighting(preset) {
    return VALID_LIGHTING.has(preset) ? preset : 'golden';
  }

  function emptyFeatureCollection() {
    return { type: 'FeatureCollection', features: [] };
  }

  function computeWardHeights(props, edition) {
    const anyPct = Number(props.any_service_area_pct ?? props.any_pct ?? 0) || 0;
    const freqPct = Number(props.frequent_service_area_pct ?? props.freq_pct ?? 0) || 0;
    const gapPct =
      props.gap_pct != null
        ? Math.max(0, Number(props.gap_pct) || 0)
        : Math.max(0, Number((anyPct - freqPct).toFixed(1)));

    const heightGap = Math.max(24, Math.round(gapPct * 38));
    const heightFrequent = Math.max(24, Math.round(freqPct * 18));

    let popPct = null;
    let popModelled = null;
    let heightPop = 24;
    if (edition === 'lab') {
      if (props.frequent_service_pop_pct != null && Number.isFinite(Number(props.frequent_service_pop_pct))) {
        popPct = Number(props.frequent_service_pop_pct);
      }
      if (props.population_modelled != null && Number.isFinite(Number(props.population_modelled))) {
        popModelled = Number(props.population_modelled);
      }
      if (popModelled != null && popModelled > 0) {
        heightPop = Math.max(40, Math.min(2600, Math.round((popModelled / 60000) * 1800)));
      } else if (popPct != null) {
        heightPop = Math.max(24, Math.round(popPct * 18));
      } else {
        heightPop = heightFrequent;
      }
    }

    return {
      ward_no: Number(props.ward_no ?? props.Ward_No ?? 0),
      zone_no: String(props.zone_no ?? props.Zone_No ?? ''),
      zone_name: String(props.zone_name ?? props.Zone_Name ?? ''),
      area_km2: Number(props.area_km2 ?? 0) || 0,
      any_pct: Number(anyPct.toFixed(1)),
      freq_pct: Number(freqPct.toFixed(1)),
      gap_pct: Number(gapPct.toFixed(1)),
      pop_pct: popPct != null ? Number(popPct.toFixed(1)) : null,
      pop_modelled: popModelled,
      height_gap: heightGap,
      height_frequent: heightFrequent,
      height_population: heightPop,
      height_flat: 0,
    };
  }

  function normalizeWardsGeoJson(wardsGeoJson, edition) {
    if (!wardsGeoJson) return emptyFeatureCollection();
    let rawFeatures = [];
    if (Array.isArray(wardsGeoJson)) {
      rawFeatures = wardsGeoJson;
    } else if (Array.isArray(wardsGeoJson.features)) {
      rawFeatures = wardsGeoJson.features;
    } else if (Array.isArray(wardsGeoJson.wards)) {
      rawFeatures = wardsGeoJson.wards;
    }

    const features = [];
    for (const item of rawFeatures) {
      if (!item) continue;
      const geom = item.geometry;
      if (!geom || !geom.type) continue;
      const srcProps = item.properties || item;
      const norm = computeWardHeights(srcProps, edition);
      features.push({
        type: 'Feature',
        id: norm.ward_no || features.length + 1,
        properties: norm,
        geometry: geom,
      });
    }
    return { type: 'FeatureCollection', features };
  }

  function makeCirclePolygonCoords(lon, lat, radiusMetres, sides) {
    const count = sides || 8;
    const latRad = (lat * Math.PI) / 180;
    const dLat = radiusMetres / 111320;
    const dLon = radiusMetres / (111320 * Math.max(0.2, Math.cos(latRad)));
    const ring = [];
    for (let i = 0; i <= count; i++) {
      const a = (i / count) * Math.PI * 2;
      ring.push([
        Number((lon + Math.cos(a) * dLon).toFixed(6)),
        Number((lat + Math.sin(a) * dLat).toFixed(6)),
      ]);
    }
    return [ring];
  }

  function normalizeCorridors(items, defaultKind, defaultColor) {
    if (!items) return emptyFeatureCollection();
    const list = Array.isArray(items)
      ? items
      : Array.isArray(items.features)
        ? items.features
        : Array.isArray(items.corridors)
          ? items.corridors
          : [];
    const features = [];
    for (const c of list) {
      if (!c) continue;
      let geom = c.geometry || null;
      const props = c.properties || c;
      if (!geom) {
        if (Array.isArray(c.polyline_latlon) && c.polyline_latlon.length > 1) {
          geom = {
            type: 'LineString',
            coordinates: c.polyline_latlon.map(([lat, lon]) => [Number(lon), Number(lat)]),
          };
        } else if (Array.isArray(c.coordinates) && c.coordinates.length > 1) {
          geom = { type: 'LineString', coordinates: c.coordinates };
        } else if (Array.isArray(c.ordered_stops) && c.ordered_stops.length > 1) {
          geom = {
            type: 'LineString',
            coordinates: c.ordered_stops.map((s) => [Number(s.stop_lon ?? s.lon), Number(s.stop_lat ?? s.lat)]),
          };
        }
      }
      if (!geom || !geom.type) continue;
      const op = String(props.operator_id || props.operator || props.hub_operator_id || '').toUpperCase();
      const color = props.color || OPERATOR_COLORS[op] || defaultColor;
      const name = props.name || props.corridor_name || props.hub_stop_name || props.corridor_id || 'Transit Corridor';
      features.push({
        type: 'Feature',
        properties: {
          name: String(name),
          operator_id: op || defaultKind,
          color,
          status_note: String(props.status_note || props.scenario || ''),
          length_km: props.length_km ?? props.estimated_road_length_km ?? null,
          demand_served_modelled: props.demand_served_modelled ?? null,
        },
        geometry: geom,
      });
    }
    return { type: 'FeatureCollection', features };
  }

  function normalizeStops(stops) {
    if (!Array.isArray(stops)) return { markers: emptyFeatureCollection(), pillars: emptyFeatureCollection() };
    const markerFeatures = [];
    const pillarFeatures = [];

    for (const s of stops) {
      if (!s) continue;
      const lat = Number(s.stop_lat ?? s.lat);
      const lon = Number(s.stop_lon ?? s.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
      const deps = s.departures != null ? Number(s.departures) : null;
      if (deps !== null && deps <= 0) continue;

      const op = String(s.operator_id || s.operator || 'MTC');
      const color = OPERATOR_COLORS[op] || '#38bdf8';
      const isBus = op === 'MTC';
      const name = String(s.stop_name || s.name || s.stop_id || 'Stop');
      const radiusPx = isBus ? 2.6 : op === 'CMRL_P1' ? 5.5 : 4.6;

      markerFeatures.push({
        type: 'Feature',
        properties: {
          stop_id: String(s.stop_id || s.id || ''),
          name,
          operator_id: op,
          departures: deps,
          color,
          radius_px: radiusPx,
        },
        geometry: { type: 'Point', coordinates: [lon, lat] },
      });

      if (!isBus || (deps != null && deps >= 24)) {
        const pillarHeight = op === 'CMRL_P1' ? 42 : op === 'MRTS' ? 36 : op === 'SRR' ? 28 : 18;
        const pillarRadiusM = isBus ? 14 : 26;
        pillarFeatures.push({
          type: 'Feature',
          properties: {
            name,
            operator_id: op,
            departures: deps,
            color,
            height: pillarHeight,
          },
          geometry: {
            type: 'Polygon',
            coordinates: makeCirclePolygonCoords(lon, lat, pillarRadiusM, 8),
          },
        });
      }
    }

    return {
      markers: { type: 'FeatureCollection', features: markerFeatures },
      pillars: { type: 'FeatureCollection', features: pillarFeatures },
    };
  }

  function normalizePlannedStations(stations) {
    if (!Array.isArray(stations)) return { markers: emptyFeatureCollection(), pillars: emptyFeatureCollection() };
    const markerFeatures = [];
    const pillarFeatures = [];

    for (const st of stations) {
      if (!st) continue;
      const lat = Number(st.lat ?? st.stop_lat);
      const lon = Number(st.lon ?? st.stop_lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
      const name = String(st.station_name || st.stop_name || st.name || 'Planned Station');
      const corridor = String(st.corridor_id || st.corridor || 'Planned Corridor');
      const isSuburban = Boolean(st.ir_station_code) || /srr|mrts|suburban/i.test(corridor);
      const color = isSuburban ? '#f59e0b' : '#f43f5e';

      markerFeatures.push({
        type: 'Feature',
        properties: {
          name,
          corridor_id: corridor,
          ir_station_code: st.ir_station_code ? String(st.ir_station_code) : '',
          interchanges: Array.isArray(st.interchanges) ? st.interchanges.join(', ') : '',
          color,
        },
        geometry: { type: 'Point', coordinates: [lon, lat] },
      });

      pillarFeatures.push({
        type: 'Feature',
        properties: {
          name,
          corridor_id: corridor,
          color,
          height: 58,
        },
        geometry: {
          type: 'Polygon',
          coordinates: makeCirclePolygonCoords(lon, lat, 28, 8),
        },
      });
    }

    return {
      markers: { type: 'FeatureCollection', features: markerFeatures },
      pillars: { type: 'FeatureCollection', features: pillarFeatures },
    };
  }

  function buildHeightExpression(metric) {
    if (metric === 'flat') return 0;
    const prop =
      metric === 'frequent'
        ? 'height_frequent'
        : metric === 'population' && state.edition === 'lab'
          ? 'height_population'
          : 'height_gap';
    return ['coalesce', ['get', prop], 0];
  }

  function buildWardColorExpression() {
    return [
      'step',
      ['coalesce', ['get', 'freq_pct'], 0],
      '#e11d48',
      35,
      '#f97316',
      55,
      '#f59e0b',
      75,
      '#06b6d4',
      90,
      '#10b981',
    ];
  }

  function buildInitialStyle() {
    const lightCfg = LIGHTING_CONFIGS[state.lighting] || LIGHTING_CONFIGS.golden;
    return {
      version: 8,
      sources: {
        'esri-sat': {
          type: 'raster',
          tiles: [ESRI_SAT_TILES],
          tileSize: 256,
          maxzoom: 19,
          attribution: 'Tiles &copy; Esri, Maxar, Earthstar Geographics',
        },
        'osm-street': {
          type: 'raster',
          tiles: OSM_STREET_TILES,
          tileSize: 256,
          maxzoom: 19,
          attribution: '&copy; OpenStreetMap contributors (ODbL-1.0)',
        },
        'aster-wards': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-corridors': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-planned-corridors': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-feeder-loops': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-stop-pillars': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-stop-markers': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-planned-pillars': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-planned-markers': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-live-traffic-speeds': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-live-traffic-alerts': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-live-traffic-alert-pillars': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-live-mtc-buses': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-selected-route-line': { type: 'geojson', data: emptyFeatureCollection() },
        'aster-selected-route-stops': { type: 'geojson', data: emptyFeatureCollection() },
      },
      layers: [
        {
          id: 'aster-bg',
          type: 'background',
          paint: { 'background-color': '#070c18' },
        },
        {
          id: 'base-esri-sat',
          type: 'raster',
          source: 'esri-sat',
          layout: { visibility: state.basemap === 'satellite' ? 'visible' : 'none' },
          paint: {
            'raster-brightness-max': lightCfg.raster.max,
            'raster-brightness-min': lightCfg.raster.min,
            'raster-saturation': lightCfg.raster.sat,
            'raster-contrast': lightCfg.raster.contrast,
          },
        },
        {
          id: 'base-osm-street',
          type: 'raster',
          source: 'osm-street',
          layout: { visibility: state.basemap === 'street' ? 'visible' : 'none' },
          paint: {
            'raster-brightness-max': lightCfg.raster.max,
            'raster-brightness-min': lightCfg.raster.min,
            'raster-saturation': lightCfg.raster.sat,
            'raster-contrast': lightCfg.raster.contrast,
          },
        },
        {
          id: 'wards-3d-extrusion',
          type: 'fill-extrusion',
          source: 'aster-wards',
          paint: {
            'fill-extrusion-color': buildWardColorExpression(),
            'fill-extrusion-height': buildHeightExpression(state.metric),
            'fill-extrusion-base': 0,
            'fill-extrusion-opacity': state.metric === 'flat' ? lightCfg.flatWardOpacity : lightCfg.wardOpacity,
            'fill-extrusion-vertical-gradient': true,
          },
        },
        {
          id: 'wards-3d-outline',
          type: 'line',
          source: 'aster-wards',
          paint: {
            'line-color': lightCfg.wardEdgeColor,
            'line-opacity': lightCfg.wardEdgeOpacity,
            'line-width': lightCfg.wardEdgeWidth,
          },
        },
        {
          id: 'wards-3d-selected',
          type: 'line',
          source: 'aster-wards',
          filter: ['==', ['get', 'ward_no'], -1],
          paint: {
            'line-color': '#ffffff',
            'line-width': 3,
            'line-opacity': 0.98,
          },
        },
        {
          id: 'feeder-loops-glow',
          type: 'line',
          source: 'aster-feeder-loops',
          paint: {
            'line-color': '#22d3ee',
            'line-width': lightCfg.corridorGlowWidth,
            'line-opacity': lightCfg.corridorGlowOpacity,
            'line-blur': 4,
          },
        },
        {
          id: 'feeder-loops-line',
          type: 'line',
          source: 'aster-feeder-loops',
          paint: {
            'line-color': '#22d3ee',
            'line-width': 3,
            'line-dasharray': [2, 1.4],
            'line-opacity': 0.94,
          },
        },
        {
          id: 'corridors-glow',
          type: 'line',
          source: 'aster-corridors',
          paint: {
            'line-color': ['coalesce', ['get', 'color'], '#38bdf8'],
            'line-width': lightCfg.corridorGlowWidth,
            'line-opacity': lightCfg.corridorGlowOpacity,
            'line-blur': 5,
          },
        },
        {
          id: 'corridors-line',
          type: 'line',
          source: 'aster-corridors',
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: {
            'line-color': ['coalesce', ['get', 'color'], '#38bdf8'],
            'line-width': 3.5,
            'line-opacity': 0.95,
          },
        },
        {
          id: 'planned-corridors-glow',
          type: 'line',
          source: 'aster-planned-corridors',
          paint: {
            'line-color': '#f59e0b',
            'line-width': lightCfg.corridorGlowWidth,
            'line-opacity': lightCfg.corridorGlowOpacity,
            'line-blur': 4,
          },
        },
        {
          id: 'planned-corridors-line',
          type: 'line',
          source: 'aster-planned-corridors',
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: {
            'line-color': '#f59e0b',
            'line-width': 3.4,
            'line-dasharray': [2.5, 1.8],
            'line-opacity': 0.95,
          },
        },
        {
          id: 'live-traffic-speeds-glow',
          type: 'line',
          source: 'aster-live-traffic-speeds',
          layout: {
            visibility: state.liveTrafficEnabled ? 'visible' : 'none',
            'line-cap': 'round',
            'line-join': 'round',
          },
          paint: {
            'line-color': ['coalesce', ['get', 'color'], '#64748b'],
            'line-width': ['interpolate', ['linear'], ['zoom'], 10, 5, 14, 10, 17, 14],
            'line-opacity': 0.35,
            'line-blur': 4,
          },
        },
        {
          id: 'live-traffic-speeds-line',
          type: 'line',
          source: 'aster-live-traffic-speeds',
          layout: {
            visibility: state.liveTrafficEnabled ? 'visible' : 'none',
            'line-cap': 'round',
            'line-join': 'round',
          },
          paint: {
            'line-color': ['coalesce', ['get', 'color'], '#64748b'],
            'line-width': ['interpolate', ['linear'], ['zoom'], 10, 2.5, 14, 4.5, 17, 6.5],
            'line-opacity': 0.95,
          },
        },
        {
          id: 'selected-route-glow',
          type: 'line',
          source: 'aster-selected-route-line',
          layout: {
            visibility: state.liveBusesEnabled ? 'visible' : 'none',
            'line-cap': 'round',
            'line-join': 'round',
          },
          paint: {
            'line-color': '#38bdf8',
            'line-width': ['interpolate', ['linear'], ['zoom'], 10, 7, 14, 12, 17, 18],
            'line-opacity': 0.3,
            'line-blur': 4,
          },
        },
        {
          id: 'selected-route-line',
          type: 'line',
          source: 'aster-selected-route-line',
          layout: {
            visibility: state.liveBusesEnabled ? 'visible' : 'none',
            'line-cap': 'round',
            'line-join': 'round',
          },
          paint: {
            'line-color': '#0ea5e9',
            'line-width': ['interpolate', ['linear'], ['zoom'], 10, 3, 14, 4.5, 17, 6.5],
            'line-dasharray': [2, 1.2],
            'line-opacity': 0.95,
          },
        },
        {
          id: 'selected-route-stops',
          type: 'circle',
          source: 'aster-selected-route-stops',
          layout: {
            visibility: state.liveBusesEnabled ? 'visible' : 'none',
          },
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 3, 14, 4.8, 17, 6.5],
            'circle-color': '#f8fafc',
            'circle-stroke-color': '#0284c7',
            'circle-stroke-width': 2.1,
            'circle-opacity': 0.96,
            'circle-pitch-alignment': 'map',
          },
        },
        {
          id: 'live-mtc-buses-markers',
          type: 'circle',
          source: 'aster-live-mtc-buses',
          layout: {
            visibility: state.liveBusesEnabled ? 'visible' : 'none',
          },
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 4, 14, 6.5, 17, 9],
            'circle-color': ['coalesce', ['get', 'color'], '#0ea5e9'],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 1.8,
            'circle-opacity': 0.96,
            'circle-pitch-alignment': 'map',
            'circle-pitch-scale': 'map',
          },
        },
        {
          id: 'stops-3d-pillars',
          type: 'fill-extrusion',
          source: 'aster-stop-pillars',
          layout: { visibility: 'none' },
          paint: {
            'fill-extrusion-color': ['coalesce', ['get', 'color'], '#38bdf8'],
            'fill-extrusion-height': ['coalesce', ['get', 'height'], 24],
            'fill-extrusion-base': 0,
            'fill-extrusion-opacity': 0.92,
          },
        },
        {
          id: 'stops-3d-markers',
          type: 'circle',
          source: 'aster-stop-markers',
          paint: {
            'circle-radius': [
              'interpolate',
              ['linear'],
              ['zoom'],
              10,
              ['*', ['coalesce', ['get', 'radius_px'], 3], 0.55],
              14,
              ['*', ['coalesce', ['get', 'radius_px'], 3.5], 0.85],
              17,
              ['*', ['coalesce', ['get', 'radius_px'], 3.5], 1.25],
            ],
            'circle-color': ['coalesce', ['get', 'color'], '#38bdf8'],
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 1.1,
            'circle-opacity': 0.9,
            'circle-pitch-alignment': 'map',
          },
        },
        {
          id: 'planned-stations-pillars',
          type: 'fill-extrusion',
          source: 'aster-planned-pillars',
          layout: { visibility: 'none' },
          paint: {
            'fill-extrusion-color': ['coalesce', ['get', 'color'], '#f43f5e'],
            'fill-extrusion-height': ['coalesce', ['get', 'height'], 58],
            'fill-extrusion-base': 0,
            'fill-extrusion-opacity': 0.94,
          },
        },
        {
          id: 'planned-stations-markers',
          type: 'circle',
          source: 'aster-planned-markers',
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 4, 15, 7],
            'circle-color': '#0b1020',
            'circle-stroke-color': ['coalesce', ['get', 'color'], '#f43f5e'],
            'circle-stroke-width': 2.2,
            'circle-opacity': 0.95,
            'circle-pitch-alignment': 'map',
          },
        },
        {
          id: 'live-traffic-alert-pillars',
          type: 'fill-extrusion',
          source: 'aster-live-traffic-alert-pillars',
          layout: {
            visibility: state.liveTrafficEnabled ? 'visible' : 'none',
          },
          paint: {
            'fill-extrusion-color': '#dc2626',
            'fill-extrusion-height': 95,
            'fill-extrusion-base': 0,
            'fill-extrusion-opacity': 0.88,
          },
        },
        {
          id: 'live-traffic-alerts-markers',
          type: 'circle',
          source: 'aster-live-traffic-alerts',
          layout: {
            visibility: state.liveTrafficEnabled ? 'visible' : 'none',
          },
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 6, 15, 9],
            'circle-color': '#dc2626',
            'circle-stroke-color': '#ffffff',
            'circle-stroke-width': 2.2,
            'circle-opacity': 0.98,
          },
        },
      ],
    };
  }

  function makeBuildingTextureCanvas(size, painter) {
    const c = document.createElement('canvas');
    c.width = size;
    c.height = size;
    const ctx = c.getContext('2d');
    if (ctx) painter(ctx, size);
    return ctx ? ctx.getImageData(0, 0, size, size) : null;
  }

  function registerBuildingTextures(map) {
    if (!map) return;
    const S = 128;
    const palettes = {
      day: {
        wallTop: '#e7e2da',
        wallBot: '#c9c2b6',
        band: 'rgba(100,116,139,0.28)',
        winOff: '#5b728c',
        winHi: 'rgba(224,242,254,0.42)',
        winLit: null,
        mullion: 'rgba(71,85,105,0.22)',
        roofA: '#cbd5e1',
        roofB: '#94a3b8',
        roofRim: 'rgba(71,85,105,0.28)',
      },
      golden: {
        wallTop: '#e5cdb0',
        wallBot: '#bd9a74',
        band: 'rgba(120,82,48,0.28)',
        winOff: '#6d4c32',
        winHi: 'rgba(254,240,138,0.48)',
        winLit: '#fcd34d',
        mullion: 'rgba(92,62,38,0.22)',
        roofA: '#bfa386',
        roofB: '#9e8166',
        roofRim: 'rgba(84,56,34,0.28)',
      },
      night: {
        wallTop: '#243247',
        wallBot: '#141d2c',
        band: 'rgba(15,23,42,0.55)',
        winOff: '#0f172a',
        winHi: 'rgba(56,189,248,0.16)',
        winLit: '#fbbf24',
        winSoft: '#fde68a',
        mullion: 'rgba(148,163,184,0.12)',
        roofA: '#263347',
        roofB: '#182233',
        roofRim: 'rgba(148,163,184,0.14)',
      },
    };

    for (const [mode, pal] of Object.entries(palettes)) {
      const facadeId = `aster-facade-${mode}`;
      if (!map.hasImage(facadeId)) {
        const img = makeBuildingTextureCanvas(S, (ctx) => {
          const g = ctx.createLinearGradient(0, 0, 0, S);
          g.addColorStop(0, pal.wallTop);
          g.addColorStop(1, pal.wallBot);
          ctx.fillStyle = g;
          ctx.fillRect(0, 0, S, S);

          const rows = 4;
          const cols = 8;
          const rowH = S / rows;
          const colW = S / cols;
          for (let r = 0; r < rows; r++) {
            const ry = r * rowH;
            ctx.fillStyle = pal.band;
            ctx.fillRect(0, ry, S, 3);
            for (let col = 0; col < cols; col++) {
              const cx = col * colW;
              ctx.fillStyle = pal.mullion;
              ctx.fillRect(cx, ry + 3, 1, rowH - 3);
              const wx = cx + 3;
              const wy = ry + 6;
              const ww = colW - 6;
              const wh = rowH - 11;
              const seed = ((r * 13 + col * 7) % 11) / 11;
              if (mode === 'night' && seed > 0.56) {
                ctx.fillStyle = seed > 0.82 ? pal.winSoft : pal.winLit;
              } else if (mode === 'golden' && seed > 0.72) {
                ctx.fillStyle = pal.winLit;
              } else {
                ctx.fillStyle = pal.winOff;
              }
              ctx.fillRect(wx, wy, ww, wh);
              ctx.fillStyle = pal.winHi;
              ctx.fillRect(wx, wy, ww, Math.max(2, Math.floor(wh * 0.28)));
            }
          }
        });
        if (img) {
          try {
            map.addImage(facadeId, img, { pixelRatio: 2 });
          } catch (_) {}
        }
      }

      const roofId = `aster-roof-${mode}`;
      if (!map.hasImage(roofId)) {
        const img = makeBuildingTextureCanvas(S, (ctx) => {
          const g = ctx.createLinearGradient(0, 0, S, S);
          g.addColorStop(0, pal.roofA);
          g.addColorStop(1, pal.roofB);
          ctx.fillStyle = g;
          ctx.fillRect(0, 0, S, S);

          ctx.strokeStyle = pal.roofRim;
          ctx.lineWidth = 1;
          for (let i = 0; i < S; i += 32) {
            ctx.beginPath();
            ctx.moveTo(i, 0);
            ctx.lineTo(i, S);
            ctx.moveTo(0, i);
            ctx.lineTo(S, i);
            ctx.stroke();
          }
          ctx.fillStyle = pal.roofRim;
          ctx.fillRect(14, 14, 18, 12);
          ctx.fillRect(78, 68, 22, 16);
          ctx.strokeRect(46, 34, 16, 16);
        });
        if (img) {
          try {
            map.addImage(roofId, img, { pixelRatio: 2 });
          } catch (_) {}
        }
      }
    }
  }

  function addOpenFreeMapBuildings(map) {
    const beforeId = map.getLayer('stops-3d-pillars') ? 'stops-3d-pillars' : undefined;
    const facadePattern = `aster-facade-${state.lighting}`;
    const roofPattern = `aster-roof-${state.lighting}`;
    const totalHeightExpr = ['max', 8, ['coalesce', ['get', 'render_height'], 12]];
    const capBaseExpr = ['max', 7.3, ['-', totalHeightExpr, 0.7]];
    const wallBaseExpr = ['min', ['coalesce', ['get', 'render_min_height'], 0], capBaseExpr];

    try {
      registerBuildingTextures(map);
      if (!map.getSource('openfreemap')) {
        map.addSource('openfreemap', {
          type: 'vector',
          url: OPENFREEMAP_URL,
        });
      }
      if (!map.getLayer('osm-buildings-3d')) {
        map.addLayer(
          {
            id: 'osm-buildings-3d',
            type: 'fill-extrusion',
            source: 'openfreemap',
            'source-layer': 'building',
            minzoom: 11.5,
            layout: {
              visibility: state.buildingsEnabled ? 'visible' : 'none',
            },
            paint: {
              'fill-extrusion-pattern': facadePattern,
              'fill-extrusion-height': capBaseExpr,
              'fill-extrusion-base': wallBaseExpr,
              'fill-extrusion-opacity': state.metric === 'flat' ? 0.96 : 0.62,
              'fill-extrusion-vertical-gradient': true,
            },
          },
          beforeId
        );
      }
      if (!map.getLayer('osm-buildings-3d-roofs')) {
        map.addLayer(
          {
            id: 'osm-buildings-3d-roofs',
            type: 'fill-extrusion',
            source: 'openfreemap',
            'source-layer': 'building',
            minzoom: 11.5,
            layout: {
              visibility: state.buildingsEnabled ? 'visible' : 'none',
            },
            paint: {
              'fill-extrusion-pattern': roofPattern,
              'fill-extrusion-base': capBaseExpr,
              'fill-extrusion-height': totalHeightExpr,
              'fill-extrusion-opacity': state.metric === 'flat' ? 0.98 : 0.68,
              'fill-extrusion-vertical-gradient': false,
            },
          },
          beforeId
        );
      }
    } catch (_) {
      // Vector tile source may be unavailable offline; fail silently.
    }
  }

  function applyLightingToMap() {
    const map = state.map;
    if (!map || !state.ready) return;
    const cfg = LIGHTING_CONFIGS[state.lighting] || LIGHTING_CONFIGS.golden;

    try {
      if (typeof map.setSky === 'function') {
        map.setSky(cfg.sky);
      }
    } catch (_) {
      // Ignore if MapLibre build does not support setSky in current projection.
    }

    try {
      if (typeof map.setLight === 'function') {
        map.setLight(cfg.light);
      }
    } catch (_) {}

    try {
      for (const layerId of ['base-esri-sat', 'base-osm-street']) {
        if (!map.getLayer(layerId)) continue;
        map.setPaintProperty(layerId, 'raster-brightness-max', cfg.raster.max);
        map.setPaintProperty(layerId, 'raster-brightness-min', cfg.raster.min);
        map.setPaintProperty(layerId, 'raster-saturation', cfg.raster.sat);
        map.setPaintProperty(layerId, 'raster-contrast', cfg.raster.contrast);
      }
      if (map.getLayer('wards-3d-extrusion')) {
        map.setPaintProperty(
          'wards-3d-extrusion',
          'fill-extrusion-opacity',
          state.metric === 'flat' ? cfg.flatWardOpacity : cfg.wardOpacity
        );
      }
      if (map.getLayer('wards-3d-outline')) {
        map.setPaintProperty('wards-3d-outline', 'line-color', cfg.wardEdgeColor);
        map.setPaintProperty('wards-3d-outline', 'line-opacity', cfg.wardEdgeOpacity);
        map.setPaintProperty('wards-3d-outline', 'line-width', cfg.wardEdgeWidth);
      }
      for (const glowId of ['corridors-glow', 'planned-corridors-glow', 'feeder-loops-glow']) {
        if (!map.getLayer(glowId)) continue;
        map.setPaintProperty(glowId, 'line-opacity', cfg.corridorGlowOpacity);
        map.setPaintProperty(glowId, 'line-width', cfg.corridorGlowWidth);
      }
      registerBuildingTextures(map);
      if (map.getLayer('osm-buildings-3d')) {
        map.setPaintProperty('osm-buildings-3d', 'fill-extrusion-pattern', `aster-facade-${state.lighting}`);
        map.setPaintProperty('osm-buildings-3d', 'fill-extrusion-opacity', state.metric === 'flat' ? 0.96 : 0.62);
      }
      if (map.getLayer('osm-buildings-3d-roofs')) {
        map.setPaintProperty('osm-buildings-3d-roofs', 'fill-extrusion-pattern', `aster-roof-${state.lighting}`);
        map.setPaintProperty('osm-buildings-3d-roofs', 'fill-extrusion-opacity', state.metric === 'flat' ? 0.98 : 0.68);
      }
    } catch (_) {}
  }

  function applyMetricToMap() {
    const map = state.map;
    if (!map || !state.ready || !map.getLayer('wards-3d-extrusion')) return;
    const cfg = LIGHTING_CONFIGS[state.lighting] || LIGHTING_CONFIGS.golden;
    map.setPaintProperty('wards-3d-extrusion', 'fill-extrusion-height', buildHeightExpression(state.metric));
    map.setPaintProperty(
      'wards-3d-extrusion',
      'fill-extrusion-opacity',
      state.metric === 'flat' ? cfg.flatWardOpacity : cfg.wardOpacity
    );
    if (map.getLayer('osm-buildings-3d')) {
      map.setPaintProperty('osm-buildings-3d', 'fill-extrusion-opacity', state.metric === 'flat' ? 0.96 : 0.62);
    }
    if (map.getLayer('osm-buildings-3d-roofs')) {
      map.setPaintProperty('osm-buildings-3d-roofs', 'fill-extrusion-opacity', state.metric === 'flat' ? 0.98 : 0.68);
    }
  }

  function applyBasemapToMap() {
    const map = state.map;
    if (!map || !state.ready) return;
    if (map.getLayer('base-esri-sat')) {
      map.setLayoutProperty('base-esri-sat', 'visibility', state.basemap === 'satellite' ? 'visible' : 'none');
    }
    if (map.getLayer('base-osm-street')) {
      map.setLayoutProperty('base-osm-street', 'visibility', state.basemap === 'street' ? 'visible' : 'none');
    }
  }

  function applyBuildingsToMap() {
    const map = state.map;
    if (!map || !state.ready) return;
    const vis = state.buildingsEnabled ? 'visible' : 'none';
    if (map.getLayer('osm-buildings-3d')) {
      map.setLayoutProperty('osm-buildings-3d', 'visibility', vis);
    }
    if (map.getLayer('osm-buildings-3d-roofs')) {
      map.setLayoutProperty('osm-buildings-3d-roofs', 'visibility', vis);
    }
  }

  function trafficCongestionColor(c) {
    if (c == null || !Number.isFinite(Number(c))) return '#64748b';
    const v = Number(c);
    if (v >= 0.6) return '#dc2626';
    if (v >= 0.4) return '#f97316';
    if (v >= 0.2) return '#eab308';
    return '#22c55e';
  }

  function applyLiveTrafficVisibility() {
    const map = state.map;
    if (!map || !state.ready) return;
    const vis = state.liveTrafficEnabled ? 'visible' : 'none';
    for (const id of [
      'live-traffic-speeds-glow',
      'live-traffic-speeds-line',
      'live-traffic-alert-pillars',
      'live-traffic-alerts-markers',
    ]) {
      if (map.getLayer(id)) {
        map.setLayoutProperty(id, 'visibility', vis);
      }
    }
  }

  async function refreshLiveTraffic() {
    const map = state.map;
    if (!map || !state.ready || !state.liveTrafficEnabled || state.destroyed) return;
    try {
      const [sp, al] = await Promise.all([
        fetch(LIVE_TRAFFIC_API + '/speeds?min_buses=1&limit=3000').then((r) => r.json()),
        fetch(LIVE_TRAFFIC_API + '/alerts?limit=100').then((r) => r.json()),
      ]);
      if (!state.liveTrafficEnabled || state.destroyed || state.map !== map) return;
      if (global.AsterBusCalibrator && sp) global.AsterBusCalibrator.ingestGeoJson(sp);

      const speedFeatures = [];
      for (const f of sp.features || []) {
        if (!f || !f.geometry) continue;
        const p = f.properties || {};
        const cong = p.congestion != null && Number.isFinite(Number(p.congestion)) ? Number(p.congestion) : null;
        speedFeatures.push({
          type: 'Feature',
          properties: {
            from_stop: String(p.from_stop || 'Stop'),
            to_stop: String(p.to_stop || 'Stop'),
            speed_kmph_now: p.speed_kmph_now != null ? Number(p.speed_kmph_now) : null,
            speed_kmph_typical: p.speed_kmph_typical != null ? Number(p.speed_kmph_typical) : null,
            free_flow_kmph: p.free_flow_kmph != null ? Number(p.free_flow_kmph) : null,
            buses_last_hour: p.buses_last_hour != null ? Number(p.buses_last_hour) : 0,
            congestion_pct: cong != null ? Math.round(cong * 100) : null,
            color: trafficCongestionColor(cong),
          },
          geometry: f.geometry,
        });
      }

      const alertMarkers = [];
      const alertPillars = [];
      for (const f of al.features || []) {
        if (!f || !f.geometry) continue;
        const g =
          f.geometry.type === 'GeometryCollection' && Array.isArray(f.geometry.geometries)
            ? f.geometry.geometries.find((x) => x && x.type === 'Point')
            : f.geometry;
        if (!g || g.type !== 'Point' || !Array.isArray(g.coordinates)) continue;
        const lon = Number(g.coordinates[0]);
        const lat = Number(g.coordinates[1]);
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
        const p = f.properties || {};
        const props = {
          type: String(p.type || 'alert').replace(/_/g, ' '),
          place: String(p.place || 'Chennai'),
          agency: String(p.agency || 'Greater Chennai Traffic Police'),
          text: String(p.text || '').slice(0, 260),
        };
        alertMarkers.push({ type: 'Feature', properties: props, geometry: { type: 'Point', coordinates: [lon, lat] } });
        alertPillars.push({
          type: 'Feature',
          properties: props,
          geometry: { type: 'Polygon', coordinates: makeCirclePolygonCoords(lon, lat, 28, 8) },
        });
      }

      if (map.getSource('aster-live-traffic-speeds')) {
        map.getSource('aster-live-traffic-speeds').setData({ type: 'FeatureCollection', features: speedFeatures });
      }
      if (map.getSource('aster-live-traffic-alerts')) {
        map.getSource('aster-live-traffic-alerts').setData({ type: 'FeatureCollection', features: alertMarkers });
      }
      if (map.getSource('aster-live-traffic-alert-pillars')) {
        map.getSource('aster-live-traffic-alert-pillars').setData({ type: 'FeatureCollection', features: alertPillars });
      }

      state.liveTrafficAlertsList = alertMarkers.map((m) => ({
        lon: m.geometry.coordinates[0],
        lat: m.geometry.coordinates[1],
        place: m.properties.place,
        type: m.properties.type,
      }));
      state.liveTrafficAlertIdx = 0;

      const t = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' });
      state.liveTrafficStatus =
        `🚦 Live Traffic: ${alertMarkers.length} alert${alertMarkers.length === 1 ? '' : 's'} · ` +
        `${speedFeatures.length} bus-speed road${speedFeatures.length === 1 ? '' : 's'} · ${t}`;
      syncHudState();
    } catch (_) {
      if (state.liveTrafficEnabled && !state.destroyed) {
        state.liveTrafficStatus = '🚦 Live Traffic unavailable right now';
        syncHudState();
      }
    }
  }

  function flyToNextTrafficAlert() {
    const list = state.liveTrafficAlertsList || [];
    if (!list.length || !state.map || !state.ready) return;
    const item = list[state.liveTrafficAlertIdx % list.length];
    state.liveTrafficAlertIdx = (state.liveTrafficAlertIdx + 1) % list.length;
    try {
      state.map.flyTo({
        center: [item.lon, item.lat],
        zoom: 16.0,
        pitch: 64,
        bearing: -20,
        duration: 1200,
        essential: true,
      });
    } catch (_) {}
  }

  function setLiveTraffic(enabled) {
    state.liveTrafficEnabled = Boolean(enabled);
    if (state.liveTrafficTimer) {
      clearInterval(state.liveTrafficTimer);
      state.liveTrafficTimer = null;
    }
    if (state.liveTrafficEnabled) {
      state.liveTrafficStatus = '🚦 Loading live traffic…';
      applyLiveTrafficVisibility();
      syncHudState();
      if (state.ready) {
        refreshLiveTraffic();
      }
      state.liveTrafficTimer = setInterval(refreshLiveTraffic, LIVE_TRAFFIC_POLL_MS);
    } else {
      state.liveTrafficStatus = '';
      state.liveTrafficAlertsList = [];
      applyLiveTrafficVisibility();
      syncHudState();
    }
  }

  function drawRoundedRectPath(ctx, x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
    ctx.lineTo(x + radius, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
  }

  function registerBusPillImageHandler(map) {
    if (!map || map.__asterBusPillHandler) return;
    map.__asterBusPillHandler = true;
    map.on('styleimagemissing', (e) => {
      const id = e && e.id;
      if (typeof id !== 'string' || !id.startsWith('bus-pill:')) return;
      if (map.hasImage(id)) return;
      const rest = id.slice('bus-pill:'.length);
      const sep = rest.indexOf(':');
      if (sep < 0) return;
      const color = rest.slice(0, sep) || '#0ea5e9';
      const rawLabel = rest.slice(sep + 1) || 'MTC';
      const label = rawLabel.length > 12 ? rawLabel.slice(0, 11) + '…' : rawLabel;

      const dpr = 2;
      const font = '700 11px system-ui, -apple-system, BlinkMacSystemFont, sans-serif';
      const c = document.createElement('canvas');
      const ctx = c.getContext('2d');
      if (!ctx) return;
      ctx.font = font;
      const textW = Math.ceil(ctx.measureText(label).width);
      const padX = 7;
      const w = Math.max(26, textW + padX * 2);
      const h = 19;
      c.width = w * dpr;
      c.height = h * dpr;
      ctx.scale(dpr, dpr);

      drawRoundedRectPath(ctx, 1, 1, w - 2, h - 2, (h - 2) / 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = '#ffffff';
      ctx.stroke();

      ctx.font = font;
      ctx.fillStyle = '#ffffff';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(label, w / 2, h / 2 + 0.5);

      try {
        map.addImage(id, ctx.getImageData(0, 0, c.width, c.height), { pixelRatio: dpr });
      } catch (_) {}
    });
  }

  function ensureBusArrowLayer(map) {
    if (!map) return;
    registerBusPillImageHandler(map);
    try {
      if (!map.hasImage('aster-bus-arrow')) {
        const size = 32;
        const c = document.createElement('canvas');
        c.width = size;
        c.height = size;
        const ctx = c.getContext('2d');
        ctx.clearRect(0, 0, size, size);
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.moveTo(16, 3);
        ctx.lineTo(27, 27);
        ctx.lineTo(16, 21);
        ctx.lineTo(5, 27);
        ctx.closePath();
        ctx.fill();
        map.addImage('aster-bus-arrow', ctx.getImageData(0, 0, size, size), { sdf: true });
      }
      const arrowBeforeId = map.getLayer('osm-buildings-3d')
        ? 'osm-buildings-3d'
        : map.getLayer('stops-3d-pillars')
          ? 'stops-3d-pillars'
          : undefined;
      if (!map.getLayer('live-mtc-buses-arrows')) {
        map.addLayer(
          {
            id: 'live-mtc-buses-arrows',
            type: 'symbol',
            source: 'aster-live-mtc-buses',
            layout: {
              visibility: state.liveBusesEnabled ? 'visible' : 'none',
              'icon-image': 'aster-bus-arrow',
              'icon-size': ['interpolate', ['linear'], ['zoom'], 10, 0.42, 14, 0.7, 17, 1.05],
              'icon-rotate': ['coalesce', ['get', 'bearing'], 0],
              'icon-rotation-alignment': 'map',
              'icon-pitch-alignment': 'map',
              'icon-allow-overlap': true,
              'icon-ignore-placement': true,
            },
            paint: {
              'icon-color': ['coalesce', ['get', 'color'], '#0ea5e9'],
              'icon-halo-color': '#ffffff',
              'icon-halo-width': 1.5,
            },
          },
          arrowBeforeId
        );
      }
      if (!map.getLayer('live-mtc-buses-labels')) {
        const isFiltered = Boolean((state.busRouteFilter || '').trim());
        map.addLayer({
          id: 'live-mtc-buses-labels',
          type: 'symbol',
          source: 'aster-live-mtc-buses',
          minzoom: isFiltered ? 9 : 13.5,
          layout: {
            visibility: state.liveBusesEnabled ? 'visible' : 'none',
            'icon-image': [
              'concat',
              'bus-pill:',
              ['coalesce', ['get', 'color'], '#0ea5e9'],
              ':',
              ['coalesce', ['get', 'badge_label'], 'MTC'],
            ],
            'icon-offset': [0, -11],
            'icon-allow-overlap': isFiltered,
            'icon-ignore-placement': isFiltered,
            'icon-size': ['interpolate', ['linear'], ['zoom'], 9, 0.85, 14, 0.95, 17, 1.05],
          },
        });
      }
    } catch (_) {}
  }

  function applyLiveBusesVisibility() {
    const map = state.map;
    if (!map || !state.ready) return;
    const vis = state.liveBusesEnabled ? 'visible' : 'none';
    if (map.getLayer('live-mtc-buses-markers')) {
      map.setLayoutProperty('live-mtc-buses-markers', 'visibility', vis);
    }
    if (map.getLayer('live-mtc-buses-arrows')) {
      map.setLayoutProperty('live-mtc-buses-arrows', 'visibility', vis);
    }
    if (map.getLayer('live-mtc-buses-labels')) {
      map.setLayoutProperty('live-mtc-buses-labels', 'visibility', vis);
    }
    for (const rId of ['selected-route-glow', 'selected-route-line', 'selected-route-stops']) {
      if (map.getLayer(rId)) map.setLayoutProperty(rId, 'visibility', vis);
    }
  }

  function busMatchesFilter(props, qLower) {
    if (!qLower) return true;
    const r = String((props && props.route_id) || '').toLowerCase();
    const v = String((props && props.vehicle_id) || '').toLowerCase();
    return r.includes(qLower) || v.includes(qLower);
  }

  function computeBearingDeg(fromLat, fromLon, toLat, toLon) {
    const dLon = ((toLon - fromLon) * Math.PI) / 180;
    const lat1 = (fromLat * Math.PI) / 180;
    const lat2 = (toLat * Math.PI) / 180;
    const y = Math.sin(dLon) * Math.cos(lat2);
    const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
    return (Math.round((Math.atan2(y, x) * 180) / Math.PI) + 360) % 360;
  }

  function buildBusFeaturesNow(now) {
    const cal = global.AsterBusCalibrator;
    const qLower = (state.busRouteFilter || '').trim().toLowerCase();
    const features = [];
    for (const tr of state.liveBusTracks.values()) {
      if (tr.roadPath && tr.roadPath.length >= 2 && cal) {
        const u = tr.durMs > 0 ? Math.min(1, (now - tr.startMs) / tr.durMs) : 1;
        const pt = cal.samplePath(tr.roadPath, u);
        if (pt) {
          tr.curLon = pt.lon;
          tr.curLat = pt.lat;
          if (tr.props && Number.isFinite(pt.bearing)) {
            tr.props.bearing = Math.round(pt.bearing);
          }
        }
        if (u >= 1) tr.roadPath = null;
      }
      if (!busMatchesFilter(tr.props, qLower)) continue;
      features.push({
        type: 'Feature',
        properties: tr.props,
        geometry: { type: 'Point', coordinates: [tr.curLon, tr.curLat] },
      });
    }
    return { type: 'FeatureCollection', features };
  }

  function stepBus3dAnim(now) {
    if (!state.liveBusesEnabled || state.destroyed || !state.map || !state.ready) {
      state.liveBusRaf = 0;
      return;
    }
    state.liveBusRaf = global.requestAnimationFrame(stepBus3dAnim);
    if (now - state.liveBusLastFrame < 50) return;
    state.liveBusLastFrame = now;
    const src = state.map.getSource('aster-live-mtc-buses');
    if (src && state.liveBusTracks.size) {
      src.setData(buildBusFeaturesNow(now));
      if (state.followBusId) {
        const ftr = state.liveBusTracks.get(state.followBusId);
        if (ftr) {
          try {
            state.map.jumpTo({ center: [ftr.curLon, ftr.curLat] });
          } catch (_) {}
        }
      }
    }
  }

  function startBus3dAnim() {
    if (!state.liveBusRaf && state.liveBusesEnabled && !state.destroyed) {
      state.liveBusLastFrame = 0;
      state.liveBusRaf = global.requestAnimationFrame(stepBus3dAnim);
    }
  }

  function stopBus3dAnim() {
    if (state.liveBusRaf) {
      global.cancelAnimationFrame(state.liveBusRaf);
      state.liveBusRaf = 0;
    }
    state.liveBusTracks.clear();
    state.followBusId = null;
    state.followBusLabel = '';
  }

  function followLiveBus(vehId, routeId) {
    const tr = state.liveBusTracks.get(vehId);
    if (!tr || !state.map || !state.ready) return;
    state.followBusId = vehId;
    state.followBusLabel = routeId && routeId !== 'Unassigned' ? `${routeId} (${vehId})` : vehId;
    syncHudState();
    try {
      state.map.flyTo({
        center: [tr.curLon, tr.curLat],
        zoom: 16.4,
        pitch: 65,
        duration: 900,
        essential: true,
      });
    } catch (_) {}
  }

  async function refreshLiveBuses() {
    const map = state.map;
    if (!map || !state.ready || !state.liveBusesEnabled || state.destroyed) return;
    ensureBusArrowLayer(map);
    const cal = global.AsterBusCalibrator;
    if (!cal) {
      state.liveBusesStatus = '🚌 Live bus road calibration unavailable';
      syncHudState();
      return;
    }
    try {
      if (!cal.getStats().ready) {
        state.liveBusesStatus = '🚌 Calibrating Chennai road network…';
        syncHudState();
        const readyRes = await cal.ensureReady();
        if (!state.liveBusesEnabled || state.destroyed || state.map !== map) return;
        if (!readyRes || !readyRes.ready) {
          state.liveBusesStatus = '🚌 Live bus road calibration unavailable';
          syncHudState();
          return;
        }
      }
      const [vp, tu] = await Promise.all([
        fetch(LIVE_MTC_VP_URL).then((r) => r.json()),
        fetch(LIVE_MTC_TU_URL)
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
      ]);
      if (!state.liveBusesEnabled || state.destroyed || state.map !== map) return;

      const tripMeta = new Map();
      if (tu && Array.isArray(tu.entity)) {
        for (const e of tu.entity) {
          const u = e && (e.tripUpdate || e.trip_update);
          if (!u) continue;
          const trip = u.trip || {};
          const veh = u.vehicle || {};
          const stus = u.stopTimeUpdate || u.stop_time_update || [];
          const first = Array.isArray(stus) && stus.length ? stus[0] : null;
          const arr = first && (first.arrival || first.departure) ? first.arrival || first.departure : {};
          const delaySec = arr.delay != null ? Number(arr.delay) : null;
          const etaTs = arr.time != null ? Number(arr.time) : null;
          const info = {
            stopId: first ? String(first.stopId || first.stop_id || '') : '',
            delaySec: Number.isFinite(delaySec) ? delaySec : null,
            etaIst:
              Number.isFinite(etaTs) && etaTs > 0
                ? new Date(etaTs * 1000).toLocaleTimeString('en-IN', {
                    hour: '2-digit',
                    minute: '2-digit',
                    timeZone: 'Asia/Kolkata',
                  })
                : '',
          };
          const tid = trip.tripId || trip.trip_id;
          const vid = veh.id || veh.label;
          if (tid) tripMeta.set('t:' + tid, info);
          if (vid) tripMeta.set('v:' + vid, info);
        }
      }

      const nowMs = performance.now();
      const seen = new Set();
      let matched = 0;
      let moving = 0;
      let filteredOffRoad = 0;
      for (const e of (vp && vp.entity) || []) {
        const v = e && e.vehicle;
        const pos = v && v.position;
        if (!pos) continue;
        const rawLat = Number(pos.latitude);
        const rawLon = Number(pos.longitude);
        if (!Number.isFinite(rawLat) || !Number.isFinite(rawLon)) continue;
        const trip = v.trip || {};
        const veh = v.vehicle || {};
        const routeId = String(trip.routeId || trip.route_id || '');
        const snap = cal.calibrateVehicle({ lat: rawLat, lon: rawLon, bearing: pos.bearing, routeId });
        if (!snap || !snap.calibrated) {
          filteredOffRoad++;
          continue;
        }
        const lat = snap.lat;
        const lon = snap.lon;
        const tripId = String(trip.tripId || trip.trip_id || '');
        const vehId = String(veh.label || veh.id || e.id || 'MTC');
        seen.add(vehId);
        if (routeId) matched++;
        const eta = (tripId && tripMeta.get('t:' + tripId)) || tripMeta.get('v:' + vehId) || null;
        const delayMin = eta && eta.delaySec != null ? Math.round(eta.delaySec / 60) : null;
        let color = '#64748b';
        if (routeId) {
          color = delayMin != null && delayMin >= 8 ? '#dc2626' : delayMin != null && delayMin >= 3 ? '#f59e0b' : '#0ea5e9';
        }
        const prev = state.liveBusTracks.get(vehId);
        let roadPath = null;
        let curLon = lon;
        let curLat = lat;
        let bearing = snap.bearing;
        if (prev) {
          roadPath = cal.buildRoadPath(prev.cal, snap);
          if (roadPath && roadPath.length >= 2) {
            curLon = roadPath[0].lon;
            curLat = roadPath[0].lat;
            bearing = Math.round(roadPath[0].bearing);
            if (roadPath[roadPath.length - 1].cumM > 3) moving++;
          } else {
            roadPath = null;
          }
        }
        const props = {
          vehicle_id: vehId,
          route_id: routeId || 'Unassigned',
          badge_label: routeId || vehId,
          bearing,
          delay_min: delayMin,
          next_stop_id: eta ? eta.stopId : '',
          next_eta_ist: eta ? eta.etaIst : '',
          corridor_label: snap.corridorLabel || '',
          raw_offset_m: Number(snap.rawOffsetM.toFixed(1)),
          road_err_m: snap.roadDiscrepancyM.toExponential(2),
          color,
        };
        state.liveBusTracks.set(vehId, {
          curLon,
          curLat,
          roadPath,
          cal: snap,
          startMs: nowMs,
          durMs: LIVE_BUSES_POLL_MS - 500,
          props,
        });
      }
      for (const id of state.liveBusTracks.keys()) {
        if (!seen.has(id)) state.liveBusTracks.delete(id);
      }

      if (map.getSource('aster-live-mtc-buses')) {
        map.getSource('aster-live-mtc-buses').setData(buildBusFeaturesNow(nowMs));
      }
      startBus3dAnim();
      const t = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' });
      state.liveBusMatchedCount = matched;
      state.liveBusMovingCount = moving;
      state.liveBusFilteredCount = filteredOffRoad;
      state.liveBusUpdatedTime = t;
      updateLiveBusesStatus();
      updateRouteExplorer3D(state.busRouteFilter);
      syncHudState();
    } catch (_) {
      if (state.liveBusesEnabled && !state.destroyed) {
        state.liveBusesStatus = '🚌 Live MTC buses unavailable right now';
        syncHudState();
      }
    }
  }

  function clearRouteExplorer3D() {
    state.selectedRouteMeta = null;
    const map = state.map;
    if (map && state.ready) {
      if (map.getSource('aster-selected-route-line')) {
        map.getSource('aster-selected-route-line').setData(emptyFeatureCollection());
      }
      if (map.getSource('aster-selected-route-stops')) {
        map.getSource('aster-selected-route-stops').setData(emptyFeatureCollection());
      }
    }
  }

  function activeMatchedBusesFor3D(qLower) {
    const out = [];
    for (const tr of state.liveBusTracks.values()) {
      if (!busMatchesFilter(tr.props, qLower)) continue;
      out.push({
        vehId: tr.props.vehicle_id,
        routeId: tr.props.route_id,
        lat: tr.curLat,
        lon: tr.curLon,
        etaIst: tr.props.next_eta_ist || '',
        delayMin: tr.props.delay_min,
      });
    }
    return out;
  }

  async function updateRouteExplorer3D(rawQuery) {
    const map = state.map;
    const cal = global.AsterBusCalibrator;
    const raw = String(rawQuery || '').trim();
    const qLower = raw.toLowerCase();
    if (!state.liveBusesEnabled || !qLower) {
      clearRouteExplorer3D();
      updateLiveBusesStatus();
      syncHudState();
      return;
    }

    if (state.selectedRouteMeta && state.selectedRouteMeta.key === qLower) {
      state.selectedRouteMeta.bunch = cal
        ? cal.analyzeRouteBunching(state.selectedRouteMeta.corridor, activeMatchedBusesFor3D(qLower))
        : null;
      updateLiveBusesStatus();
      syncHudState();
      return;
    }

    const token = ++state.selectedRouteToken;
    const resolver = global.getPublicTransitRouteByShortName;
    if (typeof resolver !== 'function') {
      state.selectedRouteMeta = {
        key: qLower,
        route: { short_name: raw },
        corridor: null,
        bunch: cal ? cal.analyzeRouteBunching(null, activeMatchedBusesFor3D(qLower)) : null,
      };
      updateLiveBusesStatus();
      syncHudState();
      return;
    }

    const route = await resolver(raw).catch(() => null);
    if (token !== state.selectedRouteToken || state.destroyed || state.map !== map) return;
    if ((state.busRouteFilter || '').trim().toLowerCase() !== qLower || !state.liveBusesEnabled) return;

    if (!route) {
      clearRouteExplorer3D();
      state.selectedRouteMeta = {
        key: qLower,
        route: { short_name: raw },
        corridor: null,
        bunch: cal ? cal.analyzeRouteBunching(null, activeMatchedBusesFor3D(qLower)) : null,
      };
      updateLiveBusesStatus();
      syncHudState();
      return;
    }

    const corridor = cal ? cal.buildRouteCorridor(route.stops) : null;
    const bunch = cal ? cal.analyzeRouteBunching(corridor, activeMatchedBusesFor3D(qLower)) : null;
    state.selectedRouteMeta = { key: qLower, route, corridor, bunch };

    if (map && state.ready && corridor) {
      const lineFc =
        corridor.coords.length >= 2
          ? {
              type: 'FeatureCollection',
              features: [
                {
                  type: 'Feature',
                  properties: { short_name: route.short_name },
                  geometry: { type: 'LineString', coordinates: corridor.coords },
                },
              ],
            }
          : emptyFeatureCollection();
      const stopsFc = {
        type: 'FeatureCollection',
        features: (corridor.stops || []).map((st) => ({
          type: 'Feature',
          properties: {
            stop_id: st.id,
            stop_name: st.name,
            route_short_name: route.short_name,
            chainage_m: st.chainageM,
          },
          geometry: { type: 'Point', coordinates: [st.lon, st.lat] },
        })),
      };
      if (map.getSource('aster-selected-route-line')) {
        map.getSource('aster-selected-route-line').setData(lineFc);
      }
      if (map.getSource('aster-selected-route-stops')) {
        map.getSource('aster-selected-route-stops').setData(stopsFc);
      }
    }
    updateLiveBusesStatus();
    syncHudState();
  }

  function updateLiveBusesStatus() {
    if (!state.liveBusesEnabled) return;
    const total = state.liveBusTracks.size;
    if (!total && !state.liveBusUpdatedTime) return;
    const rawFilter = (state.busRouteFilter || '').trim();
    const timeSuffix = state.liveBusUpdatedTime ? ` · ${state.liveBusUpdatedTime} IST` : '';
    if (rawFilter) {
      const qLower = rawFilter.toLowerCase();
      let count = 0;
      for (const tr of state.liveBusTracks.values()) {
        if (busMatchesFilter(tr.props, qLower)) count++;
      }
      const meta = state.selectedRouteMeta && state.selectedRouteMeta.key === qLower ? state.selectedRouteMeta : null;
      const routeNote =
        meta && meta.bunch
          ? ` · 🛣 ${meta.route.short_name}${meta.corridor && meta.corridor.stops ? ` (${meta.corridor.stops.length} stops)` : ''}: ${meta.bunch.statusText}`
          : '';
      state.liveBusesStatus = `● LIVE 🚌 ${count} matching "${rawFilter}" (of ${total} road-calibrated · err < 1e-3)${routeNote}${timeSuffix}`;
    } else {
      const matched = state.liveBusMatchedCount;
      const moving = state.liveBusMovingCount;
      const filteredNote = state.liveBusFilteredCount ? ` · ${state.liveBusFilteredCount} off-road/depot filtered` : '';
      state.liveBusesStatus = `● LIVE 🚌 ${total} road-calibrated (${matched} on route${moving ? `, ${moving} moving` : ''} · err < 1e-3${filteredNote})${timeSuffix}`;
    }
  }

  function setBusRouteFilter(q) {
    state.busRouteFilter = q == null ? '' : String(q).trim();
    const isFiltered = Boolean(state.busRouteFilter);
    const map = state.map;
    if (state.ready && map) {
      try {
        if (map.getLayer('live-mtc-buses-labels')) {
          map.setLayerZoomRange('live-mtc-buses-labels', isFiltered ? 9 : 13.5, 24);
          map.setLayoutProperty('live-mtc-buses-labels', 'icon-allow-overlap', isFiltered);
          map.setLayoutProperty('live-mtc-buses-labels', 'icon-ignore-placement', isFiltered);
        }
        if (state.liveBusesEnabled && map.getSource('aster-live-mtc-buses')) {
          map.getSource('aster-live-mtc-buses').setData(buildBusFeaturesNow(performance.now()));
        }
      } catch (_) {}
    }
    updateRouteExplorer3D(state.busRouteFilter);
    updateLiveBusesStatus();
    syncHudState();
  }

  function setLiveBuses(enabled) {
    state.liveBusesEnabled = Boolean(enabled);
    if (state.liveBusesTimer) {
      clearInterval(state.liveBusesTimer);
      state.liveBusesTimer = null;
    }
    if (state.liveBusesEnabled) {
      state.liveBusesStatus = '🚌 Loading live MTC buses…';
      if (state.ready && state.map) ensureBusArrowLayer(state.map);
      applyLiveBusesVisibility();
      syncHudState();
      if (state.ready) {
        refreshLiveBuses();
      }
      state.liveBusesTimer = setInterval(refreshLiveBuses, LIVE_BUSES_POLL_MS);
    } else {
      stopBus3dAnim();
      clearRouteExplorer3D();
      state.liveBusesStatus = '';
      applyLiveBusesVisibility();
      syncHudState();
    }
  }

  function applyDataToMap() {
    const map = state.map;
    if (!map || !state.ready || !state.pendingData) return;
    const payload = state.pendingData;

    const wardsSrc = map.getSource('aster-wards');
    if (wardsSrc) {
      wardsSrc.setData(normalizeWardsGeoJson(payload.wardsGeoJson, state.edition));
    }

    const corridorsSrc = map.getSource('aster-corridors');
    if (corridorsSrc) {
      corridorsSrc.setData(normalizeCorridors(payload.corridors, 'OPERATING', '#38bdf8'));
    }

    const plannedCorrSrc = map.getSource('aster-planned-corridors');
    if (plannedCorrSrc) {
      plannedCorrSrc.setData(normalizeCorridors(payload.plannedCorridors, 'PLANNED', '#f59e0b'));
    }

    const feederSrc = map.getSource('aster-feeder-loops');
    if (feederSrc) {
      feederSrc.setData(normalizeCorridors(payload.feederLoops, 'FEEDER', '#22d3ee'));
    }

    const stopGeo = normalizeStops(payload.stops);
    if (map.getSource('aster-stop-pillars')) map.getSource('aster-stop-pillars').setData(stopGeo.pillars);
    if (map.getSource('aster-stop-markers')) map.getSource('aster-stop-markers').setData(stopGeo.markers);

    const plannedGeo = normalizePlannedStations(payload.plannedStations);
    if (map.getSource('aster-planned-pillars')) map.getSource('aster-planned-pillars').setData(plannedGeo.pillars);
    if (map.getSource('aster-planned-markers')) map.getSource('aster-planned-markers').setData(plannedGeo.markers);
  }

  function syncHudState() {
    const refs = state.hudRefs;
    if (refs.metricSelect) refs.metricSelect.value = state.metric;

    if (refs.lightingButtons) {
      for (const btn of refs.lightingButtons) {
        const active = btn.dataset.lighting === state.lighting;
        btn.setAttribute('aria-pressed', String(active));
        btn.classList.toggle('active', active);
      }
    }

    if (refs.basemapButtons) {
      for (const btn of refs.basemapButtons) {
        const active = btn.dataset.basemap === state.basemap;
        btn.setAttribute('aria-pressed', String(active));
        btn.classList.toggle('active', active);
      }
    }

    if (refs.buildingsCheckbox) {
      refs.buildingsCheckbox.checked = state.buildingsEnabled;
    }

    if (refs.liveTrafficBtn) {
      refs.liveTrafficBtn.setAttribute('aria-pressed', String(state.liveTrafficEnabled));
      refs.liveTrafficBtn.classList.toggle('active', state.liveTrafficEnabled);
      refs.liveTrafficBtn.textContent = state.liveTrafficEnabled ? '🚦 Live Traffic: On' : '🚦 Live Traffic';
    }

    if (refs.liveBusesBtn) {
      refs.liveBusesBtn.setAttribute('aria-pressed', String(state.liveBusesEnabled));
      refs.liveBusesBtn.classList.toggle('active', state.liveBusesEnabled);
      refs.liveBusesBtn.textContent = state.liveBusesEnabled ? '🚌 Live Buses: On' : '🚌 Live Buses';
    }

    if (refs.busFilterInput) {
      refs.busFilterInput.hidden = !state.liveBusesEnabled;
      if (document.activeElement !== refs.busFilterInput && refs.busFilterInput.value !== state.busRouteFilter) {
        refs.busFilterInput.value = state.busRouteFilter;
      }
    }

    if (refs.followBusBtn) {
      refs.followBusBtn.hidden = !(state.liveBusesEnabled && state.followBusId);
      if (state.followBusId) {
        refs.followBusBtn.textContent = `🎯 Following ${state.followBusLabel} · Stop`;
      }
    }

    if (refs.flyAlertBtn) {
      const nAlerts = (state.liveTrafficAlertsList || []).length;
      refs.flyAlertBtn.hidden = !(state.liveTrafficEnabled && nAlerts > 0);
      if (nAlerts > 0) {
        const nextAlert = state.liveTrafficAlertsList[state.liveTrafficAlertIdx % nAlerts];
        refs.flyAlertBtn.textContent = `🚨 Alert: ${nextAlert.place}`;
      }
    }

    if (refs.trafficLegend) {
      refs.trafficLegend.hidden = !state.liveTrafficEnabled;
    }

    if (refs.disclosure) {
      const parts = [];
      if (state.liveTrafficEnabled) parts.push(state.liveTrafficStatus || '🚦 Live Traffic');
      if (state.liveBusesEnabled) parts.push(state.liveBusesStatus || '🚌 Live MTC Buses');
      refs.disclosure.textContent = parts.length
        ? parts.join(' · ') + ' (Reclaim City)'
        : 'Ward Colors: Scheduled GTFS · Toggle Live Buses / Traffic for Real-Time GPS';
    }

    if (refs.presetButtons) {
      for (const btn of refs.presetButtons) {
        const active = btn.dataset.preset === state.activePreset;
        btn.setAttribute('aria-pressed', String(active));
        btn.classList.toggle('active', active);
      }
    }

    if (state.map && state.ready) {
      try {
        requestAnimationFrame(() => {
          if (state.map && !state.destroyed) {
            try {
              state.map.resize();
            } catch (_) {}
          }
        });
      } catch (_) {}
    }
  }

  function buildDockedControls() {
    const topBar = document.createElement('div');
    topBar.className = 'aster-3d-toolbar';

    const metricLabel = document.createElement('span');
    metricLabel.className = 'aster-3d-hud-label';
    metricLabel.textContent = '3D Height';
    topBar.appendChild(metricLabel);

    const metricSelect = document.createElement('select');
    metricSelect.className = 'aster-3d-select';
    metricSelect.setAttribute('aria-label', '3D Ward Extrusion Height Metric');
    const metricOptions = [
      ['flat', '3D Buildings + Ward Tint'],
      ['gap', 'Frequent Transit Coverage Gap Spikes'],
      ['frequent', 'Frequent Access Height'],
    ];
    if (state.edition === 'lab') {
      metricOptions.push(['population', 'Residents / Population']);
    }
    for (const [val, label] of metricOptions) {
      metricSelect.add(new Option(label, val));
    }
    metricSelect.value = state.metric;
    metricSelect.onchange = (e) => setHeightMetric(e.target.value);
    topBar.appendChild(metricSelect);

    const lightOptions = [
      ['day', '☀ Day'],
      ['golden', '🌅 Golden'],
      ['night', '🌙 Night'],
    ];
    const lightingButtons = [];
    for (const [key, label] of lightOptions) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'aster-3d-pill';
      btn.dataset.lighting = key;
      btn.textContent = label;
      btn.onclick = () => setLighting(key);
      lightingButtons.push(btn);
      topBar.appendChild(btn);
    }

    const basemapButtons = [];
    for (const [key, label] of [
      ['satellite', 'Satellite'],
      ['street', 'Street'],
    ]) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'aster-3d-pill';
      btn.dataset.basemap = key;
      btn.textContent = label;
      btn.onclick = () => {
        state.basemap = key;
        applyBasemapToMap();
        syncHudState();
      };
      basemapButtons.push(btn);
      topBar.appendChild(btn);
    }

    const bldgLabel = document.createElement('label');
    bldgLabel.className = 'aster-3d-check';
    const bldgCheckbox = document.createElement('input');
    bldgCheckbox.type = 'checkbox';
    bldgCheckbox.checked = state.buildingsEnabled;
    bldgCheckbox.onchange = (e) => {
      state.buildingsEnabled = Boolean(e.target.checked);
      applyBuildingsToMap();
    };
    bldgLabel.appendChild(bldgCheckbox);
    bldgLabel.appendChild(document.createTextNode('3D Buildings'));
    topBar.appendChild(bldgLabel);

    const liveTrafficBtn = document.createElement('button');
    liveTrafficBtn.type = 'button';
    liveTrafficBtn.className = 'aster-3d-pill';
    liveTrafficBtn.dataset.liveTraffic = '1';
    liveTrafficBtn.textContent = '🚦 Live Traffic';
    liveTrafficBtn.setAttribute('aria-pressed', 'false');
    liveTrafficBtn.onclick = () => setLiveTraffic(!state.liveTrafficEnabled);
    topBar.appendChild(liveTrafficBtn);

    const liveBusesBtn = document.createElement('button');
    liveBusesBtn.type = 'button';
    liveBusesBtn.className = 'aster-3d-pill';
    liveBusesBtn.dataset.liveBuses = '1';
    liveBusesBtn.textContent = '🚌 Live Buses';
    liveBusesBtn.setAttribute('aria-pressed', 'false');
    liveBusesBtn.onclick = () => setLiveBuses(!state.liveBusesEnabled);
    topBar.appendChild(liveBusesBtn);

    const busFilterInput = document.createElement('input');
    busFilterInput.type = 'search';
    busFilterInput.placeholder = 'Route e.g. 21G…';
    busFilterInput.setAttribute('aria-label', 'Filter 3D live buses by route');
    busFilterInput.className = 'aster-3d-select';
    busFilterInput.style.width = '126px';
    busFilterInput.style.padding = '4px 8px';
    busFilterInput.hidden = true;
    busFilterInput.oninput = (e) => setBusRouteFilter(e.target.value);
    topBar.appendChild(busFilterInput);

    const followBusBtn = document.createElement('button');
    followBusBtn.type = 'button';
    followBusBtn.className = 'aster-3d-pill active';
    followBusBtn.hidden = true;
    followBusBtn.textContent = '🎯 Following · Stop';
    followBusBtn.onclick = () => {
      state.followBusId = null;
      state.followBusLabel = '';
      syncHudState();
    };
    topBar.appendChild(followBusBtn);

    const bottomBar = document.createElement('div');
    bottomBar.className = 'aster-3d-footer';

    const flyGroup = document.createElement('div');
    flyGroup.className = 'aster-3d-footer-group';
    const flyLabel = document.createElement('span');
    flyLabel.className = 'aster-3d-hud-label';
    flyLabel.textContent = 'Fly To';
    flyGroup.appendChild(flyLabel);

    const presetButtons = [];
    for (const key of HUD_PRESET_ORDER) {
      const preset = CAMERA_PRESETS[key];
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'aster-3d-chip';
      btn.dataset.preset = key;
      btn.textContent = preset.label;
      btn.onclick = () => flyToPreset(key);
      presetButtons.push(btn);
      flyGroup.appendChild(btn);
    }

    const flyAlertBtn = document.createElement('button');
    flyAlertBtn.type = 'button';
    flyAlertBtn.className = 'aster-3d-chip';
    flyAlertBtn.dataset.flyAlert = '1';
    flyAlertBtn.style.borderColor = '#ef4444';
    flyAlertBtn.style.color = '#fca5a5';
    flyAlertBtn.hidden = true;
    flyAlertBtn.textContent = '🚨 Fly to Alert';
    flyAlertBtn.onclick = () => {
      flyToNextTrafficAlert();
      syncHudState();
    };
    flyGroup.appendChild(flyAlertBtn);
    bottomBar.appendChild(flyGroup);

    const metaGroup = document.createElement('div');
    metaGroup.className = 'aster-3d-footer-group';

    const trafficLegend = document.createElement('div');
    trafficLegend.className = 'aster-3d-legend';
    trafficLegend.hidden = true;
    trafficLegend.innerHTML =
      '<span class="aster-3d-hud-label">Slowdown</span>' +
      '<span><span class="aster-3d-swatch" style="background:#22c55e"></span>&lt;20%</span>' +
      '<span><span class="aster-3d-swatch" style="background:#eab308"></span>20–40%</span>' +
      '<span><span class="aster-3d-swatch" style="background:#f97316"></span>40–60%</span>' +
      '<span><span class="aster-3d-swatch" style="background:#dc2626"></span>≥60%</span>';
    metaGroup.appendChild(trafficLegend);

    const disclosure = document.createElement('div');
    disclosure.className = 'aster-3d-disclosure';
    disclosure.textContent = 'Ward Colors: Scheduled GTFS · Toggle Live Buses / Traffic for Real-Time GPS';
    metaGroup.appendChild(disclosure);

    bottomBar.appendChild(metaGroup);

    state.hudRefs = {
      metricSelect,
      lightingButtons,
      basemapButtons,
      buildingsCheckbox: bldgCheckbox,
      liveTrafficBtn,
      liveBusesBtn,
      busFilterInput,
      followBusBtn,
      flyAlertBtn,
      trafficLegend,
      disclosure,
      presetButtons,
    };
    syncHudState();
    return { topBar, bottomBar };
  }

  function showFallback(title, message) {
    if (state.loadingEl) state.loadingEl.hidden = true;
    const host = state.stageEl || state.shellEl;
    if (!state.fallbackEl && host) {
      const fb = document.createElement('div');
      fb.className = 'aster-3d-fallback';
      host.appendChild(fb);
      state.fallbackEl = fb;
    }
    if (state.fallbackEl) {
      state.fallbackEl.hidden = false;
      state.fallbackEl.innerHTML = `<h4>${escHtml(title)}</h4><p>${escHtml(message)}</p>`;
    }
  }

  function wireMapInteractions(map, maplibregl) {
    const popup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      maxWidth: '280px',
    });
    state.popup = popup;

    map.on('mousemove', 'wards-3d-extrusion', (e) => {
      if (!e.features || !e.features.length) return;
      map.getCanvas().style.cursor = 'pointer';
      const p = e.features[0].properties;
      const popLine =
        state.edition === 'lab' && (p.pop_pct != null || p.pop_modelled != null)
          ? `<br/>${p.pop_pct != null ? `Residents Covered: <strong>${p.pop_pct}%</strong>` : 'Modelled Residents'}${p.pop_modelled != null ? ` (~${Math.round(Number(p.pop_modelled)).toLocaleString()})` : ''}`
          : '';
      const html =
        `<strong>Ward #${escHtml(p.ward_no)}</strong> (${escHtml(p.zone_no)} · ${escHtml(p.zone_name)})` +
        `<br/>Frequent (≥4/hr): <strong>${escHtml(p.freq_pct)}%</strong> · Any: ${escHtml(p.any_pct)}%` +
        `<br/>Frequent Transit Coverage Gap: <strong>${escHtml(p.gap_pct)}%</strong> · Area: ${Number(p.area_km2 || 0).toFixed(2)} km²` +
        popLine;
      popup.setLngLat(e.lngLat).setHTML(html).addTo(map);
    });

    map.on('mouseleave', 'wards-3d-extrusion', () => {
      map.getCanvas().style.cursor = '';
      popup.remove();
    });

    map.on('click', 'wards-3d-extrusion', (e) => {
      if (!e.features || !e.features.length) return;
      const p = e.features[0].properties;
      const wardNo = Number(p.ward_no);
      state.selectedWardNo = wardNo;
      if (map.getLayer('wards-3d-selected')) {
        map.setFilter('wards-3d-selected', ['==', ['get', 'ward_no'], wardNo]);
      }
      if (typeof state.onWardClick === 'function') {
        try {
          state.onWardClick(wardNo);
        } catch (_) {}
      }
    });

    for (const bldgLayerId of ['osm-buildings-3d', 'osm-buildings-3d-roofs']) {
      map.on('mousemove', bldgLayerId, (e) => {
        if (!e.features || !e.features.length) return;
        map.getCanvas().style.cursor = 'pointer';
        const bp = e.features[0].properties || {};
        const hM = Math.max(3, Math.round(Number(bp.render_height || bp.height || 12)));
        const lvls = bp.levels != null ? Number(bp.levels) : Math.max(1, Math.round(hM / 3.2));
        const wardHits = map.queryRenderedFeatures(e.point, { layers: ['wards-3d-extrusion'] });
        const wp = wardHits && wardHits[0] ? wardHits[0].properties : null;
        const wardLine = wp
          ? `<br/>Ward #${escHtml(wp.ward_no)} (${escHtml(wp.zone_name)}) · Frequent: <strong>${escHtml(wp.freq_pct)}%</strong>`
          : '';
        popup
          .setLngLat(e.lngLat)
          .setHTML(`<strong>3D Building</strong> · ~${hM} m (~${lvls} storeys)${wardLine}`)
          .addTo(map);
      });

      map.on('mouseleave', bldgLayerId, () => {
        map.getCanvas().style.cursor = '';
        popup.remove();
      });

      map.on('click', bldgLayerId, (e) => {
        const wardHits = map.queryRenderedFeatures(e.point, { layers: ['wards-3d-extrusion'] });
        if (!wardHits || !wardHits.length) return;
        const wardNo = Number(wardHits[0].properties.ward_no);
        state.selectedWardNo = wardNo;
        if (map.getLayer('wards-3d-selected')) {
          map.setFilter('wards-3d-selected', ['==', ['get', 'ward_no'], wardNo]);
        }
        if (typeof state.onWardClick === 'function') {
          try {
            state.onWardClick(wardNo);
          } catch (_) {}
        }
      });
    }

    function formatBusPopupHtml(p) {
      const delayStr =
        p.delay_min == null
          ? ''
          : p.delay_min > 0
            ? ` · <strong>+${escHtml(p.delay_min)} min late</strong>`
            : p.delay_min < 0
              ? ` · ${escHtml(Math.abs(p.delay_min))} min early`
              : ' · On time';
      const roadLine = p.corridor_label ? `<br/>Road: ${escHtml(p.corridor_label)}` : '';
      const calLine = `<br/><span style="color:#94a3b8;font-size:11px;">Calibrated on road (GPS offset ${escHtml(p.raw_offset_m ?? 0)} m · err &lt; 1e-3)</span>`;
      return (
        `<strong>🚌 MTC Route ${escHtml(p.route_id)}</strong> (Bus ${escHtml(p.vehicle_id)})` +
        `<br/>Heading: ${p.bearing != null ? `${escHtml(p.bearing)}°` : '–'}${delayStr}` +
        `${p.next_eta_ist ? `<br/>Next stop ETA: <strong>${escHtml(p.next_eta_ist)} IST</strong>${p.next_stop_id ? ` (${escHtml(p.next_stop_id)})` : ''}` : ''}` +
        roadLine +
        calLine +
        `<br/><em>Click bus to follow live in 3D</em>`
      );
    }

    const hoverConfigs = [
      [
        'stops-3d-markers',
        (p) =>
          `<strong>${escHtml(p.name)}</strong><br/>${escHtml(p.operator_id)}${p.departures != null ? ` · ${escHtml(p.departures)} scheduled departures` : ''}`,
      ],
      [
        'planned-stations-markers',
        (p) =>
          `<strong>${escHtml(p.name)}</strong>${p.ir_station_code ? ` [${escHtml(p.ir_station_code)}]` : ''}` +
          `<br/>${escHtml(p.corridor_id)}${p.interchanges ? `<br/>Interchanges: ${escHtml(p.interchanges)}` : ''}` +
          `<br/><em>PLANNED / UNDER CONSTRUCTION</em>`,
      ],
      [
        'planned-corridors-line',
        (p) =>
          `<strong>${escHtml(p.name)}</strong>${p.length_km ? ` (${escHtml(p.length_km)} km)` : ''}` +
          `<br/><em>PLANNED / UNDER CONSTRUCTION</em>${p.status_note ? `<br/>${escHtml(p.status_note)}` : ''}`,
      ],
      [
        'feeder-loops-line',
        (p) =>
          `<strong>Proposed Feeder Loop · ${escHtml(p.name)}</strong>` +
          `<br/><em>OR-Tools Scenario (Not Operating)</em>` +
          `${p.demand_served_modelled != null ? `<br/>Modelled demand: ~${Math.round(Number(p.demand_served_modelled)).toLocaleString()}` : ''}`,
      ],
      [
        'corridors-line',
        (p) => `<strong>${escHtml(p.name)}</strong> · ${escHtml(p.operator_id)}`,
      ],
      [
        'live-traffic-speeds-line',
        (p) =>
          `<strong>🚦 ${escHtml(p.from_stop)} → ${escHtml(p.to_stop)}</strong>` +
          `<br/>Bus speed now: <strong>${p.speed_kmph_now != null ? `${escHtml(p.speed_kmph_now)} km/h` : '–'}</strong>` +
          `${p.speed_kmph_typical != null ? ` · Typical: ${escHtml(p.speed_kmph_typical)} km/h` : ''}` +
          `<br/>Slowdown vs free-flow: <strong>${p.congestion_pct != null ? `${escHtml(p.congestion_pct)}%` : '–'}</strong> · ${escHtml(p.buses_last_hour ?? 0)} buses/hr`,
      ],
      [
        'live-traffic-alerts-markers',
        (p) =>
          `<strong>🚨 ${escHtml(p.type)} · ${escHtml(p.place)}</strong>` +
          `<br/>${escHtml(p.agency)}` +
          `${p.text ? `<br/>${escHtml(p.text)}` : ''}`,
      ],
      [
        'live-traffic-alert-pillars',
        (p) =>
          `<strong>🚨 ${escHtml(p.type)} · ${escHtml(p.place)}</strong>` +
          `<br/>${escHtml(p.agency)}` +
          `${p.text ? `<br/>${escHtml(p.text)}` : ''}`,
      ],
      [
        'selected-route-stops',
        (p, e) => {
          const cal = global.AsterBusCalibrator;
          const meta = state.selectedRouteMeta;
          const coords = e && e.lngLat ? e.lngLat : { lat: 13.08, lng: 80.27 };
          const qLower = (state.busRouteFilter || '').trim().toLowerCase();
          const active = activeMatchedBusesFor3D(qLower);
          const arr = cal
            ? cal.estimateStopArrivals(
                { lat: coords.lat, lon: coords.lng },
                meta ? meta.corridor : null,
                Number(p.chainage_m),
                active
              )
            : [];
          const rows = arr.length
            ? arr
                .map((a) => {
                  const distTxt = a.distM >= 1000 ? `${(a.distM / 1000).toFixed(1)} km` : `${a.distM} m`;
                  const etaTxt = a.etaIst ? `${escHtml(a.etaIst)} IST` : `~${a.etaMin} min`;
                  return `<li><strong>${escHtml(a.vehId)}</strong> · ${distTxt} · <strong>${etaTxt}</strong></li>`;
                })
                .join('')
            : '<li>No live buses nearby on this route</li>';
          return `<strong>🚏 ${escHtml(p.stop_name || 'Stop')}</strong> (Route ${escHtml(p.route_short_name || '')})<br/>Approaching live buses:<ul style="margin:4px 0 0 14px;padding:0;font-size:11px;">${rows}</ul>`;
        },
      ],
      [
        'live-mtc-buses-markers',
        (p) => formatBusPopupHtml(p),
      ],
      [
        'live-mtc-buses-arrows',
        (p) => formatBusPopupHtml(p),
      ],
      [
        'live-mtc-buses-labels',
        (p) => formatBusPopupHtml(p),
      ],
    ];

    for (const busLayerId of ['live-mtc-buses-arrows', 'live-mtc-buses-markers', 'live-mtc-buses-labels']) {
      map.on('click', busLayerId, (e) => {
        if (!e.features || !e.features.length) return;
        const p = e.features[0].properties || {};
        if (p.vehicle_id) {
          followLiveBus(String(p.vehicle_id), String(p.route_id || ''));
        }
      });
    }

    for (const [layerId, fmt] of hoverConfigs) {
      map.on('mousemove', layerId, (e) => {
        if (!e.features || !e.features.length) return;
        map.getCanvas().style.cursor = 'pointer';
        popup.setLngLat(e.lngLat).setHTML(fmt(e.features[0].properties, e)).addTo(map);
      });
      map.on('mouseleave', layerId, () => {
        map.getCanvas().style.cursor = '';
        popup.remove();
      });
    }
  }

  async function mount(containerEl, options) {
    const el = typeof containerEl === 'string' ? document.querySelector(containerEl) : containerEl;
    if (!el) return;

    const opts = options || {};
    const nextEdition = opts.edition === 'lab' ? 'lab' : 'public';

    if (state.mounted && state.containerEl === el && !state.destroyed) {
      state.edition = nextEdition;
      state.onWardClick = typeof opts.onWardClick === 'function' ? opts.onWardClick : state.onWardClick;
      if (opts.initialLighting) setLighting(opts.initialLighting);
      if (opts.initialMetric) setHeightMetric(opts.initialMetric);
      resize();
      return;
    }

    if (state.mounted) {
      destroy();
    }

    state.destroyed = false;
    state.mounted = true;
    state.ready = false;
    state.containerEl = el;
    state.edition = nextEdition;
    state.onWardClick = typeof opts.onWardClick === 'function' ? opts.onWardClick : null;
    state.lighting = sanitizeLighting(opts.initialLighting || 'golden');
    state.metric = sanitizeMetric(opts.initialMetric || 'flat');
    state.basemap = 'satellite';
    state.buildingsEnabled = true;
    state.liveTrafficEnabled = false;
    state.liveTrafficStatus = '';
    state.liveTrafficAlertsList = [];
    state.liveTrafficAlertIdx = 0;
    if (state.liveTrafficTimer) {
      clearInterval(state.liveTrafficTimer);
      state.liveTrafficTimer = null;
    }
    state.liveBusesEnabled = false;
    state.liveBusesStatus = '';
    state.busRouteFilter = '';
    state.liveBusMatchedCount = 0;
    state.liveBusMovingCount = 0;
    state.liveBusFilteredCount = 0;
    state.liveBusUpdatedTime = '';
    if (state.liveBusesTimer) {
      clearInterval(state.liveBusesTimer);
      state.liveBusesTimer = null;
    }
    stopBus3dAnim();
    state.activePreset = 'central';
    state.selectedWardNo = null;
    state.pendingData = null;
    state.pendingPreset = null;

    el.innerHTML = '';
    const shell = document.createElement('div');
    shell.className = 'aster-3d-shell aster-3d-docked';

    const docked = buildDockedControls();

    const stageEl = document.createElement('div');
    stageEl.className = 'aster-3d-stage';

    const mapEl = document.createElement('div');
    mapEl.className = 'aster-3d-map';
    stageEl.appendChild(mapEl);

    const loadingEl = document.createElement('div');
    loadingEl.className = 'aster-3d-loading';
    loadingEl.innerHTML = '<h4>Loading 3D City &amp; Transit Twin…</h4><p>Initializing WebGL terrain, satellite imagery, and 200-ward extrusions.</p>';
    stageEl.appendChild(loadingEl);

    shell.appendChild(docked.topBar);
    shell.appendChild(stageEl);
    shell.appendChild(docked.bottomBar);
    el.appendChild(shell);

    state.shellEl = shell;
    state.stageEl = stageEl;
    state.mapEl = mapEl;
    state.loadingEl = loadingEl;
    state.fallbackEl = null;

    if (!hasWebGL()) {
      showFallback(
        '3D City View Requires WebGL',
        'WebGL hardware acceleration is unavailable in this browser context. Switch back to 2D Map to continue exploring wards and timetables.'
      );
      return;
    }

    let maplibregl;
    try {
      maplibregl = await ensureMapLibreLoaded();
    } catch (_) {
      if (!state.destroyed) {
        showFallback(
          '3D Map Engine Offline',
          'Could not reach the MapLibre GL v4.7.1 CDN to load the 3D city renderer. Switch back to 2D Map or reconnect to the internet.'
        );
      }
      return;
    }

    if (state.destroyed || state.containerEl !== el) return;

    let map;
    try {
      map = new maplibregl.Map({
        container: mapEl,
        style: buildInitialStyle(),
        center: DEFAULT_CAMERA.center,
        zoom: DEFAULT_CAMERA.zoom,
        pitch: DEFAULT_CAMERA.pitch,
        bearing: DEFAULT_CAMERA.bearing,
        maxPitch: 75,
        antialias: true,
        preserveDrawingBuffer: true,
        attributionControl: false,
      });
    } catch (_) {
      showFallback(
        '3D WebGL Context Unavailable',
        'Unable to initialize a WebGL context for the 3D city twin. Switch back to 2D Map to inspect ward coverage.'
      );
      return;
    }

    state.map = map;

    map.on('error', () => {
      // Handle vector/raster tile timeouts gracefully without breaking the 3D scene.
    });

    try {
      map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right');
      map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');
    } catch (_) {}

    map.on('load', () => {
      if (state.destroyed || state.map !== map) return;
      state.ready = true;
      if (state.loadingEl) state.loadingEl.hidden = true;
      try {
        const attrCtrl = mapEl.querySelector('.maplibregl-ctrl-attrib');
        if (attrCtrl) attrCtrl.classList.remove('maplibregl-compact-show');
      } catch (_) {}
      addOpenFreeMapBuildings(map);
      ensureBusArrowLayer(map);
      wireMapInteractions(map, maplibregl);
      applyLightingToMap();
      applyBasemapToMap();
      applyBuildingsToMap();
      applyLiveTrafficVisibility();
      applyLiveBusesVisibility();
      applyMetricToMap();
      applyDataToMap();
      if (state.liveTrafficEnabled) {
        refreshLiveTraffic();
      }
      if (state.liveBusesEnabled) {
        refreshLiveBuses();
      }
      if (state.pendingPreset) {
        const target = state.pendingPreset;
        state.pendingPreset = null;
        flyToPreset(target);
      }
      map.resize();
    });
  }

  function updateData(payload) {
    state.pendingData = payload || {};
    applyDataToMap();
  }

  function setHeightMetric(metric) {
    state.metric = sanitizeMetric(metric);
    syncHudState();
    applyMetricToMap();
  }

  function setLighting(preset) {
    state.lighting = sanitizeLighting(preset);
    syncHudState();
    applyLightingToMap();
  }

  function flyToPreset(presetId) {
    const key = presetId == null ? 'chennai' : String(presetId);
    const resolved = PRESET_ALIASES[key] !== undefined ? PRESET_ALIASES[key] : key;
    const target = typeof resolved === 'string' ? CAMERA_PRESETS[resolved] : resolved;
    if (!target) return;

    if (typeof resolved === 'string' && CAMERA_PRESETS[resolved]) {
      state.activePreset = resolved;
    }
    syncHudState();

    if (!state.map || !state.ready) {
      state.pendingPreset = key;
      return;
    }

    try {
      state.map.flyTo({
        center: target.center,
        zoom: target.zoom,
        pitch: target.pitch,
        bearing: target.bearing,
        duration: 1400,
        essential: true,
      });
    } catch (_) {}
  }

  function flyToLocation(lon, lat, zoom) {
    if (!state.map || !state.ready) return;
    const x = Number(lon);
    const y = Number(lat);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    try {
      state.map.flyTo({
        center: [x, y],
        zoom: Number.isFinite(Number(zoom)) ? Number(zoom) : 15.6,
        pitch: 65,
        bearing: state.map.getBearing(),
        duration: 1200,
        essential: true,
      });
    } catch (_) {}
  }

  function getCameraCenter() {
    if (!state.map) return null;
    try {
      const c = state.map.getCenter();
      return { lat: c.lat, lon: c.lng, zoom: state.map.getZoom() };
    } catch (_) {
      return null;
    }
  }

  function resize() {
    if (state.map) {
      try {
        state.map.resize();
      } catch (_) {}
    }
  }

  function destroy() {
    state.destroyed = true;
    state.mounted = false;
    state.ready = false;
    state.liveTrafficEnabled = false;
    state.liveTrafficStatus = '';
    state.liveTrafficAlertsList = [];
    state.liveTrafficAlertIdx = 0;
    if (state.liveTrafficTimer) {
      clearInterval(state.liveTrafficTimer);
      state.liveTrafficTimer = null;
    }
    state.liveBusesEnabled = false;
    state.liveBusesStatus = '';
    state.busRouteFilter = '';
    state.liveBusMatchedCount = 0;
    state.liveBusMovingCount = 0;
    state.liveBusUpdatedTime = '';
    if (state.liveBusesTimer) {
      clearInterval(state.liveBusesTimer);
      state.liveBusesTimer = null;
    }
    stopBus3dAnim();
    if (state.popup) {
      try {
        state.popup.remove();
      } catch (_) {}
      state.popup = null;
    }
    if (state.map) {
      try {
        state.map.remove();
      } catch (_) {}
      state.map = null;
    }
    if (state.containerEl) {
      state.containerEl.innerHTML = '';
    }
    state.containerEl = null;
    state.shellEl = null;
    state.stageEl = null;
    state.mapEl = null;
    state.fallbackEl = null;
    state.loadingEl = null;
    state.selectedWardNo = null;
    state.pendingData = null;
    state.pendingPreset = null;
    state.hudRefs = {};
  }

  global.AsterMap3D = {
    mount,
    updateData,
    setHeightMetric,
    setLighting,
    setLiveTraffic,
    setLiveBuses,
    setBusRouteFilter,
    flyToPreset,
    flyToLocation,
    getCameraCenter,
    resize,
    destroy,
  };
})(window);
