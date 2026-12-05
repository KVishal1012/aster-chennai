const workspaceViews = {
  wards:[['wards','All wards'],['compare','Compare two wards']],
  transit:[['timetable','Find Line / Station']],
  planning:[['insights','Planning experiments']],
  data:[['operators','By Mode & Outer CMA'],['receipts','Sources & Quarantine']]
};
function showPanel(name) {
  for (const panel of ['wards','compare','timetable','insights','operators','receipts']) {
    document.getElementById(`tab-${panel}`).style.display = panel === name ? (name === 'timetable' ? 'flex' : 'block') : 'none';
  }
  document.querySelectorAll('#workspaceSubnav button').forEach(b => b.setAttribute('aria-pressed',String(b.dataset.panel === name)));
  if (name === 'compare') {
    if (selectedWardNo != null) document.getElementById('compareWardA').value = String(selectedWardNo);
    loadCompare();
  }
  if (name === 'insights' && !insightsLoaded) loadInsights();
}
function showWorkspace(name) {
  document.querySelectorAll('[data-workspace]').forEach(b => { b.classList.toggle('active',b.dataset.workspace===name); b.setAttribute('aria-pressed',String(b.dataset.workspace===name)); });
  const nav = document.getElementById('workspaceSubnav');
  nav.innerHTML = workspaceViews[name].map(([id,label]) => `<button data-panel="${id}" aria-pressed="false">${label}</button>`).join('');
  nav.hidden = ['transit','planning'].includes(name);
  nav.querySelectorAll('button').forEach(b => b.onclick=()=>showPanel(b.dataset.panel));
  showPanel(workspaceViews[name][0][0]);
}
document.querySelectorAll('[data-workspace]').forEach(b => b.onclick=()=>showWorkspace(b.dataset.workspace));
const ttPanel = document.getElementById('tab-timetable');
ttPanel.style.flexDirection='column';
const findBar = ttPanel.querySelector('.toolbar');
const journeyBar = ttPanel.querySelector('.note-form');
const examples = document.getElementById('ttExampleChips');
const transitNav = document.createElement('div'); transitNav.className='segmented';
transitNav.innerHTML = '<button data-view="find" aria-pressed="true">Find Line / Station</button><button data-view="journey" aria-pressed="false">Plan Journey</button><button data-view="now" aria-pressed="false">Departing Now (IST)</button>';
ttPanel.prepend(transitNav);
let transitView = 'find';
function selectTransitView(view) {
  transitView=view;
  ++transitRequestId;
  transitNav.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===view)));
  findBar.hidden=view==='journey'; journeyBar.hidden=view!=='journey'; examples.hidden=view!=='find';
  document.getElementById('ttSearchBtn').hidden=view!=='find'; document.getElementById('ttNowBtn').hidden=view!=='now';
  document.getElementById('ttDaySel').hidden=view==='now';
  document.getElementById('ttResults').innerHTML='';
  document.getElementById('ttStatus').textContent=view==='journey' ? 'Choose an origin and destination. Results use scheduled service, not vehicle observations.' : view==='now' ? 'Scheduled departures in the next 30 minutes, India Standard Time.' : 'Search a line, station, stop code, or neighbourhood.';
  if(view==='now') runDepartingNowBoard();
}
transitNav.querySelectorAll('button').forEach(b=>b.onclick=()=>selectTransitView(b.dataset.view));
document.getElementById('ttQuery').addEventListener('keydown',e=>{ if(e.key==='Enter'&&transitView==='now') { e.stopImmediatePropagation(); runDepartingNowBoard(); } },true);
selectTransitView('find');
// Keep planning tools in focused sub-views without changing their data contracts.
const insights = document.getElementById('tab-insights');
const insightGroups=[]; let group=null;
for(const child of [...insights.children]) {
  if(child.tagName==='H4') { group=document.createElement('section'); insightGroups.push(group); }
  if(group) group.appendChild(child);
}
const planningNav=document.createElement('div'); planningNav.className='segmented';
const planningLabels=['Feeders','Phase 2','Walksheds','Live Traffic','RWA Notes'];
insightGroups.forEach((section,i)=>{ section.hidden=i!==0; insights.appendChild(section); const b=document.createElement('button'); b.textContent=planningLabels[i]; b.setAttribute('aria-pressed',String(i===0)); b.onclick=()=>{insightGroups.forEach((s,j)=>s.hidden=i!==j); [...planningNav.children].forEach((n,j)=>n.setAttribute('aria-pressed',String(i===j)));}; planningNav.appendChild(b); });
insights.prepend(planningNav);
function showWardInspector() {
  const inspector=document.getElementById('wardInspector');
  const ward=wardsData?.features?.find(f=>Number(f.properties.ward_no)===selectedWardNo);
  inspector.hidden=!ward; if(!ward) return;
  const p=ward.properties;
  inspector.innerHTML=`<div class="inspector-head"><h3>Ward ${p.ward_no} · ${escHtml(p.zone_name)}</h3><button class="btn" id="closeInspector" aria-label="Close ward inspector">×</button></div><div class="inspector-metrics">${metricBar('Any Transit',p.any_service_area_pct)}${metricBar('Frequent (≥4/hr)',p.frequent_service_area_pct)}${metricBar('Wait-Time Gap',wardGapPct(p))}${metricBar('Residents Covered',p.frequent_service_pop_pct)}</div><div id="wardLiveTraffic" style="margin:6px 0;"></div><p class="note">${Number(p.area_km2).toFixed(2)} km² · Scheduled coverage · Straight-line proximity, not a verified walking route.</p><p class="note">Scheduled modes with stops inside ward: ${modeNames((stopsData||[]).filter(s=>s.departures>0&&pointInWard(s.stop_lon,s.stop_lat,ward.geometry)).map(s=>s.operator_id))||'None in this window'} (includes historical source calendars; independent of coverage scope).</p><div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;"><a class="btn brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">🖨 Print Ward Brief</a><button class="btn" id="labCopyMemo" type="button">📋 Copy MTC/CUMTA Memo</button><span id="labMemoToast" style="font-size:11px;color:#34d399;font-weight:600;"></span></div>`;
  if(typeof window.loadWardLiveTraffic==='function')window.loadWardLiveTraffic(ward.geometry,document.getElementById('wardLiveTraffic'));
  document.getElementById('labCopyMemo').onclick=()=>{
    const ctx=window._lastWardCivicContext||{};
    const memo=`Subject: Transit Frequency & Residents Access Audit — GCC Ward ${p.ward_no} (${p.zone_name})\n\n`+
      `- Ward ${p.ward_no} (${p.zone_name}, ${Number(p.area_km2).toFixed(2)} km²)\n`+
      `- Frequent Transit (≥4/hr): ${Number(p.frequent_service_area_pct||0).toFixed(1)}% area · Residents Covered: ${p.frequent_service_pop_pct!=null?Number(p.frequent_service_pop_pct).toFixed(1)+'%':'n/a'}\n`+
      `- Any Transit: ${Number(p.any_service_area_pct||0).toFixed(1)}% · Wait-Time Gap: ${wardGapPct(p).toFixed(1)}%\n`+
      `${ctx.trafficPolice?`- Traffic Police Jurisdiction: ${ctx.trafficPolice}\n`:''}`+
      `${ctx.lawOrderPolice?`- Law & Order Police Station: ${ctx.lawOrderPolice}\n`:''}`+
      `${ctx.airWeather?`- Nearby Air & Weather: ${ctx.airWeather}\n`:''}`;
    if(navigator.clipboard?.writeText)navigator.clipboard.writeText(memo).then(()=>{const t=document.getElementById('labMemoToast');if(t)t.textContent='Memo copied';}).catch(()=>{});
  };
  document.getElementById('closeInspector').onclick=()=>{ selectedWardNo=null; inspector.hidden=true; map?.invalidateSize(); if (typeof resizeActive3dView === 'function') resizeActive3dView(); };
  if(activeMapMode==='3d-city'&&window.AsterMap3D&&typeof window.AsterMap3D.flyToLocation==='function'&&ward.geometry){
    let minLon=Infinity,maxLon=-Infinity,minLat=Infinity,maxLat=-Infinity;
    const walk=c=>{if(!Array.isArray(c))return;if(typeof c[0]==='number'&&typeof c[1]==='number'){if(c[0]<minLon)minLon=c[0];if(c[0]>maxLon)maxLon=c[0];if(c[1]<minLat)minLat=c[1];if(c[1]>maxLat)maxLat=c[1];}else{for(const x of c)walk(x);}};
    walk(ward.geometry.coordinates);
    if(Number.isFinite(minLon)&&Number.isFinite(minLat))window.AsterMap3D.flyToLocation((minLon+maxLon)/2,(minLat+maxLat)/2,15.6);
  }
  map?.invalidateSize();
  if (typeof resizeActive3dView === 'function') resizeActive3dView();
}
function renderStopTimeline(stops,routeIndex,color) {
  if(!stops.length) return '';
  const rows=stops.map((s,i)=>`<li><button type="button" data-route-index="${routeIndex}" data-stop-index="${i}"><span class="stop-name">${escHtml(s.stop_name)}</span>${s.ir_station_code?`<span class="code">${escHtml(s.ir_station_code)}</span>`:''}<span class="offset">+${s.offset_minutes ?? '—'} min</span><span>${(s.interchange_badges||[]).map(b=>`<span title="${escHtml(b.label)}">${escHtml(b.label)}</span>`).join(' ')}</span></button></li>`);
  return `<section style="--line-color:${color}"><div class="inspector-head"><strong>Ordered Stop Sequence · ${stops.length} stops</strong><button class="brief-btn" onclick="plotRouteSequenceOnMap(${routeIndex})">Plot Line</button></div><ol class="stop-timeline">${rows.slice(0,8).join('')}</ol>${rows.length>8?`<details><summary>Show ${rows.length-8} more stops</summary><ol class="stop-timeline" start="9">${rows.slice(8).join('')}</ol></details>`:''}</section>`;
}
document.getElementById('ttResults').addEventListener('click',e=>{const b=e.target.closest('[data-stop-index]'); if(!b)return; const stop=lastTimetableRoutes[Number(b.dataset.routeIndex)]?.ordered_stops?.[Number(b.dataset.stopIndex)]; if(stop)zoomToStopLatLon(stop.stop_lat,stop.stop_lon,stop.stop_name);});
document.getElementById('resetView').onclick=()=>{
  for(const layer of [journeyRouteLayer,ttHighlightMarker]) if(layer)map.removeLayer(layer);
  journeyRouteLayer=null;ttHighlightMarker=null;selectedWardNo=null;
  document.getElementById('wardInspector').hidden=true;
  document.getElementById('presetSel').value=''; map.closePopup(); map.invalidateSize(); zoomToPreset();renderWardsTable();
};
document.getElementById('stopsToggle').onchange=()=>{if(!stopsLayer)return; if(document.getElementById('stopsToggle').checked)stopsLayer.addTo(map); else map.removeLayer(stopsLayer);};
configureBasemapOptions(document.getElementById('basemapSel'));
for(const select of document.querySelectorAll('.ctrl-group select')) select.setAttribute('aria-label',select.parentElement.querySelector('.ctrl-label')?.textContent||'Map style');
document.getElementById('guideBtn').setAttribute('aria-controls','guideBox');
document.getElementById('guideBtn').addEventListener('click',()=>document.getElementById('guideBtn').setAttribute('aria-expanded',String(document.getElementById('guideBox').style.display==='block')));
showWorkspace('wards');

