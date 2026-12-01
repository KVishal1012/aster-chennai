/*BASEMAP_CONFIG*/
function configureTheme() {
  let theme = 'dark';
  try { theme = localStorage.getItem('aster-theme') || theme; } catch (_) { /* Storage can be disabled. */ }
  const button = document.getElementById('themeToggle');
  function apply(value) {
    document.documentElement.dataset.theme = value;
    button.textContent = value === 'dark' ? '☀ Light' : '☾ Dark';
    button.setAttribute('aria-pressed', String(value === 'light'));
  }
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
function metricBar(label, value) {
  const known = value != null && Number.isFinite(Number(value));
  return `<div class="metric"><div class="metric-label"><span>${label}</span><strong>${known ? Number(value).toFixed(1)+'%' : 'Unavailable'}</strong></div>${known ? `<progress aria-label="${label}" max="100" value="${Math.max(0,Math.min(100,Number(value)))}"></progress>` : '<small>Not included in this dataset</small>'}</div>`;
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

// ---- Live traffic overlay (Reclaim City API: police alerts + MTC bus speeds; no key, CORS open) ----
(function initLiveTraffic(){
  const API='https://api.reclaim.city/traffic/v1/chennai';
  const POLL_MS=60000;
  let layer=null,timer=null,btn=null,statusEl=null,on=false;
  function getMap(){
    try{ if(typeof leafMap!=='undefined'&&leafMap)return leafMap; }catch(e){}
    try{ if(typeof map!=='undefined'&&map&&map.addLayer)return map; }catch(e){}
    return null;
  }
  function color(c){ return c==null?'#64748b':c>=0.6?'#dc2626':c>=0.4?'#f97316':c>=0.2?'#eab308':'#22c55e'; }
  function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); }
  function setStatus(t){ if(statusEl)statusEl.textContent=t; }
  async function refresh(){
    const m=getMap(); if(!m||!on)return;
    try{
      const [sp,al]=await Promise.all([
        fetch(API+'/speeds?min_buses=1&limit=3000').then(r=>r.json()),
        fetch(API+'/alerts?limit=100').then(r=>r.json())
      ]);
      if(!on)return;
      if(layer)layer.clearLayers(); else layer=L.layerGroup();
      (sp.features||[]).forEach(f=>{
        const p=f.properties||{};
        L.geoJSON(f,{style:{color:color(p.congestion),weight:4,opacity:.85}})
          .bindPopup(`<b>${esc(p.from_stop)} → ${esc(p.to_stop)}</b><br>Bus speed now: ${p.speed_kmph_now??'–'} km/h<br>Typical for this hour: ${p.speed_kmph_typical??'–'} km/h<br>Slowdown vs free-flow: ${p.congestion==null?'–':Math.round(p.congestion*100)+'%'}<br>${p.buses_last_hour??0} buses in last hour`)
          .addTo(layer);
      });
      (al.features||[]).forEach(f=>{
        const g=f.geometry&&f.geometry.type==='GeometryCollection'?f.geometry.geometries.find(x=>x.type==='Point'):f.geometry;
        if(!g||g.type!=='Point')return;
        const p=f.properties||{};
        L.circleMarker([g.coordinates[1],g.coordinates[0]],{radius:8,color:'#fff',weight:2,fillColor:'#dc2626',fillOpacity:.95})
          .bindPopup(`<b>${esc((p.type||'alert').replace(/_/g,' '))} · ${esc(p.place)}</b><br>${esc(p.agency)}<br><span style="white-space:pre-wrap">${esc((p.text||'').slice(0,400))}</span>${p.source_url?`<br><a href="${esc(p.source_url)}" target="_blank" rel="noopener">Source</a>`:''}`)
          .addTo(layer);
      });
      if(!m.hasLayer(layer))layer.addTo(m);
      const nSeg=(sp.features||[]).length,nAl=(al.features||[]).length;
      const t=new Date().toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'});
      setStatus(`${nAl} police alert${nAl===1?'':'s'} · ${nSeg} road${nSeg===1?'':'s'} with live bus speeds · ${t}`+(nSeg===0?' (bus speeds fill in when MTC buses are running)':''));
    }catch(e){ setStatus('Live traffic unavailable right now'); }
  }
  function toggle(){
    on=!on;
    btn.setAttribute('aria-pressed',String(on));
    btn.textContent=on?'🚦 Live traffic: On':'🚦 Live traffic';
    if(on){ setStatus('Loading live traffic…'); refresh(); timer=setInterval(refresh,POLL_MS); }
    else{ clearInterval(timer); const m=getMap(); if(m&&layer)m.removeLayer(layer); setStatus(''); }
  }
  function mount(){
    const tools=document.querySelector('.map-tools'); if(!tools||document.getElementById('liveTrafficBtn'))return;
    btn=document.createElement('button'); btn.id='liveTrafficBtn'; btn.type='button'; btn.textContent='🚦 Live traffic'; btn.setAttribute('aria-pressed','false'); btn.onclick=toggle;
    tools.appendChild(btn);
    const wrap=tools.parentElement;
    statusEl=document.createElement('div'); statusEl.id='liveTrafficStatus';
    statusEl.style.cssText='position:absolute;left:12px;bottom:12px;z-index:1000;background:var(--panel);color:var(--text);border:1px solid var(--border);padding:5px 9px;border-radius:8px;font-size:11px;max-width:70%;empty-cells:hide';
    wrap.appendChild(statusEl);
    new MutationObserver(()=>{statusEl.style.display=(!statusEl.hidden&&statusEl.textContent)?'block':'none';}).observe(statusEl,{childList:true,characterData:true,subtree:true,attributes:true,attributeFilter:['hidden']});
    statusEl.style.display='none';
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount); else mount();
})();
