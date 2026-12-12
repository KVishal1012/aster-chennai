/*BASEMAP_CONFIG*/
function configureTheme() {
  let theme = 'dark';
  try { theme = localStorage.getItem('aster-theme') || theme; } catch (_) { /* Storage can be disabled. */ }
  const button = document.getElementById('themeToggle');
  function apply(value) {
    document.documentElement.dataset.theme = value;
    const ta = document.documentElement.lang === 'ta' || window._asterCivicLang === 'ta';
    button.textContent = value === 'dark' ? (ta ? '☀ வெளிச்சம்' : '☀ Light') : (ta ? '☾ இருள்' : '☾ Dark');
    button.setAttribute('aria-pressed', String(value === 'light'));
  }
  window.__asterSyncThemeBtn = () => apply(document.documentElement.dataset.theme || theme);
  apply(theme);
  button.onclick = () => {
    theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    apply(theme);
    try { localStorage.setItem('aster-theme', theme); } catch (_) { /* Session-only theme. */ }
  };
}
function configureBasemapOptions(select) {
  for (const [value, label] of [['carto-dark','CARTO Dark Matter'],['carto-light','CARTO Voyager']]) {
    const option = new Option(label + (CARTO_KEY ? '' : ' · key required'), value);
    option.disabled = !CARTO_KEY;
    select.add(option);
  }
  if (!CARTO_KEY) document.getElementById('basemapStatus').textContent = 'CARTO styles are available when a basemap key is configured.';
}
function makeCartoLayer(mode) {
  if (!CARTO_KEY) return null;
  const style = mode === 'carto-dark' ? 'dark_all' : 'rastertiles/voyager';
  const layer = L.tileLayer(`https://basemaps.cartocdn.com/${style}/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(CARTO_KEY)}`, {
    maxZoom:20, attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors © <a href="https://carto.com/attribution/">CARTO</a>'
  });
  layer.on('tileerror', () => { document.getElementById('basemapStatus').textContent = 'Basemap tiles unavailable. Choose Street, Satellite, or the offline map.'; });
  return layer;
}
function metricBar(label, value, toneColor) {
  const num = Number(value);
  const known = value != null && Number.isFinite(num);
  const pct = known ? Math.max(0, Math.min(100, num)) : 0;
  let barColor = toneColor || '';
  if (!barColor && known) {
    const lowLbl = String(label || '').toLowerCase();
    if (lowLbl.includes('gap') || lowLbl.includes('wait')) {
      barColor = pct >= 25 ? '#fb7185' : '#f59e0b';
    } else if (pct >= 90) barColor = '#10b981';
    else if (pct >= 75) barColor = '#06b6d4';
    else if (pct >= 55) barColor = '#f59e0b';
    else if (pct >= 35) barColor = '#f97316';
    else barColor = '#e11d48';
  }
  return `<div class="metric"><div class="metric-label"><span>${label}</span><strong class="tabular-num">${known ? num.toFixed(1)+'%' : 'Unavailable'}</strong></div>${known ? `<div class="metric-track" role="progressbar" aria-label="${label}" aria-valuenow="${pct.toFixed(1)}" aria-valuemin="0" aria-valuemax="100"><div class="metric-fill" style="width:${pct}%;background:${barColor};"></div></div>` : '<small>Not included in this dataset</small>'}</div>`;
}
configureTheme();
function pointInWard(lon,lat,geometry) {
  function inRing(ring) { let inside=false; for(let i=0,j=ring.length-1;i<ring.length;j=i++) {const a=ring[i],b=ring[j]; if((a[1]>lat)!==(b[1]>lat)&&lon<(b[0]-a[0])*(lat-a[1])/(b[1]-a[1])+a[0])inside=!inside;}return inside; }
  const polygons=geometry?.type==='Polygon'?[geometry.coordinates]:geometry?.type==='MultiPolygon'?geometry.coordinates:[];
  return polygons.some(rings=>inRing(rings[0])&&!rings.slice(1).some(inRing));
}
function modeNames(modes) { const labels={MTC:'MTC',CMRL_P1:'Metro',SRR:'Suburban',MRTS:'MRTS'}; return [...new Set(modes)].map(m=>labels[m]||m).join(' · '); }
document.addEventListener('keydown', event=>{
  if(event.key!=='Escape')return;
  document.querySelectorAll('details.layers-drawer[open]').forEach(el=>el.open=false);
  const guide=document.getElementById('metric-guide')||document.getElementById('guideBox');
  if(guide){if(guide.id==='metric-guide')guide.hidden=true;else guide.style.display='none';document.getElementById('guideBtn').setAttribute('aria-expanded','false');}
});

