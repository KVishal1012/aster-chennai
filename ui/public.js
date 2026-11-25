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
function renderWardInspector(ward) {
  const m=getWardMetric(ward);const el=document.getElementById('wardInspector');el.hidden=false;
  el.innerHTML=`<div class="inspector-head"><h3>Ward ${ward.ward_no} · ${escapeText(ward.zone_name)}</h3><button class="brief-btn" id="closeInspector" aria-label="Close ward inspector">×</button></div><div class="inspector-metrics">${metricBar('Any Transit',m.any_service_area_pct)}${metricBar('Frequent (≥4/hr)',m.frequent_service_area_pct)}${metricBar('Wait-Time Gap',waitTimeGapPct(m.any_service_area_pct,m.frequent_service_area_pct))}${metricBar('Residents Covered',null)}</div><p class="item-sub">Straight-line proximity · Scheduled service, not observed waits.</p><p id="wardModes" class="item-sub">Loading scheduled modes…</p><button class="brief-btn" id="inspectorPrint">Print Ward Brief</button>`;
  document.getElementById('inspectorPrint').onclick=()=>openWardBrief(ward);
  document.getElementById('closeInspector').onclick=()=>{state.selectedWardNo=null;el.hidden=true;document.getElementById('print-brief-btn').style.display='none';document.getElementById('selected-detail').textContent='Tap a ward to inspect coverage.';leafMap?.invalidateSize();};
  const windowId=state.windowId,calMode=state.calMode;
  loadTransitCatalog().then(()=>{
    if(state.selectedWardNo!==ward.ward_no||state.windowId!==windowId||state.calMode!==calMode)return;
    const modes=transitCatalog.stops.filter(s=>(s.windows?.[calMode]?.[windowId]?.length||0)>0&&pointInWard(s.lon,s.lat,ward.geometry)).flatMap(s=>s.windows[calMode][windowId]);
    document.getElementById('wardModes').textContent=`Scheduled modes with stops inside ward: ${modeNames(modes)||'None in this window'}.`;
  }).catch(()=>{if(document.getElementById('wardModes'))document.getElementById('wardModes').textContent='Mode detail unavailable.';});
  if(leafMap){leafMap.invalidateSize();const layer=wardsGeoLayer?.getLayers().find(l=>l.feature.properties.ward_no===ward.ward_no);if(layer)leafMap.fitBounds(layer.getBounds(),{padding:[30,30],maxZoom:15});}
}
