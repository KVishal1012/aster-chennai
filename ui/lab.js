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
  inspector.innerHTML=`<div class="inspector-head"><h3>Ward ${p.ward_no} · ${escHtml(p.zone_name)}</h3><button class="btn" id="closeInspector" aria-label="Close ward inspector">×</button></div><div class="inspector-metrics">${metricBar('Any Transit',p.any_service_area_pct)}${metricBar('Frequent (≥4/hr)',p.frequent_service_area_pct)}${metricBar('Wait-Time Gap',wardGapPct(p))}${metricBar('Residents Covered',p.frequent_service_pop_pct)}</div><p class="note">${Number(p.area_km2).toFixed(2)} km² · Scheduled coverage · Straight-line proximity, not a verified walking route.</p><p class="note">Scheduled modes with stops inside ward: ${modeNames((stopsData||[]).filter(s=>s.departures>0&&pointInWard(s.stop_lon,s.stop_lat,ward.geometry)).map(s=>s.operator_id))||'None in this window'} (includes historical source calendars; independent of coverage scope).</p><a class="btn brief-link" href="/api/brief?ward=${p.ward_no}" target="_blank" rel="noopener">Print Ward Brief</a>`;
  document.getElementById('closeInspector').onclick=()=>{ selectedWardNo=null; inspector.hidden=true; map.invalidateSize(); };
  map?.invalidateSize();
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
