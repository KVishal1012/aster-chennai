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
  inspector.innerHTML=`<div class="inspector-head"><h3>Ward ${p.ward_no} · ${escHtml(p.zone_name)}</h3><button class="btn" id="closeInspector" aria-label="Close ward inspector">×</button></div><div class="inspector-metrics">${metricBar('Any Transit',p.any_service_area_pct)}${metricBar('Frequent (≥4/hr)',p.frequent_service_area_pct)}${metricBar('Wait-Time Gap',wardGapPct(p))}${metricBar('Residents Covered',p.frequent_service_pop_pct)}</div><div id="wardLiveTraffic" style="margin:6px 0;"></div><p class="note">${Number(p.area_km2).toFixed(2)} km² · Scheduled coverage · Straight-line proximity, not a verified walking route.</p><p class="note">Scheduled modes with stops inside ward: ${modeNames((stopsData||[]).filter(s=>s.departures>0&&pointInWard(s.stop_lon,s.stop_lat,ward.geometry)).map(s=>s.operator_id))||'None in this window'} (includes historical source calendars; independent of coverage scope).</p><a class="btn brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Print Ward Brief</a>`;
  if(typeof window.loadWardLiveTraffic==='function')window.loadWardLiveTraffic(ward.geometry,document.getElementById('wardLiveTraffic'));
  document.getElementById('closeInspector').onclick=()=>{ selectedWardNo=null; inspector.hidden=true; map?.invalidateSize(); if (typeof resizeActive3dView === 'function') resizeActive3dView(); };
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
    if (typeof map !== 'undefined' && map) map.invalidateSize();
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
          initialHub: 'st_thomas_mount'
        });
        hub3dMounted = true;
      } else {
        window.AsterHub3D.resize();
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
