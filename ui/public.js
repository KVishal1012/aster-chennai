let transitCatalog=null, transitPromise=null, transitOverlay=null, transitStopsById=null, reliabilityArchiveData=null, reliabilityArchivePromise=null;
function loadReliabilityArchive() {
  if (reliabilityArchiveData) return Promise.resolve(reliabilityArchiveData);
  if (!reliabilityArchivePromise) {
    reliabilityArchivePromise = fetch('./data-public/reliability_archive.json')
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data) reliabilityArchiveData = data;
        return data;
      })
      .catch(() => null)
      .finally(() => {
        reliabilityArchivePromise = null;
      });
  }
  return reliabilityArchivePromise;
}
function indexTransitStops(catalog) {
  if (!catalog || !Array.isArray(catalog.stops)) return new Map();
  if (!transitStopsById || transitStopsById._src !== catalog.stops) {
    transitStopsById = new Map(catalog.stops.map((s) => [s.id, s]));
    transitStopsById._src = catalog.stops;
  }
  return transitStopsById;
}
window.getPublicTransitRouteByShortName = async function(query) {
  const raw = String(query || '').trim().toLowerCase();
  if (!raw) return null;
  const catalog = await loadTransitCatalog().catch(() => null);
  if (!catalog || !Array.isArray(catalog.routes)) return null;
  const mtcRoutes = catalog.routes.filter((r) => r && r.operator === 'MTC');
  let matches = mtcRoutes.filter((r) => String(r.short_name || '').trim().toLowerCase() === raw);
  if (!matches.length) {
    matches = mtcRoutes.filter((r) => String(r.short_name || '').trim().toLowerCase().startsWith(raw));
  }
  if (!matches.length) return null;
  matches.sort((a, b) => ((b.ordered_stops?.length || 0) - (a.ordered_stops?.length || 0)) || ((b.scheduled_trips || 0) - (a.scheduled_trips || 0)));
  const chosen = matches[0];
  const stopMap = indexTransitStops(catalog);
  const rawIds = Array.isArray(chosen.ordered_stops) && chosen.ordered_stops.length
    ? chosen.ordered_stops
    : [...new Set(Object.values(chosen.services || {}).flat())];
  const stops = rawIds.map((id) => stopMap.get(id)).filter((s) => s && Number.isFinite(Number(s.lat)) && Number.isFinite(Number(s.lon)));
  if (!stops.length) return null;
  return {
    id: chosen.id,
    short_name: chosen.short_name || raw.toUpperCase(),
    name: chosen.name || '',
    stops: stops.map((s) => ({ id: s.id, name: s.name, lat: Number(s.lat), lon: Number(s.lon) })),
  };
};
function escapeText(value) {return String(value??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
function setupPublicUI() {
  configureBasemapOptions(document.getElementById('basemap-select'));
  const guideEl=document.getElementById('metric-guide');
  const guideBtnEl=document.getElementById('guideBtn');
  const setGuideOpen=(open)=>{if(!guideEl)return;guideEl.hidden=!open;if(guideBtnEl)guideBtnEl.setAttribute('aria-expanded',String(open));};
  if(guideBtnEl)guideBtnEl.onclick=()=>setGuideOpen(Boolean(guideEl&&guideEl.hidden));
  document.getElementById('closeGuideBtn')?.addEventListener('click',()=>setGuideOpen(false));
  document.addEventListener('click',(e)=>{
    if(!guideEl||guideEl.hidden)return;
    if(guideEl.contains(e.target)||(guideBtnEl&&guideBtnEl.contains(e.target)))return;
    setGuideOpen(false);
  });
  const zones=new Map(state.wardsData.wards.map(w=>[w.zone_no,w.zone_name]));
  const tableZoneSel=document.getElementById('tableZoneFilter');
  for(const [zone,name] of zones){
    document.getElementById('zoneFilter').add(new Option(`${zone} · ${name}`,zone));
    if(tableZoneSel)tableZoneSel.add(new Option(`${zone} · ${name}`,zone));
  }
  if(tableZoneSel){
    tableZoneSel.add(new Option('Outer CMA (5 Sub-Districts)','OUTER_CMA'));
    tableZoneSel.add(new Option('Extended Metro (6 Sub-Districts)','EXT_METRO'));
  }
  document.getElementById('zoneFilter').onchange=e=>{state.zone=e.target.value;renderWardsList();if(typeof syncUrlState==='function')syncUrlState();};
  document.getElementById('wardSort').onchange=e=>{state.wardSort=e.target.value;renderWardsList();};
  document.getElementById('window-select')?.addEventListener('change',()=>{if(typeof syncUrlState==='function')syncUrlState();if(activeCivicTab==='table')renderWardsTable();if(publicHub3dMounted)window.AsterHub3D?.updateStops?.(buildPublicStopsFor3d());});
  document.getElementById('radius-select')?.addEventListener('change',()=>{if(typeof syncUrlState==='function')syncUrlState();if(activeCivicTab==='table')renderWardsTable();});
  document.getElementById('cal-select')?.addEventListener('change',()=>{if(typeof syncUrlState==='function')syncUrlState();if(activeCivicTab==='table')renderWardsTable();if(publicHub3dMounted)window.AsterHub3D?.updateStops?.(buildPublicStopsFor3d());});
  document.querySelectorAll('[data-ward-filter]').forEach(b=>b.onclick=()=>{state.wardFilter=b.dataset.wardFilter;document.querySelectorAll('[data-ward-filter]').forEach(n=>n.setAttribute('aria-pressed',String(n===b)));renderWardsList();});
  document.querySelectorAll('[data-public-view]').forEach(b=>b.onclick=()=>{
    const transit=b.dataset.publicView==='transit';
    document.querySelectorAll('[data-public-view]').forEach(n=>n.setAttribute('aria-pressed',String(n===b)));
    document.getElementById('publicWards').hidden=transit;document.getElementById('publicTransit').hidden=!transit;
    if(transit)loadTransitCatalog().then(renderTransit).catch(showTransitError);
  });
  for(const id of ['transitQuery','transitMode','transitCorridor'])document.getElementById(id).addEventListener(id==='transitQuery'?'input':'change',renderTransit);
  document.getElementById('resetView').onclick=()=>{
    state.selectedWardNo=null;state.selectedOuterBodyId=null;state.selectedPresetId=null;
    outerCmaFilterBodyId=null;
    document.getElementById('wardInspector').hidden=true; document.getElementById('print-brief-btn').style.display='none';
    document.getElementById('selected-detail').textContent='Tap any ward or outer area to inspect coverage.';
    if(transitOverlay&&leafMap)leafMap.removeLayer(transitOverlay);transitOverlay=null;
    renderAll();
    if(leafMap){
      leafMap.invalidateSize();
      const grp=window.L.featureGroup();
      if(state.regionScope!=='outer'&&wardsGeoLayer)grp.addLayer(wardsGeoLayer);
      if(state.regionScope!=='gcc'&&typeof metroBodiesLayer!=='undefined'&&metroBodiesLayer)grp.addLayer(metroBodiesLayer);
      const b=grp.getLayers().length?grp.getBounds():wardsGeoLayer?.getBounds();
      if(b&&b.isValid())leafMap.fitBounds(b,{padding:[16,16]});
    }
    if(typeof syncUrlState==='function')syncUrlState();
  };
  document.getElementById('transitResults').onclick=e=>{
    const route=e.target.closest('[data-transit-route]'); const stop=e.target.closest('[data-transit-stop]');
    if(route)showPublicRoute(route.dataset.transitRoute);
    if(stop)plotPublicStops([stop.dataset.transitStop]);
  };
  document.getElementById('collapseSidebarBtn')?.addEventListener('click',()=>{
    const main=document.getElementById('civicMain');
    const exp=document.getElementById('expandSidebarBtn');
    if(main)main.classList.add('sidebar-collapsed');
    if(exp)exp.hidden=false;
    setTimeout(()=>{leafMap?.invalidateSize();resizePublic3dView();},230);
  });
  document.getElementById('expandSidebarBtn')?.addEventListener('click',()=>{
    const main=document.getElementById('civicMain');
    const exp=document.getElementById('expandSidebarBtn');
    if(main)main.classList.remove('sidebar-collapsed');
    if(exp)exp.hidden=true;
    setTimeout(()=>{leafMap?.invalidateSize();resizePublic3dView();},230);
  });
  if(typeof initCivicPortal==='function')initCivicPortal();
}
function hydrateTransitCatalog(raw) {
  if (!raw || raw.schema_version !== 'aster-public-transit/v2') return raw;
  const profiles = Array.isArray(raw.window_profiles) ? raw.window_profiles : [];
  const rawStops = Array.isArray(raw.stops) ? raw.stops : [];
  const stopIds = [];
  const stops = rawStops.map((row) => {
    const sid = String(row[0]);
    stopIds.push(sid);
    const wpIdx = row.length > 5 && row[5] != null ? Number(row[5]) : -1;
    const win = wpIdx >= 0 && wpIdx < profiles.length ? profiles[wpIdx] : {};
    return { id: sid, name: row[1] || '', lat: Number(row[2]), lon: Number(row[3]), operator: row[4] || '', windows: win };
  });
  const routes = (Array.isArray(raw.routes) ? raw.routes : []).map((r) => {
    const ordIds = (r.o || []).map((idx) => stopIds[idx]).filter(Boolean);
    const ordUnique = [...new Set(ordIds)];
    const services = {};
    for (const [svcId, idxs] of Object.entries(r.s || {})) {
      services[svcId] = idxs == null ? ordUnique : idxs.map((idx) => stopIds[idx]).filter(Boolean);
    }
    return {
      id: r.id,
      short_name: r.short_name || '',
      name: r.name || '',
      operator: r.operator || '',
      corridor: r.corridor ?? null,
      services,
      ordered_stops: ordIds,
      scheduled_trips: r.scheduled_trips || 0,
      service_hours: Array.isArray(r.h) && r.h.length === 2 ? [Number(r.h[0]), Number(r.h[1])] : null,
    };
  });
  return {
    schema_version: 'aster-public-transit/v1',
    source_key: raw.source_key || 'chennai_unified_gtfs',
    disclosure: raw.disclosure || '',
    routes,
    stops,
    calendars: Array.isArray(raw.calendars) ? raw.calendars : [],
  };
}
function showTransitError() {document.getElementById('transitStatus').textContent='Transit data could not load. Reopen Lines & Stations to retry.';}
async function loadTransitCatalog() {
  if(transitCatalog)return transitCatalog;
  if(!transitPromise)transitPromise=fetch('./data-public/transit_catalog.json').then(r=>{if(!r.ok)throw Error('Transit data unavailable');return r.json();}).then(raw=>{const data=hydrateTransitCatalog(raw);transitCatalog=data;if(publicHub3dMounted)window.AsterHub3D?.updateStops?.(buildPublicStopsFor3d());return data;}).finally(()=>transitPromise=null);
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
  if(!Array.isArray(ids)||!ids.length){transitOverlay=null;return;}
  if(!transitCatalog||!Array.isArray(transitCatalog.stops)){transitOverlay=null;return;}
  transitOverlay=L.featureGroup();
  const selected=transitCatalog.stops.filter(s=>ids.includes(s.id));
  selected.forEach(s=>L.circleMarker([s.lat,s.lon],{radius:6,color:'#fff',weight:2,fillColor:'#0284c7',fillOpacity:1}).bindTooltip(escapeText(s.name)).addTo(transitOverlay));
  transitOverlay.addTo(leafMap);if(selected.length)leafMap.fitBounds(transitOverlay.getBounds(),{padding:[32,32],maxZoom:16});
  document.getElementById('selected-detail').textContent=`${selected.length} qualified GTFS stops shown. Connections and track alignments are not inferred.`;
}
function wardAssessment(freqPct, gapPct) {
  const f = Number(freqPct) || 0;
  const g = Number(gapPct) || 0;
  const ta = typeof civicLang !== 'undefined' && civicLang === 'ta';
  if (f >= 90) {
    return {
      tier: ta ? 'சிறந்த அணுகல்' : 'Strong Access',
      tone: 'pct-high',
      summary: ta
        ? 'சிறந்த நடை-அணுகல்: இந்த வார்டின் பெரும்பாலான பகுதிகள் 15 நிமிடங்களுக்குள் வரும் பேருந்து/ரயில் நிறுத்தத்திற்கு அருகில் உள்ளன.'
        : 'Strong walk-access: nearly all of this ward can walk to a bus or train running every 15 minutes or faster.',
    };
  }
  if (f >= 75) {
    return {
      tier: ta ? 'நல்ல அணுகல்' : 'Good Access',
      tone: 'pct-high',
      summary: g >= 15
        ? (ta ? 'பெரும்பாலும் நல்ல சேவை; ஆனால் சில பகுதிகளில் >15 நிமிட காத்திருப்பு வழித்தடங்கள் உள்ளன.' : 'Mostly well served, though pockets of the ward still rely on infrequent routes (>15 min wait).')
        : (ta ? 'நல்ல அன்றாட சேவை; பெரும்பாலான பகுதிகள் அடிக்கடி வரும் போக்குவரத்திற்கு அருகில் உள்ளன.' : 'Good everyday coverage, with most areas near frequent scheduled transit.'),
    };
  }
  if (g >= 20) {
    return {
      tier: ta ? 'நீண்ட காத்திருப்பு' : 'Long-Wait Bottleneck',
      tone: 'pct-gap',
      summary: ta
        ? 'நிறுத்தங்கள் அருகில் உள்ளன, ஆனால் காத்திருப்பு 15 நிமிடத்திற்கு மேல் உள்ளது — பீக் நேர/இணைப்பு பேருந்துகள் சேர்த்தால் அணுகல் உயரும்.'
        : 'Stops exist nearby, but scheduled waits exceed 15 minutes — adding peak/feeder frequency would quickly raise reliable access.',
    };
  }
  if (f >= 55) {
    return {
      tier: ta ? 'மிதமான அணுகல்' : 'Moderate Access',
      tone: 'pct-mid',
      summary: ta
        ? 'மிதமான நடை-அணுகல்: சில பகுதிகளில் அடிக்கடி சேவை உள்ளது; வெளிப்புறப் பகுதிகளில் குறைவாக உள்ளது.'
        : 'Moderate walk-access: parts of the ward have frequent transit while outer pockets rely on longer walks or rarer service.',
    };
  }
  return {
    tier: ta ? 'குறைந்த சேவைப் பகுதி' : 'Underserved Area',
    tone: 'pct-low',
    summary: ta
      ? 'இந்த நேரத்தில் நடை-அணுகல் குறைவாக உள்ளது — இணைப்புப் பேருந்து கோரிக்கைக்கு Print Brief பயன்படுத்தவும்.'
      : 'Limited walkable transit in this window — use Print Ward Brief to document gaps for feeder buses or frequency improvements.',
  };
}

function renderWardInspector(ward) {
  const m=getWardMetric(ward);
  const gap=waitTimeGapPct(m.any_service_area_pct,m.frequent_service_area_pct);
  const grade=wardAssessment(m.frequent_service_area_pct,gap);
  if (!window._asterDefaultDocTitle) window._asterDefaultDocTitle = document.title;
  document.title = `Ward ${ward.ward_no} (${ward.zone_name}) · ${Number(m.frequent_service_area_pct||0).toFixed(1)}% Frequent — Arugil Chennai`;
  const el=document.getElementById('wardInspector');
  el.hidden=false;
  const ta = typeof civicLang !== 'undefined' && civicLang === 'ta';
  const hasPop = m.frequent_service_pop_pct != null && Number.isFinite(Number(m.frequent_service_pop_pct));
  const popMetricHtml = hasPop ? metricBar(ta ? 'மக்கள் அணுகல் (2025 மதிப்பீடு)' : 'Residents Frequent (2025 est.)', m.frequent_service_pop_pct) : '';
  const popSubHtml = ward.population_modelled != null
    ? (ta
      ? ` · ~${Math.round(Number(ward.population_modelled)).toLocaleString()} மக்கள் (2025 WorldPop)`
      : ` · ~${Math.round(Number(ward.population_modelled)).toLocaleString()} residents (2025 WorldPop)`)
    : '';
  const footExtra = hasPop
    ? (ta
      ? ' மக்கள் தொகை அணுகல் 2025 WorldPop 100 மீ மதிப்பீட்டைப் பயன்படுத்துகிறது (CC-BY-4.0); அதிகாரப்பூர்வ கணக்கெடுப்பு அல்ல.'
      : ' Resident coverage uses modelled 2025 WorldPop 100 m estimates (CC-BY-4.0); not an official census count.')
    : '';
  const lblFreqBar = ta ? 'அடிக்கடி (≥4/மணி) · ≤15 நிமி காத்திருப்பு' : 'Frequent (≥4/hr) · ≤15 min wait';
  const lblAnyBar = ta ? 'ஏதேனும் சேவை · நடை தூரத்தில்' : 'Any Transit · within walk';
  const lblGapBar = ta ? 'அடிக்கடி சேவை இடைவெளி · >15 நிமி காத்திருப்பு' : 'Frequent Transit Coverage Gap · waits >15 min';
  const lblAreaModes = ta ? 'பரப்பு &amp; சேவைகள்' : 'Area &amp; Modes';
  const lblLoadingModes = ta ? 'திட்டமிட்ட சேவைகள் ஏற்றப்படுகிறது…' : 'Loading scheduled modes…';
  const lblFootNote = ta
    ? 'அதிகாரப்பூர்வ GTFS கால அட்டவணையிலிருந்து நிலப்பரப்பு அணுகல் (நேரடி வருகை அல்ல).'
    : 'Land-area coverage from official static GTFS timetables (straight-line walk zone; not live arrivals).';
  const riderRollupHtml = typeof window._arugilRenderWardRiderRollup === 'function' ? window._arugilRenderWardRiderRollup(ward.ward_no) : '';
  const p2Delta = typeof getPhase2WardDelta === 'function' ? getPhase2WardDelta(ward.ward_no) : null;
  const p2BoxHtml = renderPhase2ImpactBoxHtml(p2Delta, Number(m.frequent_service_area_pct || 0), m.frequent_service_pop_pct, ta);
  el.innerHTML=`<div class="sheet-handle" aria-hidden="true"></div><div class="inspector-head"><div class="inspector-title-row"><h3>${ta ? 'வார்டு' : 'Ward'} ${ward.ward_no} · ${escapeText(ward.zone_name)}</h3><span class="ward-tier-badge ${grade.tone}">${grade.tier}</span></div><div class="inspector-head-actions"><button class="brief-btn btn-primary" id="inspectorPrint">${ta ? '🖨 வார்டு அறிக்கை' : '🖨 Print Brief'}</button><button class="brief-btn" id="closeInspector" aria-label="Close ward inspector">×</button></div></div><p class="inspector-takeaway">${grade.summary}</p>${p2BoxHtml}<div class="inspector-metrics">${metricBar(lblFreqBar,m.frequent_service_area_pct)}${metricBar(lblAnyBar,m.any_service_area_pct)}${metricBar(lblGapBar,gap)}${popMetricHtml}<div class="metric inspector-area-card"><div class="metric-label"><span>${lblAreaModes}</span><strong class="tabular-num">${Number(ward.area_km2||0).toFixed(2)} ${ta ? 'கி.மீ²' : 'km²'}${popSubHtml}</strong></div><small id="wardModes">${lblLoadingModes}</small></div></div><div id="wardLiveTraffic" style="margin-top:6px;"></div>${riderRollupHtml}<div class="inspector-action-row"><button class="brief-btn" id="inspectorCopyMemo" type="button">📋 Copy MTC/CUMTA Memo</button><button class="brief-btn" id="inspectorCopyLink" type="button">🔗 Copy Share Link</button><button class="brief-btn" id="inspectorCompare" type="button">⚖ Compare Ward</button><span id="inspectorToast" class="copy-toast" role="status"></span></div><p class="item-sub inspector-footnote">${lblFootNote}${footExtra}</p>`;
  if(typeof window.loadWardLiveTraffic==='function')window.loadWardLiveTraffic(ward.geometry,document.getElementById('wardLiveTraffic'));
  loadReliabilityArchive().catch(()=>null);
  if(typeof civicLang!=='undefined'&&civicLang==='ta')applyCivicLang('ta');
  if(typeof syncUrlState==='function')syncUrlState();
  document.getElementById('inspectorPrint').onclick=()=>openWardBrief(ward);
  document.getElementById('inspectorCopyMemo').onclick=()=>{
    const winLabel=state.wardsData?.windows?.find(w=>w.window_id===state.windowId)?.label||state.windowId;
    const locs=(ward.localities||[]).slice(0,5).join(', ');
    const url=buildShareUrl(ward.ward_no);
    const ctx=window._lastWardCivicContext||{};
    let archiveNote='';
    const arch=reliabilityArchiveData?.summary;
    if(arch&&arch.snapshot_count>0){
      const span=arch.first_ist&&arch.last_ist&&arch.first_ist!==arch.last_ist?`${arch.first_ist} to ${arch.last_ist}`:arch.last_ist||'recent runs';
      archiveNote=`\nMulti-Day Live Reliability Evidence (${arch.snapshot_count} snapshots across ${arch.days_covered} day${arch.days_covered===1?'':'s'}, ${span}):\n`+
        `${arch.avg_city_median_kmph!=null?`- Citywide MTC median bus speed: ${arch.avg_city_median_kmph} km/h`:''}`+
        `${arch.am_peak_median_kmph!=null?` · AM Peak ${arch.am_peak_median_kmph} km/h`:''}`+
        `${arch.pm_peak_median_kmph!=null?` · PM Peak ${arch.pm_peak_median_kmph} km/h`:''}\n`;
      const wc=ward.centroid_wgs84||ward.center_wgs84;
      const nearby=(arch.chronic_bottlenecks||[]).filter(b=>wc&&b.lat!=null&&b.lon!=null&&Math.hypot((b.lon-wc[0])*108,(b.lat-wc[1])*111.3)<=2.5).slice(0,3);
      if(nearby.length){
        archiveNote+='- Nearby chronic slowdowns (≤2.5 km): '+nearby.map(b=>`${b.from_stop} → ${b.to_stop} (avg ${b.avg_speed_kmph??'–'} km/h, ${b.avg_slowdown_pct??'–'}% slower across ${b.appearances} check${b.appearances===1?'':'s'})`).join('; ')+'\n';
      }
    }
    const memo=`Subject: Transit Frequency & Walk-Access Audit — GCC Ward ${ward.ward_no} (${ward.zone_name})\n\n`+
      `Dear MTC / CUMTA / GCC Transit Team,\n\n`+
      `Based on Chennai scheduled GTFS timetable analysis (Arugil அருகில் / ASTER Chennai Explorer, ${winLabel}, ${state.radiusM} m walk radius):\n`+
      `- Ward ${ward.ward_no} (${ward.zone_name}${locs?` — ${locs}`:''}, ${Number(ward.area_km2||0).toFixed(2)} km²)\n`+
      `- Frequent Transit (≥4 trips/hr, ≤15 min wait): ${Number(m.frequent_service_area_pct||0).toFixed(1)}% of ward area\n`+
      `- Any Scheduled Transit within ${state.radiusM} m: ${Number(m.any_service_area_pct||0).toFixed(1)}% of ward area\n`+
      `- Frequent Transit Coverage Gap (stops present, waits >15 min): ${Number(gap).toFixed(1)}%\n`+
      `- Assessment: ${grade.tier} — ${grade.summary}\n`+
      `${ctx.trafficPolice?`- Traffic Police Jurisdiction: ${ctx.trafficPolice}\n`:''}`+
      `${ctx.lawOrderPolice?`- Law & Order Police Station: ${ctx.lawOrderPolice}\n`:''}`+
      `${ctx.airWeather?`- Nearby Air & Weather: ${ctx.airWeather}\n`:''}`+
      archiveNote+
      `${typeof window._arugilRiderMemoAddendum==='function'?window._arugilRiderMemoAddendum(ward.ward_no):''}`+`\n`+
      `Interactive ward audit & verification link: ${url}\n`;
    copyCivicText(memo,'Memo copied — ready to paste into email/WhatsApp');
  };
  document.getElementById('inspectorCopyLink').onclick=()=>{
    copyCivicText(buildShareUrl(ward.ward_no),'Share link copied');
  };
  document.getElementById('inspectorCompare').onclick=()=>{
    toggleCompareArea(`w:${ward.ward_no}`);
    if(compareAreaKeys.length>=2)setCivicTab('table');
    else showInspectorToast(ta ? `வார்டு ${ward.ward_no} ஒப்பீட்டில் சேர்க்கப்பட்டது` : `Added Ward ${ward.ward_no} to compare — pick a 2nd area`);
  };
  document.getElementById('closeInspector').onclick=()=>{state.selectedWardNo=null;el.hidden=true;if(window._asterDefaultDocTitle)document.title=window._asterDefaultDocTitle;document.getElementById('print-brief-btn').style.display='none';document.getElementById('selected-detail').textContent='Tap a ward or preset to inspect coverage.';leafMap?.invalidateSize();resizePublic3dView();if(typeof syncUrlState==='function')syncUrlState();};
  const windowId=state.windowId,calMode=state.calMode;
  loadTransitCatalog().then(()=>{
    if(state.selectedWardNo!==ward.ward_no||state.windowId!==windowId||state.calMode!==calMode)return;
    const modes=transitCatalog.stops.filter(s=>(s.windows?.[calMode]?.[windowId]?.length||0)>0&&pointInWard(s.lon,s.lat,ward.geometry)).flatMap(s=>s.windows[calMode][windowId]);
    const modePrefix = (typeof civicLang !== 'undefined' && civicLang === 'ta') ? 'வார்டில் உள்ள சேவைகள்:' : 'Modes in ward:';
    const modeNone = (typeof civicLang !== 'undefined' && civicLang === 'ta') ? 'இந்த நேரத்தில் சேவை இல்லை' : 'None in this window';
    document.getElementById('wardModes').textContent=`${modePrefix} ${modeNames(modes)||modeNone}`;
  }).catch(()=>{if(document.getElementById('wardModes'))document.getElementById('wardModes').textContent=(typeof civicLang !== 'undefined' && civicLang === 'ta') ? 'சேவை விவரம் கிடைக்கவில்லை.' : 'Mode detail unavailable.';});
  if(activePublicViewMode==='2d'&&leafMap){leafMap.invalidateSize();const layer=wardsGeoLayer?.getLayers().find(l=>l.feature.properties.ward_no===ward.ward_no);if(layer)leafMap.fitBounds(layer.getBounds(),{padding:[30,30],maxZoom:15});}
  if(activePublicViewMode==='3d-city'&&window.AsterMap3D&&typeof window.AsterMap3D.flyToLocation==='function'&&ward.geometry){
    let minLon=Infinity,maxLon=-Infinity,minLat=Infinity,maxLat=-Infinity;
    const walk=c=>{if(!Array.isArray(c))return;if(typeof c[0]==='number'&&typeof c[1]==='number'){if(c[0]<minLon)minLon=c[0];if(c[0]>maxLon)maxLon=c[0];if(c[1]<minLat)minLat=c[1];if(c[1]>maxLat)maxLat=c[1];}else{for(const x of c)walk(x);}};
    walk(ward.geometry.coordinates);
    if(Number.isFinite(minLon)&&Number.isFinite(minLat))window.AsterMap3D.flyToLocation((minLon+maxLon)/2,(minLat+maxLat)/2,15.6);
  }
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

let hub3dScriptPromise = null;
function ensureHub3dLoaded() {
  if (window.AsterHub3D) return Promise.resolve(true);
  if (hub3dScriptPromise) return hub3dScriptPromise;
  const src = document.querySelector('meta[name="aster-hub3d-src"]')?.getAttribute('content') || './assets/hub3d.js';
  hub3dScriptPromise = new Promise((resolve) => {
    const s = document.createElement('script');
    s.src = src;
    s.defer = true;
    s.onload = () => resolve(Boolean(window.AsterHub3D));
    s.onerror = () => resolve(false);
    document.head.appendChild(s);
  });
  return hub3dScriptPromise;
}

const ENABLE_PUBLIC_3D_HUBS = false;

function setPublicViewMode(mode) {
  if (mode === '3d-hub' && !ENABLE_PUBLIC_3D_HUBS) {
    mode = '3d-city';
  }
  const prevMode = activePublicViewMode;
  const saved2d = prevMode === '2d' && leafMap ? { center: leafMap.getCenter(), zoom: leafMap.getZoom() } : null;
  const saved3d = prevMode === '3d-city' && publicMap3dMounted && window.AsterMap3D?.getCameraCenter ? window.AsterMap3D.getCameraCenter() : null;
  activePublicViewMode = mode;
  document.getElementById('map-wrap')?.classList.toggle('is-3d', mode === '3d-city');
  document.getElementById('auditStage')?.classList.toggle('is-3d', mode === '3d-city');
  const leafEl = document.getElementById('leaflet-map');
  const svgEl = document.getElementById('ward-map');
  const map3dEl = document.getElementById('map3dContainer');
  const hub3dEl = document.getElementById('hub3dContainer');
  const toolsEl = document.querySelector('.map-tools');
  const btnMap = { '2d': 'view2dBtn', '3d-city': 'view3dCityBtn', '3d-hub': 'view3dHubBtn' };
  for (const [m, id] of Object.entries(btnMap)) {
    const btn = document.getElementById(id);
    if (btn) btn.setAttribute('aria-pressed', String(m === mode));
    if (m === '3d-hub' && btn) btn.hidden = !ENABLE_PUBLIC_3D_HUBS;
  }
  if (toolsEl) toolsEl.hidden = mode !== '2d';
  const liveStatusEl = document.getElementById('liveTrafficStatus');
  if (liveStatusEl) liveStatusEl.hidden = mode !== '2d';
  if (mode === '2d') {
    if (map3dEl) { map3dEl.hidden = true; map3dEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = true; hub3dEl.style.display = 'none'; }
    renderMap();
    if (saved3d && leafMap && Number.isFinite(saved3d.lat) && Number.isFinite(saved3d.lon)) {
      leafMap.invalidateSize();
      leafMap.setView([saved3d.lat, saved3d.lon], Math.max(11, Math.min(17, Math.round(saved3d.zoom))));
    }
    if (typeof syncUrlState === 'function') syncUrlState();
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
      if (saved2d && saved2d.zoom >= 13 && typeof window.AsterMap3D.flyToLocation === 'function') {
        setTimeout(() => {
          if (activePublicViewMode === '3d-city') {
            window.AsterMap3D.flyToLocation(saved2d.center.lng, saved2d.center.lat, Math.max(15.0, Math.min(17, saved2d.zoom + 0.6)));
          }
        }, 450);
      }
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
    if (typeof syncUrlState === 'function') syncUrlState();
    return;
  }
  if (mode === '3d-hub') {
    if (map3dEl) { map3dEl.hidden = true; map3dEl.style.display = 'none'; }
    if (hub3dEl) { hub3dEl.hidden = false; hub3dEl.style.display = 'block'; }
    ensureHub3dLoaded().then((ok) => {
      if (activePublicViewMode !== '3d-hub') return;
      if (ok && window.AsterHub3D && hub3dEl) {
        if (!publicHub3dMounted) {
          window.AsterHub3D.mount(hub3dEl, {
            edition: 'public',
            initialHub: 'st_thomas_mount',
            stops: buildPublicStopsFor3d(),
          });
          publicHub3dMounted = true;
        } else {
          window.AsterHub3D.resize();
          window.AsterHub3D.updateStops?.(buildPublicStopsFor3d());
        }
        if (!transitCatalog) {
          loadTransitCatalog()
            .then(() => {
              window.AsterHub3D?.updateStops?.(buildPublicStopsFor3d());
            })
            .catch(() => {});
        }
      } else if (hub3dEl) {
        hub3dEl.innerHTML = '<div class="aster-3d-fallback" style="padding:24px;color:var(--muted);">3D Hub Diorama module is unavailable.</div>';
      }
    });
  }
}

document.getElementById('view2dBtn')?.addEventListener('click', () => { setPublicViewMode('2d'); const d=document.getElementById('view3dDrawer'); if(d)d.open=false; });
document.getElementById('view3dCityBtn')?.addEventListener('click', () => { setPublicViewMode('3d-city'); const d=document.getElementById('view3dDrawer'); if(d)d.open=false; });
document.getElementById('view3dHubBtn')?.addEventListener('click', () => { setPublicViewMode('3d-hub'); const d=document.getElementById('view3dDrawer'); if(d)d.open=false; });
window.addEventListener('resize', resizePublic3dView);

// ---- Civic Portal: 200-Ward Data Table, CSV/GeoJSON Export, Ward Compare, Live Ops & Deep Links ----
let activeCivicTab = 'audit';
let tableSortCol = 'gap';
let tableSortAsc = false;
let compareAreaKeys = [];
let outerCmaFilterBodyId = null;
let liveOpsCache = { summary: null, bottlenecks: [], buses: [], alerts: [], recentAlerts: [], fetchedAt: '' };

function showInspectorToast(msg) {
  const el = document.getElementById('inspectorToast');
  if (!el) return;
  el.textContent = msg;
  clearTimeout(el._t);
  el._t = setTimeout(() => { if (el.textContent === msg) el.textContent = ''; }, 3200);
}

function copyCivicText(text, okMsg) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => showInspectorToast(okMsg)).catch(() => fallbackCopy(text, okMsg));
  } else {
    fallbackCopy(text, okMsg);
  }
}

