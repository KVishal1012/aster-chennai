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