// ---- Live traffic, live MTC buses & ward bottleneck diagnostics (Reclaim City APIs; no key, CORS open) ----
(function initLiveTransitAndTraffic(){
  const TRAFFIC_API='https://api.reclaim.city/traffic/v1/chennai';
  const NEAR_API='https://api.reclaim.city/traffic/v1/near';
  const GEO_LOOKUP_API='https://api.reclaimchennai.city/geo/api/lookup';
  const OPEN_METEO_WX='https://api.open-meteo.com/v1/forecast';
  const OPEN_METEO_AQ='https://air-quality-api.open-meteo.com/v1/air-quality';
  const MTC_VP_URL='https://maps.reclaim.city/mapsv2/rt/vehicle_positions.json';
  const MTC_TU_URL='https://maps.reclaim.city/mapsv2/rt/trip_updates.json';
  const TRAFFIC_POLL_MS=60000;
  const BUSES_POLL_MS=15000;

  let trafficLayer=null,trafficTimer=null,trafficBtn=null,trafficOn=false,trafficMsg='',topBottlenecks=[],trafficMinBuses=3,trafficFreshness='';
  let busesLayer=null,busesTimer=null,busesBtn=null,busFilterEl=null,busesOn=false,busesMsg='',busStats=null;
  let busTracks=new Map(),busRaf=0,busLastFrame=0;
  let routeCorridorLayer=null,routeCorridorKey='',routeCorridorRoute=null,routeCorridorData=null,routeBunchInfo=null,routeResolveToken=0;
  let statusEl=null;

  function getMap(){
    try{ if(typeof leafMap!=='undefined'&&leafMap)return leafMap; }catch(e){}
    try{ if(typeof map!=='undefined'&&map&&map.addLayer)return map; }catch(e){}
    return null;
  }
  function color(c){ return c==null?'#64748b':c>=0.6?'#dc2626':c>=0.4?'#f97316':c>=0.2?'#eab308':'#22c55e'; }
  function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); }

  function formatFreshnessIst(ts){
    const d=ts?new Date(ts):new Date();
    const valid=!Number.isNaN(d.getTime())?d:new Date();
    try{ return valid.toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'})+' IST'; }
    catch(e){ return valid.toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'}); }
  }

  function renderStatusBar(){
    if(!statusEl)return;
    const parts=[];
    if(trafficOn&&trafficMsg)parts.push(trafficMsg);
    if(busesOn&&busesMsg)parts.push(busesMsg);
    if(!parts.length){ statusEl.innerHTML=''; statusEl.style.display='none'; return; }
    let html=`<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;"><span>${esc(parts.join(' · '))}</span>`+
      (trafficOn?`<button type="button" id="trafficMinBusesBtn" class="brief-btn" title="${trafficMinBuses===3?'Filters out single-bus stop-dwell noise; click to include all ≥1 bus/hr roads':'Showing all roads including single-bus segments; click for ≥3 buses/hr reliable filter'}">${trafficMinBuses===3?'Filter: ≥3 buses/hr (Reliable)':'Filter: ≥1 bus/hr (All roads)'}</button>`:'')+
      `</div>`;
    if(busesOn&&routeCorridorRoute&&routeBunchInfo){
      const kmTxt=routeBunchInfo.corridorKm>0?` · ${routeBunchInfo.corridorKm.toFixed(1)} km`:'';
      const stCount=routeCorridorData&&routeCorridorData.stops?` · ${routeCorridorData.stops.length} stops`:'';
      const warnStyle=routeBunchInfo.bunchedPairs&&routeBunchInfo.bunchedPairs.length?'color:#fbbf24;font-weight:600;':'color:#34d399;font-weight:600;';
      html+=`<div style="margin-top:4px;padding-top:4px;border-top:1px solid var(--border);display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;">`+
        `<span>🛣 <strong>Route ${esc(routeCorridorRoute.short_name)}</strong>${kmTxt}${stCount} · <span style="${warnStyle}">${esc(routeBunchInfo.statusText)}</span></span>`+
        `<span style="display:inline-flex;gap:6px;align-items:center;"><button type="button" id="shareRouteFilterBtn" class="brief-btn">🔗 Share Route</button><button type="button" id="clearRouteFilterBtn" class="brief-btn">✕ Clear Route</button></span></div>`;
    }
    if(trafficOn&&topBottlenecks.length){
      const items=topBottlenecks.map((b,i)=>{
        const pct=b.congestion==null?'–':`${Math.round(b.congestion*100)}%`;
        const busTxt=b.buses_hr!=null?` · ${b.buses_hr} buses/hr`:'';
        return `<button type="button" data-bneck-idx="${i}" style="display:block;width:100%;text-align:left;background:transparent;border:0;border-top:1px solid var(--border);color:var(--text);padding:4px 2px;font-size:11px;cursor:pointer;"><strong>${esc(b.from_stop)} → ${esc(b.to_stop)}</strong> · ${b.speed_kmph_now??'–'} km/h (${pct} slower${busTxt})</button>`;
      }).join('');
      html+=`<details style="margin-top:4px;"><summary style="cursor:pointer;font-weight:600;font-size:11px;">🐢 Slowest Corridors Now (${topBottlenecks.length})</summary><div style="max-height:170px;overflow:auto;margin-top:3px;">${items}</div></details>`;
    }
    statusEl.innerHTML=html;
    statusEl.style.display=(!statusEl.hidden&&parts.length)?'block':'none';
    const minBusBtn=statusEl.querySelector('#trafficMinBusesBtn');
    if(minBusBtn){
      minBusBtn.onclick=()=>{
        trafficMinBuses=trafficMinBuses===3?1:3;
        trafficMsg=`Refreshing roads (≥${trafficMinBuses} bus${trafficMinBuses===1?'':'es'}/hr)…`;
        renderStatusBar();
        refreshTraffic();
      };
    }
    const clearRouteBtn=statusEl.querySelector('#clearRouteFilterBtn');
    if(clearRouteBtn){
      clearRouteBtn.onclick=()=>{
        if(busFilterEl){ busFilterEl.value=''; syncBusVisibilityAndBadges(false); }
        if(typeof syncUrlState==='function')syncUrlState();
      };
    }
    const shareRouteBtn=statusEl.querySelector('#shareRouteFilterBtn');
    if(shareRouteBtn){
      shareRouteBtn.onclick=()=>{
        const url=typeof buildShareUrl==='function'?buildShareUrl():window.location.href;
        if(navigator.clipboard&&navigator.clipboard.writeText){
          navigator.clipboard.writeText(url).catch(()=>{});
        }
        shareRouteBtn.textContent='✓ Copied!';
        setTimeout(()=>{ if(shareRouteBtn.isConnected)shareRouteBtn.textContent='🔗 Share Route'; },2000);
      };
    }
    statusEl.querySelectorAll('[data-bneck-idx]').forEach(btn=>{
      btn.onclick=()=>{
        const b=topBottlenecks[Number(btn.dataset.bneckIdx)];
        const m=getMap();
        if(!b||!m||!b.lat||!b.lon)return;
        m.setView([b.lat,b.lon],15);
        if(b.layer&&typeof b.layer.openPopup==='function')b.layer.openPopup();
      };
    });
  }

  async function refreshTraffic(){
    const m=getMap(); if(!m||!trafficOn)return;
    try{
      const [sp,al,sum]=await Promise.all([
        fetch(TRAFFIC_API+'/speeds?sort=congested&min_buses='+trafficMinBuses+'&limit=3000').then(r=>r.json()),
        fetch(TRAFFIC_API+'/alerts?limit=100').then(r=>r.json()),
        fetch(TRAFFIC_API).then(r=>r.ok?r.json():null).catch(()=>null)
      ]);
      if(!trafficOn)return;
      if(window.AsterBusCalibrator&&sp)window.AsterBusCalibrator.ingestGeoJson(sp);
      if(trafficLayer)trafficLayer.clearLayers(); else trafficLayer=L.layerGroup();
      topBottlenecks=[];
      (sp.features||[]).forEach(f=>{
        const p=f.properties||{};
        const seg=L.geoJSON(f,{style:{color:color(p.congestion),weight:4,opacity:.85}})
          .bindPopup(`<b>${esc(p.from_stop)} → ${esc(p.to_stop)}</b><br>Bus speed now: ${p.speed_kmph_now??'–'} km/h<br>Typical for this hour: ${p.speed_kmph_typical??'–'} km/h<br>Slowdown vs free-flow: ${p.congestion==null?'–':Math.round(p.congestion*100)+'%'}<br>${p.buses_last_hour??0} buses in last hour`)
          .addTo(trafficLayer);
        if(topBottlenecks.length<8&&f.geometry&&Array.isArray(f.geometry.coordinates)&&f.geometry.coordinates.length){
          const mid=f.geometry.coordinates[Math.floor(f.geometry.coordinates.length/2)];
          if(Array.isArray(mid)&&mid.length>=2){
            topBottlenecks.push({from_stop:p.from_stop||'Stop',to_stop:p.to_stop||'Stop',speed_kmph_now:p.speed_kmph_now,congestion:p.congestion,buses_hr:p.buses_last_hour??null,lon:mid[0],lat:mid[1],layer:seg});
          }
        }
      });
      (al.features||[]).forEach(f=>{
        const g=f.geometry&&f.geometry.type==='GeometryCollection'?f.geometry.geometries.find(x=>x.type==='Point'):f.geometry;
        if(!g||g.type!=='Point')return;
        const p=f.properties||{};
        L.circleMarker([g.coordinates[1],g.coordinates[0]],{radius:8,color:'#fff',weight:2,fillColor:'#dc2626',fillOpacity:.95})
          .bindPopup(`<b>${esc((p.type||'alert').replace(/_/g,' '))} · ${esc(p.place)}</b><br>${esc(p.agency)}<br><span style="white-space:pre-wrap">${esc((p.text||'').slice(0,400))}</span>${p.source_url?`<br><a href="${esc(p.source_url)}" target="_blank" rel="noopener">Source</a>`:''}`)
          .addTo(trafficLayer);
      });
      if(!m.hasLayer(trafficLayer))trafficLayer.addTo(m);
      const nSeg=(sp.features||[]).length,nAl=(al.features||[]).length;
      const rawTs=sum?.datasets?.speeds?.freshness?.source_updated||sp?.generated_at||sp?.updated_at;
      trafficFreshness=formatFreshnessIst(rawTs);
      trafficMsg=`${nAl} police alert${nAl===1?'':'s'} · ${nSeg} road${nSeg===1?'':'s'} (≥${trafficMinBuses} bus${trafficMinBuses===1?'':'es'}/hr) · updated ${trafficFreshness}`+(nSeg===0?(trafficMinBuses>1?' (try Filter: ≥1 bus/hr)':' (bus speeds fill in when MTC buses are running)'):'');
      renderStatusBar();
    }catch(e){ trafficMsg='Live traffic unavailable right now'; renderStatusBar(); }
  }

  function stepBusAnim(now){
    if(!busesOn){ busRaf=0; return; }
    busRaf=requestAnimationFrame(stepBusAnim);
    if(now-busLastFrame<45)return;
    busLastFrame=now;
    const cal=window.AsterBusCalibrator;
    if(!cal)return;
    for(const tr of busTracks.values()){
      if(!tr.roadPath||tr.roadPath.length<2)continue;
      const u=tr.durMs>0?Math.min(1,(now-tr.startMs)/tr.durMs):1;
      const pt=cal.samplePath(tr.roadPath,u);
      if(!pt)continue;
      tr.curLat=pt.lat; tr.curLon=pt.lon;
      if(tr.visible)tr.marker.setLatLng([pt.lat,pt.lon]);
      if(u>=1)tr.roadPath=null;
    }
  }

  function startBusAnim(){
    if(!busRaf&&busesOn){ busLastFrame=0; busRaf=requestAnimationFrame(stepBusAnim); }
  }

  function stopBusAnim(){
    if(busRaf){ cancelAnimationFrame(busRaf); busRaf=0; }
    busTracks.clear();
  }

  function getBusFilterQuery(){
    const raw=busFilterEl?busFilterEl.value.trim():'';
    return {raw,lower:raw.toLowerCase()};
  }

  function setBusTooltipMode(tr,shouldBadge){
    if(shouldBadge){
      if(!tr.hasBadge){
        tr.marker.unbindTooltip();
        const tt=L.tooltip({permanent:true,direction:'top',offset:[0,-6],className:'aster-bus-badge'}).setContent(esc(tr.badgeText));
        tr.marker.bindTooltip(tt);
        tr.hasBadge=true;
      }else if(tr.lastBadgeText!==tr.badgeText){
        tr.marker.setTooltipContent(esc(tr.badgeText));
      }
      tr.lastBadgeText=tr.badgeText;
    }else{
      if(tr.hasBadge||!tr.marker.getTooltip()){
        tr.marker.unbindTooltip();
        tr.marker.bindTooltip(tr.tipTxt);
        tr.hasBadge=false;
      }else if(tr.lastTipTxt!==tr.tipTxt){
        tr.marker.setTooltipContent(tr.tipTxt);
      }
      tr.lastTipTxt=tr.tipTxt;
    }
  }

  function clearRouteCorridor2D(){
    const m=getMap();
    if(m&&routeCorridorLayer){ routeCorridorLayer.clearLayers(); m.removeLayer(routeCorridorLayer); }
    routeCorridorKey=''; routeCorridorRoute=null; routeCorridorData=null; routeBunchInfo=null;
  }

  function currentVisibleRouteBuses(qLower){
    const out=[];
    for(const tr of busTracks.values()){
      if(qLower&&!tr.routeId.toLowerCase().includes(qLower)&&!tr.vehId.toLowerCase().includes(qLower))continue;
      out.push({vehId:tr.vehId,routeId:tr.routeId,lat:tr.curLat,lon:tr.curLon,etaIst:tr.etaIst||'',delayMin:tr.delayMin});
    }
    return out;
  }

  function renderRouteCorridorOnMap(fitBounds){
    const m=getMap(), cal=window.AsterBusCalibrator;
    if(!m||!cal||!routeCorridorData||!routeCorridorRoute)return;
    if(!routeCorridorLayer)routeCorridorLayer=L.layerGroup();
    routeCorridorLayer.clearLayers();
    if(routeCorridorData.coords.length>=2){
      const latLngs=routeCorridorData.coords.map(c=>[c[1],c[0]]);
      L.polyline(latLngs,{color:'#38bdf8',weight:9,opacity:0.28,interactive:false}).addTo(routeCorridorLayer);
      const coreLine=L.polyline(latLngs,{color:'#0284c7',weight:3.6,opacity:0.95,dashArray:'6,4',interactive:false}).addTo(routeCorridorLayer);
      if(fitBounds){ try{ m.fitBounds(coreLine.getBounds(),{padding:[32,32],maxZoom:15}); }catch(_){} }
    }
    const stops=routeCorridorData.stops||[];
    const routeName=routeCorridorRoute.short_name||'';
    for(const st of stops){
      const stopIcon=L.divIcon({
        className:'aster-route-stop-pin',
        html:`<span class="aster-route-stop-dot" aria-label="${esc(st.name)}"></span>`,
        iconSize:[16,16],
        iconAnchor:[8,8]
      });
      const cm=L.marker([st.lat,st.lon],{icon:stopIcon,zIndexOffset:500,title:st.name});
      cm.on('click',ev=>{ if(ev&&ev.originalEvent&&L.DomEvent)L.DomEvent.stopPropagation(ev); });
      cm.bindTooltip(`🚏 ${esc(st.name)}`,{direction:'top',offset:[0,-6]}).bindPopup(()=>{
        const {lower}=getBusFilterQuery();
        const active=currentVisibleRouteBuses(lower);
        const arr=cal.estimateStopArrivals(st,routeCorridorData,st.chainageM,active);
        const rows=arr.length
          ? arr.map(a=>{
              const km=a.distM>=1000?`${(a.distM/1000).toFixed(1)} km`:`${a.distM} m`;
              const eta=a.etaIst?`${esc(a.etaIst)} IST`:`~${a.etaMin} min`;
              const del=a.delayMin!=null&&a.delayMin>0?` (+${a.delayMin}m)`:'';
              return `<li><b>${esc(a.vehId)}</b> (${esc(a.routeId||routeName)}) · ${km} · <b>${eta}</b>${esc(del)}</li>`;
            }).join('')
          : '<li>No active live buses detected on this route right now.</li>';
        return `<div><b>🚏 ${esc(st.name)}</b><br><span style="font-size:11px;color:var(--muted,#94a3b8);">Route ${esc(routeName)} · Approaching live buses:</span><ul style="margin:4px 0 0 16px;padding:0;font-size:11.5px;">${rows}</ul></div>`;
      }).addTo(routeCorridorLayer);
    }
    if(!m.hasLayer(routeCorridorLayer))routeCorridorLayer.addTo(m);
    if(m.hasLayer(busesLayer)&&typeof busesLayer.bringToFront==='function'){ try{ busesLayer.bringToFront(); }catch(_){} }
  }

  async function updateRouteExplorer2D(raw,fitBounds){
    const cal=window.AsterBusCalibrator;
    const qLower=String(raw||'').trim().toLowerCase();
    if(!busesOn||!qLower){ clearRouteCorridor2D(); renderStatusBar(); return; }
    const active=currentVisibleRouteBuses(qLower);
    if(routeCorridorKey===qLower&&routeCorridorData){
      routeBunchInfo=cal?cal.analyzeRouteBunching(routeCorridorData,active):null;
      if(fitBounds)renderRouteCorridorOnMap(true);
      renderStatusBar();
      return;
    }
    const token=++routeResolveToken;
    if(typeof window.getPublicTransitRouteByShortName!=='function'){
      routeCorridorKey=qLower; routeCorridorRoute={short_name:raw}; routeCorridorData=null;
      routeBunchInfo=cal?cal.analyzeRouteBunching(null,active):null;
      renderStatusBar();
      return;
    }
    const route=await window.getPublicTransitRouteByShortName(raw).catch(()=>null);
    if(token!==routeResolveToken||!busesOn)return;
    if(getBusFilterQuery().lower!==qLower)return;
    if(!route){
      clearRouteCorridor2D();
      routeCorridorKey=qLower; routeCorridorRoute={short_name:raw};
      routeBunchInfo=cal?cal.analyzeRouteBunching(null,active):null;
      renderStatusBar();
      return;
    }
    routeCorridorKey=qLower;
    routeCorridorRoute=route;
    routeCorridorData=cal?cal.buildRouteCorridor(route.stops):null;
    routeBunchInfo=cal?cal.analyzeRouteBunching(routeCorridorData,currentVisibleRouteBuses(qLower)):null;
    renderRouteCorridorOnMap(Boolean(fitBounds));
    renderStatusBar();
  }

  function syncBusVisibilityAndBadges(fitRouteBounds){
    if(!busesOn||!busesLayer)return;
    const m=getMap();
    const {raw,lower}=getBusFilterQuery();
    const hasFilter=lower.length>0;
    const zoom=m?m.getZoom():0;
    const bounds=m&&zoom>=14?m.getBounds():null;
    let visibleCount=0,badgeCount=0;
    for(const tr of busTracks.values()){
      const match=!hasFilter||tr.routeId.toLowerCase().includes(lower)||tr.vehId.toLowerCase().includes(lower);
      tr.visible=match;
      if(match){
        visibleCount++;
        if(!busesLayer.hasLayer(tr.marker)){
          tr.marker.setLatLng([tr.curLat,tr.curLon]);
          busesLayer.addLayer(tr.marker);
        }
        let shouldBadge=false;
        if(hasFilter){
          shouldBadge=true;
        }else if(bounds&&zoom>=14&&badgeCount<80&&bounds.contains([tr.curLat,tr.curLon])){
          shouldBadge=true;
          badgeCount++;
        }
        setBusTooltipMode(tr,shouldBadge);
      }else{
        if(busesLayer.hasLayer(tr.marker))busesLayer.removeLayer(tr.marker);
      }
    }
    if(!hasFilter){
      clearRouteCorridor2D();
    }else{
      updateRouteExplorer2D(raw,fitRouteBounds===true);
    }
    if(busStats){
      if(hasFilter){
        busesMsg=`● LIVE 🚌 ${visibleCount} matching route "${raw}" (of ${busStats.total} road-calibrated · err < 1e-3) · ${busStats.t} IST`;
      }else{
        const filteredNote=busStats.filteredOffRoad?` · ${busStats.filteredOffRoad} off-road/depot filtered`:'';
        busesMsg=`● LIVE 🚌 ${busStats.total} road-calibrated (${busStats.matched} on route${busStats.moving?`, ${busStats.moving} moving`:''} · err < 1e-3${filteredNote}) · ${busStats.t} IST`;
      }
      renderStatusBar();
    }
  }

  function onMapMoveOrZoom(){
    syncBusVisibilityAndBadges();
  }

  async function refreshBuses(){
    const m=getMap(); if(!m||!busesOn)return;
    const cal=window.AsterBusCalibrator;
    if(!cal){
      busesMsg='Live bus road calibration unavailable right now';
      renderStatusBar();
      return;
    }
    try{
      if(!cal.getStats().ready){
        busesMsg='🚌 Calibrating Chennai road network…';
        renderStatusBar();
        const readyRes=await cal.ensureReady();
        if(!busesOn)return;
        if(!readyRes||!readyRes.ready){
          busesMsg='Live bus road calibration unavailable right now';
          renderStatusBar();
          return;
        }
      }
      const [vp,tu]=await Promise.all([
        fetch(MTC_VP_URL).then(r=>r.json()),
        fetch(MTC_TU_URL).then(r=>r.ok?r.json():null).catch(()=>null)
      ]);
      if(!busesOn)return;
      const etaMap=new Map();
      if(tu&&Array.isArray(tu.entity)){
        for(const e of tu.entity){
          const u=e&&(e.tripUpdate||e.trip_update); if(!u)continue;
          const trip=u.trip||{},veh=u.vehicle||{};
          const stus=u.stopTimeUpdate||u.stop_time_update||[];
          const first=Array.isArray(stus)&&stus.length?stus[0]:null;
          const arr=first&&(first.arrival||first.departure)?(first.arrival||first.departure):{};
          const delaySec=arr.delay!=null?Number(arr.delay):null;
          const etaTs=arr.time!=null?Number(arr.time):null;
          const info={
            stopId:first?String(first.stopId||first.stop_id||''):'',
            delayMin:Number.isFinite(delaySec)?Math.round(delaySec/60):null,
            etaIst:Number.isFinite(etaTs)&&etaTs>0?new Date(etaTs*1000).toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata'}):''
          };
          if(trip.tripId||trip.trip_id)etaMap.set('t:'+(trip.tripId||trip.trip_id),info);
          if(veh.id||veh.label)etaMap.set('v:'+(veh.id||veh.label),info);
        }
      }
      if(!busesLayer)busesLayer=L.layerGroup();
      const nowMs=performance.now();
      const seen=new Set();
      let total=0,matched=0,moving=0,filteredOffRoad=0,maxRoadErr=0;
      for(const e of (vp&&vp.entity)||[]){
        const v=e&&e.vehicle,pos=v&&v.position; if(!pos)continue;
        const rawLat=Number(pos.latitude),rawLon=Number(pos.longitude);
        if(!Number.isFinite(rawLat)||!Number.isFinite(rawLon))continue;
        const trip=v.trip||{},veh=v.vehicle||{};
        const routeId=String(trip.routeId||trip.route_id||'');
        const snap=cal.calibrateVehicle({lat:rawLat,lon:rawLon,bearing:pos.bearing,routeId});
        if(!snap||!snap.calibrated){
          filteredOffRoad++;
          continue;
        }
        const lat=snap.lat,lon=snap.lon;
        maxRoadErr=Math.max(maxRoadErr,snap.roadDiscrepancyM||0,snap.roadDiscrepancyDeg||0);
        total++;
        const tripId=String(trip.tripId||trip.trip_id||'');
        const vehId=String(veh.label||veh.id||e.id||'MTC');
        seen.add(vehId);
        if(routeId)matched++;
        const eta=(tripId&&etaMap.get('t:'+tripId))||etaMap.get('v:'+vehId)||null;
        const d=eta?eta.delayMin:null;
        const fill=!routeId?'#64748b':(d!=null&&d>=8)?'#dc2626':(d!=null&&d>=3)?'#f59e0b':'#0ea5e9';
        const delayTxt=d==null?'':d>0?`<br>Delay: <b>+${d} min</b>`:d<0?`<br>Early: ${Math.abs(d)} min`:'<br>Status: On time';
        const etaTxt=eta&&eta.etaIst?`<br>Next stop ETA: <b>${esc(eta.etaIst)} IST</b>${eta.stopId?` (${esc(eta.stopId)})`:''}`:'';
        const roadTxt=snap.corridorLabel?`<br>Road: ${esc(snap.corridorLabel)}`:'';
        const calTxt=`<br><span style="color:var(--muted,#94a3b8);font-size:10.5px;">Calibrated on road (GPS offset ${snap.rawOffsetM.toFixed(1)} m · err &lt; 1e-3)</span>`;
        const routeBtnHtml=routeId?`<br><button type="button" class="brief-btn" data-show-bus-route="${esc(routeId)}" style="margin-top:4px;">🗺 Show Route &amp; Stops</button>`:'';
        const popupHtml=`<b>🚌 MTC Route ${esc(routeId||'Unassigned')}</b><br>Bus: ${esc(vehId)} · Heading: ${snap.bearing}°${delayTxt}${etaTxt}${roadTxt}${calTxt}${routeBtnHtml}`;
        const tipTxt=routeId?`🚌 ${routeId}`:`🚌 ${vehId}`;
        const badgeText=routeId||vehId;

        const prev=busTracks.get(vehId);
        if(prev){
          const roadPath=cal.buildRoadPath(prev.cal,snap);
          if(roadPath&&roadPath.length>=2){
            prev.roadPath=roadPath;
            prev.startMs=nowMs;
            prev.durMs=BUSES_POLL_MS-500;
            if(roadPath[roadPath.length-1].cumM>3)moving++;
          }else{
            prev.roadPath=null;
            prev.curLat=lat; prev.curLon=lon;
            prev.marker.setLatLng([lat,lon]);
          }
          prev.cal=snap; prev.routeId=routeId; prev.vehId=vehId; prev.tipTxt=tipTxt; prev.badgeText=badgeText; prev.etaIst=eta?eta.etaIst:''; prev.delayMin=d;
          prev.marker.setStyle({radius:routeId?6:4.5,fillColor:fill});
          prev.marker.setPopupContent(popupHtml);
        }else{
          const marker=L.circleMarker([lat,lon],{radius:routeId?6:4.5,color:'#fff',weight:1.6,fillColor:fill,fillOpacity:.95})
            .bindTooltip(tipTxt)
            .bindPopup(popupHtml);
          busTracks.set(vehId,{curLat:lat,curLon:lon,roadPath:null,cal:snap,startMs:nowMs,durMs:BUSES_POLL_MS-500,marker,routeId,vehId,tipTxt,badgeText,etaIst:eta?eta.etaIst:'',delayMin:d,hasBadge:false,lastBadgeText:'',lastTipTxt:tipTxt,visible:true});
        }
      }
      for(const [id,tr] of busTracks.entries()){
        if(!seen.has(id)){ busesLayer.removeLayer(tr.marker); busTracks.delete(id); }
      }
      if(!m.hasLayer(busesLayer))busesLayer.addTo(m);
      startBusAnim();
      const t=new Date().toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata'});
      busStats={total,matched,moving,filteredOffRoad,maxRoadErr,t};
      syncBusVisibilityAndBadges();
    }catch(e){ busesMsg='Live MTC buses unavailable right now'; renderStatusBar(); }
  }

  function syncLiveBtnLabels(){
    const ta = document.documentElement.lang === 'ta' || window._asterCivicLang === 'ta';
    if(trafficBtn)trafficBtn.textContent=trafficOn?(ta?'🚦 நேரடி நெரிசல்: இயக்கு':'🚦 Live traffic: On'):(ta?'🚦 நேரடி நெரிசல்':'🚦 Live traffic');
    if(busesBtn)busesBtn.textContent=busesOn?(ta?'🚌 நேரடி பேருந்துகள்: இயக்கு':'🚌 Live buses: On'):(ta?'🚌 நேரடி பேருந்துகள்':'🚌 Live buses');
  }
  window.__asterSyncLiveBtns = syncLiveBtnLabels;

  function toggleTraffic(){
    trafficOn=!trafficOn;
    trafficBtn.setAttribute('aria-pressed',String(trafficOn));
    syncLiveBtnLabels();
    if(trafficOn){ trafficMsg='Loading live traffic…'; renderStatusBar(); refreshTraffic(); trafficTimer=setInterval(refreshTraffic,TRAFFIC_POLL_MS); }
    else{ clearInterval(trafficTimer); const m=getMap(); if(m&&trafficLayer)m.removeLayer(trafficLayer); trafficMsg=''; topBottlenecks=[]; renderStatusBar(); }
  }

  function toggleBuses(){
    busesOn=!busesOn;
    busesBtn.setAttribute('aria-pressed',String(busesOn));
    syncLiveBtnLabels();
    if(busFilterEl){
      busFilterEl.hidden=!busesOn;
      busFilterEl.style.display=busesOn?'':'none';
    }
    const m=getMap();
    if(busesOn){
      if(m){ m.off('zoomend moveend',onMapMoveOrZoom); m.on('zoomend moveend',onMapMoveOrZoom); }
      busesMsg='Loading live MTC buses…'; renderStatusBar(); refreshBuses(); busesTimer=setInterval(refreshBuses,BUSES_POLL_MS);
    }else{
      if(m)m.off('zoomend moveend',onMapMoveOrZoom);
      clearInterval(busesTimer); stopBusAnim(); clearRouteCorridor2D();
      if(m&&busesLayer){ busesLayer.clearLayers(); m.removeLayer(busesLayer); }
      busStats=null; busesMsg=''; renderStatusBar();
      if(typeof syncUrlState==='function')syncUrlState();
    }
  }

  function geometryCentroid(geom){
    if(!geom||!geom.coordinates)return null;
    let minLon=Infinity,maxLon=-Infinity,minLat=Infinity,maxLat=-Infinity;
    const walk=c=>{
      if(!Array.isArray(c))return;
      if(typeof c[0]==='number'&&typeof c[1]==='number'){
        if(c[0]<minLon)minLon=c[0]; if(c[0]>maxLon)maxLon=c[0];
        if(c[1]<minLat)minLat=c[1]; if(c[1]>maxLat)maxLat=c[1];
      }else{ for(const x of c)walk(x); }
    };
    walk(geom.coordinates);
    if(!Number.isFinite(minLon)||!Number.isFinite(minLat))return null;
    return {lat:(minLat+maxLat)/2,lon:(minLon+maxLon)/2};
  }

  window.loadWardLiveTraffic=async function(geometry,targetEl){
    if(!targetEl)return;
    const c=geometryCentroid(geometry);
    if(!c){ targetEl.textContent=''; return; }
    const reqId=String(Date.now())+Math.random();
    targetEl.dataset.liveReq=reqId;
    window._lastWardCivicContext=null;
    targetEl.textContent='Loading live traffic, jurisdiction & air/weather…';
    try{
      const latS=c.lat.toFixed(5),lonS=c.lon.toFixed(5);
      const [nearData,geoData,wxData,aqData]=await Promise.all([
        fetch(`${NEAR_API}?lat=${latS}&lon=${lonS}&radius=1500`).then(r=>r.ok?r.json():null).catch(()=>null),
        fetch(`${GEO_LOOKUP_API}?lat=${latS}&lng=${lonS}`).then(r=>r.ok?r.json():null).catch(()=>null),
        fetch(`${OPEN_METEO_WX}?latitude=${latS}&longitude=${lonS}&current=temperature_2m,precipitation`).then(r=>r.ok?r.json():null).catch(()=>null),
        fetch(`${OPEN_METEO_AQ}?latitude=${latS}&longitude=${lonS}&current=pm2_5,us_aqi`).then(r=>r.ok?r.json():null).catch(()=>null)
      ]);
      if(targetEl.dataset.liveReq!==reqId)return;

      const lines=[];
      const ctx={};
      if(geoData&&geoData.in_coverage!==false){
        const tp=geoData.traffic_police||null;
        const lo=geoData.law_and_order_police||null;
        const jParts=[];
        if(tp&&tp.station){
          ctx.trafficPolice=`${tp.station}${tp.sub_division?` (${tp.sub_division})`:''}`;
          jParts.push(`Traffic PS: <b>${esc(tp.station)}</b>`);
        }
        if(lo&&lo.station){
          ctx.lawOrderPolice=`${lo.station}${lo.phone?` · ${lo.phone}`:''}`;
          jParts.push(`L&amp;O PS: <b>${esc(lo.station)}</b>${lo.phone?` (${esc(lo.phone)})`:''}`);
        }
        if(jParts.length)lines.push(`🚔 ${jParts.join(' · ')}`);
      }

      const wx=wxData&&wxData.current?wxData.current:null;
      const aq=aqData&&aqData.current?aqData.current:null;
      const eParts=[];
      if(aq&&aq.pm2_5!=null)eParts.push(`PM2.5 <b>${Math.round(aq.pm2_5)} µg/m³</b>`);
      if(aq&&aq.us_aqi!=null)eParts.push(`AQI <b>${Math.round(aq.us_aqi)}</b>`);
      if(wx&&wx.temperature_2m!=null)eParts.push(`${Number(wx.temperature_2m).toFixed(1)}°C`);
      if(wx&&wx.precipitation!=null&&Number(wx.precipitation)>0)eParts.push(`Rain ${Number(wx.precipitation).toFixed(1)} mm`);
      if(eParts.length){
        ctx.airWeather=eParts.map(x=>x.replace(/<[^>]+>/g,'')).join(' · ');
        lines.push(`🌤 <b>Air &amp; Weather:</b> ${eParts.join(' · ')}`);
      }

      if(nearData){
        const alerts=nearData.alerts||[];
        const speeds=(nearData.speeds||[]).slice().sort((a,b)=>(b.properties?.congestion??-1)-(a.properties?.congestion??-1));
        const med=nearData.city_median_kmph_now;
        if(alerts.length){
          const a=alerts[0].properties||{};
          lines.push(`<span style="color:#f87171;font-weight:700;">🚨 ${alerts.length} active alert nearby:</span> ${esc((a.type||'alert').replace(/_/g,' '))} at ${esc(a.place||'nearby')}`);
        }
        if(speeds.length){
          const top=speeds.slice(0,2).map(s=>{
            const p=s.properties||{};
            const pct=p.congestion==null?'':` (${Math.round(p.congestion*100)}% slower)`;
            const fromLbl=(p.from_stop||'').trim()||'Segment';
            const toLbl=(p.to_stop||'').trim()||'Stop';
            return `${esc(fromLbl)} → ${esc(toLbl)}: <b>${p.speed_kmph_now??'–'} km/h</b>${pct}`;
          }).join(' · ');
          lines.push(`🚦 <b>Live MTC speeds (1.5 km):</b> ${top}`);
        }else{
          lines.push(`🚦 No live MTC bus-speed segments in 1.5 km right now${med!=null?` (Chennai median: ${med} km/h)`:''}.`);
        }
      }

      window._lastWardCivicContext=ctx;
      if(lines.length){
        targetEl.innerHTML=`<div style="padding:7px 9px;border-radius:8px;border:1px solid var(--border);background:rgba(15,23,42,.32);font-size:11.5px;line-height:1.5;">${lines.join('<br>')}</div>`;
      }else{
        targetEl.textContent='';
      }
    }catch(_){
      if(targetEl.dataset.liveReq===reqId)targetEl.textContent='';
    }
  };

  function mount(){
    const tools=document.querySelector('.map-tools'); if(!tools||document.getElementById('liveTrafficBtn'))return;
    trafficBtn=document.createElement('button'); trafficBtn.id='liveTrafficBtn'; trafficBtn.type='button'; trafficBtn.textContent='🚦 Live traffic'; trafficBtn.setAttribute('aria-pressed','false'); trafficBtn.onclick=toggleTraffic;
    tools.appendChild(trafficBtn);
    if(!document.getElementById('asterBusBadgeStyle')){
      const st=document.createElement('style');
      st.id='asterBusBadgeStyle';
      st.textContent='.leaflet-tooltip.aster-bus-badge{background:rgba(15,23,42,.92);color:#fff;border:1px solid rgba(255,255,255,.22);border-radius:999px;padding:1px 6px;font-size:10px;font-weight:700;line-height:1.3;letter-spacing:.01em;box-shadow:0 1px 4px rgba(0,0,0,.35);pointer-events:none;white-space:nowrap;}.leaflet-tooltip.aster-bus-badge::before{display:none;}.aster-route-stop-pin{background:transparent;border:0;display:flex;align-items:center;justify-content:center;cursor:pointer;}.aster-route-stop-dot{width:10px;height:10px;border-radius:50%;background:#f8fafc;border:2px solid #0284c7;box-shadow:0 1px 4px rgba(0,0,0,.45);display:block;}.aster-route-stop-pin:hover .aster-route-stop-dot{transform:scale(1.25);background:#38bdf8;border-color:#fff;}';
      document.head.appendChild(st);
    }
    busesBtn=document.createElement('button'); busesBtn.id='liveBusesBtn'; busesBtn.type='button'; busesBtn.textContent='🚌 Live buses'; busesBtn.setAttribute('aria-pressed','false'); busesBtn.onclick=toggleBuses;
    tools.appendChild(busesBtn);
    busFilterEl=document.createElement('input');
    busFilterEl.id='liveBusRouteFilter';
    busFilterEl.type='search';
    busFilterEl.placeholder='Route (e.g. 21G)…';
    busFilterEl.setAttribute('aria-label','Filter live MTC buses by route');
    busFilterEl.hidden=true;
    busFilterEl.style.cssText='display:none;width:136px;padding:4px 8px;border-radius:8px;border:1px solid var(--border);background:var(--panel);color:var(--text);font-size:12px;';
    busFilterEl.addEventListener('input',()=>{ syncBusVisibilityAndBadges(false); if(typeof syncUrlState==='function')syncUrlState(); });
    tools.appendChild(busFilterEl);
    document.addEventListener('click',e=>{
      const rBtn=e.target&&e.target.closest?e.target.closest('[data-show-bus-route]'):null;
      if(!rBtn||!busFilterEl)return;
      busFilterEl.value=rBtn.dataset.showBusRoute||'';
      syncBusVisibilityAndBadges(true);
      if(typeof syncUrlState==='function')syncUrlState();
    });
    const mapBox=document.getElementById('map-wrap')||document.querySelector('.map-shell')||tools.parentElement;
    statusEl=document.createElement('div'); statusEl.id='liveTrafficStatus';
    statusEl.style.cssText='margin-top:6px;background:var(--surface);color:var(--text);border:1px solid var(--border);padding:6px 10px;border-radius:8px;font-size:11.5px;flex-shrink:0;';
    mapBox.after(statusEl);
    new MutationObserver(()=>{statusEl.style.display=(!statusEl.hidden&&statusEl.textContent)?'block':'none';}).observe(statusEl,{attributes:true,attributeFilter:['hidden']});
    statusEl.style.display='none';
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount); else mount();
})();