function fallbackCopy(text, okMsg) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand('copy'); showInspectorToast(okMsg); } catch (_) {}
  ta.remove();
}

function buildShareUrl(wardNo, outerBodyId) {
  const u = new URL(window.location.href);
  u.searchParams.set('tab', activeCivicTab);
  u.searchParams.set('window', state.windowId);
  u.searchParams.set('radius', String(state.radiusM));
  if (state.regionScope && state.regionScope !== 'metro') u.searchParams.set('region', state.regionScope); else u.searchParams.delete('region');
  if (typeof civicLang !== 'undefined' && civicLang === 'ta') u.searchParams.set('lang', 'ta'); else u.searchParams.delete('lang');
  if (state.zone) u.searchParams.set('zone', state.zone); else u.searchParams.delete('zone');
  const w = wardNo !== undefined ? wardNo : state.selectedWardNo;
  const ab = outerBodyId !== undefined ? outerBodyId : state.selectedOuterBodyId;
  if (ab) {
    u.searchParams.set('area', String(ab));
    u.searchParams.delete('ward');
  } else if (w != null) {
    u.searchParams.set('ward', String(w));
    u.searchParams.delete('area');
  } else {
    u.searchParams.delete('ward');
    u.searchParams.delete('area');
  }
  if (activePublicViewMode && activePublicViewMode !== '2d') u.searchParams.set('view', activePublicViewMode); else u.searchParams.delete('view');
  const routeFilterVal = (document.getElementById('liveBusRouteFilter')?.value || '').trim();
  if (routeFilterVal) u.searchParams.set('route', routeFilterVal); else u.searchParams.delete('route');
  if (compareAreaKeys.length) u.searchParams.set('compare', compareAreaKeys.join(',')); else u.searchParams.delete('compare');
  return u.toString();
}

function syncUrlState() {
  try {
    const next = buildShareUrl(state.selectedWardNo, state.selectedOuterBodyId);
    window.history.replaceState(null, '', next);
  } catch (_) {}
}

function setRegionScope(scope) {
  const next = ['metro', 'gcc', 'outer'].includes(scope) ? scope : 'metro';
  state.regionScope = next;
  document.querySelectorAll('[data-region-scope]').forEach((b) => {
    b.setAttribute('aria-pressed', String(b.dataset.regionScope === next));
  });
  const trf = document.getElementById('tableRegionFilter');
  if (trf && trf.value !== next) trf.value = next;
  if (next === 'gcc' && state.selectedOuterBodyId) {
    state.selectedOuterBodyId = null;
    const insp = document.getElementById('wardInspector');
    if (insp) insp.hidden = true;
  } else if (next === 'outer' && state.selectedWardNo != null) {
    state.selectedWardNo = null;
    const insp = document.getElementById('wardInspector');
    if (insp) insp.hidden = true;
  }
  renderAll();
  if (activeCivicTab === 'table') {
    renderWardsTable();
    renderCompareBar();
  }
  if (activePublicViewMode === '2d' && typeof leafMap !== 'undefined' && leafMap && !state.selectedWardNo && !state.selectedOuterBodyId) {
    setTimeout(() => {
      if (!leafMap) return;
      leafMap.invalidateSize();
      const grp = window.L.featureGroup();
      if (next !== 'outer' && typeof wardsGeoLayer !== 'undefined' && wardsGeoLayer) grp.addLayer(wardsGeoLayer);
      if (next !== 'gcc' && typeof metroBodiesLayer !== 'undefined' && metroBodiesLayer) grp.addLayer(metroBodiesLayer);
      const b = grp.getLayers().length ? grp.getBounds() : wardsGeoLayer?.getBounds();
      if (b && b.isValid()) leafMap.fitBounds(b, { padding: [18, 18] });
    }, 50);
  }
  syncUrlState();
}

