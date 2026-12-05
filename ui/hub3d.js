/**
 * ASTER Chennai — Photorealistic PBR 3D Multimodal Hub Diorama Studio
 * Exposes window.AsterHub3D with lazy-loaded Three.js r160 ES modules.
 */
(function (global) {
  'use strict';

  const THREE_URL = 'https://esm.sh/three@0.160.0';
  const ORBIT_URL = 'https://esm.sh/three@0.160.0/examples/jsm/controls/OrbitControls.js';
  const ROOM_ENV_URL = 'https://esm.sh/three@0.160.0/examples/jsm/environments/RoomEnvironment.js';
  const LIVE_MTC_VP_URL = 'https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json';
  const HUB_MODE_LABELS = { CMRL_P1: 'Metro', SRR: 'Suburban', MRTS: 'MRTS', MTC: 'MTC' };
  const HUB_MODE_ORDER = ['Metro', 'Suburban', 'MRTS', 'MTC'];

  function haversineMeters(lat1, lon1, lat2, lon2) {
    const R = 6371000;
    const toRad = (deg) => (deg * Math.PI) / 180;
    const dLat = toRad(lat2 - lat1);
    const dLon = toRad(lon2 - lon1);
    const a =
      Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
    return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  const HUB_METADATA = {
    st_thomas_mount: {
      id: 'st_thomas_mount',
      label: 'St. Thomas Mount 3-Tier',
      shortTitle: 'St. Thomas Mount Multimodal Stack (STM)',
      lat: 12.9951,
      lon: 80.1994,
      transferNotes:
        'Glazed skywalk & escalator core links CMRL Green Line (L3), MRTS Phase II (L2), Southern Railway Suburban (L1), and GST/Butt Rd MTC feeder bays (G).',
      caption:
        'Four-tier vertical interchange: Ground GST/Butt Rd & MTC Feeder Terminal → Level 1 (+0.6m) 4-track Southern Railway South Line → Level 2 (+9.5m) Elevated MRTS Phase II Viaduct → Level 3 (+17.0m) CMRL Green Line Arched Metro Deck, linked by a glazed skywalk & escalator core.',
      tiers: [
        { tag: 'L3 · +17m', text: 'CMRL Green Line Metro', color: '#10b981' },
        { tag: 'L2 · +9.5m', text: 'MRTS Phase II Viaduct', color: '#38bdf8' },
        { tag: 'L1 · +0.6m', text: 'Southern Railway 4-Track', color: '#f59e0b' },
        { tag: 'G · 0m', text: 'GST Rd & MTC Bus Bay', color: '#ef4444' },
      ],
      cameras: {
        hero: { pos: [52, 34, 54], target: [0, 8, 2] },
        platform: { pos: [17, 20.8, 22], target: [0, 17.2, -2] },
        top: { pos: [2, 88, 18], target: [0, 4, 0] },
        street: { pos: [-28, 4.4, -33], target: [0, 11, 0] },
      },
    },
    guindy: {
      id: 'guindy',
      label: 'Guindy–Alandur',
      shortTitle: 'Guindy–Alandur Multimodal Interchange (GDY)',
      lat: 13.0067,
      lon: 80.2128,
      transferNotes:
        'Elevated glazed skybridge across GST Rd connects CMRL Blue Line Metro to Guindy Suburban Station & Guindy Industrial Estate MTC Bus Terminus.',
      caption:
        'High-capacity arterial interchange: GST Road & +6.2m concrete flyover flanked by the MTC Guindy Industrial Estate Bus Terminus, at-grade Southern Railway Suburban Station, and +12.5m CMRL Blue Line Metro Station connected by an elevated glazed skybridge.',
      tiers: [
        { tag: 'L2 · +12.5m', text: 'CMRL Blue Line Metro', color: '#0284c7' },
        { tag: 'L1 · +7.5m', text: 'Glazed Skybridge & Flyover', color: '#94a3b8' },
        { tag: 'G · +0.5m', text: 'Guindy Suburban 4-Track', color: '#f59e0b' },
        { tag: 'G · 0m', text: 'GST Rd & MTC Terminus', color: '#ef4444' },
      ],
      cameras: {
        hero: { pos: [50, 32, 50], target: [-2, 6, 0] },
        platform: { pos: [-3, 15.8, 22], target: [-12, 12.2, -2] },
        top: { pos: [0, 86, 16], target: [0, 4, 0] },
        street: { pos: [-25, 4.2, -35], target: [-2, 8.5, 0] },
      },
    },
    chennai_central: {
      id: 'chennai_central',
      label: 'Chennai Central',
      shortTitle: 'Chennai Central / Park Complex (MAS)',
      lat: 13.0827,
      lon: 80.2755,
      transferNotes:
        'Subway & concourse escalators link underground CMRL Metro (B1) with Chennai Central / Moore Market Suburban (G), MRTS Park Town (L1), and PH Rd MTC Bus Plaza.',
      caption:
        'Historic heart of Chennai transit: Red-brick Indo-Saracenic Central Terminus & Clock Tower fronting a 6-track Suburban train shed, elevated +9.5m MRTS Park Town Viaduct, Poonamallee High Rd MTC Bus Plaza, and sunlit cutaway (-7.5m) CMRL Metro Underground Concourse.',
      tiers: [
        { tag: 'L1 · +9.5m', text: 'MRTS Park Town Viaduct', color: '#38bdf8' },
        { tag: 'G · 0m', text: 'Central Heritage & Suburban', color: '#e11d48' },
        { tag: 'G · 0m', text: 'PH Road & MTC Bus Plaza', color: '#f59e0b' },
        { tag: 'B1 · -7.5m', text: 'CMRL Metro Cutaway', color: '#0284c7' },
      ],
      cameras: {
        hero: { pos: [54, 34, -52], target: [2, 6, -4] },
        platform: { pos: [20, 14.5, -36], target: [-4, -2.5, -24] },
        top: { pos: [4, 88, -12], target: [2, 2, 0] },
        street: { pos: [-26, 4.5, -49], target: [0, 10, -10] },
      },
    },
    koyambedu_cmbt: {
      id: 'koyambedu_cmbt',
      label: 'Koyambedu CMBT',
      shortTitle: 'Koyambedu CMBT–Metro Interchange (CMBT)',
      lat: 13.0694,
      lon: 80.2054,
      transferNotes:
        '100-Ft Rd glazed skywalk & footbridge connect elevated CMRL Green Line Metro (L2) directly to CMBT 3-finger sawtooth MTC & SETC bus bays (G).',
      caption:
        'High-volume intercity & city bus hub linked to CMRL Green Line: Ground 100-Ft Jawaharlal Nehru Inner Ring Road & 3-finger CMBT sawtooth bus concourse (MTC & SETC bays) → Level 1 (+6.8m) 100-Ft Road Flyover & Glazed Skywalk → Level 2 (+14.5m) Elevated CMRL Green Line Metro Station.',
      tiers: [
        { tag: 'L2 · +14.5m', text: 'CMRL Green Line Metro', color: '#10b981' },
        { tag: 'L1 · +6.8m', text: '100-Ft Flyover & Skywalk', color: '#94a3b8' },
        { tag: 'G · 0m', text: 'CMBT 3-Finger Bus Bays', color: '#ef4444' },
        { tag: 'G · 0m', text: '100-Ft Inner Ring Rd', color: '#f59e0b' },
      ],
      cameras: {
        hero: { pos: [54, 34, 52], target: [-2, 7, 0] },
        platform: { pos: [34, 18.2, 20], target: [20, 14.8, -2] },
        top: { pos: [0, 88, 16], target: [-2, 4, 0] },
        street: { pos: [-30, 4.4, -36], target: [4, 10, 0] },
      },
    },
  };

  const LIGHTING_PRESETS = {
    golden: {
      id: 'golden',
      label: '🌅 Golden Hour',
      topColor: 0x1f3356,
      horizonColor: 0xf49758,
      bottomColor: 0x472b28,
      sunColor: 0xffcf87,
      sunDir: [-0.72, 0.25, 0.64],
      sunPos: [-65, 23, 58],
      sunLightColor: 0xffb469,
      sunIntensity: 3.1,
      hemiSky: 0xffd6a8,
      hemiGround: 0x3b3342,
      hemiIntensity: 0.85,
      fogColor: 0xd88c5c,
      fogDensity: 0.0028,
      exposure: 1.15,
      starIntensity: 0.1,
      nightFactor: 0.32,
    },
    day: {
      id: 'day',
      label: '☀ Daylight',
      topColor: 0x1d6ce0,
      horizonColor: 0xdbeafe,
      bottomColor: 0x94a3b8,
      sunColor: 0xffffff,
      sunDir: [0.45, 0.82, 0.35],
      sunPos: [38, 72, 32],
      sunLightColor: 0xfffaf0,
      sunIntensity: 2.8,
      hemiSky: 0xbae6fd,
      hemiGround: 0x475569,
      hemiIntensity: 1.05,
      fogColor: 0xc7dff2,
      fogDensity: 0.0021,
      exposure: 1.12,
      starIntensity: 0.0,
      nightFactor: 0.0,
    },
    night: {
      id: 'night',
      label: '🌙 Night',
      topColor: 0x030712,
      horizonColor: 0x091124,
      bottomColor: 0x050914,
      sunColor: 0x6b8fd4,
      sunDir: [-0.5, 0.55, -0.65],
      sunPos: [-45, 50, -55],
      sunLightColor: 0x6b8fd4,
      sunIntensity: 0.55,
      hemiSky: 0x1e3a6e,
      hemiGround: 0x0f172a,
      hemiIntensity: 0.42,
      fogColor: 0x091124,
      fogDensity: 0.0036,
      exposure: 1.25,
      starIntensity: 0.95,
      nightFactor: 1.0,
    },
  };

  let threePromise = null;

  async function loadThreeModules() {
    if (!threePromise) {
      threePromise = Promise.all([
        import(THREE_URL),
        import(ORBIT_URL),
        import(ROOM_ENV_URL),
      ]).then(([THREE, orbitMod, envMod]) => ({
        THREE,
        OrbitControls: orbitMod.OrbitControls,
        RoomEnvironment: envMod.RoomEnvironment,
      })).catch((err) => {
        threePromise = null;
        throw err;
      });
    }
    return threePromise;
  }

  function injectScopedStyles() {
    if (typeof document === 'undefined' || document.getElementById('aster-hub3d-styles')) {
      return;
    }
    const style = document.createElement('style');
    style.id = 'aster-hub3d-styles';
    style.textContent = `
      .aster-hub3d-root {
        position: relative;
        width: 100%;
        height: 100%;
        min-height: 280px;
        overflow: hidden;
        background: radial-gradient(circle at 50% 35%, #162238 0%, #091124 100%);
        color: #f1f5f9;
        font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        user-select: none;
      }
      .aster-hub3d-canvas-wrap {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
      }
      .aster-hub3d-canvas-wrap canvas {
        display: block;
        width: 100% !important;
        height: 100% !important;
        outline: none;
      }
      .aster-hub3d-hud-tl {
        position: absolute;
        top: 12px;
        left: 12px;
        right: 12px;
        z-index: 25;
        display: flex;
        flex-direction: column;
        gap: 6px;
        max-width: calc(100% - 24px);
        pointer-events: none;
      }
      .aster-hub3d-row {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 5px;
        pointer-events: none;
      }
      .aster-hub3d-group {
        display: inline-flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 3px;
        padding: 3px;
        border-radius: 10px;
        background: rgba(10, 17, 34, 0.76);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.25);
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
        pointer-events: auto;
      }
      .aster-hub3d-btn {
        appearance: none;
        border: 0;
        border-radius: 7px;
        padding: 5px 9px;
        font-size: 11px;
        font-weight: 600;
        line-height: 1.2;
        color: #cbd5e1;
        background: transparent;
        cursor: pointer;
        white-space: nowrap;
        transition: background 0.15s ease, color 0.15s ease;
      }
      .aster-hub3d-btn:hover {
        color: #ffffff;
        background: rgba(255, 255, 255, 0.1);
      }
      .aster-hub3d-btn[aria-pressed="true"],
      .aster-hub3d-btn.is-active {
        background: #0284c7;
        color: #ffffff;
        box-shadow: 0 2px 8px rgba(2, 132, 199, 0.45);
      }
      .aster-hub3d-hud-bottom {
        position: absolute;
        left: 12px;
        right: 12px;
        bottom: 12px;
        z-index: 25;
        display: flex;
        flex-wrap: wrap;
        align-items: flex-end;
        justify-content: space-between;
        gap: 8px;
        pointer-events: none;
      }
      .aster-hub3d-hud-bl {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 6px;
        max-width: min(340px, 100%);
        flex: 1 1 220px;
        pointer-events: none;
      }
      .aster-hub3d-caption {
        pointer-events: auto;
        padding: 8px 11px;
        border-radius: 11px;
        background: rgba(10, 17, 34, 0.8);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.26);
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.4);
        font-size: 11px;
        line-height: 1.45;
        color: #e2e8f0;
      }
      .aster-hub3d-caption-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 0;
      }
      .aster-hub3d-caption.is-expanded .aster-hub3d-caption-head {
        margin-bottom: 5px;
      }
      .aster-hub3d-caption-body {
        display: none;
      }
      .aster-hub3d-caption.is-expanded .aster-hub3d-caption-body {
        display: block;
      }
      .aster-hub3d-caption-title {
        font-size: 12px;
        font-weight: 700;
        color: #ffffff;
      }
      .aster-hub3d-collapse {
        border: 1px solid rgba(148, 163, 184, 0.3);
        background: rgba(255, 255, 255, 0.08);
        color: #cbd5e1;
        border-radius: 6px;
        padding: 1px 6px;
        font-size: 10px;
        cursor: pointer;
      }
      .aster-hub3d-tiers {
        display: flex;
        flex-wrap: wrap;
        gap: 4px;
        margin-top: 6px;
      }
      .aster-hub3d-tier-chip {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        padding: 2px 6px;
        border-radius: 999px;
        background: rgba(15, 23, 42, 0.85);
        border: 1px solid rgba(148, 163, 184, 0.22);
        font-size: 10px;
        color: #e2e8f0;
      }
      .aster-hub3d-tier-dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        flex-shrink: 0;
      }
      .aster-hub3d-realdata {
        pointer-events: auto;
        width: 100%;
        box-sizing: border-box;
        padding: 7px 10px;
        border-radius: 11px;
        background: rgba(10, 17, 34, 0.82);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.26);
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.4);
        font-size: 10.5px;
        line-height: 1.4;
        color: #e2e8f0;
        display: flex;
        flex-direction: column;
        gap: 4px;
      }
      .aster-hub3d-realdata-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 6px;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 0.03em;
        text-transform: uppercase;
        color: #93c5fd;
      }
      .aster-hub3d-realdata-modes {
        display: flex;
        flex-wrap: wrap;
        gap: 4px;
      }
      .aster-hub3d-mode-pill {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        padding: 1px 6px;
        border-radius: 999px;
        background: rgba(15, 23, 42, 0.85);
        border: 1px solid rgba(148, 163, 184, 0.22);
        font-size: 10px;
        color: #f1f5f9;
      }
      .aster-hub3d-realdata-live {
        color: #cbd5e1;
      }
      .aster-hub3d-realdata-transfer {
        color: #94a3b8;
        font-size: 10px;
        border-top: 1px solid rgba(148, 163, 184, 0.16);
        padding-top: 4px;
      }
      .aster-hub3d-disclosure {
        pointer-events: auto;
        align-self: flex-start;
        padding: 4px 10px;
        border-radius: 999px;
        background: rgba(10, 17, 34, 0.78);
        border: 1px solid rgba(148, 163, 184, 0.25);
        font-size: 10px;
        font-weight: 600;
        color: #cbd5e1;
        letter-spacing: 0.01em;
        white-space: normal;
        line-height: 1.3;
        max-width: 100%;
      }
      .aster-hub3d-hud-br {
        display: flex;
        flex-direction: column;
        align-items: flex-end;
        gap: 6px;
        max-width: 100%;
        flex: 0 1 auto;
        margin-left: auto;
        pointer-events: none;
      }
      .aster-hub3d-layers {
        pointer-events: auto;
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        padding: 6px 10px;
        border-radius: 10px;
        background: rgba(10, 17, 34, 0.78);
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid rgba(148, 163, 184, 0.25);
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
      }
      .aster-hub3d-layer-label {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        font-size: 11px;
        font-weight: 600;
        color: #e2e8f0;
        cursor: pointer;
        white-space: nowrap;
      }
      .aster-hub3d-layer-label input {
        margin: 0;
        accent-color: #38bdf8;
        cursor: pointer;
      }
      .aster-hub3d-fallback {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        text-align: center;
        padding: 24px;
        gap: 10px;
        background: linear-gradient(160deg, #0f172a 0%, #1e293b 100%);
        color: #e2e8f0;
      }
      .aster-hub3d-fallback h4 {
        margin: 0;
        font-size: 15px;
        color: #ffffff;
      }
      .aster-hub3d-fallback p {
        margin: 0;
        max-width: 420px;
        font-size: 12px;
        line-height: 1.5;
        color: #94a3b8;
      }
      .aster-hub3d-loading {
        position: absolute;
        inset: 0;
        z-index: 30;
        display: flex;
        align-items: center;
        justify-content: center;
        background: rgba(9, 17, 36, 0.72);
        backdrop-filter: blur(4px);
        font-size: 12px;
        font-weight: 600;
        color: #e2e8f0;
        letter-spacing: 0.02em;
      }
      @media (max-width: 780px) {
        .aster-hub3d-hud-tl {
          top: 10px;
          max-width: calc(100% - 20px);
        }
        .aster-hub3d-hud-bottom {
          left: 10px;
          right: 10px;
          bottom: 10px;
        }
        .aster-hub3d-hud-bl {
          max-width: 100%;
        }
      }
    `;
    document.head.appendChild(style);
  }

  function makeCanvas(w, h) {
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    return c;
  }

  function seededRandom(seed) {
    let s = seed % 2147483647;
    if (s <= 0) s += 2147483646;
    return () => {
      s = (s * 16807) % 2147483647;
      return (s - 1) / 2147483646;
    };
  }

  function createTextures(THREE, maxAniso) {
    const aniso = Math.min(8, maxAniso || 4);
    const created = [];

    function wrapTex(canvas, repeatX, repeatY, isColor) {
      const tex = new THREE.CanvasTexture(canvas);
      tex.wrapS = THREE.RepeatWrapping;
      tex.wrapT = THREE.RepeatWrapping;
      tex.repeat.set(repeatX, repeatY);
      tex.anisotropy = aniso;
      if (isColor) {
        tex.colorSpace = THREE.SRGBColorSpace;
      }
      created.push(tex);
      return tex;
    }

    // 1. Precast weathered concrete + bump
    const concCanvas = makeCanvas(512, 512);
    const concCtx = concCanvas.getContext('2d');
    const concBumpCanvas = makeCanvas(512, 512);
    const concBumpCtx = concBumpCanvas.getContext('2d');
    concCtx.fillStyle = '#9aa1a8';
    concCtx.fillRect(0, 0, 512, 512);
    concBumpCtx.fillStyle = '#808080';
    concBumpCtx.fillRect(0, 0, 512, 512);
    const rng1 = seededRandom(101);
    for (let i = 0; i < 4500; i++) {
      const x = rng1() * 512;
      const y = rng1() * 512;
      const r = 1 + rng1() * 3.5;
      const shade = Math.floor(132 + rng1() * 42);
      concCtx.fillStyle = `rgba(${shade}, ${shade + 2}, ${shade + 5}, 0.22)`;
      concCtx.fillRect(x, y, r, r);
      const b = Math.floor(110 + rng1() * 45);
      concBumpCtx.fillStyle = `rgba(${b},${b},${b},0.35)`;
      concBumpCtx.fillRect(x, y, r, r);
    }
    // Formwork panel joints & monsoon weathering streaks
    concCtx.strokeStyle = 'rgba(62, 68, 76, 0.38)';
    concCtx.lineWidth = 2;
    concBumpCtx.strokeStyle = 'rgba(30, 30, 30, 0.6)';
    concBumpCtx.lineWidth = 2;
    for (let p = 0; p < 512; p += 128) {
      concCtx.beginPath();
      concCtx.moveTo(p, 0);
      concCtx.lineTo(p, 512);
      concCtx.moveTo(0, p);
      concCtx.lineTo(512, p);
      concCtx.stroke();
      concBumpCtx.beginPath();
      concBumpCtx.moveTo(p, 0);
      concBumpCtx.lineTo(p, 512);
      concBumpCtx.moveTo(0, p);
      concBumpCtx.lineTo(512, p);
      concBumpCtx.stroke();
    }
    for (let s = 0; s < 26; s++) {
      const sx = rng1() * 512;
      const grd = concCtx.createLinearGradient(sx, 0, sx, 90 + rng1() * 140);
      grd.addColorStop(0, 'rgba(65, 68, 62, 0.22)');
      grd.addColorStop(1, 'rgba(65, 68, 62, 0)');
      concCtx.fillStyle = grd;
      concCtx.fillRect(sx - 3, 0, 6, 230);
    }
    const concrete = wrapTex(concCanvas, 2, 2, true);
    const concreteBump = wrapTex(concBumpCanvas, 2, 2, false);

    // 2. Arterial asphalt road (lanes + yellow divider)
    const roadCanvas = makeCanvas(512, 512);
    const roadCtx = roadCanvas.getContext('2d');
    roadCtx.fillStyle = '#252930';
    roadCtx.fillRect(0, 0, 512, 512);
    const rng2 = seededRandom(202);
    for (let i = 0; i < 6000; i++) {
      const x = rng2() * 512;
      const y = rng2() * 512;
      const v = Math.floor(28 + rng2() * 34);
      roadCtx.fillStyle = `rgba(${v},${v + 2},${v + 5},0.35)`;
      roadCtx.fillRect(x, y, 2, 2);
    }
    // Subtle wheel track polish
    roadCtx.fillStyle = 'rgba(18, 20, 25, 0.28)';
    roadCtx.fillRect(72, 0, 44, 512);
    roadCtx.fillRect(148, 0, 44, 512);
    roadCtx.fillRect(320, 0, 44, 512);
    roadCtx.fillRect(396, 0, 44, 512);
    // Double yellow divider center
    roadCtx.fillStyle = '#eab308';
    roadCtx.fillRect(248, 0, 6, 512);
    roadCtx.fillRect(258, 0, 6, 512);
    // White dashed lane dividers
    roadCtx.fillStyle = '#e2e8f0';
    for (let y = 16; y < 512; y += 64) {
      roadCtx.fillRect(126, y, 5, 34);
      roadCtx.fillRect(382, y, 5, 34);
    }
    // Road edge solid lines
    roadCtx.fillStyle = 'rgba(241, 245, 249, 0.72)';
    roadCtx.fillRect(14, 0, 5, 512);
    roadCtx.fillRect(493, 0, 5, 512);
    const roadAsphalt = wrapTex(roadCanvas, 1, 6, true);

    // 3. Plain asphalt + MTC bus bay hatch
    const busCanvas = makeCanvas(512, 256);
    const busCtx = busCanvas.getContext('2d');
    busCtx.fillStyle = '#262a32';
    busCtx.fillRect(0, 0, 512, 256);
    for (let i = 0; i < 2400; i++) {
      const v = Math.floor(28 + rng2() * 32);
      busCtx.fillStyle = `rgba(${v},${v},${v + 4},0.35)`;
      busCtx.fillRect(rng2() * 512, rng2() * 256, 2, 2);
    }
    busCtx.strokeStyle = '#f59e0b';
    busCtx.lineWidth = 6;
    busCtx.strokeRect(14, 14, 484, 228);
    busCtx.fillStyle = 'rgba(245, 158, 11, 0.16)';
    for (let x = 20; x < 492; x += 36) {
      busCtx.beginPath();
      busCtx.moveTo(x, 18);
      busCtx.lineTo(x + 18, 18);
      busCtx.lineTo(x - 16, 238);
      busCtx.lineTo(x - 34, 238);
      busCtx.closePath();
      busCtx.fill();
    }
    busCtx.fillStyle = 'rgba(255, 247, 214, 0.86)';
    busCtx.font = 'bold 42px sans-serif';
    busCtx.textAlign = 'center';
    busCtx.fillText('MTC BUS BAY', 256, 144);
    const busBay = wrapTex(busCanvas, 1, 1, true);

    // 4. Zebra crosswalk
    const zebraCanvas = makeCanvas(256, 256);
    const zebraCtx = zebraCanvas.getContext('2d');
    zebraCtx.fillStyle = '#252930';
    zebraCtx.fillRect(0, 0, 256, 256);
    zebraCtx.fillStyle = '#f1f5f9';
    for (let x = 14; x < 244; x += 38) {
      zebraCtx.fillRect(x, 20, 22, 216);
    }
    const crosswalk = wrapTex(zebraCanvas, 2, 1, true);

    // 5. Crushed granite railway ballast + bump
    const balCanvas = makeCanvas(512, 512);
    const balCtx = balCanvas.getContext('2d');
    const balBumpCanvas = makeCanvas(512, 512);
    const balBumpCtx = balBumpCanvas.getContext('2d');
    balCtx.fillStyle = '#57534e';
    balCtx.fillRect(0, 0, 512, 512);
    balBumpCtx.fillStyle = '#606060';
    balBumpCtx.fillRect(0, 0, 512, 512);
    const rng3 = seededRandom(303);
    const stonePalette = ['#6b6761', '#78716c', '#44403c', '#8a8178', '#5c544e', '#9ca3af'];
    for (let i = 0; i < 9000; i++) {
      const x = rng3() * 512;
      const y = rng3() * 512;
      const w = 2 + rng3() * 4.5;
      const h = 2 + rng3() * 4.5;
      balCtx.fillStyle = stonePalette[Math.floor(rng3() * stonePalette.length)];
      balCtx.fillRect(x, y, w, h);
      const bv = Math.floor(80 + rng3() * 165);
      balBumpCtx.fillStyle = `rgb(${bv},${bv},${bv})`;
      balBumpCtx.fillRect(x, y, w, h);
    }
    const ballast = wrapTex(balCanvas, 2, 10, true);
    const ballastBump = wrapTex(balBumpCanvas, 2, 10, false);

    // 6. Standing-seam steel canopy ribs
    const ribCanvas = makeCanvas(512, 512);
    const ribCtx = ribCanvas.getContext('2d');
    ribCtx.fillStyle = '#cbd5e1';
    ribCtx.fillRect(0, 0, 512, 512);
    for (let x = 0; x < 512; x += 24) {
      const g = ribCtx.createLinearGradient(x, 0, x + 24, 0);
      g.addColorStop(0, '#64748b');
      g.addColorStop(0.18, '#e2e8f0');
      g.addColorStop(0.65, '#cbd5e1');
      g.addColorStop(1, '#475569');
      ribCtx.fillStyle = g;
      ribCtx.fillRect(x, 0, 24, 512);
    }
    ribCtx.strokeStyle = 'rgba(51, 65, 85, 0.32)';
    ribCtx.lineWidth = 2;
    for (let y = 0; y < 512; y += 128) {
      ribCtx.beginPath();
      ribCtx.moveTo(0, y);
      ribCtx.lineTo(512, y);
      ribCtx.stroke();
    }
    const canopyRib = wrapTex(ribCanvas, 3, 2, true);

    // 7. Glazed curtain-wall mullion grid
    const glassCanvas = makeCanvas(512, 512);
    const glassCtx = glassCanvas.getContext('2d');
    const glassGrad = glassCtx.createLinearGradient(0, 0, 512, 512);
    glassGrad.addColorStop(0, 'rgba(125, 211, 252, 0.48)');
    glassGrad.addColorStop(0.5, 'rgba(56, 189, 248, 0.34)');
    glassGrad.addColorStop(1, 'rgba(14, 116, 144, 0.45)');
    glassCtx.fillStyle = glassGrad;
    glassCtx.fillRect(0, 0, 512, 512);
    glassCtx.strokeStyle = 'rgba(226, 232, 240, 0.85)';
    glassCtx.lineWidth = 6;
    for (let i = 0; i <= 512; i += 64) {
      glassCtx.beginPath();
      glassCtx.moveTo(i, 0);
      glassCtx.lineTo(i, 512);
      glassCtx.moveTo(0, i);
      glassCtx.lineTo(512, i);
      glassCtx.stroke();
    }
    const glassMullion = wrapTex(glassCanvas, 2, 1, true);

    // 8. Platform deck tiles with yellow tactile edge
    const platCanvas = makeCanvas(512, 512);
    const platCtx = platCanvas.getContext('2d');
    platCtx.fillStyle = '#9ca3af';
    platCtx.fillRect(0, 0, 512, 512);
    const rng4 = seededRandom(404);
    for (let y = 0; y < 512; y += 32) {
      for (let x = 0; x < 512; x += 32) {
        const tone = Math.floor(146 + rng4() * 18);
        platCtx.fillStyle = `rgb(${tone}, ${tone + 3}, ${tone + 6})`;
        platCtx.fillRect(x + 1, y + 1, 30, 30);
      }
    }
    // Yellow tactile edge strips on left and right edges
    platCtx.fillStyle = '#facc15';
    platCtx.fillRect(8, 0, 18, 512);
    platCtx.fillRect(486, 0, 18, 512);
    const platformDeck = wrapTex(platCanvas, 1, 8, true);

    // 9. Heritage red-brick facade (Chennai Central)
    const brickCanvas = makeCanvas(512, 512);
    const brickCtx = brickCanvas.getContext('2d');
    brickCtx.fillStyle = '#d6ccc2';
    brickCtx.fillRect(0, 0, 512, 512);
    const rng5 = seededRandom(505);
    const rowH = 16;
    const colW = 36;
    const brickTones = ['#9a3428', '#8c2d23', '#a63e30', '#7f2820', '#b24838'];
    for (let row = 0; row < 512 / rowH; row++) {
      const offset = (row % 2) * (colW / 2);
      for (let col = -1; col < 512 / colW + 1; col++) {
        brickCtx.fillStyle = brickTones[Math.floor(rng5() * brickTones.length)];
        brickCtx.fillRect(col * colW + offset + 2, row * rowH + 2, colW - 3, rowH - 3);
      }
    }
    const brickHeritage = wrapTex(brickCanvas, 3, 2, true);

    // 10. Chennai urban building facade + night emissive window grid
    const bldCanvas = makeCanvas(512, 512);
    const bldCtx = bldCanvas.getContext('2d');
    const bldEmCanvas = makeCanvas(512, 512);
    const bldEmCtx = bldEmCanvas.getContext('2d');
    bldCtx.fillStyle = '#cbd5e1';
    bldCtx.fillRect(0, 0, 512, 512);
    bldEmCtx.fillStyle = '#000000';
    bldEmCtx.fillRect(0, 0, 512, 512);
    const rng6 = seededRandom(606);
    for (let y = 0; y < 512; y += 32) {
      bldCtx.fillStyle = 'rgba(100, 116, 139, 0.25)';
      bldCtx.fillRect(0, y, 512, 4);
      for (let x = 12; x < 500; x += 32) {
        bldCtx.fillStyle = '#1e293b';
        bldCtx.fillRect(x, y + 7, 20, 18);
        bldCtx.fillStyle = 'rgba(148, 197, 255, 0.28)';
        bldCtx.fillRect(x + 2, y + 9, 8, 14);
        const litChance = rng6();
        if (litChance > 0.36) {
          bldEmCtx.fillStyle = litChance > 0.72 ? '#ffd996' : litChance > 0.5 ? '#bae6fd' : '#fca564';
          bldEmCtx.fillRect(x + 2, y + 9, 16, 14);
        }
      }
    }
    const buildingFacade = wrapTex(bldCanvas, 2, 2, true);
    const buildingEmissive = wrapTex(bldEmCanvas, 2, 2, true);

    // 11. Urban ground plaza pavers
    const plazaCanvas = makeCanvas(512, 512);
    const plazaCtx = plazaCanvas.getContext('2d');
    plazaCtx.fillStyle = '#525864';
    plazaCtx.fillRect(0, 0, 512, 512);
    const rng7 = seededRandom(707);
    for (let y = 0; y < 512; y += 16) {
      for (let x = 0; x < 512; x += 32) {
        const off = ((y / 16) % 2) * 16;
        const v = Math.floor(74 + rng7() * 20);
        plazaCtx.fillStyle = `rgb(${v},${v + 4},${v + 9})`;
        plazaCtx.fillRect((x + off) % 512 + 1, y + 1, 30, 14);
      }
    }
    const groundPlaza = wrapTex(plazaCanvas, 12, 12, true);

    return {
      concrete,
      concreteBump,
      roadAsphalt,
      busBay,
      crosswalk,
      ballast,
      ballastBump,
      canopyRib,
      glassMullion,
      platformDeck,
      brickHeritage,
      buildingFacade,
      buildingEmissive,
      groundPlaza,
      disposeAll() {
        for (const t of created) {
          t.dispose();
        }
      },
    };
  }

  function createSkyDome(THREE) {
    const geo = new THREE.SphereGeometry(420, 32, 20);
    const mat = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      uniforms: {
        uTopColor: { value: new THREE.Color(0x1f3356) },
        uHorizonColor: { value: new THREE.Color(0xf49758) },
        uBottomColor: { value: new THREE.Color(0x472b28) },
        uSunColor: { value: new THREE.Color(0xffcf87) },
        uSunDir: { value: new THREE.Vector3(-0.72, 0.25, 0.64).normalize() },
        uStarIntensity: { value: 0.1 },
      },
      vertexShader: `
        varying vec3 vWorldPos;
        void main() {
          vec4 worldPosition = modelMatrix * vec4(position, 1.0);
          vWorldPos = worldPosition.xyz;
          gl_Position = projectionMatrix * viewMatrix * worldPosition;
        }
      `,
      fragmentShader: `
        uniform vec3 uTopColor;
        uniform vec3 uHorizonColor;
        uniform vec3 uBottomColor;
        uniform vec3 uSunColor;
        uniform vec3 uSunDir;
        uniform float uStarIntensity;
        varying vec3 vWorldPos;

        float hash(vec3 p) {
          p = fract(p * 0.3183099 + 0.1);
          p *= 17.0;
          return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
        }

        void main() {
          vec3 dir = normalize(vWorldPos);
          float h = dir.y;
          vec3 col = h >= 0.0
            ? mix(uHorizonColor, uTopColor, pow(clamp(h, 0.0, 1.0), 0.55))
            : mix(uHorizonColor, uBottomColor, clamp(-h * 3.0, 0.0, 1.0));

          float sunDot = max(dot(dir, normalize(uSunDir)), 0.0);
          col += uSunColor * pow(sunDot, 10.0) * 0.35;
          col += uSunColor * pow(sunDot, 160.0) * 0.9;

          if (uStarIntensity > 0.01 && h > 0.08) {
            float starVal = hash(floor(dir * 260.0));
            float star = smoothstep(0.994, 0.999, starVal) * smoothstep(0.08, 0.35, h);
            col += vec3(0.85, 0.92, 1.0) * star * uStarIntensity;
          }

          gl_FragColor = vec4(col, 1.0);
        }
      `,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.renderOrder = -10;
    return mesh;
  }

  function createHubController(containerEl, initialOpts) {
    injectScopedStyles();

    const state = {
      edition: initialOpts?.edition === 'lab' ? 'lab' : 'public',
      hubId: HUB_METADATA[initialOpts?.initialHub] ? initialOpts.initialHub : 'st_thomas_mount',
      lighting: LIGHTING_PRESETS[initialOpts?.initialLighting] ? initialOpts.initialLighting : 'golden',
      cameraView: 'hero',
      animated: true,
      layers: {
        metro: true,
        suburbanMrts: true,
        roadMtc: true,
        cityContext: true,
      },
      captionExpanded: false,
      stops: Array.isArray(initialOpts?.stops) && initialOpts.stops.length > 0 ? initialOpts.stops : null,
      liveStatus: 'loading',
      liveEntities: null,
      destroyed: false,
      ready: false,
    };

    const rootEl = document.createElement('div');
    rootEl.className = 'aster-hub3d-root';

    const canvasWrapEl = document.createElement('div');
    canvasWrapEl.className = 'aster-hub3d-canvas-wrap';
    rootEl.appendChild(canvasWrapEl);

    const loadingEl = document.createElement('div');
    loadingEl.className = 'aster-hub3d-loading';
    loadingEl.textContent = 'Initializing 3D Multimodal Hub Studio…';
    rootEl.appendChild(loadingEl);

    // Build floating HUD
    const hudTL = document.createElement('div');
    hudTL.className = 'aster-hub3d-hud-tl';

    const hubRow = document.createElement('div');
    hubRow.className = 'aster-hub3d-row';
    const hubGroup = document.createElement('div');
    hubGroup.className = 'aster-hub3d-group';
    const hubButtons = {};
    for (const meta of Object.values(HUB_METADATA)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'aster-hub3d-btn aster-3d-pill';
      btn.textContent = meta.label;
      btn.setAttribute('aria-pressed', String(meta.id === state.hubId));
      btn.onclick = () => api.setHub(meta.id);
      hubGroup.appendChild(btn);
      hubButtons[meta.id] = btn;
    }
    hubRow.appendChild(hubGroup);

    const lightGroup = document.createElement('div');
    lightGroup.className = 'aster-hub3d-group';
    const lightButtons = {};
    for (const preset of Object.values(LIGHTING_PRESETS)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'aster-hub3d-btn aster-3d-pill';
      btn.textContent = preset.label;
      btn.setAttribute('aria-pressed', String(preset.id === state.lighting));
      btn.onclick = () => api.setLighting(preset.id);
      lightGroup.appendChild(btn);
      lightButtons[preset.id] = btn;
    }
    hubRow.appendChild(lightGroup);

    const animGroup = document.createElement('div');
    animGroup.className = 'aster-hub3d-group';
    const animBtn = document.createElement('button');
    animBtn.type = 'button';
    animBtn.className = 'aster-hub3d-btn aster-3d-pill';
    animBtn.textContent = '⏸ Pause';
    animBtn.setAttribute('aria-pressed', 'true');
    animBtn.onclick = () => api.setAnimated(!state.animated);
    animGroup.appendChild(animBtn);
    hubRow.appendChild(animGroup);

    hudTL.appendChild(hubRow);
    rootEl.appendChild(hudTL);

    // Bottom-left caption & disclosure + Bottom-right camera views & layers
    const hudBottom = document.createElement('div');
    hudBottom.className = 'aster-hub3d-hud-bottom';

    const hudBL = document.createElement('div');
    hudBL.className = 'aster-hub3d-hud-bl';

    const captionEl = document.createElement('div');
    captionEl.className = 'aster-hub3d-caption';
    hudBL.appendChild(captionEl);

    const realDataEl = document.createElement('div');
    realDataEl.className = 'aster-hub3d-realdata';
    hudBL.appendChild(realDataEl);

    const disclosureEl = document.createElement('div');
    disclosureEl.className = 'aster-hub3d-disclosure aster-3d-pill';
    disclosureEl.textContent = 'Photorealistic 3D Concept Model · Illustrative Transit Geometry';
    hudBL.appendChild(disclosureEl);

    hudBottom.appendChild(hudBL);

    // Bottom-right camera views & layers
    const hudBR = document.createElement('div');
    hudBR.className = 'aster-hub3d-hud-br';

    const camGroup = document.createElement('div');
    camGroup.className = 'aster-hub3d-group';
    const camButtons = {};
    const camDefs = [
      ['hero', 'Hero Orbit'],
      ['platform', 'Platform'],
      ['top', 'Top-Down'],
      ['street', 'Street'],
    ];
    for (const [id, label] of camDefs) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'aster-hub3d-btn aster-3d-pill';
      btn.textContent = label;
      btn.setAttribute('aria-pressed', String(id === state.cameraView));
      btn.onclick = () => api.setCameraView(id);
      camGroup.appendChild(btn);
      camButtons[id] = btn;
    }
    hudBR.appendChild(camGroup);

    const layersBar = document.createElement('div');
    layersBar.className = 'aster-hub3d-layers';
    const layerDefs = [
      ['metro', 'Metro'],
      ['suburbanMrts', 'Suburban / MRTS'],
      ['roadMtc', 'MTC & Roads'],
      ['cityContext', 'City Context'],
    ];
    for (const [key, label] of layerDefs) {
      const lbl = document.createElement('label');
      lbl.className = 'aster-hub3d-layer-label';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = state.layers[key];
      cb.onchange = () => {
        state.layers[key] = cb.checked;
        if (runtime.layerGroups[key]) {
          runtime.layerGroups[key].visible = cb.checked;
        }
      };
      lbl.appendChild(cb);
      lbl.appendChild(document.createTextNode(label));
      layersBar.appendChild(lbl);
    }
    hudBR.appendChild(layersBar);
    hudBottom.appendChild(hudBR);
    rootEl.appendChild(hudBottom);

    containerEl.replaceChildren(rootEl);

    function renderCaption() {
      const meta = HUB_METADATA[state.hubId];
      captionEl.classList.toggle('is-expanded', state.captionExpanded);
      captionEl.replaceChildren();

      const head = document.createElement('div');
      head.className = 'aster-hub3d-caption-head';
      const title = document.createElement('span');
      title.className = 'aster-hub3d-caption-title';
      title.textContent = meta.shortTitle;
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'aster-hub3d-collapse';
      toggle.textContent = state.captionExpanded ? '▾ Hide' : 'ⓘ Tiers';
      toggle.onclick = () => {
        state.captionExpanded = !state.captionExpanded;
        renderCaption();
      };
      head.append(title, toggle);

      const body = document.createElement('div');
      body.className = 'aster-hub3d-caption-body';
      const desc = document.createElement('div');
      desc.textContent = meta.caption;
      const tiers = document.createElement('div');
      tiers.className = 'aster-hub3d-tiers';
      for (const t of meta.tiers) {
        const chip = document.createElement('span');
        chip.className = 'aster-hub3d-tier-chip';
        const dot = document.createElement('span');
        dot.className = 'aster-hub3d-tier-dot';
        dot.style.background = t.color;
        const txt = document.createElement('span');
        txt.textContent = `${t.tag} · ${t.text}`;
        chip.append(dot, txt);
        tiers.appendChild(chip);
      }
      body.append(desc, tiers);
      captionEl.append(head, body);
    }

    function renderRealData() {
      const meta = HUB_METADATA[state.hubId];
      if (!meta || !realDataEl) return;
      realDataEl.replaceChildren();

      const head = document.createElement('div');
      head.className = 'aster-hub3d-realdata-head';
      const title = document.createElement('span');
      title.textContent = 'Real Hub Data';
      const coords = document.createElement('span');
      coords.textContent = `${meta.lat.toFixed(4)}°N, ${meta.lon.toFixed(4)}°E`;
      head.append(title, coords);
      realDataEl.appendChild(head);

      // Scheduled GTFS departures within 450m
      const modesWrap = document.createElement('div');
      modesWrap.className = 'aster-hub3d-realdata-modes';
      if (!state.stops || state.stops.length === 0) {
        const loadingSpan = document.createElement('span');
        loadingSpan.textContent = 'Loading GTFS departures…';
        modesWrap.appendChild(loadingSpan);
      } else {
        const counts = { Metro: 0, Suburban: 0, MRTS: 0, MTC: 0 };
        let matchedStops = 0;
        for (const s of state.stops) {
          const sLat = Number(s.stop_lat ?? s.lat);
          const sLon = Number(s.stop_lon ?? s.lon);
          if (!Number.isFinite(sLat) || !Number.isFinite(sLon)) continue;
          if (haversineMeters(meta.lat, meta.lon, sLat, sLon) <= 450) {
            matchedStops += 1;
            const op = String(s.operator_id ?? s.operator ?? '');
            const label = HUB_MODE_LABELS[op] || op;
            const dep = Number(s.departures || 0);
            if (Object.prototype.hasOwnProperty.call(counts, label)) {
              counts[label] += Number.isFinite(dep) ? dep : 0;
            }
          }
        }
        if (matchedStops === 0) {
          const noneSpan = document.createElement('span');
          noneSpan.textContent = 'No GTFS stops matched ≤450m';
          modesWrap.appendChild(noneSpan);
        } else {
          for (const mode of HUB_MODE_ORDER) {
            const pill = document.createElement('span');
            pill.className = 'aster-hub3d-mode-pill';
            pill.textContent = `${mode} ${counts[mode]}`;
            modesWrap.appendChild(pill);
          }
        }
      }
      realDataEl.appendChild(modesWrap);

      // Live MTC buses within 600m
      const liveDiv = document.createElement('div');
      liveDiv.className = 'aster-hub3d-realdata-live';
      if (state.liveStatus === 'loading' && !state.liveEntities) {
        liveDiv.textContent = '🚌 Loading live MTC buses (≤600m)…';
      } else if (state.liveStatus === 'error' && !state.liveEntities) {
        liveDiv.textContent = '🚌 Live MTC bus feed unavailable';
      } else {
        let busCount = 0;
        const routeCounts = new Map();
        for (const e of state.liveEntities || []) {
          const v = e && e.vehicle;
          const pos = v && v.position;
          if (!pos) continue;
          const bLat = Number(pos.latitude);
          const bLon = Number(pos.longitude);
          if (!Number.isFinite(bLat) || !Number.isFinite(bLon)) continue;
          if (haversineMeters(meta.lat, meta.lon, bLat, bLon) <= 600) {
            busCount += 1;
            const trip = v.trip || {};
            const routeId = String(trip.routeId || trip.route_id || '').trim();
            if (routeId) {
              routeCounts.set(routeId, (routeCounts.get(routeId) || 0) + 1);
            }
          }
        }
        const topRoutes = [...routeCounts.entries()]
          .sort((a, b) => b[1] - a[1])
          .slice(0, 8)
          .map(([r]) => r);
        if (busCount === 0) {
          liveDiv.textContent = '🚌 0 live buses ≤600m';
        } else if (topRoutes.length > 0) {
          const suffix = routeCounts.size > 8 ? ', …' : '';
          liveDiv.textContent = `🚌 ${busCount} live ${busCount === 1 ? 'bus' : 'buses'} ≤600m: ${topRoutes.join(', ')}${suffix}`;
        } else {
          liveDiv.textContent = `🚌 ${busCount} live ${busCount === 1 ? 'bus' : 'buses'} ≤600m`;
        }
      }
      realDataEl.appendChild(liveDiv);

      // Walking transfer notes
      if (meta.transferNotes) {
        const transferDiv = document.createElement('div');
        transferDiv.className = 'aster-hub3d-realdata-transfer';
        transferDiv.textContent = `🚶 ${meta.transferNotes}`;
        realDataEl.appendChild(transferDiv);
      }
    }

    function updateHudButtons() {
      for (const [id, btn] of Object.entries(hubButtons)) {
        btn.setAttribute('aria-pressed', String(id === state.hubId));
      }
      for (const [id, btn] of Object.entries(lightButtons)) {
        btn.setAttribute('aria-pressed', String(id === state.lighting));
      }
      for (const [id, btn] of Object.entries(camButtons)) {
        btn.setAttribute('aria-pressed', String(id === state.cameraView));
      }
      animBtn.textContent = state.animated ? '⏸ Pause' : '▶ Play';
      animBtn.setAttribute('aria-pressed', String(state.animated));
      renderCaption();
    }

    updateHudButtons();
    renderRealData();

    let liveFetchSeq = 0;
    function fetchLiveBuses() {
      if (state.destroyed || typeof global.fetch !== 'function') return;
      const seq = ++liveFetchSeq;
      global
        .fetch(LIVE_MTC_VP_URL)
        .then((r) => {
          if (!r.ok) throw new Error('Live bus feed unavailable');
          return r.json();
        })
        .then((vp) => {
          if (state.destroyed || seq !== liveFetchSeq) return;
          state.liveEntities = Array.isArray(vp?.entity) ? vp.entity : [];
          state.liveStatus = 'ok';
          renderRealData();
        })
        .catch(() => {
          if (state.destroyed || seq !== liveFetchSeq) return;
          state.liveStatus = 'error';
          renderRealData();
        });
    }

    const runtime = {
      THREE: null,
      renderer: null,
      scene: null,
      camera: null,
      controls: null,
      textures: null,
      envTex: null,
      skyMesh: null,
      sunLight: null,
      hemiLight: null,
      hubRoot: null,
      layerGroups: {},
      animators: [],
      nightLights: [],
      nightEmissives: [],
      hubDisposables: { geometries: [], materials: [] },
      tween: null,
      rafId: 0,
      liveIntervalId: 0,
      resizeObserver: null,
      lastTs: 0,
      elapsed: 0,
    };

    function trackGeo(g) {
      runtime.hubDisposables.geometries.push(g);
      return g;
    }

    function trackMat(m) {
      runtime.hubDisposables.materials.push(m);
      return m;
    }

    function clearHubScene() {
      if (runtime.hubRoot && runtime.scene) {
        runtime.scene.remove(runtime.hubRoot);
      }
      for (const g of runtime.hubDisposables.geometries) {
        g.dispose();
      }
      for (const m of runtime.hubDisposables.materials) {
        m.dispose();
      }
      runtime.hubDisposables = { geometries: [], materials: [] };
      runtime.animators = [];
      runtime.nightLights = [];
      runtime.nightEmissives = [];
      runtime.layerGroups = {};
      runtime.hubRoot = null;
    }

    function applyLightingNow(presetId) {
      const preset = LIGHTING_PRESETS[presetId] || LIGHTING_PRESETS.golden;
      if (!runtime.scene || !runtime.THREE) return;
      const { THREE } = runtime;

      runtime.renderer.toneMappingExposure = preset.exposure;
      runtime.scene.fog = new THREE.FogExp2(preset.fogColor, preset.fogDensity);

      if (runtime.skyMesh) {
        const u = runtime.skyMesh.material.uniforms;
        u.uTopColor.value.setHex(preset.topColor);
        u.uHorizonColor.value.setHex(preset.horizonColor);
        u.uBottomColor.value.setHex(preset.bottomColor);
        u.uSunColor.value.setHex(preset.sunColor);
        u.uSunDir.value.set(preset.sunDir[0], preset.sunDir[1], preset.sunDir[2]).normalize();
        u.uStarIntensity.value = preset.starIntensity;
      }

      if (runtime.sunLight) {
        runtime.sunLight.color.setHex(preset.sunLightColor);
        runtime.sunLight.intensity = preset.sunIntensity;
        runtime.sunLight.position.set(preset.sunPos[0], preset.sunPos[1], preset.sunPos[2]);
      }

      if (runtime.hemiLight) {
        runtime.hemiLight.color.setHex(preset.hemiSky);
        runtime.hemiLight.groundColor.setHex(preset.hemiGround);
        runtime.hemiLight.intensity = preset.hemiIntensity;
      }

      const nf = preset.nightFactor;
      for (const item of runtime.nightLights) {
        item.light.intensity = item.base * nf;
      }
      for (const item of runtime.nightEmissives) {
        item.mat.emissiveIntensity = item.min + (item.max - item.min) * nf;
      }
    }

    function setCameraImmediateOrTween(viewId, immediate) {
      if (!runtime.camera || !runtime.controls || !runtime.THREE) return;
      const meta = HUB_METADATA[state.hubId];
      const spec = meta.cameras[viewId] || meta.cameras.hero;
      const { THREE } = runtime;
      const endPos = new THREE.Vector3(spec.pos[0], spec.pos[1], spec.pos[2]);
      const endTarget = new THREE.Vector3(spec.target[0], spec.target[1], spec.target[2]);

      if (immediate) {
        runtime.tween = null;
        runtime.camera.position.copy(endPos);
        runtime.controls.target.copy(endTarget);
        runtime.controls.update();
        return;
      }

      runtime.tween = {
        startPos: runtime.camera.position.clone(),
        endPos,
        startTarget: runtime.controls.target.clone(),
        endTarget,
        t: 0,
        duration: 0.75,
      };
    }

    // --- Shared PBR Geometry Builders ---

    function makeSharedMaterials() {
      const { THREE } = runtime;
      const tex = runtime.textures;
      return {
        concrete: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.concrete,
            bumpMap: tex.concreteBump,
            bumpScale: 0.06,
            roughness: 0.85,
            metalness: 0.04,
          })
        ),
        concreteDark: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.concrete,
            color: 0x64748b,
            roughness: 0.88,
            metalness: 0.05,
          })
        ),
        steel: trackMat(
          new THREE.MeshStandardMaterial({
            color: 0x94a3b8,
            roughness: 0.34,
            metalness: 0.82,
          })
        ),
        darkSteel: trackMat(
          new THREE.MeshStandardMaterial({
            color: 0x334155,
            roughness: 0.42,
            metalness: 0.78,
          })
        ),
        railSteel: trackMat(
          new THREE.MeshStandardMaterial({
            color: 0xd1d5db,
            roughness: 0.22,
            metalness: 0.92,
          })
        ),
        canopyMetal: trackMat(
          new THREE.MeshPhysicalMaterial({
            map: tex.canopyRib,
            color: 0xe2e8f0,
            roughness: 0.32,
            metalness: 0.72,
            clearcoat: 0.35,
            clearcoatRoughness: 0.25,
          })
        ),
        canopyMetalDouble: trackMat(
          new THREE.MeshPhysicalMaterial({
            map: tex.canopyRib,
            color: 0xe2e8f0,
            roughness: 0.32,
            metalness: 0.72,
            clearcoat: 0.35,
            clearcoatRoughness: 0.25,
            side: THREE.DoubleSide,
          })
        ),
        glass: trackMat(
          new THREE.MeshPhysicalMaterial({
            map: tex.glassMullion,
            color: 0x93c5fd,
            roughness: 0.08,
            metalness: 0.12,
            clearcoat: 1.0,
            clearcoatRoughness: 0.06,
            transparent: true,
            opacity: 0.56,
            envMapIntensity: 1.5,
            side: THREE.DoubleSide,
          })
        ),
        platform: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.platformDeck,
            roughness: 0.78,
            metalness: 0.06,
          })
        ),
        ballast: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.ballast,
            bumpMap: tex.ballastBump,
            bumpScale: 0.14,
            roughness: 0.94,
            metalness: 0.02,
          })
        ),
        sleeper: trackMat(
          new THREE.MeshStandardMaterial({
            color: 0x9ca3af,
            roughness: 0.9,
            metalness: 0.03,
          })
        ),
        road: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.roadAsphalt,
            roughness: 0.82,
            metalness: 0.04,
          })
        ),
        busBay: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.busBay,
            roughness: 0.82,
            metalness: 0.04,
          })
        ),
        crosswalk: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.crosswalk,
            roughness: 0.8,
            metalness: 0.04,
          })
        ),
        plaza: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.groundPlaza,
            roughness: 0.86,
            metalness: 0.04,
          })
        ),
        brick: trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.brickHeritage,
            roughness: 0.84,
            metalness: 0.04,
          })
        ),
        creamTrim: trackMat(
          new THREE.MeshStandardMaterial({
            color: 0xf5efe6,
            roughness: 0.74,
            metalness: 0.04,
          })
        ),
        copperWire: trackMat(
          new THREE.MeshStandardMaterial({
            color: 0x475569,
            roughness: 0.4,
            metalness: 0.8,
          })
        ),
      };
    }

    function addBaseDioramaPlinth(group, mats, cutout) {
      const { THREE } = runtime;
      const size = 132;
      const half = size * 0.5;

      if (!cutout) {
        const ground = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(size, 1.4, size)), mats.plaza);
        ground.position.set(0, -0.7, 0);
        ground.receiveShadow = true;
        group.add(ground);
      } else {
        const { minX, maxX, minZ, maxZ } = cutout;
        const strips = [
          // North & South full-width strips
          [0, (-half + minZ) * 0.5, size, minZ + half],
          [0, (maxZ + half) * 0.5, size, half - maxZ],
          // West & East strips flanking the cutout
          [(-half + minX) * 0.5, (minZ + maxZ) * 0.5, minX + half, maxZ - minZ],
          [(maxX + half) * 0.5, (minZ + maxZ) * 0.5, half - maxX, maxZ - minZ],
        ];
        for (const [cx, cz, sw, sd] of strips) {
          if (sw > 0.1 && sd > 0.1) {
            const seg = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(sw, 1.4, sd)), mats.plaza);
            seg.position.set(cx, -0.7, cz);
            seg.receiveShadow = true;
            group.add(seg);
          }
        }
      }

      const trimMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x1e293b,
          roughness: 0.55,
          metalness: 0.35,
        })
      );
      const plinthY = cutout ? -9.2 : -2.1;
      const plinth = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(134.2, 1.8, 134.2)), trimMat);
      plinth.position.set(0, plinthY, 0);
      plinth.receiveShadow = true;
      group.add(plinth);
    }

    function addViaduct(parent, mats, opts) {
      const { THREE } = runtime;
      const {
        axis = 'x', // 'x' or 'z'
        posCoord = 0,
        y = 9.5,
        length = 126,
        width = 8.4,
        pierSpacing = 18,
        portalWidth = 0,
        accentColor = null,
      } = opts;

      const g = new THREE.Group();
      const deckGeo = trackGeo(
        axis === 'x'
          ? new THREE.BoxGeometry(length, 0.7, width)
          : new THREE.BoxGeometry(width, 0.7, length)
      );
      const deck = new THREE.Mesh(deckGeo, mats.concrete);
      deck.position.set(axis === 'x' ? 0 : posCoord, y - 0.35, axis === 'x' ? posCoord : 0);
      deck.castShadow = true;
      deck.receiveShadow = true;
      g.add(deck);

      // Tapered box girder spine
      const spineGeo = trackGeo(
        axis === 'x'
          ? new THREE.BoxGeometry(length, 1.35, width * 0.54)
          : new THREE.BoxGeometry(width * 0.54, 1.35, length)
      );
      const spine = new THREE.Mesh(spineGeo, mats.concreteDark);
      spine.position.set(axis === 'x' ? 0 : posCoord, y - 1.35, axis === 'x' ? posCoord : 0);
      spine.castShadow = true;
      spine.receiveShadow = true;
      g.add(spine);

      // Side parapet walls
      const pOffsets = [-width * 0.47, width * 0.47];
      for (const off of pOffsets) {
        const pGeo = trackGeo(
          axis === 'x'
            ? new THREE.BoxGeometry(length, 0.95, 0.35)
            : new THREE.BoxGeometry(0.35, 0.95, length)
        );
        const parapet = new THREE.Mesh(pGeo, mats.concrete);
        parapet.position.set(
          axis === 'x' ? 0 : posCoord + off,
          y + 0.48,
          axis === 'x' ? posCoord + off : 0
        );
        parapet.castShadow = true;
        parapet.receiveShadow = true;
        g.add(parapet);
      }

      // Line accent LED strip along exterior parapet
      if (accentColor != null) {
        const stripMat = trackMat(
          new THREE.MeshStandardMaterial({
            color: accentColor,
            emissive: accentColor,
            emissiveIntensity: 0.4,
            roughness: 0.3,
          })
        );
        runtime.nightEmissives.push({ mat: stripMat, min: 0.15, max: 1.45 });
        for (const off of [-width * 0.495, width * 0.495]) {
          const sGeo = trackGeo(
            axis === 'x'
              ? new THREE.BoxGeometry(length * 0.98, 0.16, 0.08)
              : new THREE.BoxGeometry(0.08, 0.16, length * 0.98)
          );
          const strip = new THREE.Mesh(sGeo, stripMat);
          strip.position.set(
            axis === 'x' ? 0 : posCoord + off,
            y - 0.15,
            axis === 'x' ? posCoord + off : 0
          );
          g.add(strip);
        }
      }

      // Piers
      const halfLen = length * 0.45;
      const pierH = Math.max(2, y - 2.0);
      const colGeo = trackGeo(new THREE.CylinderGeometry(0.75, 0.92, pierH, 8));
      const plinthGeo = trackGeo(new THREE.BoxGeometry(2.6, 0.6, 2.6));
      const capGeo = trackGeo(
        axis === 'x'
          ? new THREE.BoxGeometry(2.0, 0.9, width * 0.72)
          : new THREE.BoxGeometry(width * 0.72, 0.9, 2.0)
      );

      for (let d = -halfLen; d <= halfLen + 0.1; d += pierSpacing) {
        if (portalWidth > 0 && Math.abs(d) < 12) {
          // Straddling portal frame pier over lower corridor
          const pArmGeo = trackGeo(
            axis === 'x'
              ? new THREE.BoxGeometry(1.5, 1.3, portalWidth)
              : new THREE.BoxGeometry(portalWidth, 1.3, 1.5)
          );
          const beam = new THREE.Mesh(pArmGeo, mats.concrete);
          beam.position.set(axis === 'x' ? d : posCoord, y - 2.4, axis === 'x' ? posCoord : d);
          beam.castShadow = true;
          g.add(beam);

          for (const side of [-1, 1]) {
            const legGeo = trackGeo(new THREE.BoxGeometry(1.3, pierH, 1.3));
            const leg = new THREE.Mesh(legGeo, mats.concrete);
            leg.position.set(
              axis === 'x' ? d : posCoord + side * (portalWidth * 0.46),
              pierH * 0.5,
              axis === 'x' ? posCoord + side * (portalWidth * 0.46) : d
            );
            leg.castShadow = true;
            leg.receiveShadow = true;
            g.add(leg);
          }
          continue;
        }

        const px = axis === 'x' ? d : posCoord;
        const pz = axis === 'x' ? posCoord : d;
        const col = new THREE.Mesh(colGeo, mats.concrete);
        col.position.set(px, pierH * 0.5, pz);
        col.castShadow = true;
        col.receiveShadow = true;
        g.add(col);

        const base = new THREE.Mesh(plinthGeo, mats.concreteDark);
        base.position.set(px, 0.3, pz);
        base.receiveShadow = true;
        g.add(base);

        const cap = new THREE.Mesh(capGeo, mats.concrete);
        cap.position.set(px, y - 2.15, pz);
        cap.castShadow = true;
        g.add(cap);
      }

      parent.add(g);
      return g;
    }

    function addTracksAndOHE(parent, mats, opts) {
      const { THREE } = runtime;
      const {
        axis = 'x',
        y = 0.6,
        length = 124,
        trackOffsets = [-2.2, 2.2],
        ballasted = true,
        includeOHE = true,
        oheWidth = 10,
      } = opts;

      const g = new THREE.Group();

      if (ballasted) {
        const minOff = Math.min(...trackOffsets) - 2.1;
        const maxOff = Math.max(...trackOffsets) + 2.1;
        const spanW = maxOff - minOff;
        const centerOff = (minOff + maxOff) * 0.5;
        const balGeo = trackGeo(
          axis === 'x'
            ? new THREE.BoxGeometry(length, 0.45, spanW)
            : new THREE.BoxGeometry(spanW, 0.45, length)
        );
        const balMesh = new THREE.Mesh(balGeo, mats.ballast);
        balMesh.position.set(
          axis === 'x' ? 0 : centerOff,
          y - 0.22,
          axis === 'x' ? centerOff : 0
        );
        balMesh.receiveShadow = true;
        g.add(balMesh);
      }

      // Instanced sleepers + continuous steel rails
      const sleeperSpacing = 0.85;
      const sleeperCount = Math.floor(length / sleeperSpacing);
      const slGeo = trackGeo(
        axis === 'x'
          ? new THREE.BoxGeometry(0.24, 0.14, 2.2)
          : new THREE.BoxGeometry(2.2, 0.14, 0.24)
      );

      for (const off of trackOffsets) {
        const slInst = new THREE.InstancedMesh(slGeo, mats.sleeper, sleeperCount);
        const dummy = new THREE.Object3D();
        for (let i = 0; i < sleeperCount; i++) {
          const d = -length * 0.5 + 0.5 + i * sleeperSpacing;
          dummy.position.set(axis === 'x' ? d : off, y + 0.05, axis === 'x' ? off : d);
          dummy.updateMatrix();
          slInst.setMatrixAt(i, dummy.matrix);
        }
        slInst.receiveShadow = true;
        g.add(slInst);

        for (const rOff of [-0.72, 0.72]) {
          const railGeo = trackGeo(
            axis === 'x'
              ? new THREE.BoxGeometry(length, 0.12, 0.09)
              : new THREE.BoxGeometry(0.09, 0.12, length)
          );
          const rail = new THREE.Mesh(railGeo, mats.railSteel);
          rail.position.set(
            axis === 'x' ? 0 : off + rOff,
            y + 0.16,
            axis === 'x' ? off + rOff : 0
          );
          g.add(rail);
        }
      }

      // OHE Portal masts + overhead contact wire
      if (includeOHE) {
        const minOff = Math.min(...trackOffsets) - 2.3;
        const maxOff = Math.max(...trackOffsets) + 2.3;
        const portalSpan = Math.max(oheWidth, maxOff - minOff);
        const midOff = (minOff + maxOff) * 0.5;
        const mastH = 5.4;
        const mastGeo = trackGeo(new THREE.BoxGeometry(0.24, mastH, 0.24));
        const crossGeo = trackGeo(
          axis === 'x'
            ? new THREE.BoxGeometry(0.22, 0.24, portalSpan)
            : new THREE.BoxGeometry(portalSpan, 0.24, 0.22)
        );

        for (let d = -length * 0.44; d <= length * 0.44 + 0.1; d += 18) {
          for (const side of [-1, 1]) {
            const mast = new THREE.Mesh(mastGeo, mats.darkSteel);
            mast.position.set(
              axis === 'x' ? d : midOff + side * portalSpan * 0.48,
              y + mastH * 0.5,
              axis === 'x' ? midOff + side * portalSpan * 0.48 : d
            );
            mast.castShadow = true;
            g.add(mast);
          }
          const cross = new THREE.Mesh(crossGeo, mats.darkSteel);
          cross.position.set(
            axis === 'x' ? d : midOff,
            y + mastH - 0.15,
            axis === 'x' ? midOff : d
          );
          cross.castShadow = true;
          g.add(cross);
        }

        // Contact + catenary wires per track
        const wireGeo = trackGeo(
          axis === 'x'
            ? new THREE.BoxGeometry(length, 0.03, 0.03)
            : new THREE.BoxGeometry(0.03, 0.03, length)
        );
        for (const off of trackOffsets) {
          const contact = new THREE.Mesh(wireGeo, mats.copperWire);
          contact.position.set(axis === 'x' ? 0 : off, y + 4.35, axis === 'x' ? off : 0);
          g.add(contact);
          const catenary = new THREE.Mesh(wireGeo, mats.copperWire);
          catenary.position.set(axis === 'x' ? 0 : off, y + 4.95, axis === 'x' ? off : 0);
          g.add(catenary);
        }
      }

      parent.add(g);
      return g;
    }

    function addStationCanopy(parent, mats, opts) {
      const { THREE } = runtime;
      const {
        axis = 'x',
        x = 0,
        z = 0,
        y = 0,
        length = 34,
        width = 11,
        height = 5.4,
        arch = true,
        accentColor = 0x38bdf8,
        enclosedGlass = false,
      } = opts;

      const g = new THREE.Group();
      g.position.set(x, y, z);

      // Platform slab
      const platGeo = trackGeo(
        axis === 'x'
          ? new THREE.BoxGeometry(length, 0.8, width * 0.72)
          : new THREE.BoxGeometry(width * 0.72, 0.8, length)
      );
      const plat = new THREE.Mesh(platGeo, mats.platform);
      plat.position.y = 0.4;
      plat.receiveShadow = true;
      plat.castShadow = true;
      g.add(plat);

      // Steel support columns along platform centerline
      const colGeo = trackGeo(new THREE.CylinderGeometry(0.18, 0.22, height, 8));
      for (let d = -length * 0.4; d <= length * 0.4 + 0.1; d += 8.5) {
        for (const side of enclosedGlass ? [-width * 0.44, width * 0.44] : [0]) {
          const col = new THREE.Mesh(colGeo, mats.steel);
          col.position.set(
            axis === 'x' ? d : side,
            height * 0.5 + 0.6,
            axis === 'x' ? side : d
          );
          col.castShadow = true;
          g.add(col);
        }
      }

      // Roof canopy (curved vault or pitched standing-seam)
      if (arch) {
        const roofGeo = trackGeo(
          new THREE.CylinderGeometry(width * 0.54, width * 0.54, length, 20, 1, true, -Math.PI * 0.36, Math.PI * 0.72)
        );
        const roof = new THREE.Mesh(roofGeo, mats.canopyMetalDouble);
        if (axis === 'x') {
          roof.rotation.z = Math.PI * 0.5;
        } else {
          roof.rotation.x = Math.PI * 0.5;
        }
        roof.position.y = height - width * 0.12;
        roof.castShadow = true;
        roof.receiveShadow = true;
        g.add(roof);
      } else {
        const roofGeo = trackGeo(
          axis === 'x'
            ? new THREE.BoxGeometry(length, 0.26, width)
            : new THREE.BoxGeometry(width, 0.26, length)
        );
        const roof = new THREE.Mesh(roofGeo, mats.canopyMetal);
        roof.position.y = height + 0.6;
        roof.castShadow = true;
        roof.receiveShadow = true;
        g.add(roof);
      }

      // Optional glazed curtain walls
      if (enclosedGlass) {
        const wallH = height * 0.68;
        for (const side of [-width * 0.46, width * 0.46]) {
          const wallGeo = trackGeo(
            axis === 'x'
              ? new THREE.PlaneGeometry(length * 0.96, wallH)
              : new THREE.PlaneGeometry(length * 0.96, wallH)
          );
          const wall = new THREE.Mesh(wallGeo, mats.glass);
          wall.position.set(
            axis === 'x' ? 0 : side,
            wallH * 0.5 + 1.0,
            axis === 'x' ? side : 0
          );
          if (axis === 'z') {
            wall.rotation.y = Math.PI * 0.5;
          }
          g.add(wall);
        }
      }

      // Under-canopy LED light strip + night point light
      const ledMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: accentColor,
          emissive: accentColor,
          emissiveIntensity: 0.4,
          roughness: 0.2,
        })
      );
      runtime.nightEmissives.push({ mat: ledMat, min: 0.15, max: 1.8 });
      const ledGeo = trackGeo(
        axis === 'x'
          ? new THREE.BoxGeometry(length * 0.88, 0.12, 0.32)
          : new THREE.BoxGeometry(0.32, 0.12, length * 0.88)
      );
      const led = new THREE.Mesh(ledGeo, ledMat);
      led.position.y = height - 0.15;
      g.add(led);

      const stationLight = new THREE.PointLight(0xffe7ba, 0, 26, 1.6);
      stationLight.position.set(0, height - 0.6, 0);
      g.add(stationLight);
      runtime.nightLights.push({ light: stationLight, base: 18 });

      parent.add(g);
      return g;
    }

    function createMetroTrain(lineColorHex) {
      const { THREE } = runtime;
      const train = new THREE.Group();

      const bodyMat = trackMat(
        new THREE.MeshPhysicalMaterial({
          color: 0xdbe2ea,
          metalness: 0.86,
          roughness: 0.22,
          clearcoat: 0.45,
          clearcoatRoughness: 0.15,
        })
      );
      const stripeMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: lineColorHex,
          roughness: 0.35,
          metalness: 0.25,
        })
      );
      const winMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x0f172a,
          emissive: 0xffd599,
          emissiveIntensity: 0.12,
          roughness: 0.12,
          metalness: 0.5,
        })
      );
      runtime.nightEmissives.push({ mat: winMat, min: 0.04, max: 1.15 });

      const headMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xffffff,
          emissive: 0xfff3c4,
          emissiveIntensity: 0.6,
        })
      );
      runtime.nightEmissives.push({ mat: headMat, min: 0.35, max: 2.5 });

      const tailMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xef4444,
          emissive: 0xef4444,
          emissiveIntensity: 0.6,
        })
      );
      runtime.nightEmissives.push({ mat: tailMat, min: 0.35, max: 2.2 });

      const bogieMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x1e293b,
          roughness: 0.75,
          metalness: 0.55,
        })
      );

      const carCount = 4;
      const carLen = 8.4;
      const gap = 0.45;
      const step = carLen + gap;
      const totalLen = carCount * carLen + (carCount - 1) * gap;
      const startX = -totalLen * 0.5 + carLen * 0.5;

      const bodyGeo = trackGeo(new THREE.BoxGeometry(carLen, 2.25, 2.55));
      const stripeGeo = trackGeo(new THREE.BoxGeometry(carLen + 0.02, 0.26, 2.58));
      const winGeo = trackGeo(new THREE.BoxGeometry(carLen * 0.82, 0.85, 2.59));
      const hvacGeo = trackGeo(new THREE.BoxGeometry(2.4, 0.28, 1.6));
      const bogieGeo = trackGeo(new THREE.BoxGeometry(1.9, 0.42, 2.1));
      const bellowsGeo = trackGeo(new THREE.BoxGeometry(gap + 0.1, 1.95, 2.15));

      for (let i = 0; i < carCount; i++) {
        const cx = startX + i * step;
        const car = new THREE.Group();
        car.position.x = cx;

        const body = new THREE.Mesh(bodyGeo, bodyMat);
        body.position.y = 1.55;
        body.castShadow = true;
        car.add(body);

        const stripe = new THREE.Mesh(stripeGeo, stripeMat);
        stripe.position.y = 1.05;
        car.add(stripe);

        const win = new THREE.Mesh(winGeo, winMat);
        win.position.y = 1.75;
        car.add(win);

        const hvac = new THREE.Mesh(hvacGeo, bogieMat);
        hvac.position.set(0, 2.8, 0);
        car.add(hvac);

        for (const bx of [-2.5, 2.5]) {
          const bogie = new THREE.Mesh(bogieGeo, bogieMat);
          bogie.position.set(bx, 0.32, 0);
          car.add(bogie);
        }

        // Front & rear sloped cab lights
        if (i === carCount - 1 || i === 0) {
          const dir = i === carCount - 1 ? 1 : -1;
          const noseGeo = trackGeo(new THREE.BoxGeometry(0.6, 1.85, 2.38));
          const nose = new THREE.Mesh(noseGeo, bodyMat);
          nose.position.set(dir * (carLen * 0.5 + 0.2), 1.38, 0);
          nose.rotation.z = dir * -0.18;
          car.add(nose);

          const windGeo = trackGeo(new THREE.BoxGeometry(0.15, 0.88, 2.05));
          const wind = new THREE.Mesh(windGeo, winMat);
          wind.position.set(dir * (carLen * 0.5 + 0.4), 1.82, 0);
          wind.rotation.z = dir * -0.18;
          car.add(wind);

          const lampMat = dir === 1 ? headMat : tailMat;
          const lampGeo = trackGeo(new THREE.BoxGeometry(0.12, 0.2, 0.34));
          for (const lz of [-0.72, 0.72]) {
            const lamp = new THREE.Mesh(lampGeo, lampMat);
            lamp.position.set(dir * (carLen * 0.5 + 0.48), 0.9, lz);
            car.add(lamp);
          }
        }

        train.add(car);

        if (i < carCount - 1) {
          const bel = new THREE.Mesh(bellowsGeo, bogieMat);
          bel.position.set(cx + step * 0.5, 1.48, 0);
          train.add(bel);
        }
      }

      return train;
    }

    function createEMUTrain(accentHex) {
      const { THREE } = runtime;
      const train = new THREE.Group();

      const creamMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xe7e5e4,
          roughness: 0.45,
          metalness: 0.35,
        })
      );
      const bandMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: accentHex,
          roughness: 0.4,
          metalness: 0.25,
        })
      );
      const winMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x1e293b,
          emissive: 0xfde68a,
          emissiveIntensity: 0.1,
          roughness: 0.2,
        })
      );
      runtime.nightEmissives.push({ mat: winMat, min: 0.04, max: 0.95 });

      const darkMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x334155,
          roughness: 0.65,
          metalness: 0.6,
        })
      );

      const headMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xffffff,
          emissive: 0xfef08a,
          emissiveIntensity: 0.6,
        })
      );
      runtime.nightEmissives.push({ mat: headMat, min: 0.3, max: 2.4 });

      const carCount = 3;
      const carLen = 9.2;
      const gap = 0.4;
      const step = carLen + gap;
      const startX = -((carCount - 1) * step) * 0.5;

      const bodyGeo = trackGeo(new THREE.BoxGeometry(carLen, 2.45, 2.65));
      const bandGeo = trackGeo(new THREE.BoxGeometry(carLen + 0.03, 0.55, 2.68));
      const winGeo = trackGeo(new THREE.BoxGeometry(carLen * 0.84, 0.78, 2.69));
      const bogieGeo = trackGeo(new THREE.BoxGeometry(2.0, 0.42, 2.15));

      for (let i = 0; i < carCount; i++) {
        const cx = startX + i * step;
        const car = new THREE.Group();
        car.position.x = cx;

        const body = new THREE.Mesh(bodyGeo, creamMat);
        body.position.y = 1.65;
        body.castShadow = true;
        car.add(body);

        const band = new THREE.Mesh(bandGeo, bandMat);
        band.position.y = 1.05;
        car.add(band);

        const win = new THREE.Mesh(winGeo, winMat);
        win.position.y = 1.92;
        car.add(win);

        for (const bx of [-2.8, 2.8]) {
          const bogie = new THREE.Mesh(bogieGeo, darkMat);
          bogie.position.set(bx, 0.3, 0);
          car.add(bogie);
        }

        // Diamond Pantograph on middle coach reaching OHE contact wire
        if (i === 1) {
          const pBase = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(1.1, 0.14, 1.1)), darkMat);
          pBase.position.y = 2.94;
          car.add(pBase);

          const pArm1 = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.08, 1.35, 0.08)), darkMat);
          pArm1.position.set(-0.35, 3.45, 0);
          pArm1.rotation.z = -0.48;
          car.add(pArm1);

          const pArm2 = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.08, 1.35, 0.08)), darkMat);
          pArm2.position.set(0.35, 3.45, 0);
          pArm2.rotation.z = 0.48;
          car.add(pArm2);

          const collector = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.18, 0.06, 1.35)), darkMat);
          collector.position.set(0, 4.18, 0);
          car.add(collector);
        }

        if (i === 0 || i === carCount - 1) {
          const dir = i === carCount - 1 ? 1 : -1;
          const lamp = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.14, 0.34, 0.5)), headMat);
          lamp.position.set(dir * (carLen * 0.5 + 0.05), 2.38, 0);
          car.add(lamp);
        }

        train.add(car);
      }

      return train;
    }

    function createMTCBus(liveryHex) {
      const { THREE } = runtime;
      const bus = new THREE.Group();

      const bodyMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: liveryHex,
          roughness: 0.38,
          metalness: 0.18,
        })
      );
      const roofMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xf8fafc,
          roughness: 0.5,
          metalness: 0.1,
        })
      );
      const glassMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x0f172a,
          emissive: 0xfde68a,
          emissiveIntensity: 0.08,
          roughness: 0.15,
        })
      );
      runtime.nightEmissives.push({ mat: glassMat, min: 0.04, max: 0.8 });

      const wheelMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x111827,
          roughness: 0.85,
        })
      );
      const headMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xffffff,
          emissive: 0xfef3c7,
          emissiveIntensity: 0.7,
        })
      );
      runtime.nightEmissives.push({ mat: headMat, min: 0.3, max: 2.2 });

      const hull = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(5.6, 1.85, 2.05)), bodyMat);
      hull.position.y = 1.25;
      hull.castShadow = true;
      bus.add(hull);

      const roof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(5.5, 0.25, 1.98)), roofMat);
      roof.position.y = 2.28;
      bus.add(roof);

      const sideWin = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(4.6, 0.78, 2.08)), glassMat);
      sideWin.position.set(-0.2, 1.62, 0);
      bus.add(sideWin);

      const wind = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.12, 0.92, 1.82)), glassMat);
      wind.position.set(2.8, 1.56, 0);
      bus.add(wind);

      const destMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xf59e0b,
          emissive: 0xf59e0b,
          emissiveIntensity: 0.85,
        })
      );
      const dest = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.1, 0.24, 1.15)), destMat);
      dest.position.set(2.81, 2.1, 0);
      bus.add(dest);

      const lampGeo = trackGeo(new THREE.BoxGeometry(0.1, 0.18, 0.28));
      for (const lz of [-0.68, 0.68]) {
        const lamp = new THREE.Mesh(lampGeo, headMat);
        lamp.position.set(2.82, 0.75, lz);
        bus.add(lamp);
      }

      const wheelGeo = trackGeo(new THREE.CylinderGeometry(0.42, 0.42, 0.28, 14));
      wheelGeo.rotateX(Math.PI * 0.5);
      for (const wx of [-1.7, 1.7]) {
        for (const wz of [-0.95, 0.95]) {
          const w = new THREE.Mesh(wheelGeo, wheelMat);
          w.position.set(wx, 0.42, wz);
          bus.add(w);
        }
      }

      return bus;
    }

    function addRoadStrip(parent, mats, opts) {
      const { THREE } = runtime;
      const { axis = 'x', x = 0, z = 0, length = 126, width = 12, y = 0.04 } = opts;
      const roadGeo = trackGeo(new THREE.PlaneGeometry(width, length));
      const road = new THREE.Mesh(roadGeo, mats.road);
      road.rotation.x = -Math.PI * 0.5;
      if (axis === 'x') {
        road.rotation.z = Math.PI * 0.5;
      }
      road.position.set(x, y, z);
      road.receiveShadow = true;
      parent.add(road);
      return road;
    }

    function addEscalatorSkywalkTower(parent, mats, x, z, maxHeight) {
      const { THREE } = runtime;
      const g = new THREE.Group();
      g.position.set(x, 0, z);

      const coreW = 6.5;
      const coreD = 6.5;
      // Steel frame columns
      const colGeo = trackGeo(new THREE.BoxGeometry(0.35, maxHeight + 1.2, 0.35));
      for (const cx of [-coreW * 0.45, coreW * 0.45]) {
        for (const cz of [-coreD * 0.45, coreD * 0.45]) {
          const c = new THREE.Mesh(colGeo, mats.steel);
          c.position.set(cx, (maxHeight + 1.2) * 0.5, cz);
          c.castShadow = true;
          g.add(c);
        }
      }

      // Glazed enclosure
      const glassBox = new THREE.Mesh(
        trackGeo(new THREE.BoxGeometry(coreW * 0.9, maxHeight + 0.6, coreD * 0.9)),
        mats.glass
      );
      glassBox.position.y = (maxHeight + 0.6) * 0.5;
      g.add(glassBox);

      // Internal illuminated stair/escalator flights
      const escMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x38bdf8,
          emissive: 0x0ea5e9,
          emissiveIntensity: 0.45,
          roughness: 0.3,
        })
      );
      runtime.nightEmissives.push({ mat: escMat, min: 0.2, max: 1.5 });
      const steps = Math.max(2, Math.round(maxHeight / 4.5));
      for (let i = 0; i < steps; i++) {
        const flight = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(5.2, 0.35, 1.4)), escMat);
        flight.position.set(0, (i + 0.5) * (maxHeight / steps), i % 2 === 0 ? -1.2 : 1.2);
        flight.rotation.z = i % 2 === 0 ? 0.52 : -0.52;
        g.add(flight);
      }

      // Roof cap
      const cap = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(coreW + 0.6, 0.4, coreD + 0.6)), mats.canopyMetal);
      cap.position.y = maxHeight + 1.3;
      cap.castShadow = true;
      g.add(cap);

      const atriumLight = new THREE.PointLight(0xffdfb0, 0, 22, 1.5);
      atriumLight.position.set(0, maxHeight * 0.55, 0);
      g.add(atriumLight);
      runtime.nightLights.push({ light: atriumLight, base: 14 });

      parent.add(g);
      return g;
    }

    function addGlazedSkybridge(parent, mats, x1, z1, x2, z2, y, width = 3.8) {
      const { THREE } = runtime;
      const dx = x2 - x1;
      const dz = z2 - z1;
      const len = Math.hypot(dx, dz);
      const angle = Math.atan2(dx, dz);

      const bridge = new THREE.Group();
      bridge.position.set((x1 + x2) * 0.5, y, (z1 + z2) * 0.5);
      bridge.rotation.y = angle;

      const deck = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(width, 0.35, len)), mats.concrete);
      deck.castShadow = true;
      bridge.add(deck);

      const tube = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(width * 0.94, 3.1, len)), mats.glass);
      tube.position.y = 1.7;
      bridge.add(tube);

      const roof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(width + 0.3, 0.24, len)), mats.canopyMetal);
      roof.position.y = 3.32;
      roof.castShadow = true;
      bridge.add(roof);

      parent.add(bridge);
      return bridge;
    }

    function addStreetlamps(parent, mats, positions) {
      const { THREE } = runtime;
      const poleGeo = trackGeo(new THREE.CylinderGeometry(0.08, 0.13, 5.8, 8));
      const armGeo = trackGeo(new THREE.BoxGeometry(1.1, 0.1, 0.12));
      const bulbGeo = trackGeo(new THREE.BoxGeometry(0.5, 0.1, 0.26));
      const bulbMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xffe4b5,
          emissive: 0xffb347,
          emissiveIntensity: 0.4,
        })
      );
      runtime.nightEmissives.push({ mat: bulbMat, min: 0.1, max: 2.6 });

      positions.forEach((p, idx) => {
        const g = new THREE.Group();
        g.position.set(p[0], 0, p[1]);
        g.rotation.y = p[2] || 0;

        const pole = new THREE.Mesh(poleGeo, mats.darkSteel);
        pole.position.y = 2.9;
        pole.castShadow = true;
        g.add(pole);

        const arm = new THREE.Mesh(armGeo, mats.darkSteel);
        arm.position.set(0.5, 5.75, 0);
        g.add(arm);

        const bulb = new THREE.Mesh(bulbGeo, bulbMat);
        bulb.position.set(0.85, 5.66, 0);
        g.add(bulb);

        // Selective real PointLights (max ~6 per hub for smooth 60fps shadows/lighting)
        if (idx % 2 === 0 && idx < 12) {
          const pl = new THREE.PointLight(0xffbe6b, 0, 18, 1.7);
          pl.position.set(0.85, 5.4, 0);
          g.add(pl);
          runtime.nightLights.push({ light: pl, base: 14 });
        }

        parent.add(g);
      });
    }

    function addFoliageInstanced(parent, palmPositions, neemPositions) {
      const { THREE } = runtime;

      if (palmPositions.length) {
        const trunkGeo = trackGeo(new THREE.CylinderGeometry(0.14, 0.24, 5.8, 7));
        const trunkMat = trackMat(
          new THREE.MeshStandardMaterial({ color: 0x6b5344, roughness: 0.92 })
        );
        const trunks = new THREE.InstancedMesh(trunkGeo, trunkMat, palmPositions.length);
        trunks.castShadow = true;
        trunks.receiveShadow = true;

        const frondGeo = trackGeo(new THREE.ConeGeometry(0.55, 2.9, 5));
        frondGeo.rotateX(Math.PI * 0.42);
        const frondMat = trackMat(
          new THREE.MeshStandardMaterial({ color: 0x2d6a3e, roughness: 0.78 })
        );
        const frondsPerPalm = 6;
        const fronds = new THREE.InstancedMesh(
          frondGeo,
          frondMat,
          palmPositions.length * frondsPerPalm
        );
        fronds.castShadow = true;

        const dummy = new THREE.Object3D();
        const rng = seededRandom(818);
        let fIdx = 0;

        palmPositions.forEach(([x, z], i) => {
          const s = 0.85 + rng() * 0.35;
          dummy.position.set(x, 2.9 * s, z);
          dummy.rotation.set((rng() - 0.5) * 0.08, rng() * Math.PI * 2, (rng() - 0.5) * 0.08);
          dummy.scale.set(s, s, s);
          dummy.updateMatrix();
          trunks.setMatrixAt(i, dummy.matrix);

          for (let f = 0; f < frondsPerPalm; f++) {
            const ang = (f / frondsPerPalm) * Math.PI * 2 + rng() * 0.25;
            dummy.position.set(
              x + Math.sin(ang) * 1.15 * s,
              5.65 * s,
              z + Math.cos(ang) * 1.15 * s
            );
            dummy.rotation.set(0.25, ang, 0);
            dummy.scale.set(s, s, s);
            dummy.updateMatrix();
            fronds.setMatrixAt(fIdx++, dummy.matrix);
          }
        });

        parent.add(trunks, fronds);
      }

      if (neemPositions.length) {
        const stemGeo = trackGeo(new THREE.CylinderGeometry(0.18, 0.28, 3.0, 7));
        const stemMat = trackMat(
          new THREE.MeshStandardMaterial({ color: 0x5c4738, roughness: 0.9 })
        );
        const stems = new THREE.InstancedMesh(stemGeo, stemMat, neemPositions.length);
        stems.castShadow = true;

        const crownGeo = trackGeo(new THREE.DodecahedronGeometry(2.15, 1));
        const crownMat = trackMat(
          new THREE.MeshStandardMaterial({ color: 0x3b7a44, roughness: 0.85 })
        );
        const crowns = new THREE.InstancedMesh(crownGeo, crownMat, neemPositions.length);
        crowns.castShadow = true;
        crowns.receiveShadow = true;

        const dummy = new THREE.Object3D();
        const rng = seededRandom(929);

        neemPositions.forEach(([x, z], i) => {
          const s = 0.85 + rng() * 0.45;
          dummy.position.set(x, 1.5 * s, z);
          dummy.rotation.set(0, rng() * Math.PI * 2, 0);
          dummy.scale.set(s, s, s);
          dummy.updateMatrix();
          stems.setMatrixAt(i, dummy.matrix);

          dummy.position.set(x, 4.1 * s, z);
          dummy.scale.set(s * 1.15, s * 0.88, s * 1.15);
          dummy.updateMatrix();
          crowns.setMatrixAt(i, dummy.matrix);
        });

        parent.add(stems, crowns);
      }
    }

    function addCityContextBuildings(parent, mats, specs) {
      const { THREE } = runtime;
      const tex = runtime.textures;

      const palette = [0xd6d3d1, 0xcbd5e1, 0xe7d8c9, 0xb8c4d4, 0xd8cfc4];
      const bldMats = palette.map((col) => {
        const m = trackMat(
          new THREE.MeshStandardMaterial({
            map: tex.buildingFacade,
            emissiveMap: tex.buildingEmissive,
            emissive: new THREE.Color(0xffffff),
            emissiveIntensity: 0.0,
            color: col,
            roughness: 0.72,
            metalness: 0.08,
          })
        );
        runtime.nightEmissives.push({ mat: m, min: 0.0, max: 1.05 });
        return m;
      });

      specs.forEach(([x, z, w, h, d], idx) => {
        const mat = bldMats[idx % bldMats.length];
        const b = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(w, h, d)), mat);
        b.position.set(x, h * 0.5, z);
        b.castShadow = true;
        b.receiveShadow = true;
        parent.add(b);

        // Rooftop parapet & water tank detail
        const cap = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(w + 0.3, 0.5, d + 0.3)), mats.concreteDark);
        cap.position.set(x, h + 0.25, z);
        parent.add(cap);

        if (idx % 2 === 0) {
          const tank = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(2.2, 1.4, 2.0)), mats.concrete);
          tank.position.set(x + w * 0.2, h + 1.1, z - d * 0.18);
          parent.add(tank);
        }
      });
    }

    function addTrainMotion(trainMesh, axis, fixedY, fixedCross, span, phaseOffset, dwellDuration) {
      // Smooth arrival -> deceleration -> station dwell -> acceleration -> departure cycle
      const cycle = 16.0;
      const halfSpan = span;

      runtime.animators.push((elapsed) => {
        const t = (elapsed + phaseOffset) % cycle;
        const travelT = (cycle - dwellDuration) * 0.5;
        let coord = 0;

        if (t < travelT) {
          // Approaching station from -halfSpan to 0 (ease out)
          const u = t / travelT;
          const eased = 1 - Math.pow(1 - u, 3);
          coord = -halfSpan * (1 - eased);
        } else if (t < travelT + dwellDuration) {
          // Dwelling at station platform
          coord = 0;
        } else {
          // Departing station from 0 to +halfSpan (ease in)
          const u = (t - travelT - dwellDuration) / travelT;
          const eased = Math.pow(u, 2.8);
          coord = halfSpan * eased;
        }

        if (axis === 'x') {
          trainMesh.position.set(coord, fixedY, fixedCross);
          trainMesh.rotation.y = 0;
        } else {
          trainMesh.position.set(fixedCross, fixedY, coord);
          trainMesh.rotation.y = -Math.PI * 0.5;
        }
      });
    }

    function addBusBayMotion(busMesh, bayX, roadZ, phaseOffset, axis) {
      const cycle = 14.0;
      runtime.animators.push((elapsed) => {
        const t = (elapsed + phaseOffset) % cycle;
        let main = 0;
        let pullIn = 0;

        if (t < 4.5) {
          const u = t / 4.5;
          const eased = 1 - Math.pow(1 - u, 2.4);
          main = -54 + (54 + bayX) * eased;
          pullIn = u > 0.55 ? Math.sin(((u - 0.55) / 0.45) * Math.PI * 0.5) * 4.5 : 0;
        } else if (t < 8.5) {
          main = bayX;
          pullIn = 4.5;
        } else {
          const u = (t - 8.5) / 5.5;
          const eased = Math.pow(u, 2.2);
          main = bayX + (56 - bayX) * eased;
          pullIn = u < 0.35 ? Math.cos((u / 0.35) * Math.PI * 0.5) * 4.5 : 0;
        }

        if (axis === 'x') {
          busMesh.position.set(main, 0.05, roadZ - pullIn);
          busMesh.rotation.y = 0;
        } else {
          busMesh.position.set(roadZ - pullIn, 0.05, main);
          busMesh.rotation.y = -Math.PI * 0.5;
        }
      });
    }

    // --- Hub Builders ---

    function buildStThomasMount(hubRoot, layers, mats) {
      const { THREE } = runtime;

      // Ground: GST / Butt Road arterial & MTC Feeder Bus Terminal
      addRoadStrip(layers.roadMtc, mats, { axis: 'x', x: 0, z: -14, length: 128, width: 11.5 });
      const zebra = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(11.5, 4.2)), mats.crosswalk);
      zebra.rotation.x = -Math.PI * 0.5;
      zebra.rotation.z = Math.PI * 0.5;
      zebra.position.set(-14, 0.06, -14);
      layers.roadMtc.add(zebra);

      // MTC Bus Feeder Terminal Bay (z = -24..-18)
      const bayPad = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(28, 7.5)), mats.busBay);
      bayPad.rotation.x = -Math.PI * 0.5;
      bayPad.position.set(4, 0.05, -22.5);
      bayPad.receiveShadow = true;
      layers.roadMtc.add(bayPad);

      const shelterRoof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(22, 0.25, 4.2)), mats.canopyMetal);
      shelterRoof.position.set(4, 3.4, -25.8);
      shelterRoof.castShadow = true;
      layers.roadMtc.add(shelterRoof);
      for (const sx of [-5, 4, 13]) {
        const post = new THREE.Mesh(trackGeo(new THREE.CylinderGeometry(0.14, 0.16, 3.3, 8)), mats.steel);
        post.position.set(sx, 1.65, -26.5);
        layers.roadMtc.add(post);
      }

      // Glazed Multi-Level Escalator & Skywalk Core (links Ground -> L1 -> L2 -> L3)
      addEscalatorSkywalkTower(layers.metro, mats, -7.5, -5.5, 17.6);
      addGlazedSkybridge(layers.metro, mats, -7.5, -5.5, -2.5, 5.5, 4.2, 3.2);
      addGlazedSkybridge(layers.metro, mats, -7.5, -5.5, -2.5, 24.0, 9.6, 3.4);
      addGlazedSkybridge(layers.metro, mats, -7.5, -5.5, -0.5, -5.5, 17.2, 3.6);

      // Level 1 (+0.6m): 4-Track Southern Railway South Line
      addTracksAndOHE(layers.suburbanMrts, mats, {
        axis: 'x',
        y: 0.6,
        length: 126,
        trackOffsets: [2.0, 5.2, 10.6, 13.8],
        ballasted: true,
        includeOHE: true,
      });
      addStationCanopy(layers.suburbanMrts, mats, {
        axis: 'x',
        x: 0,
        z: 7.9,
        y: 0.6,
        length: 34,
        width: 5.0,
        height: 4.5,
        arch: false,
        accentColor: 0xf59e0b,
      });

      // Level 2 (+9.5m): Elevated MRTS Phase II Viaduct & Station
      addViaduct(layers.suburbanMrts, mats, {
        axis: 'x',
        posCoord: 24.5,
        y: 9.5,
        length: 126,
        width: 8.6,
        pierSpacing: 18,
        accentColor: 0x38bdf8,
      });
      addTracksAndOHE(layers.suburbanMrts, mats, {
        axis: 'x',
        y: 9.5,
        length: 124,
        trackOffsets: [22.6, 26.4],
        ballasted: false,
        includeOHE: true,
        oheWidth: 7.4,
      });
      addStationCanopy(layers.suburbanMrts, mats, {
        axis: 'x',
        x: 0,
        z: 24.5,
        y: 9.5,
        length: 32,
        width: 9.2,
        height: 4.8,
        arch: true,
        accentColor: 0x38bdf8,
      });

      // Level 3 (+17.0m): Elevated CMRL Green Line Curved-Glass Metro Viaduct (along Z-axis!)
      addViaduct(layers.metro, mats, {
        axis: 'z',
        posCoord: 0,
        y: 17.0,
        length: 126,
        width: 9.0,
        pierSpacing: 18,
        portalWidth: 16,
        accentColor: 0x10b981,
      });
      addTracksAndOHE(layers.metro, mats, {
        axis: 'z',
        y: 17.0,
        length: 124,
        trackOffsets: [-2.1, 2.1],
        ballasted: false,
        includeOHE: false,
      });
      addStationCanopy(layers.metro, mats, {
        axis: 'z',
        x: 0,
        z: 0,
        y: 17.0,
        length: 38,
        width: 10.6,
        height: 5.5,
        arch: true,
        accentColor: 0x10b981,
        enclosedGlass: true,
      });

      // Animated Rolling Stock
      const metro1 = createMetroTrain(0x10b981);
      layers.metro.add(metro1);
      addTrainMotion(metro1, 'z', 17.16, -2.1, 48, 1.5, 4.2);

      const metro2 = createMetroTrain(0x10b981);
      layers.metro.add(metro2);
      addTrainMotion(metro2, 'z', 17.16, 2.1, 48, 9.5, 4.2);

      const mrtsTrain = createEMUTrain(0x0284c7);
      layers.suburbanMrts.add(mrtsTrain);
      addTrainMotion(mrtsTrain, 'x', 9.66, 22.6, 48, 3.0, 4.0);

      const srTrain = createEMUTrain(0xca8a04);
      layers.suburbanMrts.add(srTrain);
      addTrainMotion(srTrain, 'x', 0.76, 5.2, 48, 7.2, 4.4);

      const bus1 = createMTCBus(0xdc2626);
      layers.roadMtc.add(bus1);
      addBusBayMotion(bus1, 2, -16.5, 0.5, 'x');

      const bus2 = createMTCBus(0x2563eb);
      layers.roadMtc.add(bus2);
      addBusBayMotion(bus2, 11, -16.5, 7.2, 'x');

      // City Context: St. Thomas Mount hillock hint + Chennai mid-rises + palms + streetlamps
      const hillMat = trackMat(
        new THREE.MeshStandardMaterial({ color: 0x3f6236, roughness: 0.92 })
      );
      const hill = new THREE.Mesh(trackGeo(new THREE.ConeGeometry(24, 15, 7)), hillMat);
      hill.position.set(-44, 7.0, 42);
      hill.scale.set(1.25, 0.78, 1.0);
      hill.receiveShadow = true;
      hill.castShadow = true;
      layers.cityContext.add(hill);

      addCityContextBuildings(layers.cityContext, mats, [
        [-42, -38, 14, 16, 12],
        [-22, -44, 16, 21, 13],
        [28, -42, 18, 24, 14],
        [48, -36, 14, 15, 12],
        [44, 42, 16, 20, 14],
        [24, 46, 15, 17, 12],
        [-24, 45, 14, 14, 11],
      ]);

      addStreetlamps(layers.roadMtc, mats, [
        [-38, -20.5, 0],
        [-18, -20.5, 0],
        [22, -20.5, 0],
        [42, -20.5, 0],
        [-30, -8.0, Math.PI],
        [18, -8.0, Math.PI],
      ]);

      addFoliageInstanced(
        layers.cityContext,
        [
          [-34, -27],
          [-24, -27],
          [24, -27],
          [34, -27],
          [-16, -27],
          [16, 36],
          [-16, 36],
        ],
        [
          [-48, -18],
          [46, -24],
          [38, 18],
          [-36, 18],
          [-32, 36],
          [34, 34],
        ]
      );
    }

    function buildGuindy(hubRoot, layers, mats) {
      const { THREE } = runtime;

      // Ground: GST Road (Z-axis at x = -2) + Elevated Road Flyover (+6.2m)
      addRoadStrip(layers.roadMtc, mats, { axis: 'z', x: -2, z: 0, length: 128, width: 12.5 });
      const zebra = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(12.5, 4.2)), mats.crosswalk);
      zebra.rotation.x = -Math.PI * 0.5;
      zebra.position.set(-2, 0.06, -18);
      layers.roadMtc.add(zebra);

      // GST Road Flyover (center deck + ramps)
      addViaduct(layers.roadMtc, mats, {
        axis: 'z',
        posCoord: 1.5,
        y: 6.2,
        length: 76,
        width: 7.4,
        pierSpacing: 19,
      });
      // North & South flyover ramps
      for (const side of [-1, 1]) {
        const ramp = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(7.2, 0.7, 22)), mats.concrete);
        ramp.position.set(1.5, 3.05, side * 48);
        ramp.rotation.x = side * 0.28;
        ramp.castShadow = true;
        ramp.receiveShadow = true;
        layers.roadMtc.add(ramp);
      }

      // MTC Guindy Industrial Estate Bus Terminus (west plaza x = -32..-15)
      const busPad = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(28, 11)), mats.busBay);
      busPad.rotation.x = -Math.PI * 0.5;
      busPad.rotation.z = Math.PI * 0.5;
      busPad.position.set(-24, 0.05, 0);
      busPad.receiveShadow = true;
      layers.roadMtc.add(busPad);

      const mtcRoof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(5.5, 0.25, 24)), mats.canopyMetal);
      mtcRoof.position.set(-29.5, 3.6, 0);
      mtcRoof.castShadow = true;
      layers.roadMtc.add(mtcRoof);

      // At-Grade (+0.5m): Guindy Suburban Station (east side x = 18..31)
      addTracksAndOHE(layers.suburbanMrts, mats, {
        axis: 'z',
        y: 0.5,
        length: 126,
        trackOffsets: [16.5, 19.7, 25.1, 28.3],
        ballasted: true,
        includeOHE: true,
      });
      addStationCanopy(layers.suburbanMrts, mats, {
        axis: 'z',
        x: 22.4,
        z: 0,
        y: 0.5,
        length: 36,
        width: 5.0,
        height: 4.5,
        arch: false,
        accentColor: 0xf59e0b,
      });

      // Elevated (+12.5m): CMRL Blue Line Metro Viaduct & Station (west-central x = -12)
      addViaduct(layers.metro, mats, {
        axis: 'z',
        posCoord: -12,
        y: 12.5,
        length: 126,
        width: 9.0,
        pierSpacing: 18,
        accentColor: 0x0284c7,
      });
      addTracksAndOHE(layers.metro, mats, {
        axis: 'z',
        y: 12.5,
        length: 124,
        trackOffsets: [-14.1, -9.9],
        ballasted: false,
        includeOHE: false,
      });
      addStationCanopy(layers.metro, mats, {
        axis: 'z',
        x: -12,
        z: 0,
        y: 12.5,
        length: 38,
        width: 10.6,
        height: 5.4,
        arch: true,
        accentColor: 0x0284c7,
        enclosedGlass: true,
      });

      // Elevated Glazed Skybridge linking CMRL Metro Concourse <-> Suburban <-> MTC Bus Terminus
      addEscalatorSkywalkTower(layers.metro, mats, -20.5, 0, 12.5);
      addEscalatorSkywalkTower(layers.metro, mats, 12.5, 0, 9.2);
      addGlazedSkybridge(layers.metro, mats, -20.5, 0, -12, 0, 8.8, 3.6);
      addGlazedSkybridge(layers.metro, mats, -12, 0, 22.4, 0, 8.8, 3.8);

      // Animated Rolling Stock
      const blueMetro1 = createMetroTrain(0x0284c7);
      layers.metro.add(blueMetro1);
      addTrainMotion(blueMetro1, 'z', 12.66, -14.1, 48, 1.0, 4.2);

      const blueMetro2 = createMetroTrain(0x0284c7);
      layers.metro.add(blueMetro2);
      addTrainMotion(blueMetro2, 'z', 12.66, -9.9, 48, 8.8, 4.2);

      const suburbanTrain = createEMUTrain(0xd97706);
      layers.suburbanMrts.add(suburbanTrain);
      addTrainMotion(suburbanTrain, 'z', 0.66, 19.7, 48, 4.5, 4.2);

      const mtcBus1 = createMTCBus(0xdc2626);
      layers.roadMtc.add(mtcBus1);
      addBusBayMotion(mtcBus1, -4, -10.5, 1.2, 'z');

      const mtcBus2 = createMTCBus(0x0284c7);
      layers.roadMtc.add(mtcBus2);
      addBusBayMotion(mtcBus2, 6, -10.5, 8.0, 'z');

      // City Context: Guindy Industrial Estate mid-rises + greenery
      addCityContextBuildings(layers.cityContext, mats, [
        [-45, -36, 16, 22, 15],
        [-46, 32, 18, 25, 16],
        [-42, 4, 14, 16, 14],
        [44, -34, 16, 19, 14],
        [45, 28, 16, 22, 15],
        [44, 0, 14, 15, 14],
      ]);

      addStreetlamps(layers.roadMtc, mats, [
        [-9, -38, 0],
        [-9, -18, 0],
        [-9, 18, 0],
        [-9, 38, 0],
        [9, -28, Math.PI],
        [9, 28, Math.PI],
      ]);

      addFoliageInstanced(
        layers.cityContext,
        [
          [-34, -22],
          [-34, 22],
          [-22, -28],
          [-22, 28],
          [34, -22],
          [34, 22],
        ],
        [
          [-36, -42],
          [-36, 42],
          [36, -44],
          [36, 44],
          [-16, -44],
          [-16, 44],
        ]
      );
    }

    function buildChennaiCentral(hubRoot, layers, mats) {
      const { THREE } = runtime;

      // Poonamallee High Road (EVR Periyar Salai) along X-axis at z = -40
      addRoadStrip(layers.roadMtc, mats, { axis: 'x', x: 0, z: -42, length: 128, width: 12.0 });
      const busPad = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(30, 7)), mats.busBay);
      busPad.rotation.x = -Math.PI * 0.5;
      busPad.position.set(16, 0.05, -33.5);
      layers.roadMtc.add(busPad);

      // Iconic Chennai Central Red-Brick Indo-Saracenic Facade + Clock Tower (z = -8..4)
      const heritage = new THREE.Group();
      const mainWing = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(46, 11.5, 9.5)), mats.brick);
      mainWing.position.set(-4, 5.75, -4);
      mainWing.castShadow = true;
      mainWing.receiveShadow = true;
      heritage.add(mainWing);

      // White lime-plaster cornice & arched portico colonnade
      const cornice = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(47, 0.85, 10.2)), mats.creamTrim);
      cornice.position.set(-4, 11.7, -4);
      heritage.add(cornice);

      const portico = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(16, 7.2, 4.2)), mats.brick);
      portico.position.set(-4, 3.6, -10.5);
      portico.castShadow = true;
      heritage.add(portico);

      // Colonnade pillars along front
      for (let px = -24; px <= 16; px += 4) {
        const pil = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.65, 11.2, 0.65)), mats.creamTrim);
        pil.position.set(px, 5.6, -8.9);
        heritage.add(pil);
      }

      // Grand Central Clock Tower
      const tower = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(6.8, 22, 6.8)), mats.brick);
      tower.position.set(-4, 11, -4.5);
      tower.castShadow = true;
      heritage.add(tower);

      const spire = new THREE.Mesh(trackGeo(new THREE.ConeGeometry(4.2, 6.2, 4)), mats.creamTrim);
      spire.position.set(-4, 25.0, -4.5);
      spire.rotation.y = Math.PI * 0.25;
      spire.castShadow = true;
      heritage.add(spire);

      // Illuminated Clock Face
      const clockMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0xfffbeb,
          emissive: 0xfde68a,
          emissiveIntensity: 0.45,
        })
      );
      runtime.nightEmissives.push({ mat: clockMat, min: 0.15, max: 1.9 });
      const clockFace = new THREE.Mesh(trackGeo(new THREE.CylinderGeometry(1.45, 1.45, 0.25, 20)), clockMat);
      clockFace.rotation.x = Math.PI * 0.5;
      clockFace.position.set(-4, 18.2, -7.95);
      heritage.add(clockFace);

      // Twin Corner Turret Domes
      for (const tx of [-25, 17]) {
        const turret = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(4.5, 15.5, 4.5)), mats.brick);
        turret.position.set(tx, 7.75, -4);
        turret.castShadow = true;
        heritage.add(turret);

        const dome = new THREE.Mesh(trackGeo(new THREE.SphereGeometry(2.3, 16, 12)), mats.creamTrim);
        dome.position.set(tx, 16.0, -4);
        heritage.add(dome);
      }

      layers.suburbanMrts.add(heritage);

      // Multi-Platform Suburban Terminus Train Sheds (z = 4..58)
      const trackXs = [-21, -17, -9, -5, 3, 7];
      const shedGroup = new THREE.Group();
      for (const tx of [-19, -7, 5]) {
        const vault = new THREE.Mesh(
          trackGeo(new THREE.CylinderGeometry(5.8, 5.8, 48, 18, 1, true, -Math.PI * 0.38, Math.PI * 0.76)),
          mats.canopyMetalDouble
        );
        vault.rotation.x = Math.PI * 0.5;
        vault.position.set(tx, 5.2, 29);
        vault.castShadow = true;
        shedGroup.add(vault);
      }
      layers.suburbanMrts.add(shedGroup);

      // Partial track length inside terminus
      const termRailGroup = new THREE.Group();
      const bal = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(34, 0.42, 54)), mats.ballast);
      bal.position.set(-7, 0.21, 31);
      bal.receiveShadow = true;
      termRailGroup.add(bal);
      for (const tx of trackXs) {
        for (const rx of [-0.72, 0.72]) {
          const r = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.09, 0.14, 54)), mats.railSteel);
          r.position.set(tx + rx, 0.52, 31);
          termRailGroup.add(r);
        }
        // Buffer stop
        const buf = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(1.9, 0.85, 0.7)), mats.darkSteel);
        buf.position.set(tx, 0.85, 4.5);
        termRailGroup.add(buf);
      }
      layers.suburbanMrts.add(termRailGroup);

      // Elevated MRTS Park Town Viaduct (+9.5m along east edge x = 35)
      addViaduct(layers.suburbanMrts, mats, {
        axis: 'z',
        posCoord: 35,
        y: 9.5,
        length: 126,
        width: 8.6,
        pierSpacing: 18,
        accentColor: 0x38bdf8,
      });
      addTracksAndOHE(layers.suburbanMrts, mats, {
        axis: 'z',
        y: 9.5,
        length: 124,
        trackOffsets: [33.1, 36.9],
        ballasted: false,
        includeOHE: true,
        oheWidth: 7.4,
      });
      addStationCanopy(layers.suburbanMrts, mats, {
        axis: 'z',
        x: 35,
        z: 4,
        y: 9.5,
        length: 30,
        width: 9.2,
        height: 4.8,
        arch: true,
        accentColor: 0x38bdf8,
      });

      // Sunlit Cutaway Underground CMRL Metro Concourse Entrance Plaza (z = -24, y = -7.5m)
      const cutaway = new THREE.Group();
      const pitFloor = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(52, 0.6, 14)), mats.platform);
      pitFloor.position.set(-4, -7.8, -23);
      pitFloor.receiveShadow = true;
      cutaway.add(pitFloor);

      // Cutaway retaining walls (north, south, east, west)
      for (const wz of [-30.2, -15.8]) {
        const wall = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(52, 7.8, 0.6)), mats.concreteDark);
        wall.position.set(-4, -3.9, wz);
        wall.receiveShadow = true;
        cutaway.add(wall);
      }
      for (const wx of [-30.0, 22.0]) {
        const endWall = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(0.6, 7.8, 14.4)), mats.concreteDark);
        endWall.position.set(wx, -3.9, -23);
        endWall.receiveShadow = true;
        cutaway.add(endWall);
      }

      // Descending illuminated escalator truss from ground entrance down to Metro concourse
      const metroEscMat = trackMat(
        new THREE.MeshStandardMaterial({
          color: 0x38bdf8,
          emissive: 0x0284c7,
          emissiveIntensity: 0.45,
          roughness: 0.25,
        })
      );
      runtime.nightEmissives.push({ mat: metroEscMat, min: 0.2, max: 1.6 });
      const escRamp = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(13.5, 0.5, 2.8)), metroEscMat);
      escRamp.position.set(-14, -3.7, -23);
      escRamp.rotation.z = 0.55;
      cutaway.add(escRamp);

      // Skylight glass pavilion over Metro entrance escalators
      const skyPav = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(22, 3.6, 9)), mats.glass);
      skyPav.position.set(-16, 1.8, -23);
      cutaway.add(skyPav);

      const skyRoof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(23.2, 0.25, 10)), mats.canopyMetal);
      skyRoof.position.set(-16, 3.7, -23);
      skyRoof.castShadow = true;
      cutaway.add(skyRoof);

      const underLight = new THREE.PointLight(0xbae6fd, 0, 32, 1.4);
      underLight.position.set(-4, -2.5, -23);
      cutaway.add(underLight);
      runtime.nightLights.push({ light: underLight, base: 26 });

      // Subterranean tracks inside cutaway
      for (const rz of [-25.2, -20.8]) {
        for (const roff of [-0.7, 0.7]) {
          const r = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(50, 0.12, 0.09)), mats.railSteel);
          r.position.set(-4, -7.42, rz + roff);
          cutaway.add(r);
        }
      }
      layers.metro.add(cutaway);

      // Animated Rolling Stock
      const underMetro = createMetroTrain(0x0284c7);
      layers.metro.add(underMetro);
      addTrainMotion(underMetro, 'x', -7.36, -20.8, 22, 1.0, 4.0);

      const mrtsTrain = createEMUTrain(0x0284c7);
      layers.suburbanMrts.add(mrtsTrain);
      addTrainMotion(mrtsTrain, 'z', 9.66, 33.1, 48, 3.5, 4.2);

      const srSubTrain = createEMUTrain(0xca8a04);
      layers.suburbanMrts.add(srSubTrain);
      srSubTrain.rotation.y = Math.PI * 0.5;
      runtime.animators.push((elapsed) => {
        const u = (Math.sin(elapsed * 0.45) + 1) * 0.5;
        srSubTrain.position.set(-17, 0.66, 22 + u * 22);
      });

      const bus1 = createMTCBus(0xdc2626);
      layers.roadMtc.add(bus1);
      addBusBayMotion(bus1, 14, -39.5, 2.0, 'x');

      // City Context: Park Town buildings + palms + streetlamps
      addCityContextBuildings(layers.cityContext, mats, [
        [-48, -14, 15, 18, 16],
        [-48, 20, 16, 20, 18],
        [52, -16, 14, 19, 14],
        [52, 22, 15, 22, 16],
        [-44, -56, 16, 16, 12],
        [44, -56, 16, 18, 12],
      ]);

      addStreetlamps(layers.roadMtc, mats, [
        [-42, -49, 0],
        [-16, -49, 0],
        [12, -49, 0],
        [42, -49, 0],
        [-30, -35, Math.PI],
        [28, -35, Math.PI],
      ]);

      addFoliageInstanced(
        layers.cityContext,
        [
          [-34, -32],
          [-28, -32],
          [32, -32],
          [-34, -52],
          [34, -52],
        ],
        [
          [-40, -24],
          [24, -18],
          [-36, 40],
          [50, 44],
        ]
      );
    }

    function buildKoyambeduCmbt(hubRoot, layers, mats) {
      const { THREE } = runtime;

      // Ground: 100-Ft Jawaharlal Nehru Inner Ring Road (Z-axis at x = 4)
      addRoadStrip(layers.roadMtc, mats, { axis: 'z', x: 4, z: 0, length: 128, width: 14.0 });
      const zebra = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(14.0, 4.2)), mats.crosswalk);
      zebra.rotation.x = -Math.PI * 0.5;
      zebra.position.set(4, 0.06, -18);
      layers.roadMtc.add(zebra);

      // Level 1 (+6.8m): 100-Ft Inner Ring Road Flyover + ramps
      addViaduct(layers.roadMtc, mats, {
        axis: 'z',
        posCoord: 4.5,
        y: 6.8,
        length: 74,
        width: 8.0,
        pierSpacing: 18.5,
      });
      for (const side of [-1, 1]) {
        const ramp = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(7.8, 0.75, 22)), mats.concrete);
        ramp.position.set(4.5, 3.35, side * 47.5);
        ramp.rotation.x = side * 0.3;
        ramp.castShadow = true;
        ramp.receiveShadow = true;
        layers.roadMtc.add(ramp);
      }

      // Ground (west side x = -34..-8): CMBT Iconic 3-Finger Bus Terminus Concourse
      const plazaMat = trackMat(
        new THREE.MeshStandardMaterial({
          map: runtime.textures.asphalt,
          roughness: 0.9,
          metalness: 0.04,
        })
      );
      const busYard = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(34, 62)), plazaMat);
      busYard.rotation.x = -Math.PI * 0.5;
      busYard.position.set(-22, 0.04, 0);
      busYard.receiveShadow = true;
      layers.roadMtc.add(busYard);

      // CMBT Headhouse Concourse + 3 Finger Boarding Platforms
      const headhouse = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(8.5, 6.2, 48)), mats.concrete);
      headhouse.position.set(-10.5, 3.1, 0);
      headhouse.castShadow = true;
      headhouse.receiveShadow = true;
      layers.roadMtc.add(headhouse);

      const headRoof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(10.0, 0.5, 50)), mats.canopyMetal);
      headRoof.position.set(-10.5, 6.45, 0);
      headRoof.castShadow = true;
      layers.roadMtc.add(headRoof);

      const headStripe = new THREE.Mesh(
        trackGeo(new THREE.BoxGeometry(0.35, 0.65, 48.2)),
        trackMat(new THREE.MeshStandardMaterial({ color: 0xef4444, roughness: 0.4 }))
      );
      headStripe.position.set(-6.15, 5.6, 0);
      layers.roadMtc.add(headStripe);

      for (const fz of [-16, 0, 16]) {
        const fingerPad = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(22, 0.45, 5.0)), mats.platform);
        fingerPad.position.set(-25, 0.23, fz);
        fingerPad.receiveShadow = true;
        layers.roadMtc.add(fingerPad);

        const fingerCanopy = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(22.6, 0.28, 6.2)), mats.canopyMetal);
        fingerCanopy.position.set(-25, 4.1, fz);
        fingerCanopy.castShadow = true;
        layers.roadMtc.add(fingerCanopy);

        for (const px of [-33, -25, -17]) {
          const col = new THREE.Mesh(trackGeo(new THREE.CylinderGeometry(0.22, 0.24, 3.8, 8)), mats.steel);
          col.position.set(px, 2.1, fz);
          col.castShadow = true;
          layers.roadMtc.add(col);
        }

        const bayMark = new THREE.Mesh(trackGeo(new THREE.PlaneGeometry(18, 4.2)), mats.busBay);
        bayMark.rotation.x = -Math.PI * 0.5;
        bayMark.position.set(-25, 0.06, fz + 5.2);
        layers.roadMtc.add(bayMark);
      }

      // Glazed Pedestrian Skywalk (+9.4m) bridging CMBT Concourse to Elevated Metro Station
      const skywalkFloor = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(30, 0.5, 4.2)), mats.concrete);
      skywalkFloor.position.set(5, 9.4, -2);
      skywalkFloor.castShadow = true;
      layers.suburbanMrts.add(skywalkFloor);

      const skywalkGlass = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(29.6, 3.0, 4.0)), mats.glass);
      skywalkGlass.position.set(5, 11.15, -2);
      layers.suburbanMrts.add(skywalkGlass);

      const skywalkRoof = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(30.4, 0.25, 4.6)), mats.canopyMetal);
      skywalkRoof.position.set(5, 12.75, -2);
      skywalkRoof.castShadow = true;
      layers.suburbanMrts.add(skywalkRoof);

      // Level 2 (+14.5m): CMRL Green Line Koyambedu Elevated Metro Station (east side x = 20)
      addViaduct(layers.metro, mats, {
        axis: 'z',
        posCoord: 20,
        y: 14.5,
        length: 126,
        width: 9.2,
        pierSpacing: 18,
        accentColor: 0x10b981,
      });
      addTracksAndOHE(layers.metro, mats, {
        axis: 'z',
        y: 14.5,
        length: 124,
        trackOffsets: [17.9, 22.1],
        ballasted: false,
        includeOHE: false,
      });
      addStationCanopy(layers.metro, mats, {
        axis: 'z',
        x: 20,
        z: 0,
        y: 14.5,
        length: 40,
        width: 11.2,
        height: 5.6,
        arch: true,
        accentColor: 0x10b981,
        enclosedGlass: true,
      });

      // Animated Rolling Stock: 2 CMRL Green Line Trains + 3 MTC/SETC Coaches
      const metro1 = createMetroTrain(0x10b981);
      layers.metro.add(metro1);
      addTrainMotion(metro1, 'z', 14.66, 17.9, 48, 1.2, 4.2);

      const metro2 = createMetroTrain(0x10b981);
      layers.metro.add(metro2);
      addTrainMotion(metro2, 'z', 14.66, 22.1, 48, 8.8, 4.2);

      const bus1 = createMTCBus(0xdc2626);
      layers.roadMtc.add(bus1);
      addBusBayMotion(bus1, -24, -10.8, 0.8, 'x');

      const bus2 = createMTCBus(0x2563eb);
      layers.roadMtc.add(bus2);
      addBusBayMotion(bus2, -24, 5.2, 5.4, 'x');

      const bus3 = createMTCBus(0x059669);
      layers.roadMtc.add(bus3);
      addBusBayMotion(bus3, -24, 21.2, 9.6, 'x');

      // City Context: Koyambedu commercial blocks, streetlamps & tropical palms
      addCityContextBuildings(layers.cityContext, mats, [
        [-48, -32, 16, 20, 14],
        [-48, 4, 15, 18, 16],
        [-48, 36, 16, 22, 14],
        [44, -34, 16, 24, 15],
        [46, 2, 18, 28, 16],
        [44, 38, 16, 20, 14],
      ]);

      addStreetlamps(layers.roadMtc, mats, [
        [-3.5, -36, Math.PI * 0.5],
        [-3.5, -12, Math.PI * 0.5],
        [-3.5, 14, Math.PI * 0.5],
        [-3.5, 38, Math.PI * 0.5],
        [11.5, -24, -Math.PI * 0.5],
        [11.5, 24, -Math.PI * 0.5],
      ]);

      addFoliageInstanced(
        layers.cityContext,
        [
          [-38, -28],
          [-38, 28],
          [32, -26],
          [32, 26],
          [14, -38],
          [14, 38],
        ],
        [
          [-40, -10],
          [-40, 10],
          [34, -8],
          [34, 10],
        ]
      );
    }

    function buildActiveHub() {
      if (!runtime.scene || !runtime.THREE) return;
      const { THREE } = runtime;
      clearHubScene();

      const hubRoot = new THREE.Group();
      const mats = makeSharedMaterials();
      const cutout =
        state.hubId === 'chennai_central'
          ? { minX: -30, maxX: 22, minZ: -30, maxZ: -16 }
          : null;
      addBaseDioramaPlinth(hubRoot, mats, cutout);

      const layers = {
        metro: new THREE.Group(),
        suburbanMrts: new THREE.Group(),
        roadMtc: new THREE.Group(),
        cityContext: new THREE.Group(),
      };
      for (const [k, grp] of Object.entries(layers)) {
        grp.visible = Boolean(state.layers[k]);
        hubRoot.add(grp);
      }

      if (state.hubId === 'guindy') {
        buildGuindy(hubRoot, layers, mats);
      } else if (state.hubId === 'chennai_central') {
        buildChennaiCentral(hubRoot, layers, mats);
      } else if (state.hubId === 'koyambedu_cmbt') {
        buildKoyambeduCmbt(hubRoot, layers, mats);
      } else {
        buildStThomasMount(hubRoot, layers, mats);
      }

      runtime.hubRoot = hubRoot;
      runtime.layerGroups = layers;
      runtime.scene.add(hubRoot);
      applyLightingNow(state.lighting);
    }

    function renderFallback(reason) {
      loadingEl.remove();
      const fb = document.createElement('div');
      fb.className = 'aster-hub3d-fallback';
      const h4 = document.createElement('h4');
      h4.textContent = '3D Multimodal Hub Diorama Unavailable';
      const p = document.createElement('p');
      p.textContent =
        reason ||
        'WebGL or 3D studio modules could not be initialized in this browser context. Switch back to the 2D Map to continue exploring.';
      fb.append(h4, p);
      canvasWrapEl.replaceChildren(fb);
    }

    function checkWebGLAvailable() {
      try {
        const testCanvas = document.createElement('canvas');
        const gl =
          testCanvas.getContext('webgl2') ||
          testCanvas.getContext('webgl') ||
          testCanvas.getContext('experimental-webgl');
        return Boolean(gl);
      } catch (_) {
        return false;
      }
    }

    async function init() {
      if (!checkWebGLAvailable()) {
        renderFallback('WebGL hardware acceleration is disabled or unsupported in this browser.');
        return;
      }

      try {
        const { THREE, OrbitControls, RoomEnvironment } = await loadThreeModules();
        if (state.destroyed) return;

        runtime.THREE = THREE;
        const w = Math.max(1, canvasWrapEl.clientWidth || containerEl.clientWidth || 640);
        const h = Math.max(1, canvasWrapEl.clientHeight || containerEl.clientHeight || 420);

        const renderer = new THREE.WebGLRenderer({
          antialias: true,
          preserveDrawingBuffer: true,
          powerPreference: 'high-performance',
        });
        renderer.setPixelRatio(Math.min(global.devicePixelRatio || 1, 2));
        renderer.setSize(w, h, false);
        renderer.outputColorSpace = THREE.SRGBColorSpace;
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.15;
        renderer.shadowMap.enabled = true;
        renderer.shadowMap.type = THREE.PCFSoftShadowMap;
        canvasWrapEl.appendChild(renderer.domElement);
        runtime.renderer = renderer;

        const scene = new THREE.Scene();
        runtime.scene = scene;

        const pmrem = new THREE.PMREMGenerator(renderer);
        const envTex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
        pmrem.dispose();
        scene.environment = envTex;
        runtime.envTex = envTex;

        const camera = new THREE.PerspectiveCamera(42, w / h, 0.5, 700);
        runtime.camera = camera;

        const controls = new OrbitControls(camera, renderer.domElement);
        controls.enableDamping = true;
        controls.dampingFactor = 0.065;
        controls.maxPolarAngle = Math.PI * 0.58;
        controls.minDistance = 12;
        controls.maxDistance = 165;
        controls.addEventListener('start', () => {
          runtime.tween = null;
        });
        runtime.controls = controls;

        const skyMesh = createSkyDome(THREE);
        scene.add(skyMesh);
        runtime.skyMesh = skyMesh;

        const hemiLight = new THREE.HemisphereLight(0xffd6a8, 0x3b3342, 0.85);
        scene.add(hemiLight);
        runtime.hemiLight = hemiLight;

        const sunLight = new THREE.DirectionalLight(0xffb469, 3.1);
        sunLight.castShadow = true;
        sunLight.shadow.mapSize.set(2048, 2048);
        sunLight.shadow.camera.near = 10;
        sunLight.shadow.camera.far = 220;
        sunLight.shadow.camera.left = -76;
        sunLight.shadow.camera.right = 76;
        sunLight.shadow.camera.top = 76;
        sunLight.shadow.camera.bottom = -76;
        sunLight.shadow.bias = -0.0004;
        sunLight.shadow.normalBias = 0.025;
        scene.add(sunLight);
        runtime.sunLight = sunLight;

        runtime.textures = createTextures(THREE, renderer.capabilities.getMaxAnisotropy());

        buildActiveHub();
        setCameraImmediateOrTween(state.cameraView, true);

        if (typeof ResizeObserver !== 'undefined') {
          runtime.resizeObserver = new ResizeObserver(() => api.resize());
          runtime.resizeObserver.observe(containerEl);
        }

        state.ready = true;
        loadingEl.remove();

        runtime.lastTs = performance.now();
        const tick = (now) => {
          if (state.destroyed) return;
          runtime.rafId = global.requestAnimationFrame(tick);

          const dt = Math.min(0.05, Math.max(0.001, (now - runtime.lastTs) / 1000));
          runtime.lastTs = now;

          if (state.animated) {
            runtime.elapsed += dt;
            for (const fn of runtime.animators) {
              fn(runtime.elapsed);
            }
          }

          if (runtime.tween) {
            const tw = runtime.tween;
            tw.t = Math.min(1, tw.t + dt / tw.duration);
            const ease = tw.t < 0.5 ? 4 * tw.t * tw.t * tw.t : 1 - Math.pow(-2 * tw.t + 2, 3) / 2;
            camera.position.lerpVectors(tw.startPos, tw.endPos, ease);
            controls.target.lerpVectors(tw.startTarget, tw.endTarget, ease);
            if (tw.t >= 1) {
              runtime.tween = null;
            }
          }

          controls.update();
          if (camera.position.y < 1.8) camera.position.y = 1.8;
          renderer.render(scene, camera);
        };
        runtime.rafId = global.requestAnimationFrame(tick);
      } catch (err) {
        if (!state.destroyed) {
          renderFallback('3D engine modules could not be loaded (check network or WebGL support).');
        }
      }
    }

    fetchLiveBuses();
    runtime.liveIntervalId = global.setInterval(fetchLiveBuses, 30000);

    const api = {
      readyPromise: init(),
      setHub(hubId) {
        if (!HUB_METADATA[hubId] || state.destroyed) return;
        state.hubId = hubId;
        state.cameraView = 'hero';
        updateHudButtons();
        renderRealData();
        fetchLiveBuses();
        if (state.ready) {
          buildActiveHub();
          setCameraImmediateOrTween('hero', false);
        }
      },
      updateStops(stops) {
        if (state.destroyed) return;
        state.stops = Array.isArray(stops) && stops.length > 0 ? stops : null;
        renderRealData();
      },
      setLighting(preset) {
        if (!LIGHTING_PRESETS[preset] || state.destroyed) return;
        state.lighting = preset;
        updateHudButtons();
        if (state.ready) {
          applyLightingNow(preset);
        }
      },
      setCameraView(viewId) {
        if (!['hero', 'platform', 'top', 'street'].includes(viewId) || state.destroyed) return;
        state.cameraView = viewId;
        updateHudButtons();
        if (state.ready) {
          setCameraImmediateOrTween(viewId, false);
        }
      },
      setAnimated(bool) {
        if (state.destroyed) return;
        state.animated = Boolean(bool);
        updateHudButtons();
      },
      resize() {
        if (!state.ready || state.destroyed || !runtime.renderer || !runtime.camera) return;
        const w = Math.max(1, canvasWrapEl.clientWidth || containerEl.clientWidth || 640);
        const h = Math.max(1, canvasWrapEl.clientHeight || containerEl.clientHeight || 420);
        runtime.camera.aspect = w / h;
        runtime.camera.updateProjectionMatrix();
        runtime.renderer.setSize(w, h, false);
      },
      destroy() {
        if (state.destroyed) return;
        state.destroyed = true;
        if (runtime.liveIntervalId) {
          global.clearInterval(runtime.liveIntervalId);
          runtime.liveIntervalId = 0;
        }
        if (runtime.rafId) {
          global.cancelAnimationFrame(runtime.rafId);
        }
        if (runtime.resizeObserver) {
          runtime.resizeObserver.disconnect();
        }
        clearHubScene();
        if (runtime.skyMesh) {
          runtime.skyMesh.geometry.dispose();
          runtime.skyMesh.material.dispose();
        }
        if (runtime.textures) {
          runtime.textures.disposeAll();
        }
        if (runtime.envTex) {
          runtime.envTex.dispose();
        }
        if (runtime.controls) {
          runtime.controls.dispose();
        }
        if (runtime.renderer) {
          runtime.renderer.dispose();
        }
        rootEl.remove();
      },
    };

    return api;
  }

  let activeController = null;

  global.AsterHub3D = {
    mount(containerEl, options) {
      if (!containerEl) return null;
      if (activeController) {
        activeController.destroy();
        activeController = null;
      }
      activeController = createHubController(containerEl, options || {});
      return activeController.readyPromise;
    },
    setHub(hubId) {
      if (activeController) activeController.setHub(hubId);
    },
    updateStops(stops) {
      if (activeController) activeController.updateStops(stops);
    },
    setLighting(preset) {
      if (activeController) activeController.setLighting(preset);
    },
    setCameraView(viewId) {
      if (activeController) activeController.setCameraView(viewId);
    },
    setAnimated(bool) {
      if (activeController) activeController.setAnimated(bool);
    },
    resize() {
      if (activeController) activeController.resize();
    },
    destroy() {
      if (activeController) {
        activeController.destroy();
        activeController = null;
      }
    },
  };
})(typeof window !== 'undefined' ? window : globalThis);
