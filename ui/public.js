let transitCatalog=null, transitPromise=null, transitOverlay=null;
function escapeText(value) {return String(value??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function setupPublicUI() {
  configureBasemapOptions(document.getElementById('basemap-select'));
  const scope=document.createElement('details');scope.innerHTML='<summary>Service window & calendar</summary>';
  scope.append(document.getElementById('window-select').parentElement,document.getElementById('cal-select').parentElement);
  document.querySelector('.controls>.segmented').after(scope);
  document.getElementById('guideBtn').onclick=()=>{const guide=document.getElementById('metric-guide');guide.hidden=!guide.hidden;document.getElementById('guideBtn').setAttribute('aria-expanded',String(!guide.hidden));};
  const zones=new Map(state.wardsData.wards.map(w=>[w.zone_no,w.zone_name]));
  for(const [zone,name] of zones)document.getElementById('zoneFilter').add(new Option(`${zone} · ${name}`,zone));
  document.getElementById('zoneFilter').onchange=e=>{state.zone=e.target.value;renderWardsList();};
  document.getElementById('wardSort').onchange=e=>{state.wardSort=e.target.value;renderWardsList();};
  document.querySelectorAll('[data-ward-filter]').forEach(b=>b.onclick=()=>{state.wardFilter=b.dataset.wardFilter;document.querySelectorAll('[data-ward-filter]').forEach(n=>n.setAttribute('aria-pressed',String(n===b)));renderWardsList();});
  document.querySelectorAll('[data-public-view]').forEach(b=>b.onclick=()=>{
    const transit=b.dataset.publicView==='transit';
    document.querySelectorAll('[data-public-view]').forEach(n=>n.setAttribute('aria-pressed',String(n===b)));
    document.getElementById('publicWards').hidden=transit;document.getElementById('publicTransit').hidden=!transit;
    if(transit)loadTransitCatalog().then(renderTransit).catch(showTransitError);
  });
  for(const id of ['transitQuery','transitMode','transitCorridor'])document.getElementById(id).addEventListener(id==='transitQuery'?'input':'change',renderTransit);
  document.getElementById('resetView').onclick=()=>{
    state.selectedWardNo=null;state.selectedPresetId=null;
    document.getElementById('wardInspector').hidden=true; document.getElementById('print-brief-btn').style.display='none';
    document.getElementById('selected-detail').textContent='Tap a ward or preset to inspect coverage.';
    if(transitOverlay&&leafMap)leafMap.removeLayer(transitOverlay);transitOverlay=null;
    renderAll();if(leafMap&&wardsGeoLayer){leafMap.invalidateSize();leafMap.fitBounds(wardsGeoLayer.getBounds(),{padding:[16,16]});}
  };
  document.getElementById('transitResults').onclick=e=>{
    const route=e.target.closest('[data-transit-route]'); const stop=e.target.closest('[data-transit-stop]');
    if(route)showPublicRoute(route.dataset.transitRoute);
    if(stop)plotPublicStops([stop.dataset.transitStop]);
  };
}
function showTransitError() {document.getElementById('transitStatus').textContent='Transit data could not load. Reopen Lines & Stations to retry.';}
async function loadTransitCatalog() {
  if(transitCatalog)return transitCatalog;
  if(!transitPromise)transitPromise=fetch('./data-public/transit_catalog.json').then(r=>{if(!r.ok)throw Error('Transit data unavailable');return r.json();}).then(data=>{transitCatalog=data;return data;}).finally(()=>transitPromise=null);
  return transitPromise;
}
function selectedServiceIds() {
  const day=state.wardsData.windows.find(w=>w.window_id===state.windowId)?.day_type||'weekday';
  const field=day==='weekday'?'wednesday':day;
  return new Set((transitCatalog?.calendars||[]).filter(c=>Number(c[field])===1&&(state.calMode!=='active_only'||!c.is_expired_against_utc_today)).map(c=>c.service_id));
}
function routeStops(route) {const services=selectedServiceIds();return [...new Set(Object.entries(route.services).filter(([id])=>services.has(id)).flatMap(([,stops])=>stops))];}
function renderTransit() {
  if(!transitCatalog)return;
  const query=document.getElementById('transitQuery').value.trim().toLowerCase();
  const mode=document.getElementById('transitMode').value;
  const corridor=document.getElementById('transitCorridor').value;
  const stopMatches=new Set(transitCatalog.stops.filter(s=>`${s.id} ${s.name}`.toLowerCase().includes(query)).map(s=>s.id));
  const routes=transitCatalog.routes.filter(r=>(!mode||r.operator===mode)&&(!corridor||r.corridor===corridor)&&routeStops(r).length&&(!query||`${r.id} ${r.name} ${r.short_name} ${r.corridor||''}`.toLowerCase().includes(query)||routeStops(r).some(id=>stopMatches.has(id))));
  const stopIds=new Set(routes.flatMap(routeStops));
  const stops=transitCatalog.stops.filter(s=>stopIds.has(s.id)&&(!query||stopMatches.has(s.id)));
  document.getElementById('transitStatus').textContent=`${routes.length} scheduled lines / routes · ${stops.length} matching stations / stops. ${state.calMode==='active_only'?'Expired calendars excluded.':'Includes expired calendars.'} Qualified static GTFS; not live departures. Showing up to 40 routes and 40 stops; refine your search for more.`;
  document.getElementById('transitResults').innerHTML=routes.slice(0,40).map(r=>`<article class="transit-result"><h4>${escapeText(r.short_name)} · ${escapeText(r.corridor||modeNames([r.operator]))}</h4><p>${escapeText(r.name)}</p><p>${routeStops(r).length} associated stops · <span>${Object.keys(r.services).some(id=>transitCatalog.calendars.find(c=>c.service_id===id)?.is_expired_against_utc_today)?'Contains historical calendar service':'Source calendar qualified'}</span></p><button class="brief-btn" data-transit-route="${escapeText(r.id)}">Inspect stops on map</button><div id="route-${escapeText(r.id)}"></div></article>`).join('')+stops.slice(0,40).map(s=>`<article class="transit-result"><strong>${escapeText(s.name)}</strong><p>${escapeText(s.id)}</p><button class="brief-btn" data-transit-stop="${escapeText(s.id)}">Show station</button></article>`).join('');
  if(!routes.length&&!stops.length)document.getElementById('transitResults').textContent='No scheduled lines or stops match. Try another name, mode, corridor, or calendar scope.';
}
function showPublicRoute(id) {
  const route=transitCatalog.routes.find(r=>r.id===id);if(!route)return;
  const ids=routeStops(route); plotPublicStops(ids);
  const el=document.getElementById(`route-${id}`);
  el.replaceChildren();const note=document.createElement('p');note.textContent='Associated stops (alphabetical, not a stop sequence or track alignment):';el.appendChild(note);
  const details=document.createElement('details');const summary=document.createElement('summary');summary.textContent=`View ${ids.length} stops`;details.appendChild(summary);
  for(const stop of transitCatalog.stops.filter(s=>ids.includes(s.id)).sort((a,b)=>a.name.localeCompare(b.name))) {const b=document.createElement('button');b.className='item-btn';b.textContent=`${stop.name} · ${stop.id}`;b.dataset.transitStop=stop.id;details.appendChild(b);}el.appendChild(details);
}
function plotPublicStops(ids) {
  if(typeof L==='undefined'||state.basemap==='svg'){document.getElementById('transitStatus').textContent='Station map requires an online basemap. The static line/stop list remains available.';return;}
  initLeafletMap();if(transitOverlay)leafMap.removeLayer(transitOverlay);
  transitOverlay=L.featureGroup();
  const selected=transitCatalog.stops.filter(s=>ids.includes(s.id));
  selected.forEach(s=>L.circleMarker([s.lat,s.lon],{radius:6,color:'#fff',weight:2,fillColor:'#0284c7',fillOpacity:1}).bindTooltip(escapeText(s.name)).addTo(transitOverlay));
  transitOverlay.addTo(leafMap);if(selected.length)leafMap.fitBounds(transitOverlay.getBounds(),{padding:[32,32],maxZoom:16});
  document.getElementById('selected-detail').textContent=`${selected.length} qualified GTFS stops shown. Connections and track alignments are not inferred.`;
}
function wardAssessment(freqPct, gapPct) {
  const f = Number(freqPct) || 0;
  const g = Number(gapPct) || 0;
  if (f >= 90) {
    return {
      tier: 'Strong Access',
      tone: 'pct-high',
      summary: 'Strong walk-access: nearly all of this ward can walk to a bus or train running every 15 minutes or faster.',
    };
  }
  if (f >= 75) {
    return {
      tier: 'Good Access',
      tone: 'pct-high',
      summary: g >= 15
        ? 'Mostly well served, though pockets of the ward still rely on infrequent routes (>15 min wait).'
        : 'Good everyday coverage, with most areas near frequent scheduled transit.',
    };
  }
  if (g >= 20) {
    return {
      tier: 'Long-Wait Bottleneck',
      tone: 'pct-gap',
      summary: 'Stops exist nearby, but scheduled waits exceed 15 minutes — adding peak/feeder frequency would quickly raise reliable access.',
    };
  }
  if (f >= 55) {
    return {
      tier: 'Moderate Access',
      tone: 'pct-mid',
      summary: 'Moderate walk-access: parts of the ward have frequent transit while outer pockets rely on longer walks or rarer service.',
    };
  }
  return {
    tier: 'Underserved Area',
    tone: 'pct-low',
    summary: 'Limited walkable transit in this window — use Print Ward Brief to document gaps for feeder buses or frequency improvements.',
  };
}

function renderWardInspector(ward) {
  const m=getWardMetric(ward);
  const gap=waitTimeGapPct(m.any_service_area_pct,m.frequent_service_area_pct);
  const grade=wardAssessment(m.frequent_service_area_pct,gap);
  const el=document.getElementById('wardInspector');
  el.hidden=false;
  el.innerHTML=`<div class="inspector-head"><div class="inspector-title-row"><h3>Ward ${ward.ward_no} · ${escapeText(ward.zone_name)}</h3><span class="ward-tier-badge ${grade.tone}">${grade.tier}</span></div><div class="inspector-head-actions"><button class="brief-btn" id="inspectorPrint">Print Ward Brief</button><button class="brief-btn" id="closeInspector" aria-label="Close ward inspector">×</button></div></div><p class="inspector-takeaway">${grade.summary}</p><div class="inspector-metrics">${metricBar('Frequent (≥4/hr) · ≤15 min wait',m.frequent_service_area_pct)}${metricBar('Any Transit · within walk',m.any_service_area_pct)}${metricBar('Wait-Time Gap · waits >15 min',gap)}<div class="metric inspector-area-card"><div class="metric-label"><span>Area &amp; Modes</span><strong>${Number(ward.area_km2||0).toFixed(2)} km²</strong></div><small id="wardModes">Loading scheduled modes…</small></div></div><div id="wardLiveTraffic" style="margin-top:6px;"></div><p class="item-sub inspector-footnote">Land-area coverage from official static GTFS timetables (straight-line walk zone; not live arrivals).</p>`;
  if(typeof window.loadWardLiveTraffic==='function')window.loadWardLiveTraffic(ward.geometry,document.getElementById('wardLiveTraffic'));
  document.getElementById('inspectorPrint').onclick=()=>openWardBrief(ward);
  document.getElementById('closeInspector').onclick=()=>{state.selectedWardNo=null;el.hidden=true;document.getElementById('print-brief-btn').style.display='none';document.getElementById('selected-detail').textContent='Tap a ward or preset to inspect coverage.';leafMap?.invalidateSize();resizePublic3dView();};
  const windowId=state.windowId,calMode=state.calMode;
  loadTransitCatalog().then(()=>{
    if(state.selectedWardNo!==ward.ward_no||state.windowId!==windowId||state.calMode!==calMode)return;
    const modes=transitCatalog.stops.filter(s=>(s.windows?.[calMode]?.[windowId]?.length||0)>0&&pointInWard(s.lon,s.lat,ward.geometry)).flatMap(s=>s.windows[calMode][windowId]);
    document.getElementById('wardModes').textContent=`Modes in ward: ${modeNames(modes)||'None in this window'}`;
  }).catch(()=>{if(document.getElementById('wardModes'))document.getElementById('wardModes').textContent='Mode detail unavailable.';});
  if(activePublicViewMode==='2d'&&leafMap){leafMap.invalidateSize();const layer=wardsGeoLayer?.getLayers().find(l=>l.feature.properties.ward_no===ward.ward_no);if(layer)leafMap.fitBounds(layer.getBounds(),{padding:[30,30],maxZoom:15});}
  resizePublic3dView();
}

let activePublicViewMode='2d';
let publicMap3dMounted=false;
let publicHub3dMounted=false;

function resizePublic3dView() {
  if (activePublicViewMode === '3d-city' && publicMap3dMounted && window.AsterMap3D) {
    window.AsterMap3D.resize();
  } else if (activePublicViewMode === '3d-hub' && publicHub3dMounted && window.AsterHub3D) {
    window.AsterHub3D.resize();
  }
}

function buildPublicWardsGeoJson() {
  const wards = state.wardsData?.wards || [];
  return {
    type: 'FeatureCollection',
    features: wards.map((w) => {
      const m = getWardMetric(w);
      const anyPct = Number(m.any_service_area_pct || 0);
      const freqPct = Number(m.frequent_service_area_pct || 0);
      return {
        type: 'Feature',
        properties: {
          unit_id: w.unit_id,
          ward_no: w.ward_no,
          zone_no: w.zone_no,
          zone_name: w.zone_name,
          area_km2: w.area_km2,
          localities: w.localities || [],
          any_service_area_pct: anyPct,
          frequent_service_area_pct: freqPct,
          gap_pct: waitTimeGapPct(anyPct, freqPct),
        },
        geometry: w.geometry,
      };
    }),
  };
}

function buildPublicStopsFor3d() {
  if (!transitCatalog || !Array.isArray(transitCatalog.stops)) return [];
  return transitCatalog.stops.map((s) => ({
    stop_id: s.id,
    stop_name: s.name,
    stop_lat: s.lat,
    stop_lon: s.lon,
    operator_id: s.operator,
    departures: (s.windows?.[state.calMode]?.[state.windowId]?.length || 0),
  }));
}

function refreshPublic3dTwin() {
  if (activePublicViewMode !== '3d-city' || !publicMap3dMounted || !window.AsterMap3D) return;
  if (!state.wardsData?.wards?.length) return;
  window.AsterMap3D.updateData({
    wardsGeoJson: buildPublicWardsGeoJson(),
    stops: buildPublicStopsFor3d(),
  });
}

function flyPublic3dToPreset(presetId) {
  if (activePublicViewMode === '3d-city' && publicMap3dMounted && window.AsterMap3D && presetId) {
    window.AsterMap3D.flyToPreset(presetId);
  }
}

function setPublicViewMode(mode) {
  activePublicViewMode = mode;
  const leafEl = document.getElementById('leaflet-map');
  const svgEl = document.getElementById('ward-map');
  const map3dEl = document.getElementById('map3dContainer');
  const hub3dEl = document.getElementById('hub3dContainer');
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
    if (map3dEl) { map3dEl.hidden = true; map3dEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = true; hub3dEl.style.display = 'none'; }
    renderMap();
    return;
  }
  if (leafEl) leafEl.style.display = 'none';
  if (svgEl) svgEl.style.display = 'none';
  if (mode === '3d-city') {
    if (hub3dEl) { hub3dEl.hidden = true; hub3dEl.style.display = 'none'; }
    if (map3dEl) { map3dEl.hidden = false; map3dEl.style.display = 'block'; }
    if (window.AsterMap3D && map3dEl) {
      if (!publicMap3dMounted) {
        window.AsterMap3D.mount(map3dEl, {
          edition: 'public',
          onWardClick: (wno) => {
            const w = state.wardsData?.wards?.find((x) => x.ward_no === Number(wno));
            if (w) {
              selectWard(w);
              renderWardsList();
            }
          },
        });
        publicMap3dMounted = true;
      } else {
        window.AsterMap3D.resize();
      }
      refreshPublic3dTwin();
      if (!transitCatalog) {
        loadTransitCatalog()
          .then(() => {
            if (activePublicViewMode === '3d-city') refreshPublic3dTwin();
          })
          .catch(() => {});
      }
    } else if (map3dEl) {
      map3dEl.innerHTML = '<div class="aster-3d-fallback" style="padding:24px;color:var(--muted);">3D City Twin module is unavailable.</div>';
    }
    return;
  }
  if (mode === '3d-hub') {
    if (map3dEl) { map3dEl.hidden = true; map3dEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = false; hub3dEl.style.display = 'block'; }
    if (window.AsterHub3D && hub3dEl) {
      if (!publicHub3dMounted) {
        window.AsterHub3D.mount(hub3dEl, {
          edition: 'public',
          initialHub: 'st_thomas_mount',
        });
        publicHub3dMounted = true;
      } else {
        window.AsterHub3D.resize();
      }
    } else if (hub3dEl) {
      hub3dEl.innerHTML = '<div class="aster-3d-fallback" style="padding:24px;color:var(--muted);">3D Hub Diorama module is unavailable.</div>';
    }
  }
}

document.getElementById('view2dBtn')?.addEventListener('click', () => setPublicViewMode('2d'));
document.getElementById('view3dCityBtn')?.addEventListener('click', () => setPublicViewMode('3d-city'));
document.getElementById('view3dHubBtn')?.addEventListener('click', () => setPublicViewMode('3d-hub'));
window.addEventListener('resize', resizePublic3dView);