function setCivicTab(tab) {
  activeCivicTab = ['audit', 'table', 'live', 'transit'].includes(tab) ? tab : 'audit';
  document.querySelectorAll('[data-civic-tab]').forEach((b) => {
    b.setAttribute('aria-pressed', String(b.dataset.civicTab === activeCivicTab));
  });
  const mainEl = document.getElementById('civicMain');
  const sidebarEl = document.getElementById('civicSidebar');
  const auditEl = document.getElementById('auditStage');
  const tableEl = document.getElementById('tableStage');
  const liveEl = document.getElementById('liveStage');
  const isFull = activeCivicTab === 'table' || activeCivicTab === 'live';

  if (mainEl) mainEl.classList.toggle('full-width', isFull);
  if (sidebarEl) sidebarEl.hidden = isFull;
  if (auditEl) auditEl.hidden = isFull;
  if (tableEl) tableEl.hidden = activeCivicTab !== 'table';
  if (liveEl) liveEl.hidden = activeCivicTab !== 'live';

  if (activeCivicTab === 'audit' || activeCivicTab === 'transit') {
    const isTransit = activeCivicTab === 'transit';
    document.getElementById('publicWards').hidden = isTransit;
    document.getElementById('publicTransit').hidden = !isTransit;
    document.querySelectorAll('[data-public-view]').forEach((b) => {
      b.setAttribute('aria-pressed', String((b.dataset.publicView === 'transit') === isTransit));
    });
    if (isTransit) loadTransitCatalog().then(renderTransit).catch(showTransitError);
    if (activePublicViewMode === '2d' && leafMap) setTimeout(() => leafMap.invalidateSize(), 60);
    resizePublic3dView();
  } else if (activeCivicTab === 'table') {
    renderWardsTable();
    renderCompareBar();
  } else if (activeCivicTab === 'live') {
    if (!liveOpsCache.fetchedAt) loadLiveOps();
    else renderLiveOps();
  }
  syncUrlState();
}

function areaDropoffPp(item) {
  const byCal = item.metrics?.[state.calMode] || {};
  const radKey = String(state.radiusM);
  const am = Number(byCal?.weekday_am?.[radKey]?.frequent_service_area_pct ?? 0);
  const eve = Number(byCal?.late_evening?.[radKey]?.frequent_service_area_pct ?? 0);
  return Number(Math.max(0, am - eve).toFixed(1));
}
function wardDropoffPp(ward) {
  return areaDropoffPp(ward);
}

function renderZoneRollup() {
  const strip = document.getElementById('zoneRollupStrip');
  if (!strip) return;
  const wards = state.wardsData?.wards || [];
  const outerBodies = state.metroBodiesData?.bodies || [];
  const regScope = document.getElementById('tableRegionFilter')?.value || state.regionScope || 'metro';
  const activeZone = document.getElementById('tableZoneFilter')?.value || '';
  const map = new Map();
  if (regScope !== 'outer') {
    for (const w of wards) {
      const key = w.zone_no;
      if (!map.has(key)) map.set(key, { zone_no: w.zone_no, zone_name: w.zone_name, n: 0, freqSum: 0, gapSum: 0, dropSum: 0 });
      const g = map.get(key);
      const m = getWardMetric(w);
      const freq = Number(m.frequent_service_area_pct || 0);
      const any = Number(m.any_service_area_pct || 0);
      g.n += 1;
      g.freqSum += freq;
      g.gapSum += waitTimeGapPct(any, freq);
      g.dropSum += areaDropoffPp(w);
    }
  }
  if (regScope !== 'gcc' && outerBodies.length) {
    for (const [key, ringId, label] of [
      ['OUTER_CMA', 'outer_cma', 'Outer CMA'],
      ['EXT_METRO', 'extended_metro', 'Extended Metro'],
    ]) {
      const grp = outerBodies.filter((b) => b.ring === ringId);
      if (!grp.length) continue;
      let freqSum = 0, gapSum = 0, dropSum = 0;
      for (const b of grp) {
        const m = getOuterBodyMetric(b);
        const freq = Number(m.frequent_service_area_pct || 0);
        const any = Number(m.any_service_area_pct || 0);
        freqSum += freq;
        gapSum += waitTimeGapPct(any, freq);
        dropSum += areaDropoffPp(b);
      }
      map.set(key, { zone_no: key === 'OUTER_CMA' ? 'OUTER' : 'EXT', zone_name: label, key, n: grp.length, freqSum, gapSum, dropSum });
    }
  }
  const zones = [...map.values()];
  strip.innerHTML = zones
    .map((z) => {
      const rKey = z.key || z.zone_no;
      const af = (z.freqSum / z.n).toFixed(0);
      const ag = (z.gapSum / z.n).toFixed(0);
      const ad = (z.dropSum / z.n).toFixed(0);
      return `<button type="button" class="zone-rollup-card" data-rollup-zone="${escapeText(rKey)}" aria-pressed="${String(activeZone === rKey)}">
        <strong>${escapeText(z.zone_no)} · ${escapeText(z.zone_name)} (${z.n})</strong>
        <span>Freq ${af}% · Gap ${ag}% · Drop -${ad}pp</span>
      </button>`;
    })
    .join('');
  strip.querySelectorAll('[data-rollup-zone]').forEach((btn) => {
    btn.onclick = () => {
      const sel = document.getElementById('tableZoneFilter');
      if (!sel) return;
      sel.value = sel.value === btn.dataset.rollupZone ? '' : btn.dataset.rollupZone;
      renderWardsTable();
    };
  });
}

function getFilteredTableRows() {
  const wards = state.wardsData?.wards || [];
  const outerBodies = state.metroBodiesData?.bodies || [];
  const regScope = document.getElementById('tableRegionFilter')?.value || state.regionScope || 'metro';
  const q = (document.getElementById('tableSearch')?.value || '').trim().toLowerCase();
  const z = document.getElementById('tableZoneFilter')?.value || '';
  const tier = document.getElementById('tableTierFilter')?.value || 'all';

  const rows = [];
  if (regScope !== 'outer' && z !== 'OUTER_CMA' && z !== 'EXT_METRO') {
    for (const w of wards) {
      if (z && w.zone_no !== z) continue;
      const m = getWardMetric(w);
      const freq = Number(m.frequent_service_area_pct || 0);
      const any = Number(m.any_service_area_pct || 0);
      const gap = waitTimeGapPct(any, freq);
      const dropoff = areaDropoffPp(w);
      if (tier === 'critical' && !(freq < 35)) continue;
      if (tier === 'low' && !(freq >= 35 && freq < 55)) continue;
      if (tier === 'gap' && !(gap >= 15)) continue;
      if (tier === 'dropoff' && !(dropoff >= 20)) continue;
      if (tier === 'strong' && !(freq >= 90)) continue;
      const locs = (w.localities || []).join(', ');
      const keyStopsList = (w.key_stops || []).filter((st) => {
        const low = st.toLowerCase();
        return !(w.localities || []).some((loc) => loc.toLowerCase().includes(low));
      });
      const keyStops = keyStopsList.join(', ');
      if (q) {
        const hay = `ward ${w.ward_no} ${w.zone_no} ${w.zone_name} ${locs} ${keyStops} ${w.localities_search || ''}`.toLowerCase();
        if (!hay.includes(q)) continue;
      }
      rows.push({
        kind: 'ward',
        jurisdiction_type: 'gcc_ward',
        area_id: w.unit_id,
        ward: w,
        ward_no: w.ward_no,
        zone_no: w.zone_no,
        zone_name: w.zone_name,
        localities: locs,
        key_stops: keyStops,
        localities_list: w.localities || [],
        key_stops_list: keyStopsList,
        area_km2: Number(w.area_km2 || 0),
        population_modelled: w.population_modelled != null ? Number(w.population_modelled) : null,
        frequent_pop: m.frequent_service_pop_pct != null ? Number(m.frequent_service_pop_pct) : null,
        frequent: freq,
        any,
        gap,
        dropoff,
        grade: wardAssessment(freq, gap),
      });
    }
  }

  if (regScope !== 'gcc' && outerBodies.length) {
    for (let idx = 0; idx < outerBodies.length; idx += 1) {
      const b = outerBodies[idx];
      const zKey = b.ring === 'outer_cma' ? 'OUTER_CMA' : 'EXT_METRO';
      if (z && z !== zKey) continue;
      const m = getOuterBodyMetric(b);
      const freq = Number(m.frequent_service_area_pct || 0);
      const any = Number(m.any_service_area_pct || 0);
      const gap = waitTimeGapPct(any, freq);
      const dropoff = areaDropoffPp(b);
      if (tier === 'critical' && !(freq < 35)) continue;
      if (tier === 'low' && !(freq >= 35 && freq < 55)) continue;
      if (tier === 'gap' && !(gap >= 15)) continue;
      if (tier === 'dropoff' && !(dropoff >= 20)) continue;
      if (tier === 'strong' && !(freq >= 90)) continue;
      const locs = (b.localities || []).join(', ');
      const keyStops = (b.key_stops || []).join(', ');
      if (q) {
        const hay = `${b.id} ${b.name} ${b.name_local || ''} ${b.ring} ${locs} ${keyStops} ${b.localities_search || ''}`.toLowerCase();
        if (!hay.includes(q)) continue;
      }
      rows.push({
        kind: 'outer',
        jurisdiction_type: b.ring === 'outer_cma' ? 'outer_cma_subdistrict' : 'extended_metro_subdistrict',
        area_id: b.id,
        body: b,
        ward_no: 1000 + idx + 1,
        zone_no: b.ring === 'outer_cma' ? 'OUTER' : 'EXT',
        zone_name: b.name,
        localities: locs,
        key_stops: keyStops,
        localities_list: b.localities || [],
        key_stops_list: b.key_stops || [],
        area_km2: Number(b.area_km2 || 0),
        population_modelled: b.population_modelled != null ? Number(b.population_modelled) : null,
        frequent_pop: m.frequent_service_pop_pct != null ? Number(m.frequent_service_pop_pct) : null,
        frequent: freq,
        any,
        gap,
        dropoff,
        grade: wardAssessment(freq, gap),
      });
    }
  }

  rows.sort((a, b) => {
    let cmp = 0;
    if (tableSortCol === 'zone_name') cmp = a.zone_name.localeCompare(b.zone_name);
    else cmp = (a[tableSortCol] ?? 0) - (b[tableSortCol] ?? 0);
    return tableSortAsc ? cmp : -cmp;
  });
  return rows;
}

function renderWardsTable() {
  const tbody = document.getElementById('wardsTableBody');
  if (!tbody) return;
  renderZoneRollup();
  const rows = getFilteredTableRows();
  const winLabel = state.wardsData?.windows?.find((w) => w.window_id === state.windowId)?.label || state.windowId;
  const note = document.getElementById('tableScopeNote');
  const totalPool = (state.wardsData?.wards || []).length + (state.metroBodiesData?.bodies || []).length;
  if (note) {
    note.textContent = `Showing ${rows.length} of ${totalPool} metro areas · ${winLabel} · ${state.radiusM} m walk radius · Click zone cards or column headers to filter & sort.`;
  }
  document.querySelectorAll('#wardsDataTable thead th[data-sort-col]').forEach((th) => {
    const base = th.dataset.baseLabel || th.textContent.replace(/[▲▼]/g, '').trim();
    th.dataset.baseLabel = base;
    th.textContent = th.dataset.sortCol === tableSortCol ? `${base} ${tableSortAsc ? '▲' : '▼'}` : base;
  });
  const ta = typeof civicLang !== 'undefined' && civicLang === 'ta';
  tbody.innerHTML = rows
    .map((r) => {
      const dropStyle = r.dropoff >= 25 ? 'color:#f87171;' : r.dropoff >= 15 ? 'color:#fbbf24;' : '';
      const popBadge = r.frequent_pop != null ? `<div style="font-size:10.5px;color:var(--muted);">Pop: ${r.frequent_pop.toFixed(1)}%</div>` : '';
      const curHtml = (r.localities_list || []).map((l) => `<span class="loc-tag">${escapeText(l)}</span>`);
      const stopHtml = (r.key_stops_list || []).slice(0, curHtml.length ? 2 : 3).map((s) => `<span class="loc-tag loc-tag-stop">${escapeText(s)}</span>`);
      const locCellHtml = curHtml.concat(stopHtml).join(' ') || `<span style="color:var(--muted);font-size:11px;">${ta ? 'பகுதியில் நிறுத்தம் இல்லை' : 'No stops in area'}</span>`;

      if (r.kind === 'outer') {
        const b = r.body;
        const cmpKey = `o:${b.id}`;
        const inCmp = compareAreaKeys.includes(cmpKey);
        const p2O = typeof getPhase2OuterDelta === 'function' ? getPhase2OuterDelta(b.id) : null;
        const p2OChip = p2O && (p2O.d_freq > 0.04 || p2O.m_d > 0.04)
          ? `<div class="p2-table-delta">${p2O.m_d > 0.04 ? `Metro +${Number(p2O.m_d).toFixed(1)} pp` : ''}${p2O.m_d > 0.04 && p2O.d_freq > 0.04 ? ' · ' : ''}${p2O.d_freq > 0.04 ? `All +${Number(p2O.d_freq).toFixed(1)} pp` : ''}</div>`
          : '';
        const ringCls = b.ring === 'outer_cma' ? 'outer-cma' : 'extended-metro';
        const ringTxt = b.ring === 'outer_cma' ? (ta ? 'வெளி CMA' : 'Outer CMA') : (ta ? 'விரிவு மெட்ரோ' : 'Extended');
        const label = ta && b.name_local ? b.name_local : b.name;
        return `<tr class="outer-table-row">
          <td class="num"><span class="ring-badge ${ringCls}">${escapeText(ringTxt)}</span></td>
          <td><strong>${escapeText(label)}</strong></td>
          <td><div class="table-locs">${locCellHtml}</div></td>
          <td class="num">${r.area_km2.toFixed(1)}</td>
          <td class="num">${r.frequent.toFixed(1)}%${p2OChip}${popBadge}</td>
          <td class="num">${r.any.toFixed(1)}%</td>
          <td class="num">${r.gap.toFixed(1)}%</td>
          <td class="num" style="${dropStyle}">${r.dropoff > 0 ? `-${r.dropoff.toFixed(1)} pp` : '0.0 pp'}</td>
          <td><span class="ward-tier-badge ${r.grade.tone}">${escapeText(r.grade.tier)}</span></td>
          <td><div class="row-actions">
            <button type="button" class="brief-btn" data-tbl-outer-inspect="${escapeText(b.id)}">Map</button>
            <button type="button" class="brief-btn" data-tbl-outer-brief="${escapeText(b.id)}">Brief</button>
            <button type="button" class="brief-btn" data-tbl-compare-key="${escapeText(cmpKey)}" aria-pressed="${inCmp}">${inCmp ? '✓ Cmp' : 'Cmp'}</button>
          </div></td>
        </tr>`;
      }

      const cmpKey = `w:${r.ward_no}`;
      const inCmp = compareAreaKeys.includes(cmpKey);
      const p2W = typeof getPhase2WardDelta === 'function' ? getPhase2WardDelta(r.ward_no) : null;
      const p2WChip = p2W && (p2W.d_freq > 0.04 || p2W.m_d > 0.04)
        ? `<div class="p2-table-delta">${p2W.m_d > 0.04 ? `Metro +${Number(p2W.m_d).toFixed(1)} pp` : ''}${p2W.m_d > 0.04 && p2W.d_freq > 0.04 ? ' · ' : ''}${p2W.d_freq > 0.04 ? `All +${Number(p2W.d_freq).toFixed(1)} pp` : ''}</div>`
        : '';
      return `<tr>
        <td class="num">#${r.ward_no}</td>
        <td>${escapeText(r.zone_no)} · ${escapeText(r.zone_name)}</td>
        <td><div class="table-locs">${locCellHtml}</div></td>
        <td class="num">${r.area_km2.toFixed(2)}</td>
        <td class="num">${r.frequent.toFixed(1)}%${p2WChip}${popBadge}</td>
        <td class="num">${r.any.toFixed(1)}%</td>
        <td class="num">${r.gap.toFixed(1)}%</td>
        <td class="num" style="${dropStyle}">${r.dropoff > 0 ? `-${r.dropoff.toFixed(1)} pp` : '0.0 pp'}</td>
        <td><span class="ward-tier-badge ${r.grade.tone}">${escapeText(r.grade.tier)}</span></td>
        <td><div class="row-actions">
          <button type="button" class="brief-btn" data-tbl-inspect="${r.ward_no}">Map</button>
          <button type="button" class="brief-btn" data-tbl-brief="${r.ward_no}">Brief</button>
          <button type="button" class="brief-btn" data-tbl-compare-key="${cmpKey}" aria-pressed="${inCmp}">${inCmp ? '✓ Cmp' : 'Cmp'}</button>
        </div></td>
      </tr>`;
    })
    .join('');
}

function resolveCompareItem(key) {
  const sKey = String(key || '').trim();
  if (!sKey) return null;
  if (sKey.startsWith('o:')) {
    const id = sKey.slice(2);
    const b = state.metroBodiesData?.bodies?.find((x) => x.id === id);
    if (!b) return null;
    const m = typeof getOuterBodyMetric === 'function' ? getOuterBodyMetric(b) : { any_service_area_pct: 0, frequent_service_area_pct: 0 };
    const freq = Number(m.frequent_service_area_pct || 0);
    const any = Number(m.any_service_area_pct || 0);
    const gap = waitTimeGapPct(any, freq);
    return {
      key: `o:${b.id}`,
      shortLabel: b.name,
      title: `${b.name} (${b.ring === 'outer_cma' ? 'Outer CMA' : 'Extended Metro'})`,
      freq,
      any,
      gap,
      area_km2: Number(b.area_km2 || 0),
    };
  }
  const n = sKey.startsWith('w:') ? Number(sKey.slice(2)) : Number(sKey);
  const w = state.wardsData?.wards?.find((x) => x.ward_no === n);
  if (!w) return null;
  const m = getWardMetric(w);
  const freq = Number(m.frequent_service_area_pct || 0);
  const any = Number(m.any_service_area_pct || 0);
  const gap = waitTimeGapPct(any, freq);
  return {
    key: `w:${w.ward_no}`,
    shortLabel: `Ward #${w.ward_no}`,
    title: `Ward #${w.ward_no} · ${w.zone_name}`,
    freq,
    any,
    gap,
    area_km2: Number(w.area_km2 || 0),
  };
}

function toggleCompareArea(areaKey) {
  const k = String(areaKey || '').trim();
  if (!k) return;
  const idx = compareAreaKeys.indexOf(k);
  if (idx >= 0) compareAreaKeys.splice(idx, 1);
  else {
    if (compareAreaKeys.length >= 2) compareAreaKeys.shift();
    compareAreaKeys.push(k);
  }
  renderCompareBar();
  if (activeCivicTab === 'table') renderWardsTable();
  syncUrlState();
}

function toggleCompareWard(wardNo) {
  toggleCompareArea(`w:${Number(wardNo)}`);
}