let activeMapMode = '2d';
let map3dMounted = false;
let hub3dMounted = false;
let feederLoopsCache = null;
let lab3dOverlaysPromise = null;

function resizeActive3dView() {
  if (activeMapMode === '3d-city' && map3dMounted && window.AsterMap3D) {
    window.AsterMap3D.resize();
  } else if (activeMapMode === '3d-hub' && hub3dMounted && window.AsterHub3D) {
    window.AsterHub3D.resize();
  }
}

function buildLabWardsGeoJson() {
  if (!wardsData || !Array.isArray(wardsData.features)) return null;
  return {
    type: 'FeatureCollection',
    features: wardsData.features.map(f => ({
      type: 'Feature',
      properties: {
        ...f.properties,
        gap_pct: wardGapPct(f.properties)
      },
      geometry: f.geometry
    }))
  };
}

function refresh3dTwinData() {
  if (hub3dMounted && window.AsterHub3D?.updateStops) {
    window.AsterHub3D.updateStops(Array.isArray(stopsData) ? stopsData : []);
  }
  if (activeMapMode !== '3d-city' || !map3dMounted || !window.AsterMap3D) return;
  const wardsGeoJson = buildLabWardsGeoJson();
  if (!wardsGeoJson) return;
  const plannedStations = [
    ...(Array.isArray(phase2Data?.stations) ? phase2Data.stations : []),
    ...(Array.isArray(suburbanExtData?.stations) ? suburbanExtData.stations : [])
  ];
  const plannedCorridors = [
    ...(Array.isArray(phase2Data?.corridors) ? phase2Data.corridors : []),
    ...(Array.isArray(suburbanExtData?.corridors) ? suburbanExtData.corridors : [])
  ];
  const feederLoops = Array.isArray(feederLoopsCache?.features) ? feederLoopsCache.features : [];
  window.AsterMap3D.updateData({
    wardsGeoJson,
    stops: Array.isArray(stopsData) ? stopsData : [],
    corridors: [],
    plannedStations,
    plannedCorridors,
    feederLoops
  });
}