function renderCompareBar() {
  const bar = document.getElementById('wardCompareBar');
  if (!bar) return;
  if (!compareAreaKeys.length) {
    bar.hidden = true;
    bar.innerHTML = '';
    return;
  }
  const items = compareAreaKeys.map(resolveCompareItem).filter(Boolean);
  if (!items.length) {
    bar.hidden = true;
    bar.innerHTML = '';
    return;
  }
  bar.hidden = false;
  let html = items
    .map(
      (it) => `<div class="compare-card">
      <h4><span>${escapeText(it.title)}</span><button type="button" class="brief-btn" data-cmp-remove="${escapeText(it.key)}">×</button></h4>
      <div>Frequent: <strong>${it.freq.toFixed(1)}%</strong> · Any: <strong>${it.any.toFixed(1)}%</strong> · Gap: <strong>${it.gap.toFixed(1)}%</strong> · Area: ${it.area_km2.toFixed(1)} km²</div>
    </div>`
    )
    .join('');
  if (items.length === 2) {
    const df = items[1].freq - items[0].freq;
    const dg = items[1].gap - items[0].gap;
    html += `<div class="compare-card">
      <h4><span>Difference (${escapeText(items[1].shortLabel)} vs ${escapeText(items[0].shortLabel)})</span><button type="button" class="brief-btn" id="clearCompareBtn">Clear</button></h4>
      <div>Frequent Δ: <strong>${df >= 0 ? '+' : ''}${df.toFixed(1)} pp</strong> · Frequent Transit Coverage Gap Δ: <strong>${dg >= 0 ? '+' : ''}${dg.toFixed(1)} pp</strong></div>
    </div>`;
  }
  bar.innerHTML = html;
  bar.querySelectorAll('[data-cmp-remove]').forEach((b) => {
    b.onclick = () => toggleCompareArea(b.dataset.cmpRemove);
  });
  const clr = document.getElementById('clearCompareBtn');
  if (clr) clr.onclick = () => { compareAreaKeys = []; renderCompareBar(); renderWardsTable(); syncUrlState(); };
}

function downloadTextFile(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function csvCell(v) {
  const s = String(v == null ? '' : v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function exportWardsCsv() {
  const rows = getFilteredTableRows();
  const header = ['area_id', 'jurisdiction_type', 'ward_no', 'zone_no', 'zone_name', 'localities', 'key_stops', 'area_km2', 'population_modelled_2025', 'frequent_pct', 'frequent_pop_pct_est', 'any_transit_pct', 'wait_time_gap_pct', 'am_to_eve_dropoff_pp', 'access_tier', 'window_id', 'radius_m'];
  const lines = [header.join(',')].concat(
    rows.map((r) =>
      [
        r.area_id || '',
        r.jurisdiction_type || 'gcc_ward',
        r.kind === 'outer' ? '' : r.ward_no,
        r.zone_no,
        r.zone_name,
        r.localities,
        r.key_stops || '',
        r.area_km2.toFixed(3),
        r.population_modelled != null ? Math.round(r.population_modelled) : '',
        r.frequent.toFixed(2),
        r.frequent_pop != null ? r.frequent_pop.toFixed(2) : '',
        r.any.toFixed(2),
        r.gap.toFixed(2),
        r.dropoff.toFixed(2),
        r.grade.tier,
        state.windowId,
        state.radiusM,
      ]
        .map(csvCell)
        .join(',')
    )
  );
  downloadTextFile(`chennai-metro-areas-${state.windowId}-${state.radiusM}m.csv`, lines.join('\n') + '\n', 'text/csv;charset=utf-8');
}

function exportWardsGeoJson() {
  const rows = getFilteredTableRows();
  const fc = {
    type: 'FeatureCollection',
    metadata: { city: 'Chennai Metro Region', scope: state.regionScope, window_id: state.windowId, radius_m: state.radiusM, calendar_mode: state.calMode },
    features: rows.map((r) => ({
      type: 'Feature',
      properties: {
        area_id: r.area_id || '',
        jurisdiction_type: r.jurisdiction_type || 'gcc_ward',
        ward_no: r.kind === 'outer' ? null : r.ward_no,
        zone_no: r.zone_no,
        zone_name: r.zone_name,
        localities: r.localities,
        key_stops: r.key_stops || '',
        area_km2: r.area_km2,
        population_modelled_2025: r.population_modelled != null ? Math.round(r.population_modelled) : null,
        frequent_service_area_pct: r.frequent,
        frequent_service_pop_pct: r.frequent_pop,
        any_service_area_pct: r.any,
        wait_time_gap_pct: r.gap,
        am_to_eve_dropoff_pp: r.dropoff,
        access_tier: r.grade.tier,
      },
      geometry: (r.ward || r.body).geometry,
    })),
  };
  downloadTextFile(`chennai-metro-areas-${state.windowId}-${state.radiusM}m.geojson`, JSON.stringify(fc, null, 2), 'application/geo+json;charset=utf-8');
}

async function loadLiveOps() {
  const summaryEl = document.getElementById('liveOpsSummary');
  const minBuses = Number(document.getElementById('liveMinBuses')?.value || 3) || 1;
  if (summaryEl) summaryEl.textContent = 'Loading live Chennai MTC buses, road speeds, and police alerts…';
  try {
    // M2: Prefer edge-cached /api/live single-request proxy on Vercel; fall back gracefully on static/offline hosts
    const [proxyRes, arch] = await Promise.all([
      fetch(`/api/live?min_buses=${minBuses}`, { headers: { Accept: 'application/json' } })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      loadReliabilityArchive(),
    ]);
    if (arch) reliabilityArchiveData = arch;
    if (proxyRes && proxyRes.schema_version === 'arugil-live-proxy/v1' && Array.isArray(proxyRes.buses)) {
      liveOpsCache = {
        summary: proxyRes.summary || null,
        bottlenecks: proxyRes.bottlenecks || [],
        buses: proxyRes.buses || [],
        alerts: proxyRes.alerts || [],
        recentAlerts: proxyRes.recentAlerts || [],
        fetchedAt: proxyRes.fetchedAt || '',
      };
      renderLiveOps();
      return;
    }

    const [sum, sp, al, alHist, vp, tu] = await Promise.all([
      fetch('https://api.reclaim.city/traffic/v1/chennai').then((r) => r.json()).catch(() => null),
      fetch(`https://api.reclaim.city/traffic/v1/chennai/speeds?sort=congested&min_buses=${minBuses}&limit=40`).then((r) => r.json()).catch(() => ({ features: [] })),
      fetch('https://api.reclaim.city/traffic/v1/chennai/alerts?limit=50').then((r) => r.json()).catch(() => ({ features: [] })),
      fetch('https://api.reclaim.city/traffic/v1/chennai/alerts/history?limit=5').then((r) => r.json()).catch(() => ({ features: [] })),
      fetch('https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json').then((r) => r.json()).catch(() => ({ entity: [] })),
      fetch('https://maps.reclaim.city/mapsv2/rt/trip_updates.json').then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]);

    const etaMap = new Map();
    for (const e of (tu && tu.entity) || []) {
      const u = e && (e.tripUpdate || e.trip_update);
      if (!u) continue;
      const trip = u.trip || {}, veh = u.vehicle || {};
      const stus = u.stopTimeUpdate || u.stop_time_update || [];
      const first = Array.isArray(stus) && stus.length ? stus[0] : null;
      const arr = first && (first.arrival || first.departure) ? (first.arrival || first.departure) : {};
      const delaySec = arr.delay != null ? Number(arr.delay) : null;
      const etaTs = arr.time != null ? Number(arr.time) : null;
      const stopEtas = {};
      if (Array.isArray(stus)) {
        for (const stu of stus) {
          const sid = String(stu?.stopId || stu?.stop_id || '');
          if (!sid) continue;
          const a = stu.arrival || stu.departure || {};
          const ts = a.time != null ? Number(a.time) : null;
          const ds = a.delay != null ? Number(a.delay) : null;
          stopEtas[sid] = {
            etaTs: Number.isFinite(ts) && ts > 0 ? ts : null,
            delayMin: Number.isFinite(ds) ? Math.round(ds / 60) : null,
          };
        }
      }
      const info = {
        stopId: first ? String(first.stopId || first.stop_id || '') : '',
        delayMin: Number.isFinite(delaySec) ? Math.round(delaySec / 60) : null,
        etaIst: Number.isFinite(etaTs) && etaTs > 0
          ? new Date(etaTs * 1000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })
          : '',
        stopEtas,
      };
      if (trip.tripId || trip.trip_id) etaMap.set('t:' + (trip.tripId || trip.trip_id), info);
      if (veh.id || veh.label) etaMap.set('v:' + (veh.id || veh.label), info);
    }

    const buses = [];
    for (const e of (vp && vp.entity) || []) {
      const v = e && e.vehicle, pos = v && v.position;
      if (!pos) continue;
      const lat = Number(pos.latitude), lon = Number(pos.longitude);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
      const trip = v.trip || {}, veh = v.vehicle || {};
      const routeId = String(trip.routeId || trip.route_id || '');
      const tripId = String(trip.tripId || trip.trip_id || '');
      const vehId = String(veh.label || veh.id || e.id || 'MTC');
      const rawSpeed = pos.speed != null ? Number(pos.speed) : null;
      const speedKmph = Number.isFinite(rawSpeed) && rawSpeed > 0 ? (rawSpeed <= 30 ? rawSpeed * 3.6 : rawSpeed) : null;
      const eta = (tripId && etaMap.get('t:' + tripId)) || etaMap.get('v:' + vehId) || null;
      buses.push({
        routeId: routeId || 'Unassigned',
        hasRoute: Boolean(routeId),
        vehId,
        lat,
        lon,
        speedKmph,
        delayMin: eta ? eta.delayMin : null,
        etaIst: eta ? eta.etaIst : '',
        stopId: eta ? eta.stopId : '',
        stopEtas: eta ? eta.stopEtas : null,
      });
    }
    buses.sort((a, b) => (b.hasRoute - a.hasRoute) || ((b.delayMin ?? -999) - (a.delayMin ?? -999)));

    const bottlenecks = (sp.features || []).map((f) => {
      const p = f.properties || {};
      const coords = f.geometry && Array.isArray(f.geometry.coordinates) ? f.geometry.coordinates : [];
      const mid = coords.length ? coords[Math.floor(coords.length / 2)] : null;
      return {
        from_stop: p.from_stop || 'Stop',
        to_stop: p.to_stop || 'Stop',
        speed_now: p.speed_kmph_now,
        speed_typ: p.speed_kmph_typical,
        congestion: p.congestion,
        buses_hr: p.buses_last_hour ?? 0,
        lon: mid && mid.length >= 2 ? mid[0] : null,
        lat: mid && mid.length >= 2 ? mid[1] : null,
      };
    });

    const mapAlert = (f) => {
      const p = f.properties || {};
      const g = f.geometry && f.geometry.type === 'GeometryCollection'
        ? (f.geometry.geometries || []).find((x) => x.type === 'Point')
        : f.geometry;
      const startTs = p.start ? Number(p.start) : null;
      const dateIst = Number.isFinite(startTs) && startTs > 0
        ? new Date(startTs * 1000).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', timeZone: 'Asia/Kolkata' })
        : '';
      return {
        type: String(p.type || 'alert').replace(/_/g, ' '),
        place: p.place || 'Chennai',
        agency: p.agency || 'Greater Chennai Traffic Police',
        text: p.text || '',
        source_url: p.source_url || '',
        dateIst,
        lon: g && g.type === 'Point' ? g.coordinates[0] : null,
        lat: g && g.type === 'Point' ? g.coordinates[1] : null,
      };
    };
    const alerts = (al.features || []).map(mapAlert);
    const recentAlerts = (alHist.features || []).map(mapAlert);

    const srcUpdated = sum?.datasets?.speeds?.freshness?.source_updated || sum?.datasets?.alerts?.freshness?.source_updated;
    const fetchedAt = srcUpdated
      ? new Date(Number(srcUpdated) * 1000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }) + ' IST'
      : new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }) + ' IST';

    liveOpsCache = {
      summary: sum,
      bottlenecks,
      buses,
      alerts,
      recentAlerts,
      fetchedAt,
    };
    renderLiveOps();
  } catch (_) {
    if (summaryEl) summaryEl.textContent = 'Live operations feeds unavailable right now. Click Refresh to retry.';
  }
}

function renderLiveSpeedChart(summary) {
  const el = document.getElementById('liveSpeedChart');
  if (!el) return;
  const byHr = summary?.datasets?.speeds?.city_median_kmph_by_hour;
  if (!Array.isArray(byHr) || byHr.length < 24) {
    el.hidden = true;
    return;
  }
  const nowMed = summary?.datasets?.speeds?.city_median_kmph_now;
  const istHour = Number(new Date().toLocaleString('en-US', { hour: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' })) % 24;
  const minV = Math.min(...byHr, nowMed != null ? nowMed : Infinity);
  const maxV = Math.max(...byHr, nowMed != null ? nowMed : -Infinity);
  const span = Math.max(1, maxV - minV);
  const slowH = byHr.reduce((bi, v, i) => (v < byHr[bi] ? i : bi), 0);
  const fastH = byHr.reduce((bi, v, i) => (v > byHr[bi] ? i : bi), 0);

  const W = 720, H = 68, padX = 22, padT = 8, padB = 16;
  const xFor = (h) => padX + (h / 23) * (W - padX * 2);
  const yFor = (v) => padT + (1 - (v - minV) / span) * (H - padT - padB);
  const pts = byHr.map((v, h) => `${xFor(h).toFixed(1)},${yFor(v).toFixed(1)}`).join(' ');
  const areaPts = `${xFor(0).toFixed(1)},${(H - padB).toFixed(1)} ${pts} ${xFor(23).toFixed(1)},${(H - padB).toFixed(1)}`;
  const nowX = xFor(istHour).toFixed(1);
  const nowY = yFor(nowMed != null ? nowMed : byHr[istHour]).toFixed(1);
  const ticks = [0, 6, 12, 18, 23]
    .map((h) => `<text x="${xFor(h).toFixed(1)}" y="${H - 3}" text-anchor="middle" fill="#94a3b8" font-size="9">${String(h).padStart(2, '0')}:00</text>`)
    .join('');

  el.hidden = false;
  el.innerHTML =
    `<div class="live-speed-chart-head">` +
    `<span><strong>📈 24-Hour Chennai MTC Bus Speed Curve (IST)</strong> · Slowest: <strong>${byHr[slowH]} km/h</strong> (${String(slowH).padStart(2, '0')}:00) · Fastest: <strong>${byHr[fastH]} km/h</strong> (${String(fastH).padStart(2, '0')}:00)</span>` +
    `<span>Now (${String(istHour).padStart(2, '0')}:00 IST): <strong>${nowMed != null ? `${nowMed} km/h` : '—'}</strong> vs typical <strong>${byHr[istHour]} km/h</strong></span>` +
    `</div>` +
    `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="24-hour Chennai median bus speed curve">` +
    `<polygon points="${areaPts}" fill="rgba(56,189,248,0.16)" />` +
    `<polyline points="${pts}" fill="none" stroke="#38bdf8" stroke-width="2.2" />` +
    `<line x1="${nowX}" y1="${padT}" x2="${nowX}" y2="${H - padB}" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="3,2" />` +
    `<circle cx="${nowX}" cy="${nowY}" r="4.5" fill="#f59e0b" stroke="#ffffff" stroke-width="1.5" />` +
    ticks +
    `</svg>`;
}

function renderLiveOps() {
  const { summary, bottlenecks, buses, alerts, recentAlerts, fetchedAt } = liveOpsCache;
  const matched = buses.filter((b) => b.hasRoute).length;
  const med = summary?.datasets?.speeds?.city_median_kmph_now;
  const summaryEl = document.getElementById('liveOpsSummary');
  if (summaryEl) summaryEl.textContent = `Chennai feed updated ${fetchedAt} · Live Reclaim City MTC GPS & @ChennaiTraffic (unfabricated open feeds).`;

  const kpis = document.getElementById('liveOpsKpis');
  if (kpis) {
    kpis.innerHTML =
      `<div class="stat"><div class="stat-val">${buses.length}</div><div class="stat-sub">Live MTC Buses (${matched} on route)</div></div>` +
      `<div class="stat"><div class="stat-val">${med != null ? `${med} km/h` : '—'}</div><div class="stat-sub">Chennai Median Bus Speed Now</div></div>` +
      `<div class="stat"><div class="stat-val">${bottlenecks.length}</div><div class="stat-sub">Top Congested Corridors Listed</div></div>` +
      `<div class="stat"><div class="stat-val">${alerts.length}</div><div class="stat-sub">Active Traffic Police Alerts</div></div>`;
  }
  renderLiveSpeedChart(summary);
  renderReliabilityArchivePanel(reliabilityArchiveData);

  const bBody = document.getElementById('liveBottlenecksBody');
  if (bBody) {
    bBody.innerHTML = bottlenecks.length
      ? bottlenecks
          .map((b, i) => {
            const pct = b.congestion == null ? '—' : `${Math.round(b.congestion * 100)}%`;
            return `<tr>
              <td><strong>${escapeText(b.from_stop)}</strong> → ${escapeText(b.to_stop)}</td>
              <td class="num">${b.speed_now != null ? `${b.speed_now} km/h` : '—'}</td>
              <td class="num">${b.speed_typ != null ? `${b.speed_typ} km/h` : '—'}</td>
              <td class="num">${pct}</td>
              <td class="num">${b.buses_hr}</td>
              <td>${b.lat != null ? `<button type="button" class="brief-btn" data-live-bneck="${i}">Map</button>` : '—'}</td>
            </tr>`;
          })
          .join('')
      : '<tr><td colspan="6">No live bus-speed bottlenecks right now (populates when MTC buses are operating).</td></tr>';
  }

  renderLiveBusesTable();

  const aList = document.getElementById('liveAlertsList');
  if (aList) {
    const fmtCard = (a, kind, idx) =>
      `<div class="live-alert-card" style="${kind === 'recent' ? 'border-color:var(--border);background:var(--surface);' : ''}">` +
      `<strong>${kind === 'active' ? '🚨 ACTIVE' : '🕒 Recent'}${a.dateIst ? ` (${escapeText(a.dateIst)})` : ''} · ${escapeText(a.type)} · ${escapeText(a.place)}</strong> (${escapeText(a.agency)})` +
      `<div style="margin-top:4px;">${escapeText(a.text.slice(0, 240))}</div>` +
      `<div style="margin-top:5px;display:flex;gap:8px;align-items:center;">` +
      `${a.lat != null ? `<button type="button" class="brief-btn" data-live-alert-kind="${kind}" data-live-alert="${idx}">Locate on Map</button>` : ''}` +
      `${a.source_url ? `<a href="${escapeText(a.source_url)}" target="_blank" rel="noopener">Verify @ChennaiTraffic post ↗</a>` : ''}` +
      `</div></div>`;
    if (alerts.length) {
      aList.innerHTML = alerts.map((a, i) => fmtCard(a, 'active', i)).join('');
    } else if (recentAlerts && recentAlerts.length) {
      aList.innerHTML =
        '<p class="item-sub" style="margin:0 0 6px;">0 active Greater Chennai Traffic Police alerts right now. Recent verified <strong>@ChennaiTraffic</strong> advisories:</p>' +
        recentAlerts.map((a, i) => fmtCard(a, 'recent', i)).join('');
    } else {
      aList.innerHTML = '<p class="item-sub">0 active Greater Chennai Traffic Police alerts right now.</p>';
    }
  }
}

let archiveRecurringOnly = false;
function exportReliabilityArchiveCsv(arch) {
  const snaps = (arch && arch.snapshots) || [];
  const header = ['captured_ist', 'ist_date', 'peak_period', 'city_median_kmph', 'live_buses_total', 'live_buses_on_route', 'active_alerts_count'];
  const lines = [header.join(',')].concat(
    snaps.map((s) =>
      [s.captured_ist || '', s.ist_date || '', s.peak_period || '', s.city_median_kmph ?? '', s.live_buses_total ?? '', s.live_buses_on_route ?? '', s.active_alerts_count ?? '']
        .map(csvCell)
        .join(',')
    )
  );
  downloadTextFile('chennai-reliability-archive.csv', lines.join('\n') + '\n', 'text/csv;charset=utf-8');
}

function renderReliabilityArchivePanel(arch) {
  const el = document.getElementById('liveReliabilityArchive');
  if (!el) return;
  const s = arch && arch.summary;
  if (!s || !s.snapshot_count) {
    el.hidden = true;
    return;
  }
  const span = s.first_ist && s.last_ist && s.first_ist !== s.last_ist ? `${escapeText(s.first_ist)} → ${escapeText(s.last_ist)}` : escapeText(s.last_ist || '');
  const peakParts = [];
  if (s.avg_city_median_kmph != null) peakParts.push(`Overall median: <strong>${s.avg_city_median_kmph} km/h</strong>`);
  if (s.am_peak_median_kmph != null) peakParts.push(`AM peak: <strong>${s.am_peak_median_kmph} km/h</strong>`);
  if (s.pm_peak_median_kmph != null) peakParts.push(`PM peak: <strong>${s.pm_peak_median_kmph} km/h</strong>`);
  if (s.weekday_median_kmph != null) peakParts.push(`Weekday: <strong>${s.weekday_median_kmph} km/h</strong>`);
  if (s.weekend_median_kmph != null) peakParts.push(`Weekend: <strong>${s.weekend_median_kmph} km/h</strong>`);

  const allChronic = s.chronic_bottlenecks || [];
  const hasRecurring = allChronic.some((b) => Number(b.appearances) >= 2);
  if (!hasRecurring) archiveRecurringOnly = false;
  const shownChronic = (archiveRecurringOnly ? allChronic.filter((b) => Number(b.appearances) >= 2) : allChronic).slice(0, 6);
  const chips = shownChronic.map((b) =>
    `<button type="button" class="brief-btn" data-arch-lat="${b.lat ?? ''}" data-arch-lon="${b.lon ?? ''}" style="font-size:11px;">` +
    `${escapeText(b.from_stop)} → ${escapeText(b.to_stop)} · ${b.avg_speed_kmph ?? '–'} km/h (${b.avg_slowdown_pct ?? '–'}% · ${b.appearances}×)</button>`
  ).join(' ');

  let trendHtml = '';
  const trendPts = (s.daily_trend || []).filter((d) => d.median_kmph != null);
  if (trendPts.length >= 2) {
    const W = 520, H = 48, px = 22, py = 8, pb = 14;
    const vals = trendPts.map((d) => Number(d.median_kmph));
    const mn = Math.min(...vals), mx = Math.max(...vals);
    const sp = Math.max(1, mx - mn);
    const xAt = (i) => px + (i / (trendPts.length - 1)) * (W - px * 2);
    const yAt = (v) => py + (1 - (v - mn) / sp) * (H - py - pb);
    const line = trendPts.map((d, i) => `${xAt(i).toFixed(1)},${yAt(d.median_kmph).toFixed(1)}`).join(' ');
    const dots = trendPts.map((d, i) => `<circle cx="${xAt(i).toFixed(1)}" cy="${yAt(d.median_kmph).toFixed(1)}" r="3.2" fill="${d.is_weekend ? '#34d399' : '#38bdf8'}"><title>${escapeText(d.date)}: ${d.median_kmph} km/h</title></circle>`).join('');
    trendHtml = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Daily median bus speed trend" style="margin-top:5px;max-height:50px;"><polyline points="${line}" fill="none" stroke="#38bdf8" stroke-width="2" />${dots}<text x="${px}" y="${H - 2}" fill="#94a3b8" font-size="8.5">${escapeText(trendPts[0].date)}</text><text x="${W - px}" y="${H - 2}" text-anchor="end" fill="#94a3b8" font-size="8.5">${escapeText(trendPts[trendPts.length - 1].date)}</text></svg>`;
  }

  const filterControls = hasRecurring
    ? `<button type="button" class="brief-btn" id="archFilterAllBtn" aria-pressed="${String(!archiveRecurringOnly)}" style="font-size:11px;">All top</button><button type="button" class="brief-btn" id="archFilterRecBtn" aria-pressed="${String(archiveRecurringOnly)}" style="font-size:11px;">Recurring ≥2×</button>`
    : '';
  const exportBtn = `<button type="button" class="brief-btn" id="exportArchiveCsvBtn" style="font-size:11px;">⬇ Export Archive CSV</button>`;

  el.hidden = false;
  el.innerHTML =
    `<div class="live-speed-chart-head">` +
    `<span><strong>🗂 Multi-Day Live Reliability Archive</strong> · ${s.snapshot_count} snapshot${s.snapshot_count === 1 ? '' : 's'} over ${s.days_covered} day${s.days_covered === 1 ? '' : 's'}${span ? ` (${span})` : ''}</span>` +
    `<span style="display:inline-flex;flex-wrap:wrap;gap:6px;align-items:center;">${peakParts.join(' · ')} ${filterControls} ${exportBtn}</span>` +
    `</div>` +
    trendHtml +
    (chips ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:5px;">${chips}</div>` : '');
  el.querySelectorAll('[data-arch-lat]').forEach((btn) => {
    btn.onclick = () => {
      const lat = Number(btn.dataset.archLat), lon = Number(btn.dataset.archLon);
      if (Number.isFinite(lat) && Number.isFinite(lon)) focusLivePointOnMap(lat, lon, true, false);
    };
  });
  const fa = document.getElementById('archFilterAllBtn');
  if (fa) fa.onclick = () => { archiveRecurringOnly = false; renderReliabilityArchivePanel(arch); };
  const fr = document.getElementById('archFilterRecBtn');
  if (fr) fr.onclick = () => { archiveRecurringOnly = true; renderReliabilityArchivePanel(arch); };
  const eb = document.getElementById('exportArchiveCsvBtn');
  if (eb) eb.onclick = () => exportReliabilityArchiveCsv(arch);
}

function renderLiveBusesTable() {
  const tbody = document.getElementById('liveBusesBody');
  if (!tbody) return;
  const q = (document.getElementById('liveBusSearch')?.value || '').trim().toLowerCase();
  const filtered = liveOpsCache.buses.filter((b) => !q || b.routeId.toLowerCase().includes(q) || b.vehId.toLowerCase().includes(q));
  tbody.innerHTML = filtered.length
    ? filtered
        .slice(0, 80)
        .map((b, i) => {
          const status = b.delayMin == null ? 'Live GPS' : b.delayMin > 0 ? `+${b.delayMin} min late` : b.delayMin < 0 ? `${Math.abs(b.delayMin)} min early` : 'On time';
          return `<tr>
            <td><strong>${escapeText(b.routeId)}</strong></td>
            <td class="num">${escapeText(b.vehId)}</td>
            <td>${escapeText(status)}</td>
            <td class="num">${b.etaIst ? `${escapeText(b.etaIst)} IST` : '—'}</td>
            <td class="row-actions">${b.hasRoute ? `<button type="button" class="brief-btn" data-live-bus-route="${escapeText(b.routeId)}">Route</button>` : ''}<button type="button" class="brief-btn" data-live-bus-lat="${b.lat}" data-live-bus-lon="${b.lon}">Map</button></td>
          </tr>`;
        })
        .join('')
    : '<tr><td colspan="5">No matching live MTC buses found.</td></tr>';
}

function exportBottlenecksCsv() {
  const rows = liveOpsCache.bottlenecks || [];
  const header = ['from_stop', 'to_stop', 'speed_kmph_now', 'speed_kmph_typical', 'slowdown_pct', 'buses_last_hour', 'lat', 'lon'];
  const lines = [header.join(',')].concat(
    rows.map((b) =>
      [b.from_stop, b.to_stop, b.speed_now ?? '', b.speed_typ ?? '', b.congestion != null ? Math.round(b.congestion * 100) : '', b.buses_hr, b.lat ?? '', b.lon ?? '']
        .map(csvCell)
        .join(',')
    )
  );
  downloadTextFile('chennai-live-bottlenecks.csv', lines.join('\n') + '\n', 'text/csv;charset=utf-8');
}

window.focusLiveRouteOnMap = function(routeId) {
  setCivicTab('audit');
  setPublicViewMode('2d');
  const bb = document.getElementById('liveBusesBtn');
  if (bb && bb.getAttribute('aria-pressed') !== 'true') bb.click();
  setTimeout(() => {
    const inp = document.getElementById('liveBusRouteFilter');
    if (inp) {
      inp.value = String(routeId || '');
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    }
  }, 160);
};

function focusLivePointOnMap(lat, lon, enableTraffic, enableBuses) {
  setCivicTab('audit');
  setPublicViewMode('2d');
  if (enableTraffic) {
    const tb = document.getElementById('liveTrafficBtn');
    if (tb && tb.getAttribute('aria-pressed') !== 'true') tb.click();
  }
  if (enableBuses) {
    const bb = document.getElementById('liveBusesBtn');
    if (bb && bb.getAttribute('aria-pressed') !== 'true') bb.click();
  }
  setTimeout(() => {
    if (leafMap && Number.isFinite(lat) && Number.isFinite(lon)) {
      leafMap.invalidateSize();
      leafMap.setView([lat, lon], 15);
    }
  }, 120);
}

function initCivicPortal() {
  document.querySelectorAll('[data-civic-tab]').forEach((b) => {
    b.onclick = () => setCivicTab(b.dataset.civicTab);
  });
  document.querySelectorAll('[data-region-scope]').forEach((b) => {
    b.onclick = () => setRegionScope(b.dataset.regionScope);
  });
  document.getElementById('tableRegionFilter')?.addEventListener('change', (e) => {
    const wrap = document.querySelector('.civic-table-wrap');
    if (wrap) wrap.scrollLeft = 0;
    setRegionScope(e.target.value);
  });
  document.getElementById('tableSearch')?.addEventListener('input', () => {
    const wrap = document.querySelector('.civic-table-wrap');
    if (wrap) wrap.scrollLeft = 0;
    renderWardsTable();
  });
  document.getElementById('tableZoneFilter')?.addEventListener('change', () => {
    const wrap = document.querySelector('.civic-table-wrap');
    if (wrap) wrap.scrollLeft = 0;
    renderWardsTable();
  });
  document.getElementById('tableTierFilter')?.addEventListener('change', () => {
    const wrap = document.querySelector('.civic-table-wrap');
    if (wrap) wrap.scrollLeft = 0;
    renderWardsTable();
  });
  document.getElementById('exportCsvBtn')?.addEventListener('click', exportWardsCsv);
  document.getElementById('quickExportCsvBtn')?.addEventListener('click', exportWardsCsv);
  document.getElementById('exportGeoJsonBtn')?.addEventListener('click', exportWardsGeoJson);
  document.getElementById('refreshLiveOpsBtn')?.addEventListener('click', loadLiveOps);
  document.getElementById('liveMinBuses')?.addEventListener('change', loadLiveOps);
  document.getElementById('exportBottlenecksCsvBtn')?.addEventListener('click', exportBottlenecksCsv);
  document.getElementById('liveBusSearch')?.addEventListener('input', renderLiveBusesTable);
  document.getElementById('langToggle')?.addEventListener('click', () => {
    applyCivicLang(civicLang === 'ta' ? 'en' : 'ta');
    renderSummary();
    renderWardsList();
    if (state.selectedWardNo != null) {
      const selW = state.wardsData?.wards?.find((x) => x.ward_no === state.selectedWardNo);
      if (selW) renderWardInspector(selW);
    } else if (state.selectedOuterBodyId) {
      const selO = state.metroBodiesData?.bodies?.find((b) => b.id === state.selectedOuterBodyId);
      if (selO) renderOuterBodyInspector(selO);
    }
    if (activeCivicTab === 'table') renderWardsTable();
    syncUrlState();
  });
  document.getElementById('toggleOuterCma')?.addEventListener('change', (e) => {
    if (!e.target.checked) outerCmaFilterBodyId = null;
    toggleOuterCmaLayer(Boolean(e.target.checked));
    if (!e.target.checked && state.selectedOuterBodyId) {
      const selO = state.metroBodiesData?.bodies?.find((b) => b.id === state.selectedOuterBodyId);
      if (selO) renderOuterBodyInspector(selO);
    }
  });
  document.getElementById('togglePlannedMetro')?.addEventListener('change', (e) => {
    togglePlannedMetroLayer(Boolean(e.target.checked));
  });
  document.getElementById('togglePhase2Sim')?.addEventListener('change', (e) => {
    togglePhase2Simulator(Boolean(e.target.checked));
  });
  document.getElementById('phase2SimPill')?.addEventListener('click', () => {
    togglePhase2Simulator(!state.phase2SimEnabled);
  });

  document.querySelectorAll('#wardsDataTable thead th[data-sort-col]').forEach((th) => {
    th.onclick = () => {
      const col = th.dataset.sortCol;
      if (tableSortCol === col) tableSortAsc = !tableSortAsc;
      else { tableSortCol = col; tableSortAsc = col === 'ward_no' || col === 'zone_name'; }
      renderWardsTable();
    };
  });

  document.getElementById('wardsTableBody')?.addEventListener('click', (e) => {
    const oInsp = e.target.closest('[data-tbl-outer-inspect]');
    const oBrief = e.target.closest('[data-tbl-outer-brief]');
    const insp = e.target.closest('[data-tbl-inspect]');
    const brief = e.target.closest('[data-tbl-brief]');
    const cmpKeyBtn = e.target.closest('[data-tbl-compare-key]');
    if (oInsp) {
      const ob = state.metroBodiesData?.bodies?.find((b) => b.id === oInsp.dataset.tblOuterInspect);
      if (ob) {
        if (state.regionScope === 'gcc') setRegionScope('metro');
        setCivicTab('audit');
        selectOuterBody(ob);
        renderWardsList();
        renderMap();
      }
    } else if (oBrief) {
      const ob = state.metroBodiesData?.bodies?.find((b) => b.id === oBrief.dataset.tblOuterBrief);
      if (ob) openOuterBodyBrief(ob);
    } else if (insp) {
      const w = state.wardsData?.wards?.find((x) => x.ward_no === Number(insp.dataset.tblInspect));
      if (w) { setCivicTab('audit'); selectWard(w); renderWardsList(); renderMap(); }
    } else if (brief) {
      const w = state.wardsData?.wards?.find((x) => x.ward_no === Number(brief.dataset.tblBrief));
      if (w) openWardBrief(w);
    } else if (cmpKeyBtn) {
      toggleCompareArea(cmpKeyBtn.dataset.tblCompareKey);
    }
  });

  document.getElementById('liveBottlenecksBody')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-live-bneck]');
    if (!btn) return;
    const b = liveOpsCache.bottlenecks[Number(btn.dataset.liveBneck)];
    if (b && b.lat != null && b.lon != null) focusLivePointOnMap(b.lat, b.lon, true, false);
  });

  document.getElementById('liveBusesBody')?.addEventListener('click', (e) => {
    const rBtn = e.target.closest('[data-live-bus-route]');
    if (rBtn) {
      window.focusLiveRouteOnMap(rBtn.dataset.liveBusRoute);
      return;
    }
    const btn = e.target.closest('[data-live-bus-lat]');
    if (!btn) return;
    focusLivePointOnMap(Number(btn.dataset.liveBusLat), Number(btn.dataset.liveBusLon), false, true);
  });

  document.getElementById('liveAlertsList')?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-live-alert]');
    if (!btn) return;
    const list = btn.dataset.liveAlertKind === 'recent' ? liveOpsCache.recentAlerts : liveOpsCache.alerts;
    const a = (list || [])[Number(btn.dataset.liveAlert)];
    if (a && a.lat != null && a.lon != null) focusLivePointOnMap(a.lat, a.lon, true, false);
  });

  // Restore deep-linked civic state from URL query params
  try {
    const sp = new URLSearchParams(window.location.search);
    const win = sp.get('window');
    if (win && state.wardsData?.windows?.some((w) => w.window_id === win)) {
      state.windowId = win;
      const ws = document.getElementById('window-select');
      if (ws) ws.value = win;
    }
    const rad = Number(sp.get('radius'));
    if ([400, 800, 1600].includes(rad)) {
      state.radiusM = rad;
      const rs = document.getElementById('radius-select');
      if (rs) rs.value = String(rad);
    }
    const zone = sp.get('zone');
    if (zone) {
      state.zone = zone;
      const zs = document.getElementById('zoneFilter');
      if (zs) zs.value = zone;
      const tzs = document.getElementById('tableZoneFilter');
      if (tzs) tzs.value = zone;
    }
    const regParam = sp.get('region');
    if (regParam && ['metro', 'gcc', 'outer'].includes(regParam)) {
      state.regionScope = regParam;
      document.querySelectorAll('[data-region-scope]').forEach((b) => {
        b.setAttribute('aria-pressed', String(b.dataset.regionScope === regParam));
      });
      const trf = document.getElementById('tableRegionFilter');
      if (trf) trf.value = regParam;
    }
    const tab = sp.get('tab');
    const wardNo = Number(sp.get('ward'));
    const areaId = (sp.get('area') || '').trim();
    const viewParam = sp.get('view');
    const routeParam = (sp.get('route') || '').trim();
    const cmpParam = sp.get('compare');
    if (cmpParam) {
      const parsedKeys = cmpParam
        .split(',')
        .map((v) => v.trim())
        .map((v) => (/^\d+$/.test(v) ? `w:${Number(v)}` : v))
        .filter((k) => resolveCompareItem(k) != null);
      if (parsedKeys.length) {
        compareAreaKeys = parsedKeys.slice(0, 2);
        renderCompareBar();
      }
    }
    if (win || rad || zone || regParam) renderAll();
    if (tab && ['audit', 'table', 'live', 'transit'].includes(tab)) {
      setCivicTab(tab);
    }
    const langParam = sp.get('lang');
    if (langParam === 'ta' || langParam === 'en') {
      applyCivicLang(langParam);
    } else {
      try {
        const savedLang = localStorage.getItem('aster_lang');
        if (savedLang === 'ta') applyCivicLang('ta');
      } catch (_) {}
    }
    if (areaId) {
      const ob = state.metroBodiesData?.bodies?.find((b) => b.id === areaId);
      if (ob) {
        if (!tab || tab === 'audit') setCivicTab('audit');
        selectOuterBody(ob);
        renderWardsList();
        renderMap();
      }
    } else if (Number.isFinite(wardNo) && wardNo > 0) {
      const w = state.wardsData?.wards?.find((x) => x.ward_no === wardNo);
      if (w) {
        if (!tab || tab === 'audit') setCivicTab('audit');
        selectWard(w);
        renderWardsList();
      }
    }
    if (viewParam === '3d-city' && (!tab || tab === 'audit' || tab === 'transit')) {
      setPublicViewMode('3d-city');
    }
    if (routeParam) {
      if (viewParam === '3d-city') {
        setTimeout(() => {
          window.AsterMap3D?.setLiveBuses?.(true);
          window.AsterMap3D?.setBusRouteFilter?.(routeParam);
        }, 250);
      } else {
        window.focusLiveRouteOnMap(routeParam);
      }
    }
  } catch (_) {}

  if ('serviceWorker' in navigator && (window.location.protocol === 'https:' || window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1')) {
    navigator.serviceWorker.register('./sw.js', { scope: './' }).catch(() => {});
  }
}