function ensureLab3dOverlays() {
  if (lab3dOverlaysPromise) return lab3dOverlaysPromise;
  const tasks = [];
  if (!phase2Data) {
    tasks.push(fetch('/api/cmrl-phase2').then(r => r.json()).then(d => { phase2Data = d; }).catch(() => null));
  }
  if (!suburbanExtData) {
    tasks.push(fetch('/api/suburban-extensions').then(r => r.json()).then(d => { suburbanExtData = d; }).catch(() => null));
  }
  if (!feederLoopsCache) {
    tasks.push(fetch('/api/proposed-feeders').then(r => r.json()).then(d => { feederLoopsCache = d; }).catch(() => null));
  }
  if (!tasks.length) return Promise.resolve();
  lab3dOverlaysPromise = Promise.all(tasks).finally(() => { lab3dOverlaysPromise = null; });
  return lab3dOverlaysPromise;
}

function setMapViewMode(mode) {
  const prevMode = activeMapMode;
  const saved2d = prevMode === '2d' && typeof map !== 'undefined' && map ? { center: map.getCenter(), zoom: map.getZoom() } : null;
  const saved3d = prevMode === '3d-city' && map3dMounted && window.AsterMap3D?.getCameraCenter ? window.AsterMap3D.getCameraCenter() : null;
  activeMapMode = mode;
  const mapEl = document.getElementById('mapContainer');
  const map3dEl = document.getElementById('map3dContainer');
  const hub3dEl = document.getElementById('hub3dContainer');
  const hoverEl = document.getElementById('hoverInfo');
  const toolsEl = document.querySelector('.map-tools');
  const btnMap = { '2d': 'view2dBtn', '3d-city': 'view3dCityBtn', '3d-hub': 'view3dHubBtn' };
  for (const [m, id] of Object.entries(btnMap)) {
    const btn = document.getElementById(id);
    if (btn) btn.setAttribute('aria-pressed', String(m === mode));
  }
  if (toolsEl) toolsEl.hidden = mode !== '2d';
  const liveStatusEl = document.getElementById('liveTrafficStatus');
  if (liveStatusEl) liveStatusEl.hidden = mode !== '2d';
  if (mode === '2d') {
    if (mapEl) { mapEl.hidden = false; mapEl.style.display = ''; }
    if (map3dEl) { map3dEl.hidden = true; map3dEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = true; hub3dEl.style.display = 'none'; }
    if (hoverEl) hoverEl.style.display = '';
    if (typeof map !== 'undefined' && map) {
      map.invalidateSize();
      if (saved3d && Number.isFinite(saved3d.lat) && Number.isFinite(saved3d.lon)) {
        map.setView([saved3d.lat, saved3d.lon], Math.max(11, Math.min(17, Math.round(saved3d.zoom))));
      }
    }
    return;
  }
  if (mode === '3d-city') {
    if (mapEl) { mapEl.hidden = true; mapEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = true; hub3dEl.style.display = 'none'; }
    if (map3dEl) { map3dEl.hidden = false; map3dEl.style.display = 'block'; }
    if (hoverEl) hoverEl.style.display = 'none';
    if (window.AsterMap3D && map3dEl) {
      if (!map3dMounted) {
        window.AsterMap3D.mount(map3dEl, {
          edition: 'lab',
          onWardClick: (wno) => {
            zoomToWard(wno);
            showWardInspector();
            resizeActive3dView();
          }
        });
        map3dMounted = true;
      } else {
        window.AsterMap3D.resize();
      }
      refresh3dTwinData();
      if (saved2d && saved2d.zoom >= 13 && typeof window.AsterMap3D.flyToLocation === 'function') {
        setTimeout(() => {
          if (activeMapMode === '3d-city') {
            window.AsterMap3D.flyToLocation(saved2d.center.lng, saved2d.center.lat, Math.max(15.0, Math.min(17, saved2d.zoom + 0.6)));
          }
        }, 450);
      }
      ensureLab3dOverlays().then(() => {
        if (activeMapMode === '3d-city') refresh3dTwinData();
      });
    } else if (map3dEl) {
      map3dEl.innerHTML = '<div class="aster-3d-fallback" style="padding:24px;color:var(--muted);">3D City Twin module is unavailable.</div>';
    }
    return;
  }
  if (mode === '3d-hub') {
    if (mapEl) { mapEl.hidden = true; mapEl.style.display = 'none'; }
    if (map3dEl) { map3dEl.hidden = true; map3dEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = false; hub3dEl.style.display = 'block'; }
    if (hoverEl) hoverEl.style.display = 'none';
    if (window.AsterHub3D && hub3dEl) {
      if (!hub3dMounted) {
        window.AsterHub3D.mount(hub3dEl, {
          edition: 'lab',
          initialHub: 'st_thomas_mount',
          stops: Array.isArray(stopsData) ? stopsData : []
        });
        hub3dMounted = true;
      } else {
        window.AsterHub3D.resize();
        window.AsterHub3D.updateStops?.(Array.isArray(stopsData) ? stopsData : []);
      }
    } else if (hub3dEl) {
      hub3dEl.innerHTML = '<div class="aster-3d-fallback" style="padding:24px;color:var(--muted);">3D Hub Diorama module is unavailable.</div>';
    }
  }
}