let outerCmaData = null;
let outerCmaLayer = null;
let outerCmaEnabled = false;
let metroBodiesLayer = null;
let plannedMetroData = null;
let plannedMetroLayer = null;
let plannedMetroEnabled = false;

const PHASE2_CORRIDOR_COLORS = {
  C3: '#a855f7',
  C4: '#f59e0b',
  C5: '#ec4899',
};

function hydrateOuterCmaGrid(raw) {
  if (!raw || !Array.isArray(raw.cells)) return raw;
  const winOrder = Array.isArray(raw.window_order) ? raw.window_order : null;
  const radOrder = Array.isArray(raw.radius_order) ? raw.radius_order : null;
  const subList = Array.isArray(raw.subregions) ? raw.subregions : null;
  if (!winOrder || !radOrder) return raw;
  const nRad = radOrder.length;
  raw.cells.forEach((c) => {
    if (!c.subregion && subList && c.s != null) {
      c.subregion = subList[c.s] || 'Outer Metro';
    }
    if (Array.isArray(c.m)) {
      const mObj = {};
      for (let wi = 0; wi < winOrder.length; wi += 1) {
        const wMap = {};
        for (let ri = 0; ri < nRad; ri += 1) {
          wMap[radOrder[ri]] = c.m[wi * nRad + ri] || [0, 0, null];
        }
        mObj[winOrder[wi]] = wMap;
      }
      c.m = mObj;
    }
  });
  return raw;
}

function renderMetroBodiesLayer() {
  if (typeof leafMap === 'undefined' || !leafMap || typeof window.L === 'undefined') return;
  if (metroBodiesLayer) {
    leafMap.removeLayer(metroBodiesLayer);
    metroBodiesLayer = null;
  }
  const bodies = state.metroBodiesData?.bodies || [];
  if (state.regionScope === 'gcc' || !bodies.length) return;
  const hasQuery = Boolean(state.query.trim());
  const ta = typeof civicLang !== 'undefined' && civicLang === 'ta';
  const fc = {
    type: 'FeatureCollection',
    features: bodies.map((b) => ({
      type: 'Feature',
      properties: b,
      geometry: b.geometry,
    })),
  };
  metroBodiesLayer = window.L.geoJSON(fc, {
    style: (f) => {
      const b = f.properties;
      const m = typeof getOuterBodyMetric === 'function' ? getOuterBodyMetric(b) : { frequent_service_area_pct: 0 };
      const p2 = typeof getPhase2OuterDelta === 'function' ? getPhase2OuterDelta(b.id) : null;
      const dispFreq = p2 ? Number(m.frequent_service_area_pct || 0) + Number(p2.d_freq || 0) : Number(m.frequent_service_area_pct || 0);
      const isSel = state.selectedOuterBodyId === b.id;
      const isMatch = !hasQuery || (typeof outerBodyMatchesQuery === 'function' ? outerBodyMatchesQuery(b, state.query) : true);
      return {
        color: isSel ? '#38bdf8' : (hasQuery && isMatch) ? '#e2e8f0' : '#94a3b8',
        weight: isSel ? 2.8 : (hasQuery && isMatch) ? 2.0 : 1.5,
        dashArray: isSel ? null : '5,4',
        fillColor: colorForPct(dispFreq),
        fillOpacity: isSel ? 0.62 : (hasQuery && !isMatch) ? 0.12 : (hasQuery && isMatch) ? 0.52 : 0.40,
      };
    },
    onEachFeature: (f, layer) => {
      const b = f.properties;
      const m = typeof getOuterBodyMetric === 'function' ? getOuterBodyMetric(b) : { frequent_service_area_pct: 0 };
      const p2 = typeof getPhase2OuterDelta === 'function' ? getPhase2OuterDelta(b.id) : null;
      const ringTxt = b.ring === 'outer_cma' ? (ta ? 'வெளி CMA' : 'Outer CMA') : (ta ? 'விரிவு மெட்ரோ' : 'Extended Metro');
      const disp = ta && b.name_local ? b.name_local : b.name;
      const metricTip = p2
        ? `${Number(m.frequent_service_area_pct || 0).toFixed(1)}% → ${Math.min(100, Number(m.frequent_service_area_pct || 0) + Number(p2.d_freq || 0)).toFixed(1)}% (+${Number(p2.d_freq || 0).toFixed(1)} pp · PROJECTED)`
        : `${m.frequent_service_area_pct}% ${ta ? 'அடிக்கடி' : 'Freq'}`;
      layer.bindTooltip(`<strong>${escapeText(disp)}</strong> · ${metricTip} (${escapeText(ringTxt)})`);
      layer.on('click', () => {
        selectOuterBody(b);
        renderWardsList();
        renderMap();
      });
    },
  });
  if (!document.body.classList.contains('mode-commute')) {
    metroBodiesLayer.addTo(leafMap);
    if (typeof metroBodiesLayer.bringToBack === 'function') metroBodiesLayer.bringToBack();
  }
}