document.getElementById('view2dBtn')?.addEventListener('click', () => setMapViewMode('2d'));
document.getElementById('view3dCityBtn')?.addEventListener('click', () => setMapViewMode('3d-city'));
document.getElementById('view3dHubBtn')?.addEventListener('click', () => setMapViewMode('3d-hub'));
document.getElementById('presetSel')?.addEventListener('change', (e) => {
  if (activeMapMode === '3d-city' && map3dMounted && window.AsterMap3D && e.target.value) {
    window.AsterMap3D.flyToPreset(e.target.value);
  }
});
window.addEventListener('resize', resizeActive3dView);

// ---- Lab Civic Exports (GeoJSON) + Live Chennai Ops Panel ----
(function initLabCivicTools() {
  const wardsToolbar = document.querySelector('#tab-wards .toolbar');
  if (wardsToolbar && !document.getElementById('labExportGeoJsonBtn')) {
    const geoBtn = document.createElement('button');
    geoBtn.id = 'labExportGeoJsonBtn';
    geoBtn.className = 'btn';
    geoBtn.type = 'button';
    geoBtn.textContent = '⬇ GeoJSON';
    geoBtn.onclick = () => {
      if (!wardsData || !Array.isArray(wardsData.features)) return;
      const fc = {
        type: 'FeatureCollection',
        features: wardsData.features.map((f) => ({
          type: 'Feature',
          properties: { ...f.properties, gap_pct: wardGapPct(f.properties) },
          geometry: f.geometry,
        })),
      };
      const blob = new Blob([JSON.stringify(fc, null, 2)], { type: 'application/geo+json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'chennai-lab-wards.geojson';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
    wardsToolbar.appendChild(geoBtn);
  }

  const liveTrafficSection = insightGroups[3];
  if (liveTrafficSection && !document.getElementById('labLiveOpsCard')) {
    const card = document.createElement('div');
    card.id = 'labLiveOpsCard';
    card.style.cssText = 'margin:10px 0;padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--surface);';
    card.innerHTML =
      '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;">' +
      '<strong>🚦 Live Chennai MTC &amp; Road Bottlenecks (Reclaim City)</strong>' +
      '<button id="labLiveOpsRefresh" class="btn" type="button">↻ Load Live Ops</button>' +
      '</div>' +
      '<div id="labLiveOpsBody" class="note">Click Load Live Ops to inspect live MTC buses, top congested road segments, and active police alerts.</div>';
    liveTrafficSection.prepend(card);

    async function refreshLabLiveOps() {
      const body = document.getElementById('labLiveOpsBody');
      if (!body) return;
      body.textContent = 'Fetching live MTC buses & road speeds…';
      try {
        const [sum, sp, al, vp] = await Promise.all([
          fetch('https://api.reclaim.city/traffic/v1/chennai').then((r) => r.json()).catch(() => null),
          fetch('https://api.reclaim.city/traffic/v1/chennai/speeds?sort=congested&min_buses=1&limit=10').then((r) => r.json()).catch(() => ({ features: [] })),
          fetch('https://api.reclaim.city/traffic/v1/chennai/alerts?limit=10').then((r) => r.json()).catch(() => ({ features: [] })),
          fetch('https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json').then((r) => r.json()).catch(() => ({ entity: [] })),
        ]);
        const med = sum?.datasets?.speeds?.city_median_kmph_now;
        const buses = (vp && vp.entity) || [];
        const matched = buses.filter((e) => e?.vehicle?.trip?.routeId || e?.vehicle?.trip?.route_id).length;
        const topSegs = (sp.features || []).slice(0, 8).map((f) => {
          const p = f.properties || {};
          const pct = p.congestion != null ? `${Math.round(p.congestion * 100)}% slower` : '';
          return `<li><strong>${escHtml(p.from_stop || '')} → ${escHtml(p.to_stop || '')}</strong>: ${p.speed_kmph_now ?? '–'} km/h ${pct ? `(${pct})` : ''}</li>`;
        });
        body.innerHTML =
          `<div style="margin-bottom:6px;"><strong>${buses.length}</strong> live MTC buses (${matched} on route) · Median speed: <strong>${med != null ? `${med} km/h` : '–'}</strong> · Active police alerts: <strong>${(al.features || []).length}</strong></div>` +
          (topSegs.length ? `<ol style="margin:4px 0 0 18px;padding:0;font-size:12px;">${topSegs.join('')}</ol>` : '<p class="note">No live bus-speed bottlenecks right now.</p>');
      } catch (_) {
        body.textContent = 'Live operations feed unavailable right now.';
      }
    }
    document.getElementById('labLiveOpsRefresh')?.addEventListener('click', refreshLabLiveOps);
  }
})();