function openOuterBodyBrief(body) {
  if (!body) return;
  const winList = state.wardsData?.windows || [];
  const radii = [400, 800, 1600];
  const byCal = body.metrics?.[state.calMode] || {};
  const mNow = typeof getOuterBodyMetric === 'function' ? getOuterBodyMetric(body) : { any_service_area_pct: 0, frequent_service_area_pct: 0 };
  const gapNow = waitTimeGapPct(mNow.any_service_area_pct, mNow.frequent_service_area_pct);
  const grade = typeof wardAssessment === 'function' ? wardAssessment(mNow.frequent_service_area_pct, gapNow) : { tier: '', summary: '' };
  const dropoffPp = areaDropoffPp(body);
  const hasPop = body.population_modelled != null;
  const rowsHtml = winList
    .map((w) =>
      radii
        .map((r) => {
          const m = byCal?.[w.window_id]?.[String(r)] || { any_service_area_pct: 0, frequent_service_area_pct: 0 };
          const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
          const popCell = hasPop ? `<td>${m.frequent_service_pop_pct != null ? `${m.frequent_service_pop_pct}%` : '—'}</td>` : '';
          return `<tr><td>${escapeText(formatWindowLabel(w))}</td><td>${escapeText(walkRadiusLabel(r))}</td><td>${m.any_service_area_pct}%</td><td><strong>${m.frequent_service_area_pct}%</strong></td><td>${gap}%</td>${popCell}</tr>`;
        })
        .join('')
    )
    .join('');
  const locsStr = (body.localities || []).join(' · ');
  const keyStopsStr = (body.key_stops || []).join(' · ');
  const riderAdd = typeof window._arugilAreaRiderMemoAddendum === 'function' ? window._arugilAreaRiderMemoAddendum(body.id) : '';
  const riderBriefHtml = riderAdd ? `<div class="note"><strong>Rider-Reported Field Signals (RIDER-REPORTED):</strong>${escapeText(riderAdd)}</div>` : '';
  const popSummaryHtml = hasPop ? ` · Est. 2025 Residents (WorldPop): ~${Math.round(Number(body.population_modelled)).toLocaleString()}` : '';
  const popColHead = hasPop ? '<th>Residents Freq (2025 est.)</th>' : '';
  const ringLabel = body.ring === 'outer_cma' ? 'Outer CMA Sub-District' : 'Extended Chennai Metro Sub-District';
  const receiptsHtml = (state.receiptsData?.receipts || [])
    .map((r) => `<li><code>${escapeText(r.source_key)}</code> (${escapeText(r.licence)}) — SHA-256: <code>${escapeText(r.sha256)}</code></li>`)
    .join('');
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"/><title>${escapeText(body.name)} Transit Brief · Arugil (அருகில்) Chennai Metro</title>
  <style>body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#0f172a;line-height:1.5;}
  h1{margin:0 0 4px;} .sub{color:#475569;margin-bottom:10px;font-size:13.5px;}
  .tier-box{background:#f8fafc;border:1px solid #cbd5e1;padding:10px 12px;border-radius:6px;margin:10px 0;font-size:13.5px;}
  .note{background:#fef3c7;border:1px solid #f59e0b;padding:10px 12px;border-radius:6px;font-size:12.5px;margin:12px 0;}
  table{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:10px;} th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left;} th{background:#f1f5f9;}
  .print-btn{padding:8px 14px;background:#0284c7;color:#fff;border:none;border-radius:6px;cursor:pointer;font-weight:600;margin-bottom:12px;}
  @media print{.print-btn{display:none;}}</style></head><body>
  <button class="print-btn" onclick="window.print()">Print / Save PDF</button>
  <h1>${escapeText(body.name)} ${body.name_local ? `(${escapeText(body.name_local)})` : ''} — Transit Coverage Brief</h1>
  <div class="sub">Arugil (அருகில்) · ${ringLabel} · Land Area: ${body.area_km2} km²${popSummaryHtml} · Modes: ${escapeText(modeNames(body.operating_modes || []) || 'None')}</div>
  ${locsStr ? `<div class="sub"><strong>Localities:</strong> ${escapeText(locsStr)}</div>` : ''}
  ${keyStopsStr ? `<div class="sub"><strong>Key Transit Stops:</strong> ${escapeText(keyStopsStr)}</div>` : ''}
  <div class="tier-box"><strong>${escapeText(grade.tier)}</strong> (${escapeText(walkRadiusLabel(state.radiusM))}, AM→Late-Eve Drop: -${dropoffPp.toFixed(1)} pp) — ${escapeText(grade.summary)}</div>
  ${riderBriefHtml}
  <div class="note"><strong>Methodological Disclosures:</strong> Sub-district boundary from OpenStreetMap (admin_level=6, ODbL-1.0) outside the 200 GCC wards. Scheduled coverage computed from static GTFS timetables in EPSG:32644. Population figures are modelled 2025 WorldPop R2025A 100 m estimates (CC-BY-4.0), not official Census counts.</div>
  <table><thead><tr><th>Service Window</th><th>Walking Distance</th><th>Any Transit</th><th>Frequent (≥4/hr)</th><th>Frequent Transit Coverage Gap</th>${popColHead}</tr></thead><tbody>${rowsHtml}</tbody></table>
  <h3>Verified Public Source Receipts</h3><ul>${receiptsHtml}</ul></body></html>`;
  const win = window.open('', '_blank');
  if (win) { win.document.open(); win.document.write(html); win.document.close(); }
}

function renderOuterBodyInspector(body) {
  if (!body) return;
  const m = typeof getOuterBodyMetric === 'function' ? getOuterBodyMetric(body) : { any_service_area_pct: 0, frequent_service_area_pct: 0 };
  const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
  const grade = wardAssessment(m.frequent_service_area_pct, gap);
  if (!window._asterDefaultDocTitle) window._asterDefaultDocTitle = document.title;
  document.title = `${body.name} · ${Number(m.frequent_service_area_pct || 0).toFixed(1)}% Frequent — Arugil Chennai Metro`;
  const el = document.getElementById('wardInspector');
  el.hidden = false;
  const ta = typeof civicLang !== 'undefined' && civicLang === 'ta';
  const hasPop = m.frequent_service_pop_pct != null && Number.isFinite(Number(m.frequent_service_pop_pct));
  const popMetricHtml = hasPop ? metricBar(ta ? 'மக்கள் அணுகல் (2025 மதிப்பீடு)' : 'Residents Frequent (2025 est.)', m.frequent_service_pop_pct) : '';
  const popSubHtml = body.population_modelled != null
    ? (ta ? ` · ~${Math.round(Number(body.population_modelled)).toLocaleString()} மக்கள் (2025 WorldPop)` : ` · ~${Math.round(Number(body.population_modelled)).toLocaleString()} residents (2025 WorldPop)`)
    : '';
  const ringBadgeTxt = body.ring === 'outer_cma'
    ? (ta ? 'வெளி CMA · OSM எல்லை' : 'Outer CMA · OSM Sub-District')
    : (ta ? 'விரிவு மெட்ரோ · OSM எல்லை' : 'Extended Metro · OSM Sub-District');
  const ringCls = body.ring === 'outer_cma' ? 'outer-cma' : 'extended-metro';
  const titleTxt = ta && body.name_local ? body.name_local : body.name;
  const locs = (ta && body.localities_local?.length ? body.localities_local : body.localities || []).slice(0, 6);
  const stops = (body.key_stops || []).slice(0, 4);
  const chipsHtml = (locs.length || stops.length)
    ? `<div class="item-locs" style="margin:6px 0 8px;">${locs.map((l) => `<span class="loc-tag">${escapeText(l)}</span>`).join(' ')} ${stops.map((s) => `<span class="loc-tag loc-tag-stop">${escapeText(s)}</span>`).join(' ')}</div>`
    : '';
  const lblFreqBar = ta ? 'அடிக்கடி (≥4/மணி) · ≤15 நிமி காத்திருப்பு' : 'Frequent (≥4/hr) · ≤15 min wait';
  const lblAnyBar = ta ? 'ஏதேனும் சேவை · நடை தூரத்தில்' : 'Any Transit · within walk';
  const lblGapBar = ta ? 'அடிக்கடி சேவை இடைவெளி · >15 நிமி காத்திருப்பு' : 'Frequent Transit Coverage Gap · waits >15 min';
  const lblAreaModes = ta ? 'பரப்பு &amp; சேவைகள்' : 'Area &amp; Modes';
  const modesStr = modeNames(body.operating_modes || []) || (ta ? 'தற்போது இல்லை' : 'None in window');
  const lblFootNote = ta
    ? 'GCC-க்கு வெளியே உள்ள OSM admin_level=6 எல்லை (ODbL-1.0); நிலப்பரப்பு & 2025 WorldPop மதிப்பீடு (அதிகாரப்பூர்வ வார்டு கணக்கெடுப்பு அல்ல).'
    : 'Outer Metro OSM sub-district boundary (ODbL-1.0) outside 200 GCC wards; scheduled GTFS + 2025 WorldPop estimates.';

  const riderRollupHtml = typeof window._arugilRenderAreaRiderRollup === 'function' ? window._arugilRenderAreaRiderRollup(body.id) : '';
  const p2Delta = typeof getPhase2OuterDelta === 'function' ? getPhase2OuterDelta(body.id) : null;
  const p2BoxHtml = renderPhase2ImpactBoxHtml(p2Delta, Number(m.frequent_service_area_pct || 0), m.frequent_service_pop_pct, ta);
  const scopedCount = outerCmaEnabled && outerCmaFilterBodyId === body.id && outerCmaData?.cells
    ? outerCmaData.cells.filter((c) => (c.local_body_id || c.lb) === body.id).length
    : 0;
  const scopedBannerHtml = outerCmaEnabled && outerCmaFilterBodyId === body.id
    ? `<div class="scoped-grid-banner"><span>${ta ? `காட்டுவது: ${scopedCount || 'அனைத்து'} (1 கி.மீ²) கட்டங்கள்` : `Showing ${scopedCount || 'all'} 1 km² cells in ${escapeText(titleTxt)}`}</span><button type="button" class="brief-btn" id="expandAllGridBtn">${ta ? 'அனைத்து 2,636 கட்டங்கள்' : 'Show all 2,636 cells'}</button></div>`
    : '';
  const inCompare = compareAreaKeys.includes(`o:${body.id}`);

  el.innerHTML = `<div class="sheet-handle" aria-hidden="true"></div><div class="inspector-head"><div class="inspector-title-row"><h3>${escapeText(titleTxt)}</h3><span class="ring-badge ${ringCls}">${escapeText(ringBadgeTxt)}</span><span class="ward-tier-badge ${grade.tone}">${grade.tier}</span></div><div class="inspector-head-actions"><button class="brief-btn btn-primary" id="inspectorPrint">${ta ? '🖨 அறிக்கை' : '🖨 Print Area Brief'}</button><button class="brief-btn" id="closeInspector" aria-label="Close area inspector">×</button></div></div><p class="inspector-takeaway">${grade.summary}</p>${p2BoxHtml}${chipsHtml}<div class="inspector-metrics">${metricBar(lblFreqBar, m.frequent_service_area_pct)}${metricBar(lblAnyBar, m.any_service_area_pct)}${metricBar(lblGapBar, gap)}${popMetricHtml}<div class="metric inspector-area-card"><div class="metric-label"><span>${lblAreaModes}</span><strong class="tabular-num">${Number(body.area_km2 || 0).toFixed(1)} ${ta ? 'கி.மீ²' : 'km²'}${popSubHtml}</strong></div><small>${ta ? 'இயங்கும் சேவைகள்:' : 'Operating modes:'} ${escapeText(modesStr)}</small></div></div><div id="wardLiveTraffic" style="margin-top:6px;"></div>${riderRollupHtml}${scopedBannerHtml}<div class="inspector-action-row"><button class="brief-btn" id="inspectorOuterGrid" type="button">${ta ? '▦ 1 கி.மீ கட்டம்' : '▦ 1 km² Grid'}</button><button class="brief-btn" id="inspectorCopyMemo" type="button">${ta ? '📋 MTC/CUMTA மனு நகல்' : '📋 Copy MTC/CUMTA Memo'}</button><button class="brief-btn" id="inspectorCopyLink" type="button">${ta ? '🔗 இணைப்பு நகல்' : '🔗 Copy Share Link'}</button><button class="brief-btn" id="inspectorCompare" type="button">${inCompare ? (ta ? '✓ ஒப்பீட்டில்' : '✓ In Compare') : (ta ? '⚖ ஒப்பிடு' : '⚖ Compare Area')}</button><span id="inspectorToast" class="copy-toast" role="status"></span></div><p class="item-sub inspector-footnote">${lblFootNote}</p>`;

  if (typeof window.loadWardLiveTraffic === 'function') window.loadWardLiveTraffic(body.geometry, document.getElementById('wardLiveTraffic'));
  if (typeof syncUrlState === 'function') syncUrlState();
  document.getElementById('inspectorPrint').onclick = () => openOuterBodyBrief(body);
  document.getElementById('inspectorOuterGrid').onclick = async () => {
    outerCmaFilterBodyId = body.id;
    const cb = document.getElementById('toggleOuterCma');
    if (cb) cb.checked = true;
    await toggleOuterCmaLayer(true);
    if (typeof fitMapToFeatures === 'function') fitMapToFeatures([], [body]);
    renderOuterBodyInspector(body);
    showInspectorToast(ta ? 'பகுதி 1 கி.மீ கட்டம் இயக்கப்பட்டது' : 'Scoped 1 km² metric grid enabled');
  };
  document.getElementById('expandAllGridBtn')?.addEventListener('click', () => {
    outerCmaFilterBodyId = null;
    renderOuterCmaOverlay();
    renderOuterBodyInspector(body);
    showInspectorToast(ta ? 'அனைத்து 2,636 கட்டங்களும் காட்டப்படுகின்றன' : 'Showing all 2,636 Metro 1 km² cells');
  });
  document.getElementById('inspectorCompare').onclick = () => {
    toggleCompareArea(`o:${body.id}`);
    if (compareAreaKeys.length >= 2) setCivicTab('table');
    else {
      renderOuterBodyInspector(body);
      showInspectorToast(ta ? `${titleTxt} ஒப்பீட்டில் சேர்க்கப்பட்டது` : `Added ${body.name} to compare — pick a 2nd area`);
    }
  };
  document.getElementById('inspectorCopyMemo').onclick = () => {
    const winLabel = state.wardsData?.windows?.find((w) => w.window_id === state.windowId)?.label || state.windowId;
    const url = buildShareUrl(null, body.id);
    const riderAdd = typeof window._arugilAreaRiderMemoAddendum === 'function' ? window._arugilAreaRiderMemoAddendum(body.id) : '';
    const memo = `Subject: Outer Metro Transit Walk-Access Audit — ${body.name} (${ringBadgeTxt})\n\n` +
      `Dear MTC / CUMTA / CMDA Transit Planning Team,\n\n` +
      `Based on Chennai scheduled GTFS timetable analysis (Arugil அருகில், ${winLabel}, ${state.radiusM} m walk radius):\n` +
      `- Area: ${body.name} (${body.name_local || ''}), ${body.area_km2} km²\n` +
      `- Frequent Transit (≥4 trips/hr, ≤15 min wait): ${Number(m.frequent_service_area_pct || 0).toFixed(1)}% of area` +
      `${m.frequent_service_pop_pct != null ? ` (~${m.frequent_service_pop_pct}% of est. residents)` : ''}\n` +
      `- Any Scheduled Transit within ${state.radiusM} m: ${Number(m.any_service_area_pct || 0).toFixed(1)}% of area\n` +
      `- Frequent Transit Coverage Gap (stops present, waits >15 min): ${Number(gap).toFixed(1)}%\n` +
      `- Key Localities: ${(body.localities || []).join(', ')}\n` +
      (riderAdd ? `${riderAdd}\n` : '') + `\n` +
      `Interactive area audit link: ${url}\n`;
    copyCivicText(memo, 'Memo copied — ready to paste into email/WhatsApp');
  };
  document.getElementById('inspectorCopyLink').onclick = () => {
    copyCivicText(buildShareUrl(null, body.id), 'Share link copied');
  };
  document.getElementById('closeInspector').onclick = () => {
    state.selectedOuterBodyId = null;
    el.hidden = true;
    if (window._asterDefaultDocTitle) document.title = window._asterDefaultDocTitle;
    document.getElementById('print-brief-btn').style.display = 'none';
    document.getElementById('selected-detail').textContent = 'Tap any ward or outer area to inspect coverage.';
    renderMap();
    if (typeof syncUrlState === 'function') syncUrlState();
  };
  if (activePublicViewMode === '2d' && leafMap && typeof fitMapToFeatures === 'function') {
    leafMap.invalidateSize();
    fitMapToFeatures([], [body]);
  }
}

function selectOuterBody(body) {
  if (!body) return;
  state.selectedWardNo = null;
  state.selectedOuterBodyId = body.id;
  renderOuterBodyInspector(body);
  const m = typeof getOuterBodyMetric === 'function' ? getOuterBodyMetric(body) : { any_service_area_pct: 0, frequent_service_area_pct: 0 };
  const gap = waitTimeGapPct(m.any_service_area_pct, m.frequent_service_area_pct);
  document.getElementById('selected-detail').textContent =
    `${body.name} (${body.ring === 'outer_cma' ? 'Outer CMA' : 'Extended Metro'}) · Area ${body.area_km2} km² · Frequent (≥4/hr) ${m.frequent_service_area_pct}% · Any Transit ${m.any_service_area_pct}% · Gap ${gap}%`;
  const briefBtn = document.getElementById('print-brief-btn');
  const inspector = document.getElementById('wardInspector');
  if (briefBtn) {
    const inspectorVisible = inspector && !inspector.hidden;
    briefBtn.style.display = inspectorVisible ? 'none' : 'inline-block';
    briefBtn.textContent = `Print ${body.name} Brief`;
    briefBtn.onclick = () => openOuterBodyBrief(body);
  }
}

function renderOuterCmaOverlay() {
  if (typeof leafMap === 'undefined' || !leafMap || typeof L === 'undefined') return;
  if (outerCmaLayer) {
    leafMap.removeLayer(outerCmaLayer);
    outerCmaLayer = null;
  }
  if (!outerCmaEnabled || !outerCmaData || !Array.isArray(outerCmaData.cells)) return;
  let cellsToShow = outerCmaData.cells;
  if (outerCmaFilterBodyId) {
    const filtered = outerCmaData.cells.filter((c) => (c.local_body_id || c.lb) === outerCmaFilterBodyId);
    if (filtered.length) cellsToShow = filtered;
  }
  const isScoped = Boolean(outerCmaFilterBodyId && cellsToShow.length < outerCmaData.cells.length);
  const fc = {
    type: 'FeatureCollection',
    features: cellsToShow.map((c) => ({
      type: 'Feature',
      properties: { id: c.id, subregion: c.subregion, area_km2: c.area_km2, pop: c.pop, m: c.m, lb: c.local_body_id || c.lb, r: c.ring || c.r },
      geometry: c.g,
    })),
  };
  outerCmaLayer = L.geoJSON(fc, {
    style: (feat) => {
      const vals = feat.properties?.m?.[state.windowId]?.[String(state.radiusM)] || [0, 0, null];
      return {
        color: isScoped ? '#38bdf8' : '#64748b',
        weight: isScoped ? 1.0 : 0.75,
        dashArray: isScoped ? null : '3,3',
        fillColor: colorForPct(Number(vals[1] || 0)),
        fillOpacity: isScoped ? 0.48 : 0.36,
      };
    },
    onEachFeature: (feat, layer) => {
      const p = feat.properties;
      const vals = p?.m?.[state.windowId]?.[String(state.radiusM)] || [0, 0, null];
      const popLine = p.pop != null
        ? `<br>Est. 2025 Pop (WorldPop): ~${Math.round(p.pop).toLocaleString()}${vals[2] != null ? ` (${vals[2]}% frequent)` : ''}`
        : '';
      const ringNote = p.r === 'extended_metro' ? 'Extended Metro Corridor · 1 km² Grid' : 'Outer CMA · 1 km² Grid';
      layer.bindPopup(
        `<strong>${escapeText(p.subregion)}</strong> (${escapeText(p.id)})<br>` +
        `Frequent (≥4/hr): <b>${vals[1]}%</b> · Any Transit: ${vals[0]}% · ${p.area_km2} km²` +
        popLine +
        `<br><span style="font-size:10.5px;color:var(--muted,#94a3b8);">${ringNote} (scheduled GTFS)</span>`
      );
    },
  }).addTo(leafMap);
  if (typeof outerCmaLayer.bringToBack === 'function') outerCmaLayer.bringToBack();
}

async function toggleOuterCmaLayer(enable) {
  outerCmaEnabled = Boolean(enable);
  const cb = document.getElementById('toggleOuterCma');
  if (!outerCmaEnabled) {
    renderOuterCmaOverlay();
    return;
  }
  if (!outerCmaData) {
    try {
      const resp = await fetch('./data-public/outer_cma_grid.json');
      if (!resp.ok) throw new Error('Outer CMA grid unavailable');
      outerCmaData = hydrateOuterCmaGrid(await resp.json());
    } catch (_) {
      outerCmaEnabled = false;
      if (cb) { cb.checked = false; cb.disabled = true; }
      const bs = document.getElementById('basemapStatus');
      if (bs) bs.textContent = 'Metro 1 km² grid layer is not included in this build.';
      return;
    }
  }
  if (typeof activePublicViewMode === 'undefined' || activePublicViewMode === '2d') {
    initLeafletMap();
    renderOuterCmaOverlay();
  }
}

function renderPlannedMetroOverlay() {
  if (typeof leafMap === 'undefined' || !leafMap || typeof L === 'undefined') return;
  if (plannedMetroLayer) {
    leafMap.removeLayer(plannedMetroLayer);
    plannedMetroLayer = null;
  }
  if (!plannedMetroEnabled || !plannedMetroData || !Array.isArray(plannedMetroData.stations)) return;
  const grp = L.featureGroup();
  const byCorridor = new Map();
  for (const st of plannedMetroData.stations) {
    const cid = st.corridor_id || 'C3';
    if (!byCorridor.has(cid)) byCorridor.set(cid, []);
    byCorridor.get(cid).push(st);
  }
  for (const [cid, list] of byCorridor.entries()) {
    const col = PHASE2_CORRIDOR_COLORS[cid] || '#a855f7';
    if (list.length >= 2) {
      L.polyline(
        list.map((s) => [s.lat, s.lon]),
        { color: col, weight: 3.2, opacity: 0.9, dashArray: '7,6', interactive: false }
      ).addTo(grp);
    }
    for (const s of list) {
      const ix = (s.interchanges || []).length ? `<br>Interchange: ${escapeText(s.interchanges.join(', '))}` : '';
      L.circleMarker([s.lat, s.lon], {
        radius: 5.5,
        color: col,
        weight: 2.4,
        fillColor: '#ffffff',
        fillOpacity: 0.95,
      })
        .bindTooltip(`🚧 ${escapeText(s.station_name)} (${escapeText(cid)} Planned)`)
        .bindPopup(
          `<strong>🚧 ${escapeText(s.station_name)}</strong><br>` +
          `<span style="color:${col};font-weight:700;">PLANNED · UNDER CONSTRUCTION (Not Operating)</span><br>` +
          `${escapeText(s.corridor_name)} · ${escapeText(s.alignment_type || 'planned')}${ix}<br>` +
          `<span style="font-size:10.5px;color:var(--muted,#94a3b8);">Excluded from operating transit coverage scores.</span>`
        )
        .addTo(grp);
    }
  }
  plannedMetroLayer = grp.addTo(leafMap);
}

async function togglePlannedMetroLayer(enable) {
  plannedMetroEnabled = Boolean(enable);
  const cb = document.getElementById('togglePlannedMetro');
  if (!plannedMetroEnabled) {
    renderPlannedMetroOverlay();
    return;
  }
  if (!plannedMetroData) {
    try {
      const resp = await fetch('./data-public/planned_metro.json');
      if (!resp.ok) throw new Error('Planned Metro overlay unavailable');
      plannedMetroData = await resp.json();
    } catch (_) {
      plannedMetroEnabled = false;
      if (cb) { cb.checked = false; cb.disabled = true; }
      const bs = document.getElementById('basemapStatus');
      if (bs) bs.textContent = 'Planned Phase 2 overlay is not included in this build.';
      return;
    }
  }
  if (typeof activePublicViewMode === 'undefined' || activePublicViewMode === '2d') {
    initLeafletMap();
    renderPlannedMetroOverlay();
  }
}

function renderPhase2ImpactBoxHtml(p2Delta, baseFreq, basePop, ta) {
  if (!state.phase2SimEnabled || !p2Delta) return '';
  const df = Number(p2Delta.d_freq || 0);
  const bf = Number(baseFreq || 0);
  const af = Math.min(100, Number((bf + df).toFixed(1)));
  const md = Number(p2Delta.m_d || 0);
  const mb = Number(p2Delta.m_b || 0);
  const ma = Number(p2Delta.m_a || (mb + md));
  const mRes = p2Delta.m_res != null ? Number(p2Delta.m_res) : 0;
  const title = ta
    ? '🚧 திட்டமிடப்பட்ட மெட்ரோ கட்டம் 2 தாக்கம் (கட்டுமானத்தில் · இயங்கவில்லை)'
    : '🚧 Projected CMRL Phase 2 Impact (Under Construction · Not Operating)';
  const resGain = p2Delta.res_gain != null ? Number(p2Delta.res_gain) : 0;
  const lines = [];
  if (md > 0.04 || mRes > 0) {
    lines.push(
      ta
        ? `<strong>மெட்ரோ நடை-அணுகல் (P1 → P1+P2):</strong> ${mb.toFixed(1)}% → ${ma.toFixed(1)}% (+${md.toFixed(1)} pp)${mRes > 0 ? ` · ~+${mRes.toLocaleString()} மக்கள் புதிய மெட்ரோ அணுகல்` : ''}`
        : `<strong>Metro Rapid-Transit (P1 → P1+P2):</strong> ${mb.toFixed(1)}% → ${ma.toFixed(1)}% (+${md.toFixed(1)} pp)${mRes > 0 ? ` · ~+${mRes.toLocaleString()} est. residents gain Metro walk` : ''}`
    );
  }
  if (df > 0.04 || resGain > 0) {
    const dp = p2Delta.d_pop != null ? Number(p2Delta.d_pop) : null;
    const popPart = dp != null && basePop != null
      ? (ta ? ` · மக்கள்: ${Number(basePop).toFixed(1)}% → ${Math.min(100, Number(basePop) + dp).toFixed(1)}% (+${dp.toFixed(1)} pp)` : ` · Residents: ${Number(basePop).toFixed(1)}% → ${Math.min(100, Number(basePop) + dp).toFixed(1)}% (+${dp.toFixed(1)} pp)`)
      : '';
    lines.push(
      `${ta ? '<strong>அனைத்து அடிக்கடி போக்குவரத்து:</strong>' : '<strong>All-Mode Frequent Access:</strong>'} ${bf.toFixed(1)}% → ${af.toFixed(1)}% (+${df.toFixed(1)} pp)${popPart}`
    );
  }
  if (!lines.length) {
    lines.push(
      ta
        ? `இந்த நடை தூரத்தில் நேரடி கட்டம் 2 நிலைய மாற்றம் இல்லை (${bf.toFixed(1)}% அடிக்கடி அணுகல்).`
        : `No direct Phase 2 station gain inside this walk radius (${bf.toFixed(1)}% operating frequent access).`
    );
  }
  return `<div class="phase2-dossier-box"><div class="phase2-dossier-head"><span class="prov-badge rider">PROJECTED · NOT OPERATING</span> <strong>${escapeText(title)}</strong></div><div class="phase2-dossier-body">${lines.join('<br/>')}</div></div>`;
}

function syncPhase2SimUI() {
  const pill = document.getElementById('phase2SimPill');
  const cb = document.getElementById('togglePhase2Sim');
  const banner = document.getElementById('phase2SimBanner');
  const ta = typeof civicLang !== 'undefined' && civicLang === 'ta';
  if (pill) {
    pill.setAttribute('aria-pressed', String(Boolean(state.phase2SimEnabled)));
    pill.textContent = ta
      ? (state.phase2SimEnabled ? '🚧 கட்டம் 2 உருவகப்படுத்துதல்: இயக்கு' : '🚧 மெட்ரோ கட்டம் 2 உருவகப்படுத்து (திட்டமிட்டது)')
      : (state.phase2SimEnabled ? '🚧 Simulating Phase 2: ON' : '🚧 Simulate Phase 2 Opening (Projected)');
  }
  if (cb) cb.checked = Boolean(state.phase2SimEnabled);
  if (banner) {
    banner.hidden = !state.phase2SimEnabled;
    if (state.phase2SimEnabled) {
      const msg = ta
        ? 'திட்டமிட்ட கணிப்பு (இயங்கவில்லை): 34 கட்டம் 2 மெட்ரோ நிலையங்கள் — முன்பு → பின்பு (+pp) வளர்ச்சியைக் காட்டுகிறது.'
        : 'PROJECTED · NOT OPERATING: Simulating 34 CMRL Phase 2 stations (Corridors 3, 4, 5) — Before → After gain.';
      banner.innerHTML = `<span>${escapeText(msg)}</span><button type="button" class="brief-btn" id="exitPhase2SimBtn">${ta ? 'நிறுத்து' : 'Exit Sim'}</button>`;
      document.getElementById('exitPhase2SimBtn')?.addEventListener('click', () => togglePhase2Simulator(false));
    } else {
      banner.innerHTML = '';
    }
  }
}

async function togglePhase2Simulator(enable) {
  state.phase2SimEnabled = Boolean(enable);
  if (state.phase2SimEnabled && !state.phase2SimData) {
    try {
      const resp = await fetch('./data-public/phase2_impact.json');
      if (!resp.ok) throw new Error('Phase 2 simulator data unavailable');
      state.phase2SimData = await resp.json();
    } catch (_) {
      state.phase2SimEnabled = false;
      const bs = document.getElementById('basemapStatus');
      if (bs) bs.textContent = 'Projected Phase 2 simulation data is not included in this build.';
      syncPhase2SimUI();
      return;
    }
  }
  syncPhase2SimUI();
  if (state.phase2SimEnabled) {
    const pmCb = document.getElementById('togglePlannedMetro');
    if (pmCb) pmCb.checked = true;
    await togglePlannedMetroLayer(true);
  }
  renderAll();
  if (activeCivicTab === 'table') renderWardsTable();
}

function refreshPublicOverlays() {
  if (outerCmaEnabled && outerCmaData) renderOuterCmaOverlay();
  if (plannedMetroEnabled && plannedMetroData) renderPlannedMetroOverlay();
}

let civicLang = 'en';
const CIVIC_I18N = {
  en: {
    langBtn: 'தமிழ்',
    badge: 'Explore transit access across Chennai.',
    tabs: { audit: 'Ward Audit', table: 'Area Table', live: 'Live Ops', transit: 'Lines & Stations' },
    views: { '2d': '🗺 2D Map', '3d-city': '🏙 3D Buildings', '3d-hub': '🏛 3D Hubs' },
    regionScopes: { metro: 'Full Metro', gcc: 'GCC (200)', outer: 'Outer (12)' },
    sidebarWards: 'Areas',
    sidebarTransit: 'Lines & Stations',
    explorerTitle: 'Explore Areas',
    collapseSidebar: '⟨ Hide',
    expandSidebar: '☰ Explore Areas',
    searchLbl: 'Search Ward, Town or Locality (English / தமிழ்)',
    searchPh: 'e.g. Tambaram, Ward 136, வேளச்சேரி...',
    windowLbl: 'Time of Day',
    radiusLbl: 'Walking Distance',
    presetsSum: 'Featured Corridors (9)',
    presetsHint: 'Jump the map to 9 key Chennai Metro transit corridors:',
    auditSum: 'Advanced: Timetable Scope (Audit)',
    filterAll: 'All',
    filterUnder: 'Underserved <60%',
    filterGap: 'Gap ≥15%',
    layersSum: 'Map Layers',
    resetView: '↺ Reset View',
    outerCmaLbl: 'Metro 1 km² Grid (Outer CMA + Corridors)',
    plannedMetroLbl: 'Planned Metro Phase 2 (Under Construction · Not Operating)',
    phase2SimLbl: 'Simulate Metro Phase 2 Opening (Projected)',
    guideTitle: 'Quick Guide · How to read this map',
    guideItems: [
      '<strong>Frequent buses &amp; trains:</strong> How much of your area is a short walk from a bus or train arriving every <strong>15 minutes or faster</strong>.',
      '<strong>Any nearby stop:</strong> How much of your area has a bus stop or train station within walking distance — even if buses come rarely.',
      '<strong>Long waits:</strong> Places that <em>have</em> a stop nearby, but riders still wait <strong>more than 15 minutes</strong> between buses or trains.',
      '<strong>Live buses &amp; traffic:</strong> Turn on <strong>Live buses</strong> or <strong>Live traffic</strong> (or open <strong>Live Ops</strong>) to track MTC buses on the road right now, check arrival times at stops, or print a 1-page summary for your area.',
    ],
    tableTitle: 'Chennai Metro Transit Access Table',
    liveTitle: 'Chennai Live Transit & Traffic Operations',
    liveSlowH: '🐢 Slowest Corridors Right Now',
    liveBusH: '🚌 Live MTC Buses & Next-Stop ETAs',
    liveAlertH: '🚨 Active Traffic Police Alerts',
    exportCsv: '⬇ Export CSV',
    exportGeo: '⬇ Export GeoJSON',
    refreshLive: '↻ Refresh Live Data',
    exportBneck: '⬇ Export Bottlenecks CSV',
    guideBtn: '? Methodology',
    feedbackLink: '💬 Feedback',
    purposeSum: 'How to use for civic work',
    receiptsSum: 'Data sources & receipts',
    tableScopeNote: 'Click any column header to sort, select a ward to inspect on map, or export filtered rows for reports.',
    tableSearchPh: 'Filter ward, zone, locality…',
    tableCols: ['Ward #', 'Zone', 'Localities / Key Stops', 'Area (km²)', 'Frequent (≥4/hr)', 'Any Transit', 'Frequent Transit Coverage Gap', 'AM→Eve Drop', 'Status', 'Actions'],
    liveOpsSummary: 'Real-time MTC bus GPS, live stop-to-stop road speeds, and Greater Chennai Traffic Police alerts (via Reclaim City open APIs).',
    liveBusSearchPh: 'Filter bus route (e.g. 21G, V51, M70)…',
    liveSlowCols: ['Corridor (From → To)', 'Speed Now', 'Typical', 'Slowdown', 'Buses/hr', 'Map'],
    liveBusCols: ['Route', 'Bus ID', 'Status / Delay', 'Next Stop ETA', 'Map'],
    transitQueryLbl: 'Find line, station or stop code',
    transitQueryPh: 'South Line, TBM, Blue, 29A…',
    transitModeLbl: 'Mode',
    transitCorridorLbl: 'Corridor filter',
    printBrief: '🖨 Print Brief',
    copyMemo: '📋 Copy MTC/CUMTA Memo',
    copyLink: '🔗 Copy Share Link',
    compareWard: '⚖ Compare Ward',
  },
  ta: {
    langBtn: 'English',
    badge: 'சென்னை பொதுப் போக்குவரத்து அருகில்',
    tabs: { audit: 'பகுதி தணிக்கை', table: 'பகுதி அட்டவணை', live: 'நேரடி நிலை', transit: 'வழித்தடங்கள் & நிறுத்தங்கள்' },
    views: { '2d': '🗺 2D வரைபடம்', '3d-city': '🏙 3D கட்டிடங்கள்', '3d-hub': '🏛 3D மையங்கள்' },
    regionScopes: { metro: 'முழு மெட்ரோ', gcc: 'GCC (200)', outer: 'வெளி (12)' },
    sidebarWards: 'பகுதிகள்',
    sidebarTransit: 'வழித்தடங்கள்',
    explorerTitle: 'பகுதிகள்',
    collapseSidebar: '⟨ மறை',
    expandSidebar: '☰ பகுதிகள்',
    searchLbl: 'வார்டு, நகர் அல்லது பகுதியைத் தேடுங்கள் (English / தமிழ்)',
    searchPh: 'எ.கா. தாம்பரம், Ward 136, வேளச்சேரி...',
    windowLbl: 'பயண நேரம்',
    radiusLbl: 'நடை தூரம்',
    presetsSum: 'முக்கிய வழித்தடங்கள் (9)',
    presetsHint: 'சென்னை மெட்ரோவின் 9 முக்கிய வழித்தடங்களுக்கு வரைபடத்தை நகர்த்தவும்:',
    auditSum: 'மேம்பட்டது: கால அட்டவணை வரம்பு',
    filterAll: 'அனைத்தும்',
    filterUnder: 'குறைந்த சேவை <60%',
    filterGap: 'இடைவெளி ≥15%',
    layersSum: 'வரைபட அடுக்குகள்',
    resetView: '↺ மீட்டமை',
    outerCmaLbl: 'மெட்ரோ 1 கி.மீ கட்டம் (வெளி பகுதிகள்)',
    plannedMetroLbl: 'திட்டமிடப்பட்ட மெட்ரோ கட்டம் 2 (கட்டுமானத்தில் · இயங்கவில்லை)',
    phase2SimLbl: 'மெட்ரோ கட்டம் 2 உருவகப்படுத்துதல் (திட்டமிட்டது)',
    guideTitle: 'எளிய வழிகாட்டி · வரைபடத்தை எவ்வாறு படிப்பது',
    guideItems: [
      '<strong>அடிக்கடி பேருந்து &amp; ரயில்:</strong> <strong>15 நிமிடங்களுக்குள்</strong> வரும் பேருந்து அல்லது ரயிலுக்கு நடந்து செல்லக்கூடிய பகுதியின் சதவீதம்.',
      '<strong>அருகிலுள்ள நிறுத்தம்:</strong> குறைவான பேருந்துகள் வந்தாலும், நடை தூரத்திற்குள் பேருந்து/ரயில் நிறுத்தம் உள்ள பகுதி.',
      '<strong>நீண்ட காத்திருப்பு:</strong> நிறுத்தம் அருகில் இருந்தாலும், பயணிகள் <strong>15 நிமிடங்களுக்கு மேல்</strong> காத்திருக்க வேண்டிய பகுதிகள்.',
      '<strong>நேரடி பேருந்து &amp; போக்குவரத்து:</strong> சாலையில் செல்லும் MTC பேருந்துகளைப் பார்க்க <strong>Live buses</strong> / <strong>Live traffic</strong> அல்லது <strong>நேரடி நிலை</strong> தாவலைத் திறக்கவும்.',
    ],
    tableTitle: 'சென்னை மெட்ரோ போக்குவரத்து அணுகல் அட்டவணை',
    liveTitle: 'சென்னை நேரடி பேருந்து & போக்குவரத்து நிலை',
    liveSlowH: '🐢 இப்போது மிகவும் மெதுவான சாலைகள்',
    liveBusH: '🚌 நேரடி MTC பேருந்துகள் & வருகை நேரம்',
    liveAlertH: '🚨 போக்குவரத்து காவல்துறை எச்சரிக்கைகள்',
    exportCsv: '⬇ CSV பதிவிறக்கம்',
    exportGeo: '⬇ GeoJSON பதிவிறக்கம்',
    refreshLive: '↻ புதுப்பிக்கவும்',
    exportBneck: '⬇ நெரிசல் CSV',
    guideBtn: '? வழிமுறை',
    feedbackLink: '💬 கருத்து',
    purposeSum: 'குடிமைப் பணிக்கு பயன்படுத்தும் முறை',
    receiptsSum: 'தரவு மூலங்கள் & சான்றுகள்',
    tableScopeNote: 'வரிசையாக்க நெடுவரிசையைத் தட்டவும், வரைபடத்தில் பார்க்க வார்டைத் தேர்வு செய்யவும் அல்லது CSV பதிவிறக்கவும்.',
    tableSearchPh: 'வார்டு, மண்டலம், பகுதியை வடிகட்டு…',
    tableCols: ['வார்டு #', 'மண்டலம்', 'பகுதிகள் / முக்கிய நிறுத்தங்கள்', 'பரப்பு (கி.மீ²)', 'அடிக்கடி (≥4/மணி)', 'ஏதேனும் சேவை', 'அடிக்கடி சேவை இடைவெளி', 'காலை→இரவு சரிவு', 'நிலை', 'செயல்கள்'],
    liveOpsSummary: 'நேரடி MTC பேருந்து GPS, சாலை வேகம் மற்றும் சென்னை போக்குவரத்து காவல்துறை எச்சரிக்கைகள் (Reclaim City திறந்த API).',
    liveBusSearchPh: 'பேருந்து எண் தேடு (எ.கா. 21G, V51, M70)…',
    liveSlowCols: ['சாலை (தொடக்கம் → முடிவு)', 'தற்போதைய வேகம்', 'வழக்கம்', 'வேகக் குறைவு', 'பேருந்து/மணி', 'வரைபடம்'],
    liveBusCols: ['வழித்தடம்', 'பேருந்து எண்', 'நிலை / தாமதம்', 'அடுத்த நிறுத்த நேரம்', 'வரைபடம்'],
    transitQueryLbl: 'வழித்தடம், நிலையம் அல்லது நிறுத்தக் குறியீடு',
    transitQueryPh: 'எ.கா. South Line, TBM, Blue, 29A…',
    transitModeLbl: 'போக்குவரத்து வகை',
    transitCorridorLbl: 'வழித்தட வடிகட்டி',
    printBrief: '🖨 வார்டு அறிக்கை',
    copyMemo: '📋 MTC/CUMTA மனு நகல்',
    copyLink: '🔗 இணைப்பு நகல்',
    compareWard: '⚖ ஒப்பிடு',
  },
};

function applyCivicLang(lang) {
  civicLang = lang === 'ta' ? 'ta' : 'en';
  window._asterCivicLang = civicLang;
  document.documentElement.lang = civicLang;
  try { localStorage.setItem('aster_lang', civicLang); } catch (_) {}
  const t = CIVIC_I18N[civicLang];
  const lb = document.getElementById('langToggle');
  if (lb) lb.textContent = t.langBtn;
  const badge = document.querySelector('.app-header .badge');
  if (badge) badge.textContent = t.badge;
  const gb = document.getElementById('guideBtn');
  if (gb) gb.textContent = t.guideBtn;
  const fl = document.getElementById('feedbackLink');
  if (fl) fl.textContent = t.feedbackLink;
  const pur = document.querySelector('.purpose-card > summary');
  if (pur) pur.textContent = t.purposeSum;
  const rcp = document.getElementById('receipts-panel')?.parentElement?.querySelector('summary');
  if (rcp) rcp.textContent = t.receiptsSum;
  const tsn = document.getElementById('tableScopeNote');
  if (tsn) tsn.textContent = t.tableScopeNote;
  const tsInp = document.getElementById('tableSearch');
  if (tsInp) tsInp.placeholder = t.tableSearchPh;
  document.querySelectorAll('#wardsDataTable thead th').forEach((th, idx) => {
    if (t.tableCols[idx]) {
      th.dataset.baseLabel = t.tableCols[idx];
      th.textContent = (typeof tableSortCol !== 'undefined' && th.dataset.sortCol === tableSortCol)
        ? `${t.tableCols[idx]} ${tableSortAsc ? '▲' : '▼'}`
        : t.tableCols[idx];
    }
  });
  const los = document.getElementById('liveOpsSummary');
  if (los && !los.textContent.startsWith('Live snapshot')) los.textContent = t.liveOpsSummary;
  const lbs = document.getElementById('liveBusSearch');
  if (lbs) lbs.placeholder = t.liveBusSearchPh;
  const livePanelsEl = document.querySelectorAll('#liveStage .live-panel');
  if (livePanelsEl[0]) livePanelsEl[0].querySelectorAll('thead th').forEach((th, idx) => { if (t.liveSlowCols[idx]) th.textContent = t.liveSlowCols[idx]; });
  if (livePanelsEl[1]) livePanelsEl[1].querySelectorAll('thead th').forEach((th, idx) => { if (t.liveBusCols[idx]) th.textContent = t.liveBusCols[idx]; });
  const tql = document.querySelector('label[for="transitQuery"]'); if (tql) tql.textContent = t.transitQueryLbl;
  const tqi = document.getElementById('transitQuery'); if (tqi) tqi.placeholder = t.transitQueryPh;
  const tml = document.querySelector('label[for="transitMode"]'); if (tml) tml.textContent = t.transitModeLbl;
  const tcl = document.querySelector('label[for="transitCorridor"]'); if (tcl) tcl.textContent = t.transitCorridorLbl;
  document.querySelectorAll('[data-civic-tab]').forEach((b) => {
    const k = b.dataset.civicTab;
    if (t.tabs[k]) b.textContent = t.tabs[k];
  });
  document.querySelectorAll('[data-region-scope]').forEach((b) => {
    const k = b.dataset.regionScope;
    if (t.regionScopes && t.regionScopes[k]) b.textContent = t.regionScopes[k];
  });
  const matchingLbl = document.getElementById('matchingAreasLbl');
  if (matchingLbl) {
    const cnt = document.getElementById('ward-count')?.textContent || '0';
    matchingLbl.innerHTML = `${civicLang === 'ta' ? 'பொருந்தும் பகுதிகள்' : 'Matching Areas'} (<span id="ward-count">${escapeText(cnt)}</span>)`;
  }
  const sw = document.querySelector('[data-public-view="wards"]'); if (sw) sw.textContent = t.sidebarWards;
  const st = document.querySelector('[data-public-view="transit"]'); if (st) st.textContent = t.sidebarTransit;
  const et = document.getElementById('explorerHeadTitle'); if (et) et.textContent = t.explorerTitle;
  const cb = document.getElementById('collapseSidebarBtn'); if (cb) cb.textContent = t.collapseSidebar;
  const ex = document.getElementById('expandSidebarBtn'); if (ex) ex.textContent = t.expandSidebar;
  const sl = document.querySelector('label[for="search-input"]'); if (sl) sl.textContent = t.searchLbl;
  const si = document.getElementById('search-input'); if (si) si.placeholder = t.searchPh;
  const wl = document.querySelector('label[for="window-select"]'); if (wl) wl.textContent = t.windowLbl;
  const rl2 = document.querySelector('label[for="radius-select"]'); if (rl2) rl2.textContent = t.radiusLbl;
  const ps = document.querySelector('.presets-drawer > summary'); if (ps) ps.textContent = t.presetsSum;
  const ph = document.querySelector('.presets-hint'); if (ph) ph.textContent = t.presetsHint;
  const as = document.querySelector('.audit-drawer > summary'); if (as) as.textContent = t.auditSum;
  if (typeof renderSearchStatus === 'function' && Array.isArray(state.lastMatchedWards)) renderSearchStatus(state.lastMatchedWards);
  const fa = document.querySelector('[data-ward-filter="all"]'); if (fa) fa.textContent = t.filterAll;
  const fu = document.querySelector('[data-ward-filter="underserved"]'); if (fu) fu.textContent = t.filterUnder;
  const fg = document.querySelector('[data-ward-filter="gap"]'); if (fg) fg.textContent = t.filterGap;
  const ls = document.querySelector('.layers-drawer > summary'); if (ls) ls.textContent = t.layersSum;
  const rv = document.getElementById('resetView'); if (rv) rv.textContent = t.resetView;
  const oc = document.getElementById('lblToggleOuterCma'); if (oc) oc.textContent = t.outerCmaLbl;
  const pm = document.getElementById('lblTogglePlannedMetro'); if (pm) pm.textContent = t.plannedMetroLbl;
  const p2l = document.getElementById('lblTogglePhase2Sim'); if (p2l) p2l.textContent = t.phase2SimLbl;
  if (typeof syncPhase2SimUI === 'function') syncPhase2SimUI();
  const gt = document.getElementById('guideTitleText') || document.querySelector('#metric-guide strong'); if (gt) gt.textContent = t.guideTitle;
  const gis = document.querySelectorAll('#metric-guide .guide-item');
  gis.forEach((el, idx) => { if (t.guideItems[idx]) el.innerHTML = t.guideItems[idx]; });
  const v2 = document.getElementById('view2dBtn'); if (v2) v2.textContent = t.views['2d'];
  const v3c = document.getElementById('view3dCityBtn'); if (v3c) v3c.textContent = t.views['3d-city'];
  const v3h = document.getElementById('view3dHubBtn'); if (v3h) v3h.textContent = t.views['3d-hub'];
  const th = document.querySelector('#tableStage .workspace-header h2'); if (th) th.textContent = t.tableTitle;
  const lh = document.querySelector('#liveStage .workspace-header h2'); if (lh) lh.textContent = t.liveTitle;
  const livePanels = document.querySelectorAll('#liveStage .live-panel h3');
  if (livePanels[0]) livePanels[0].textContent = t.liveSlowH;
  if (livePanels[1]) livePanels[1].textContent = t.liveBusH;
  if (livePanels[2]) livePanels[2].textContent = t.liveAlertH;
  const ec = document.getElementById('exportCsvBtn'); if (ec) ec.textContent = t.exportCsv;
  const qc = document.getElementById('quickExportCsvBtn'); if (qc) qc.textContent = t.exportCsv;
  const eg = document.getElementById('exportGeoJsonBtn'); if (eg) eg.textContent = t.exportGeo;
  const rl = document.getElementById('refreshLiveOpsBtn'); if (rl) rl.textContent = t.refreshLive;
  const eb = document.getElementById('exportBottlenecksCsvBtn'); if (eb) eb.textContent = t.exportBneck;
  const ip = document.getElementById('inspectorPrint'); if (ip) ip.textContent = t.printBrief;
  const im = document.getElementById('inspectorCopyMemo'); if (im) im.textContent = t.copyMemo;
  const il = document.getElementById('inspectorCopyLink'); if (il) il.textContent = t.copyLink;
  const ic = document.getElementById('inspectorCompare'); if (ic) ic.textContent = t.compareWard;
  if (typeof window.__asterSyncThemeBtn === 'function') window.__asterSyncThemeBtn();
  if (typeof window.__asterSyncLiveBtns === 'function') window.__asterSyncLiveBtns();
}
