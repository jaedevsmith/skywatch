/* SkyWatch mobile web UI. Talks to the JSON API in skywatch_app/api.py; map tiles come straight from
   their providers (Esri, Iowa State, NOAA, NASA GIBS, Open-Meteo), same sources as the Pi screen. */
(function () {
  "use strict";

  // ------------------------------------------------------------------ small helpers
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    get(k, d) { try { const v = localStorage.getItem("sw." + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("sw." + k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
  };
  const MI_PER_DEG = 69.05;
  function haversine(a, b, c, d) {
    const R = 3958.8, r = Math.PI / 180;
    const x = Math.sin((c - a) * r / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin((d - b) * r / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(x)));
  }
  const compass = (deg) => deg == null ? "" : ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(((deg % 360) + 360) % 360 / 45) % 8];
  const fmtInt = (n) => n == null ? "—" : Math.round(n).toLocaleString();
  function fmtAlt(p) {
    if (p.ground) return "GND";
    if (p.alt == null) return "—";
    return fmtInt(p.alt) + " ft";
  }
  function fmtAltShort(p) {
    if (p.ground) return "GND";
    if (p.alt == null) return "";
    return p.alt >= 18000 ? "FL" + Math.round(p.alt / 100) : (Math.round(p.alt / 100) * 100).toLocaleString();
  }
  function fmtRate(r) {
    if (r == null || Math.abs(r) < 150) return "level";
    return (r > 0 ? "↑ " : "↓ ") + fmtInt(Math.abs(r)) + " fpm";
  }
  const fmtTime = (t) => t ? new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "—";
  function ago(sec) {
    if (sec == null) return "";
    if (sec < 60) return Math.max(0, Math.round(sec)) + "s ago";
    if (sec < 3600) return Math.round(sec / 60) + " min ago";
    return Math.round(sec / 3600) + " h ago";
  }
  // Same altitude colors as the Pi: hue 20..280 over 0..40,000 ft, 80% saturation.
  function hsv(h, s, v) {
    const f = (n) => { const k = (n + h / 60) % 6; return v - v * s * Math.max(0, Math.min(k, 4 - k, 1)); };
    return `rgb(${Math.round(f(5) * 255)},${Math.round(f(3) * 255)},${Math.round(f(1) * 255)})`;
  }
  function altColor(p) {
    if (p.emerg) return "#ff2d2d";
    if (p.mil) return "#ffaa00";
    if (p.ground || p.alt == null) return "#969696";
    return hsv(20 + 260 * Math.min(Math.max(p.alt, 0), 40000) / 40000, 0.8, 1);
  }
  function tempColor(t) {
    if (t == null) return "#ccc";
    const stops = [[20, [140, 160, 255]], [40, [90, 200, 255]], [55, [90, 230, 160]], [70, [240, 230, 90]], [85, [255, 150, 60]], [100, [255, 70, 70]]];
    if (t <= stops[0][0]) return `rgb(${stops[0][1]})`;
    for (let i = 1; i < stops.length; i++) {
      if (t <= stops[i][0]) {
        const [t0, c0] = stops[i - 1], [t1, c1] = stops[i], k = (t - t0) / (t1 - t0);
        return `rgb(${c0.map((v, j) => Math.round(v + (c1[j] - v) * k))})`;
      }
    }
    return `rgb(${stops[stops.length - 1][1]})`;
  }
  const windColor = (w) => w == null ? "#ccc" : w < 10 ? "#8fd3ff" : w < 20 ? "#7df0a0" : w < 30 ? "#f0e070" : w < 40 ? "#ffa050" : "#ff6060";
  async function getJSON(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) throw new Error(r.status + " " + url);
    return r.json();
  }

  // ------------------------------------------------------------------ state
  const TABS = [
    { id: "wxmap", label: "WX MAP", icon: '<path d="M7 18a4 4 0 0 1-.6-8 6 6 0 0 1 11.4 1.4A3.5 3.5 0 0 1 17.5 18Z"/>' },
    { id: "weather", label: "WEATHER", icon: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>' },
    { id: "radar", label: "RADAR", icon: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="M12 12l6-6"/>' },
    { id: "list", label: "LIST", icon: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>' },
    { id: "more", label: "MORE", icon: '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>' },
  ];
  const S = {
    cfg: null,
    tab: store.get("tab", "wxmap"),
    wx: Object.assign({ radar: true, loop: true, sat: false, wind: true, temps: false, warn: true }, store.get("wxLayers", {})),
    rd: Object.assign({ wxradar: false, labels: true, trails: true }, store.get("radarLayers", {})),
    basemap: store.get("basemap", "dark"),
    views: store.get("views", {}),                 // tab -> {lat, lon, z}
    area: null,                                    // {lat, lon, r} planes are fetched for
    planes: [], planesAt: 0, planesErr: null, planesSource: null,
    selected: null, tracking: false,
    weather: null, weatherAt: 0,
    placeName: store.get("placeName", null),
    dismissed: new Set(),
    milSeen: {},
  };
  const isMapTab = (t) => t === "wxmap" || t === "radar";

  // ------------------------------------------------------------------ tabs
  function buildTabs() {
    for (const nav of [$("tabs"), $("tabs-wide")]) {
      nav.innerHTML = TABS.map((t) => `<button class="tab" data-tab="${t.id}"><svg viewBox="0 0 24 24">${t.icon}</svg><span>${t.label}</span></button>`).join("");
      nav.addEventListener("click", (e) => { const b = e.target.closest(".tab"); if (b) showTab(b.dataset.tab); });
    }
  }
  function showTab(id) {
    if (!TABS.some((t) => t.id === id)) id = "wxmap";
    if (isMapTab(S.tab) && map) saveView(S.tab);
    S.tab = id;
    store.set("tab", id);
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("on", b.dataset.tab === id));
    $("view-map").hidden = !isMapTab(id);
    $("view-weather").hidden = id !== "weather";
    $("view-list").hidden = id !== "list";
    $("view-more").hidden = id !== "more";
    if (isMapTab(id)) {
      const v = S.views[id] || defaultView(id);   // read first: invalidateSize() can fire moveend, which saves the view
      map.invalidateSize();
      map.setView([v.lat, v.lon], v.z, { animate: false });
      applyLayers();
    } else {
      stopLoop();
    }
    if (id === "weather") loadWeather();
    if (id === "list") renderList();
    if (id === "more") { const last = store.get("more", null); if (last && moreViews.some((v) => v.id === last)) openMoreView(last); else renderMore(); }
    else if (openMore) closeMoreView();
    if (id === "radar" || id === "list") pollPlanes(true);
    renderBanner();
    updateStatus();
  }

  // ------------------------------------------------------------------ map
  let map, baseGroup, homeMarker, planeLayer, trailLayer, windLayer;
  let radarLive = null, radarFrames = [], satLive = null, satFrames = [], warnLayer = null;
  let radarBackup = false, radarErrs = 0, radarOks = 0, backupSince = 0;

  function initMap() {
    map = L.map("map", { zoomControl: false, worldCopyJump: true, preferCanvas: false, maxZoom: 13, minZoom: 3 });
    for (const [name, z] of [["base", 200], ["wx", 350], ["labels", 380], ["warn", 390], ["windp", 450], ["trails", 460]]) {
      map.createPane(name).style.zIndex = z;
    }
    map.getPane("labels").style.pointerEvents = "none";
    map.getPane("windp").style.pointerEvents = "none";
    map.attributionControl.setPrefix(false);
    planeLayer = L.layerGroup().addTo(map);
    trailLayer = L.layerGroup().addTo(map);
    windLayer = L.layerGroup().addTo(map);
    const h = S.cfg.home;
    homeMarker = L.marker([h.lat, h.lon], { icon: L.divIcon({ className: "", html: '<div class="home-mk"></div>', iconSize: [14, 14], iconAnchor: [7, 7] }), interactive: false, keyboard: false }).addTo(map);
    map.on("moveend", onMoveEnd);
    map.on("click", () => { if (S.selected && window.innerWidth < 900) closeSheet(); });
    $("btn-home").onclick = () => goPlace(S.cfg.home.name, h.lat, h.lon, true);
    $("btn-basemap").onclick = () => { S.basemap = S.basemap === "dark" ? "sat" : "dark"; store.set("basemap", S.basemap); setBasemap(); };
    setBasemap();
  }

  function radiusZoom(lat, miles) {
    // zoom that shows `miles` from the center to the nearer screen edge
    const px = Math.min(map.getSize().x, map.getSize().y) / 2 || 300;
    const mPerPx = miles * 1609.344 / px;
    const z = Math.log2(156543.03 * Math.cos(lat * Math.PI / 180) / mPerPx);
    return Math.max(3, Math.min(13, Math.round(z * 2) / 2));
  }
  function defaultView(tab) {
    const h = S.cfg.home;
    return { lat: h.lat, lon: h.lon, z: radiusZoom(h.lat, tab === "radar" ? 58 : 150) };
  }
  function saveView(tab) {
    if (!map._loaded) return;                  // no view yet (first tab shown)
    const c = map.getCenter();
    S.views[tab] = { lat: +c.lat.toFixed(4), lon: +c.lng.toFixed(4), z: map.getZoom() };
    store.set("views", S.views);
  }
  function restoreView(tab) {
    const v = S.views[tab] || defaultView(tab);
    map.setView([v.lat, v.lon], v.z, { animate: false });
  }
  function onMoveEnd() {
    if (!isMapTab(S.tab)) return;
    saveView(S.tab);
    if (S.tab === "radar") {
      setAreaFromMap();
      pollPlanes(true);
    }
    if (S.tab === "wxmap") scheduleWind();
    const c = map.getCenter();
    if (S.placeAt && haversine(S.placeAt[0], S.placeAt[1], c.lat, c.lng) > 2) {
      S.placeName = null; S.placeAt = null; store.set("placeName", null);
    }
    updatePlaceName();
  }
  function setAreaFromMap() {
    if (!map._loaded) return;
    const c = map.getCenter(), b = map.getBounds();
    const r = Math.min(290, haversine(c.lat, c.lng, b.getNorth(), b.getEast()));          // fetch: whole screen
    const edge = Math.min(haversine(c.lat, c.lng, b.getNorth(), c.lng), haversine(c.lat, c.lng, c.lat, b.getEast()));
    S.area = { lat: c.lat, lon: c.lng, r: Math.max(2, r), edge };                         // range: nearer edge
    store.set("area", S.area);
  }
  function goPlace(name, lat, lon, isHome) {
    S.placeName = isHome ? null : name;
    S.placeAt = isHome ? null : [lat, lon];
    store.set("placeName", S.placeName);
    if (isMapTab(S.tab)) {
      map.setView([lat, lon], S.tab === "radar" ? radiusZoom(lat, 58) : map.getZoom());
    } else {
      S.area = { lat, lon, r: 58, edge: 58 };
      S.views.radar = { lat, lon, z: radiusZoom(lat, 58) };
      store.set("views", S.views);
      pollPlanes(true);
    }
    updatePlaceName();
  }
  function updatePlaceName() {
    let name = S.placeName;
    if (!name) {
      const h = S.cfg.home;
      let c = null;
      if (isMapTab(S.tab) && map && map._loaded) c = map.getCenter();
      else if (S.area) c = { lat: S.area.lat, lng: S.area.lon };
      name = !c || haversine(h.lat, h.lon, c.lat, c.lng) < 2 ? h.name : "Map center";
    }
    $("place-name").textContent = name;
  }

  function setBasemap() {
    if (baseGroup) map.removeLayer(baseGroup);
    const L0 = S.cfg.layers.basemaps[S.basemap];
    const cr = S.basemap === "sat" ? S.cfg.credits.sat_map : S.cfg.credits.map;
    baseGroup = L.layerGroup(L0.map((u, i) => L.tileLayer(u, {
      pane: i === 0 ? "base" : "labels", maxNativeZoom: 16, maxZoom: 13, attribution: i === 0 ? esc(cr) : "",
      opacity: i === 0 && S.basemap === "sat" ? 0.72 : 1, className: i === 0 && S.basemap === "dark" ? "" : "",
    }))).addTo(map);
    const b = $("btn-basemap");
    b.className = "round basemap " + S.basemap;
    b.title = S.basemap === "dark" ? "Switch to satellite map" : "Switch to dark map";
    b.textContent = S.basemap === "dark" ? "Satellite" : "Map";
  }

  // ---------- weather layers
  function wantRadar() { return S.tab === "wxmap" ? S.wx.radar : S.tab === "radar" && S.rd.wxradar; }
  function wantLoop() { return S.tab === "wxmap" && S.wx.loop && (S.wx.radar || S.wx.sat); }
  function wantSat() { return S.tab === "wxmap" && S.wx.sat; }
  function wantWarn() { return S.tab === "wxmap" && S.wx.warn; }

  // Tile URLs carry a time bucket so a page left open picks up new radar (5 min) / satellite (10 min) frames.
  const bucket = (min) => Math.floor(Date.now() / (min * 60000));
  const withBucket = (url, min) => url + (url.includes("?") ? "&" : "?") + "v=" + bucket(min);
  function radarLayer(url, opacity) {
    const lyr = L.tileLayer(withBucket(url, 5), { pane: "wx", opacity, maxNativeZoom: 10, maxZoom: 13, attribution: esc(S.cfg.credits.radar) });
    return lyr;
  }
  function makeRadarLive() {
    if (radarBackup) {
      const b = S.cfg.layers.radar_backup;
      return L.tileLayer.wms(b.url, { layers: b.layers, format: "image/png", transparent: true, version: "1.1.1", pane: "wx", opacity: 0.75, attribution: esc(S.cfg.credits.radar_backup) });
    }
    const lyr = radarLayer(S.cfg.layers.radar, 0.75);
    lyr.on("tileload", () => { radarOks++; });
    lyr.on("tileerror", () => {
      radarErrs++;
      if (radarErrs >= 6 && radarOks === 0 && !radarBackup) {    // Iowa State not answering: NOAA's mosaic
        radarBackup = true; backupSince = Date.now();
        rebuildRadar();
        flash("Iowa State radar is down — using NOAA backup");
      }
    });
    return lyr;
  }
  function rebuildRadar() {
    clearRadar();
    applyLayers();
  }
  function clearRadar() {
    if (radarLive) { map.removeLayer(radarLive); radarLive = null; }
    radarFrames.forEach((f) => map.removeLayer(f.layer)); radarFrames = [];
  }
  function clearSat() {
    if (satLive) { map.removeLayer(satLive); satLive = null; }
    satFrames.forEach((f) => map.removeLayer(f.layer)); satFrames = [];
  }

  function applyLayers() {
    renderChips();
    if (!map) return;
    if (radarBackup && Date.now() - backupSince > 600000) { radarBackup = false; radarErrs = 0; radarOks = 0; clearRadar(); }
    const loop = wantLoop() && !(S.wx.radar && radarBackup);
    // radar
    if (wantRadar()) {
      if (loop && S.wx.radar) {
        if (radarLive) { map.removeLayer(radarLive); radarLive = null; }
        if (!radarFrames.length) {
          const mins = S.cfg.layers.radar_loop_minutes;
          radarFrames = mins.map((m) => ({ label: "-" + m + " min", layer: radarLayer(S.cfg.layers.radar.replace("nexrad-n0q-900913", `nexrad-n0q-900913-m${String(m).padStart(2, "0")}m`), 0) }));
          radarFrames.push({ label: "Now", layer: makeRadarLive() });
          radarFrames.forEach((f) => f.layer.setOpacity(0).addTo(map));
        }
      } else {
        radarFrames.forEach((f) => map.removeLayer(f.layer)); radarFrames = [];
        if (!radarLive) radarLive = makeRadarLive().addTo(map);
      }
    } else clearRadar();
    // satellite (GOES)
    if (wantSat()) {
      const times = S.cfg.layers.sat_times;
      const satLoop = loop && !S.wx.radar && times && times.length;
      if (satLoop) {
        if (satLive) { map.removeLayer(satLive); satLive = null; }
        if (!satFrames.length) {
          satFrames = times.map((t, i) => ({
            label: i === times.length - 1 ? "Latest" : "-" + (times.length - 1 - i) * 10 + " min",
            layer: L.tileLayer(S.cfg.layers.sat.replace("/default/default/", `/default/${t}/`), { pane: "wx", opacity: 0, maxNativeZoom: 7, maxZoom: 13, attribution: esc(S.cfg.credits.sat) }),
          }));
          satFrames.forEach((f) => f.layer.addTo(map));
        }
      } else {
        satFrames.forEach((f) => map.removeLayer(f.layer)); satFrames = [];
        if (!satLive) satLive = L.tileLayer(withBucket(S.cfg.layers.sat, 10), { pane: "wx", opacity: 0.65, maxNativeZoom: 7, maxZoom: 13, attribution: esc(S.cfg.credits.sat) }).addTo(map);
      }
      if (satLive) satLive.setOpacity(S.wx.radar ? 0.5 : 0.7);
    } else clearSat();
    // warnings
    if (wantWarn()) {
      if (!warnLayer) {
        const w = S.cfg.layers.warnings;
        warnLayer = L.tileLayer.wms(w.url, { layers: w.layers, format: "image/png", transparent: true, version: "1.1.1", pane: "warn", opacity: 0.8 }).addTo(map);
      }
    } else if (warnLayer) { map.removeLayer(warnLayer); warnLayer = null; }
    // wind / temps
    if (S.tab === "wxmap" && (S.wx.wind || S.wx.temps)) scheduleWind(0); else windLayer.clearLayers();
    // planes only on the radar tab
    const showPlanes = S.tab === "radar";
    if (showPlanes) { planeLayer.addTo(map); trailLayer.addTo(map); renderPlanes(); }
    else { map.removeLayer(planeLayer); map.removeLayer(trailLayer); }
    // loop animation
    const frames = radarFrames.length ? radarFrames : satFrames;
    if (frames.length && isMapTab(S.tab)) startLoop(frames); else stopLoop();
    if (radarLive) radarLive.setOpacity(0.75);
  }

  // refresh overlays when their time bucket rolls over (the Pi rebuilds radar every 5 min too)
  let lastBuckets = "";
  setInterval(() => {
    const b = bucket(5) + ":" + bucket(10);
    if (lastBuckets && b !== lastBuckets && isMapTab(S.tab) && !document.hidden) {
      clearRadar(); clearSat();
      if (warnLayer) warnLayer.setParams({ v: bucket(5) });
      applyLayers();
    }
    lastBuckets = b;
  }, 30000);

  // ---------- loop animation (same timing as the Pi: 0.45 s a frame, hold 1.8 s on the newest)
  let loopTimer = null, loopIdx = 0, loopFrames = [], loopPaused = false;
  function startLoop(frames) {
    loopFrames = frames;
    $("loopbar").hidden = false;
    $("view-map").classList.add("has-loop");
    if (loopIdx >= frames.length) loopIdx = frames.length - 1;
    showFrame(loopPaused ? frames.length - 1 : loopIdx);
    if (!loopTimer && !loopPaused) tick();
  }
  function tick() {
    loopTimer = null;
    if (document.hidden || loopPaused || !loopFrames.length) return;
    loopIdx = (loopIdx + 1) % loopFrames.length;
    showFrame(loopIdx);
    loopTimer = setTimeout(tick, loopIdx === loopFrames.length - 1 ? 1800 : 450);
  }
  function showFrame(i) {
    loopIdx = i;
    loopFrames.forEach((f, j) => f.layer.setOpacity(j === i ? (radarFrames.length ? 0.75 : 0.7) : 0));
    $("loop-label").textContent = loopFrames[i].label;
    $("loop-fill").style.width = ((i + 1) / loopFrames.length * 100) + "%";
  }
  function stopLoop() {
    if (loopTimer) { clearTimeout(loopTimer); loopTimer = null; }
    loopFrames = [];
    $("loopbar").hidden = true;
    $("view-map").classList.remove("has-loop");
  }
  $("loop-play").onclick = () => {
    loopPaused = !loopPaused;
    $("loop-play").textContent = loopPaused ? "▶" : "❚❚";
    $("loop-play").setAttribute("aria-label", loopPaused ? "Play loop" : "Pause loop");
    if (loopPaused) { if (loopTimer) clearTimeout(loopTimer); loopTimer = null; showFrame(loopFrames.length - 1); }
    else tick();
  };

  // ---------- chips (layer toggles for the current map tab)
  function renderChips() {
    let chips;
    if (S.tab === "wxmap") {
      chips = [["radar", "Radar"], ["loop", "Loop"], ["sat", "Sat"], ["wind", "Wind"], ["temps", "Temps"], ["warn", "Warnings"]]
        .map(([k, t]) => `<button class="chip${S.wx[k] ? " on" : ""}${k === "warn" ? " warn" : ""}" data-set="wx" data-k="${k}">${t}</button>`);
    } else if (S.tab === "radar") {
      chips = [["wxradar", "Weather"], ["labels", "Labels"], ["trails", "Trails"]]
        .map(([k, t]) => `<button class="chip${S.rd[k] ? " on" : ""}" data-set="rd" data-k="${k}">${t}</button>`);
    } else chips = [];
    $("chips").innerHTML = chips.join("");
  }
  $("chips").addEventListener("click", (e) => {
    const b = e.target.closest(".chip");
    if (!b) return;
    const set = b.dataset.set === "wx" ? S.wx : S.rd;
    set[b.dataset.k] = !set[b.dataset.k];
    store.set(b.dataset.set === "wx" ? "wxLayers" : "radarLayers", set);
    if (b.dataset.k === "loop" || b.dataset.k === "radar" || b.dataset.k === "sat") { clearRadar(); clearSat(); }
    if (b.dataset.k === "wxradar") clearRadar();
    applyLayers();
    if (S.tab === "radar") renderPlanes();
  });

  // ---------- wind / temperature grid (Open-Meteo, straight from the browser; cached 30 min per view)
  let windTimer = null;
  const windCache = {};
  function scheduleWind(delay) {
    if (windTimer) clearTimeout(windTimer);
    windTimer = setTimeout(loadWind, delay == null ? 700 : delay);
  }
  async function loadWind() {
    if (S.tab !== "wxmap" || !(S.wx.wind || S.wx.temps)) { windLayer.clearLayers(); return; }
    const size = map.getSize();
    const cols = Math.max(3, Math.min(10, Math.round(size.x / 105)));
    const rows = Math.max(3, Math.min(10, Math.round((size.y - 90) / 105)));
    const pts = [];
    for (let j = 0; j < rows; j++) {
      for (let i = 0; i < cols; i++) {
        const ll = map.containerPointToLatLng([(i + 0.5) * size.x / cols, 50 + (j + 0.5) * (size.y - 100) / rows]);
        pts.push([+ll.lat.toFixed(2), +L.Util.wrapNum(ll.lng, [-180, 180], true).toFixed(2)]);
      }
    }
    const key = map.getZoom() + ":" + pts[0].join(",") + ":" + pts[pts.length - 1].join(",");
    let data = windCache[key] && Date.now() - windCache[key].t < 1800000 ? windCache[key].d : null;
    if (!data) {
      try {
        const url = "https://api.open-meteo.com/v1/forecast?latitude=" + pts.map((p) => p[0]).join(",") +
          "&longitude=" + pts.map((p) => p[1]).join(",") +
          "&current=temperature_2m,wind_speed_10m,wind_direction_10m,wind_gusts_10m&wind_speed_unit=mph&temperature_unit=fahrenheit";
        let d = await getJSON(url);
        if (!Array.isArray(d)) d = [d];
        data = pts.map((p, i) => Object.assign({ lat: p[0], lon: p[1] }, (d[i] || {}).current || {}));
        windCache[key] = { t: Date.now(), d: data };
        const keys = Object.keys(windCache);
        if (keys.length > 12) delete windCache[keys[0]];
      } catch (e) { flash("Wind data unavailable"); return; }
    }
    windLayer.clearLayers();
    for (const p of data) {
      const w = p.wind_speed_10m, dir = p.wind_direction_10m, t = p.temperature_2m;
      let html = "";
      if (S.wx.wind && w != null && dir != null) {
        const c = windColor(w);
        html += `<svg width="26" height="26" viewBox="-13 -13 26 26" style="transform:rotate(${dir + 180}deg)"><path d="M0 10V-9M-5-4L0-10L5-4" stroke="#000" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M0 10V-9M-5-4L0-10L5-4" stroke="${c}" stroke-width="2.2" fill="none" stroke-linecap="round"/></svg><div style="color:${c}">${Math.round(w)}${p.wind_gusts_10m > w + 8 ? " <small>g" + Math.round(p.wind_gusts_10m) + "</small>" : ""}</div>`;
      }
      if (S.wx.temps && t != null) html += `<div style="color:${tempColor(t)};font-size:13px">${Math.round(t)}°</div>`;
      if (html) windLayer.addLayer(L.marker([p.lat, p.lon], { pane: "windp", interactive: false, keyboard: false, icon: L.divIcon({ className: "wind", html, iconSize: [50, 50], iconAnchor: [25, 25] }) }));
    }
  }

  // ------------------------------------------------------------------ planes
  let pollTimer = null, pollBusy = false;
  const markers = new Map();                 // hex -> {m, key}
  async function pollPlanes(now) {
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
    const want = (S.tab === "radar" || S.tab === "list" || S.selected) && !document.hidden;
    if (want && !pollBusy) {
      if (!S.area) S.area = store.get("area", null) || { lat: S.cfg.home.lat, lon: S.cfg.home.lon, r: 58, edge: 58 };
      if (S.tab === "radar" && map) setAreaFromMap();
      const a = S.area;
      pollBusy = true;
      try {
        const d = await getJSON(`api/planes?lat=${a.lat.toFixed(4)}&lon=${a.lon.toFixed(4)}&r=${a.r.toFixed(1)}`);
        S.planes = d.planes; S.planesAt = d.t; S.planesErr = d.error; S.planesSource = d.source; S.serverSkew = Date.now() / 1000 - d.now;
        S.areaR = d.r;
        onPlanes();
      } catch (e) { S.planesErr = "SkyWatch server unreachable"; updateStatus(); }
      pollBusy = false;
    }
    if (want || S.tab === "radar" || S.tab === "list") pollTimer = setTimeout(pollPlanes, 5000);
  }
  function onPlanes() {
    if (S.tab === "radar") renderPlanes();
    if (S.tab === "list") renderList();
    if (S.selected) {
      const p = S.planes.find((q) => q.hex === S.selected);
      if (p) {
        renderDetail(p);
        if (S.tracking && map && S.tab === "radar") map.panTo([p.lat, p.lon], { animate: true });
      }
    }
    renderBanner();
    updateStatus();
  }
  // regional view (small arrows, no labels) past WIDE_MI, judged like the Pi's range: center to the nearer edge
  const wide = () => ((S.area && (S.area.edge || S.area.r)) || 0) > (S.cfg.wide_mi || 100);
  const important = (p) => p.emerg || p.mil || p.fol || p.hex === S.selected;
  function planeIcon(p, isWide) {
    const col = altColor(p), sel = p.hex === S.selected;
    if (isWide && !important(p)) {
      const html = `<svg width="14" height="14" viewBox="-7 -7 14 14" style="transform:rotate(${p.trk || 0}deg)"><path d="M0-6L4.5 5L0 2.5L-4.5 5Z" fill="${col}" stroke="#000" stroke-width="1"/></svg>`;
      return { key: "w" + col + Math.round(p.trk || 0), icon: L.divIcon({ className: "pl", html, iconSize: [14, 14], iconAnchor: [7, 7] }) };
    }
    const k = p.alt > 12000 ? 1.15 : 1;
    const sz = Math.round(26 * k);
    const ring = p.fol ? `<circle cx="12" cy="12" r="11" fill="none" stroke="#ffd24a" stroke-width="1.6"/>` : "";
    const showLb = S.rd.labels && !isWide && map.getZoom() >= 8;
    const lb = showLb ? `<div class="lb" style="left:${sz - 2}px;color:${col}"><b>${esc(p.cs || p.reg || p.hex.toUpperCase())}</b>${esc(fmtAltShort(p))}</div>` : "";
    const html = `<svg width="${sz}" height="${sz}" viewBox="0 0 24 24" style="transform:rotate(${p.trk || 0}deg)">${ring}<path d="M12 1.5l1.6 7.3 7.9 4.2v1.7l-7.9-2.2-.3 5.6 2.4 1.9v1.4L12 20.3l-3.7 1.1V20l2.4-1.9-.3-5.6-7.9 2.2V13l7.9-4.2z" fill="${col}" stroke="#000" stroke-width=".9" stroke-linejoin="round"/></svg>${lb}`;
    return { key: [col, Math.round(p.trk || 0), sz, p.fol, sel, lb].join("|"), icon: L.divIcon({ className: "pl" + (sel ? " sel" : ""), html, iconSize: [sz, sz], iconAnchor: [sz / 2, sz / 2] }) };
  }
  function renderPlanes() {
    if (!map || S.tab !== "radar") return;
    const isWide = wide();
    const seen = new Set();
    trailLayer.clearLayers();
    for (const p of S.planes) {
      if (isWide && !p.big && !important(p)) continue;
      seen.add(p.hex);
      const ic = planeIcon(p, isWide);
      let m = markers.get(p.hex);
      if (!m) {
        const mk = L.marker([p.lat, p.lon], { icon: ic.icon, keyboard: false, riseOnHover: true });
        mk.on("click", (e) => { L.DomEvent.stopPropagation(e); openPlane(p.hex); });
        mk.addTo(planeLayer);
        m = { m: mk, key: ic.key };
        markers.set(p.hex, m);
      } else {
        m.m.setLatLng([p.lat, p.lon]);
        if (m.key !== ic.key) { m.m.setIcon(ic.icon); m.key = ic.key; }
      }
      m.m.setZIndexOffset(important(p) ? 1000 : p.alt || 0);
      if (S.rd.trails && !isWide && p.trail && p.trail.length > 1) {
        L.polyline(p.trail, { pane: "trails", color: altColor(p), weight: 2, opacity: 0.45, interactive: false }).addTo(trailLayer);
      }
    }
    for (const [hx, m] of markers) if (!seen.has(hx)) { planeLayer.removeLayer(m.m); markers.delete(hx); }
    const n = S.planes.length;
    msg(n ? "" : (S.planesErr ? "No data — " + S.planesErr : S.planesAt ? "Clear skies" : "Connecting…"));
  }

  // ---------- banners: emergencies stay until dismissed, new military planes show for 20 s (like the Pi)
  function renderBanner() {
    const b = $("banner");
    const em = S.planes.find((p) => p.emerg && !S.dismissed.has(p.hex));
    const now = Date.now();
    for (const p of S.planes) if (p.mil && !S.milSeen[p.hex]) S.milSeen[p.hex] = now;
    const mil = S.planes.find((p) => p.mil && now - S.milSeen[p.hex] < 20000 && !S.dismissed.has(p.hex));
    const p = em || mil;
    if (!p || !(S.tab === "radar" || S.tab === "list")) { b.hidden = true; return; }
    b.className = "banner " + (em ? "emerg" : "mil");
    b.innerHTML = em ? `⚠ ${esc(p.emerg)} — ${esc(p.cs || p.reg || p.hex.toUpperCase())} squawking ${esc(p.sq)}, ${Math.round(p.dist)} mi ${compass(p.brg)}`
                     : `✈ Military: ${esc(p.cs || p.reg || p.hex.toUpperCase())} ${esc(p.type || "")}, ${Math.round(p.dist)} mi ${compass(p.brg)}`;
    b.hidden = false;
    b.onclick = () => { S.dismissed.add(p.hex); b.hidden = true; openPlane(p.hex); };
  }

  // ------------------------------------------------------------------ list
  function renderList() {
    if (S.tab !== "list") return;
    const ps = S.planes;
    $("list-title").textContent = "Aircraft near " + $("place-name").textContent;
    $("list-count").textContent = ps.length ? ps.length + " on the radar map" : "";
    if (!ps.length) {
      $("list").innerHTML = `<div class="empty">${S.planesErr ? "No data — " + esc(S.planesErr) : S.planesAt ? "Clear skies — no aircraft in range" : "Connecting…"}</div>`;
      return;
    }
    $("list").innerHTML = ps.map((p) => {
      const r = p.route, codes = r && r.orig && r.dest ? `${esc(r.orig.code)} → ${esc(r.dest.code)}` : "";
      const sub = [codes, esc(p.type || ""), esc((r && r.airline) || p.owner || "")].filter(Boolean).join(" · ");
      const tags = (p.emerg ? `<span class="tag e">${esc(p.emerg)}</span>` : "") + (p.mil ? '<span class="tag m">MIL</span>' : "") + (p.fol ? '<span class="tag f">★</span>' : "");
      return `<button class="prow${p.emerg ? " emerg" : ""}${p.mil ? " mil" : ""}" data-hex="${esc(p.hex)}">
        <span class="bar" style="background:${altColor(p)}"></span>
        <span style="min-width:0"><div class="cs">${esc(p.cs || p.reg || p.hex.toUpperCase())}${tags}</div><div class="sub">${sub || "&nbsp;"}</div></span>
        <span class="nums"><div>${fmtAlt(p)}</div><div>${p.mph != null ? p.mph + " mph · " : ""}${p.dist.toFixed(1)} mi ${compass(p.brg)}</div></span>
      </button>`;
    }).join("");
  }
  $("list").addEventListener("click", (e) => { const b = e.target.closest(".prow"); if (b) openPlane(b.dataset.hex); });

  // ------------------------------------------------------------------ detail sheet
  function openPlane(hx) {
    S.selected = hx; S.tracking = false; S.sheetKind = "plane";
    const p = S.planes.find((q) => q.hex === hx);
    if (p) renderDetail(p);
    openSheet("plane");
    if (S.tab === "radar") renderPlanes();
    pollPlanes(false);
    getJSON("api/plane/" + encodeURIComponent(hx)).then((d) => { S.detailInfo = d; const q = S.planes.find((x) => x.hex === hx); if (q && S.selected === hx) renderDetail(q); }).catch(() => {});
  }
  function renderDetail(p) {
    if (S.sheetKind !== "plane") return;
    const r = p.route, info = (S.detailInfo && S.detailInfo.hex === p.hex && S.detailInfo.info) || {};
    const photo = p.photo || (S.detailInfo && S.detailInfo.hex === p.hex && S.detailInfo.photo);
    let route = "";
    if (r && r.orig && r.dest) {
      let pct = null;
      if (r.orig.lat != null && r.dest.lat != null) {
        const a = haversine(r.orig.lat, r.orig.lon, p.lat, p.lon), b = haversine(p.lat, p.lon, r.dest.lat, r.dest.lon);
        if (a + b > 0) pct = Math.round(100 * a / (a + b));
      }
      route = `<div class="d-route"><div><div class="ap">${esc(r.orig.code)}</div><div class="city">${esc(r.orig.city)}</div></div><div class="arrow">✈</div><div class="r"><div class="ap">${esc(r.dest.code)}</div><div class="city">${esc(r.dest.city)}</div></div></div>` +
        (pct != null ? `<div class="prog"><div style="width:${pct}%"></div></div>` : "");
    }
    const h = S.cfg.home, dh = haversine(h.lat, h.lon, p.lat, p.lon);
    const cells = [
      ["ALTITUDE", fmtAlt(p)], ["SPEED", p.mph != null ? p.mph + " mph" : "—"], ["HEADING", p.trk != null ? Math.round(p.trk) + "° " + compass(p.trk) : "—"],
      ["CLIMB", fmtRate(p.rate)], ["SQUAWK", p.sq || "—"], ["FROM HOME", dh.toFixed(1) + " mi"],
      ["TYPE", info.type || p.desc || p.type || "—"], ["REG", p.reg || info.reg || "—"], ["HEX", p.hex.toUpperCase()],
    ];
    $("sheet-body").innerHTML = `<div class="d-head"><div class="d-cs" style="color:${p.emerg ? "#ff6b6b" : p.mil ? "#ffaa00" : "inherit"}">${esc(p.cs || p.reg || p.hex.toUpperCase())}${p.emerg ? ` <span class="tag e">${esc(p.emerg)}</span>` : ""}${p.mil ? ' <span class="tag m">MILITARY</span>' : ""}</div>
      <div class="d-air">${esc((r && r.airline) || info.owner || p.owner || "")}</div></div>
      ${route}
      ${photo ? `<img class="d-photo" src="${esc(photo)}" alt="Photo of ${esc(p.reg || p.hex)}" referrerpolicy="no-referrer" onerror="this.remove()">` : ""}
      <div class="d-grid">${cells.map(([k, v]) => `<div class="d-cell"><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>
      <div class="d-btns"><button class="btn${S.tracking ? " on" : ""}" id="d-track">${S.tracking ? "Tracking" : "Track on map"}</button></div>`;
    $("d-track").onclick = () => {
      S.tracking = !S.tracking;
      if (S.tracking) { if (S.tab !== "radar") showTab("radar"); map.setView([p.lat, p.lon], Math.max(map.getZoom(), 9)); }
      renderDetail(p);
    };
  }
  function openSheet(kind) {
    S.sheetKind = kind || "plane";
    $("sheet").hidden = false;
    $("scrim").hidden = window.innerWidth >= 900 || S.sheetKind === "plane" && S.tab === "radar";
    document.body.classList.add("panel-open");
    if (map && isMapTab(S.tab)) setTimeout(() => map.invalidateSize(), 50);
  }
  function closeSheet() {
    $("sheet").hidden = true; $("scrim").hidden = true;
    document.body.classList.remove("panel-open");
    const was = S.selected;
    S.selected = null; S.tracking = false; S.sheetKind = null;
    if (was && S.tab === "radar") renderPlanes();
    if (map && isMapTab(S.tab)) setTimeout(() => map.invalidateSize(), 50);
  }
  $("sheet-close").onclick = closeSheet;
  $("scrim").onclick = closeSheet;
  (function swipeToClose() {
    let y0 = null;
    $("sheet-grip").addEventListener("touchstart", (e) => { y0 = e.touches[0].clientY; }, { passive: true });
    $("sheet-grip").addEventListener("touchend", (e) => { if (y0 != null && e.changedTouches[0].clientY - y0 > 60) closeSheet(); y0 = null; });
  })();

  // ---------- location picker
  $("place-btn").onclick = () => {
    S.selected = null;
    const h = S.cfg.home;
    $("sheet-body").innerHTML = `<h3>Location</h3><div class="picker"><button class="home" data-i="-1">⌂ ${esc(h.name)}</button>` +
      S.cfg.places.map((p, i) => `<button data-i="${i}">${esc(p.name)}</button>`).join("") + "</div>";
    $("sheet-body").querySelector(".picker").onclick = (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const i = +b.dataset.i;
      if (i < 0) goPlace(h.name, h.lat, h.lon, true); else { const p = S.cfg.places[i]; goPlace(p.name, p.lat, p.lon, false); }
      closeSheet();
    };
    openSheet("picker");
    $("scrim").hidden = window.innerWidth >= 900;
  };

  // ------------------------------------------------------------------ weather tab
  async function loadWeather(force) {
    if (!force && S.weather && Date.now() - S.weatherAt < 120000) { renderWeather(); return; }
    try {
      S.weather = await getJSON("api/weather");
      S.weatherAt = Date.now();
    } catch (e) { /* keep the last one */ }
    renderWeather();
    updateStatus();
  }
  function renderWeather() {
    const w = S.weather;
    if (!w) { $("wx").innerHTML = '<div class="empty">Loading weather…</div>'; return; }
    const c = w.cond || {}, n = w.nws || {};
    const temp = c.temp != null ? c.temp : n.temp;
    const cards = [];
    for (const a of w.alerts || []) {
      cards.push(`<div class="card alert full"><h4>⚠ ${esc(a.event)}</h4><div>${esc(a.headline || "")}</div>
        <details><summary>Details</summary><p>${esc(a.desc || "")}</p>${a.instr ? `<p><b>What to do:</b> ${esc(a.instr)}</p>` : ""}</details></div>`);
    }
    const trend = w.pressure_trend_3h;
    const tArrow = trend == null ? "" : trend > 0.02 ? " ↑" : trend < -0.02 ? " ↓" : " →";
    const kv = [
      ["WIND", c.wind != null ? `${compass(c.wind_dir)} ${Math.round(c.wind)} mph${c.gust ? ", gusts " + Math.round(c.gust) : ""}` : n.wind || "—"],
      ["HUMIDITY", c.humidity != null ? Math.round(c.humidity) + "%" : "—"],
      ["DEW POINT", c.dewpt != null ? Math.round(c.dewpt) + "°" : "—"],
      ["PRESSURE", c.pressure != null ? c.pressure.toFixed(2) + " in" + tArrow : "—"],
      ["RAIN TODAY", c.precip_today != null ? c.precip_today.toFixed(2) + " in" : "—"],
      ["RAIN RATE", c.precip_rate != null ? c.precip_rate.toFixed(2) + " in/h" : "—"],
    ];
    if (c.uv != null) kv.push(["UV INDEX", Math.round(c.uv)]);
    const src = c.label ? `${esc(c.label)} · ${ago(w.now - (c.time || w.now))}` : (w.cond_error ? esc(w.cond_error) : "");
    cards.push(`<div class="card"><h4>NOW${src ? " · " + src : ""}</h4>
      <div class="now"><div class="big">${temp != null ? Math.round(temp) + "°" : "—"}</div>
      <div><div class="cond">${esc(n.short || "")}</div>${c.feels != null ? `<div class="feels">Feels like ${Math.round(c.feels)}°</div>` : ""}</div></div>
      <div class="kv">${kv.map(([k, v]) => `<div><b>${k}</b><span>${esc(v)}</span></div>`).join("")}</div></div>`);
    if (w.hourly && w.hourly.length) {
      cards.push(`<div class="card"><h4>NEXT 24 HOURS</h4><div class="hourly">${w.hourly.slice(0, 24).map((h) =>
        `<div class="hr"><div class="t">${esc(new Date(h.t * 1000).toLocaleTimeString([], { hour: "numeric" }))}</div><div class="tp" style="color:${tempColor(h.temp)}">${h.temp != null ? Math.round(h.temp) + "°" : "—"}</div><div class="pp">${h.pop ? h.pop + "%" : "&nbsp;"}</div></div>`).join("")}</div></div>`);
    }
    if (w.daily && w.daily.length) {
      cards.push(`<div class="card"><h4>FORECAST</h4>${w.daily.map((d) =>
        `<div class="day"><div class="n">${esc(d.name)}</div><div class="s">${esc(d.short || "")}${d.pop ? `<i>${d.pop}%</i>` : ""}</div><div class="hl">${d.hi != null ? `<span style="color:${tempColor(d.hi)}">${Math.round(d.hi)}°</span>` : ""}<span class="lo">${d.lo != null ? Math.round(d.lo) + "°" : ""}</span></div></div>`).join("")}</div>`);
    } else if (w.forecast && w.forecast.length) {
      cards.push(`<div class="card"><h4>FORECAST</h4>${w.forecast.map((d) =>
        `<div class="day"><div class="n">${esc(d.name)}</div><div class="s">${esc(d.short || "")}${d.pop ? `<i>${d.pop}%</i>` : ""}</div><div class="hl">${d.temp != null ? Math.round(d.temp) + "°" : ""}</div></div>`).join("")}</div>`);
    }
    const m = w.moon || {};
    cards.push(`<div class="card"><h4>SUN &amp; MOON</h4><div class="sky">
      <div><div class="dim">Sunrise</div><div class="b">${fmtTime(w.sun && w.sun.rise)}</div></div>
      <div><div class="dim">Sunset</div><div class="b">${fmtTime(w.sun && w.sun.set)}</div></div>
      <div><div class="dim">Moon</div><div class="b">${esc(m.name || "—")}</div><div class="dim">${m.illum != null ? Math.round(m.illum * 100) + "% lit" : ""}</div></div></div></div>`);
    const faa = Object.entries(w.faa || {});
    if (faa.length) {
      cards.push(`<div class="card"><h4>AIRPORT DELAYS (FAA)</h4>${faa.map(([code, msgs]) =>
        `<div class="day" style="grid-template-columns:52px 1fr"><div class="n">${esc(code)}</div><div class="s">${msgs.map(esc).join("<br>")}</div></div>`).join("")}</div>`);
    }
    $("wx").innerHTML = cards.join("");
  }

  // ------------------------------------------------------------------ more
  // Extra screens (more.js) register here: {id, label, desc, open(container), close()}
  const moreViews = [];
  let openMore = null;
  function registerMore(v) { moreViews.push(v); if (S.tab === "more" && !openMore) renderMore(); }
  function renderMore() {
    if (openMore) { closeMoreView(); }
    $("more").innerHTML = moreViews.map((v) => `<button class="item" data-more="${esc(v.id)}">${esc(v.label)} <span class="soon">${esc(v.desc || "")}</span></button>`).join("") + `
      <a href="classic">Classic screen <span class="soon">the Pi's display, streamed</span></a>
      <div class="card"><h4>INSTALL</h4><div class="dim">On iPhone: Share → Add to Home Screen. On Android: ⋮ → Add to Home screen. It opens full screen like an app.</div></div>`;
  }
  function openMoreView(id) {
    const v = moreViews.find((x) => x.id === id);
    if (!v) return;
    openMore = v;
    store.set("more", id);
    $("more").innerHTML = `<div class="more-head"><button class="btn back" id="more-back">‹ More</button><b>${esc(v.label)}</b></div><div id="more-body" class="more-body"></div>`;
    $("more-back").onclick = () => { store.set("more", null); renderMore(); };
    v.open($("more-body"));
  }
  function closeMoreView() { if (openMore && openMore.close) openMore.close(); openMore = null; }
  $("more").addEventListener("click", (e) => { const b = e.target.closest("[data-more]"); if (b) openMoreView(b.dataset.more); });

  // ------------------------------------------------------------------ status line + clock
  function updateStatus() {
    const dot = $("dot"), txt = $("status-text");
    if (S.tab === "radar" || S.tab === "list") {
      const age = S.planesAt ? Date.now() / 1000 - (S.serverSkew || 0) - S.planesAt : null;
      const ok = !S.planesErr && age != null && age < 20;
      dot.className = "dot " + (ok ? "ok" : S.planesAt || S.planesErr ? "bad" : "");
      txt.textContent = S.planesErr ? S.planesErr : S.planesSource ? `${S.planesSource} · ${Math.round(age || 0)}s` : "";
    } else if (S.tab === "weather" && S.weather) {
      const c = S.weather.cond;
      dot.className = "dot " + (c ? "ok" : "bad");
      txt.textContent = c ? ago(S.weather.now - c.time) : "no station";
    } else { dot.className = "dot"; txt.textContent = ""; }
  }
  let msgTimer = null;
  function msg(t) { const m = $("map-msg"); m.textContent = t; m.hidden = !t; }
  function flash(t) { msg(t); if (msgTimer) clearTimeout(msgTimer); msgTimer = setTimeout(() => msg(""), 4000); }
  function clock() { $("clock").textContent = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); }

  // ------------------------------------------------------------------ start
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { stopLoop(); return; }
    if (isMapTab(S.tab)) applyLayers();
    if (S.tab === "radar" || S.tab === "list") pollPlanes(true);
    if (S.tab === "weather") loadWeather(true);
  });
  window.addEventListener("resize", () => { if (map) map.invalidateSize(); });
  async function refreshSatTimes() {     // the server finds the newest GOES frame shortly after it starts
    try {
      const c = await getJSON("api/config");
      const old = JSON.stringify(S.cfg.layers.sat_times);
      S.cfg.layers.sat_times = c.layers.sat_times;
      if (old !== JSON.stringify(c.layers.sat_times) && S.tab === "wxmap" && S.wx.sat) { clearSat(); applyLayers(); }
    } catch (e) { /* try again later */ }
  }
  async function start() {
    buildTabs();
    clock(); setInterval(clock, 1000); setInterval(updateStatus, 1000);
    setInterval(() => { if (S.tab === "weather" && !document.hidden) loadWeather(true); }, 300000);
    setInterval(refreshSatTimes, 600000);
    try { S.cfg = await getJSON("api/config"); }
    catch (e) { document.body.insertAdjacentHTML("beforeend", '<div class="empty" style="position:fixed;inset:40% 0 auto">Can\'t reach the SkyWatch server.</div>'); return; }
    S.area = store.get("area", null) || { lat: S.cfg.home.lat, lon: S.cfg.home.lon, r: 58, edge: 58 };
    if (!S.cfg.layers.sat_times) setTimeout(refreshSatTimes, 20000);
    initMap();
    map.on("zoomend", () => { if (S.tab === "radar") renderPlanes(); });
    showTab(S.tab);
    updatePlaceName();
  }
  // Shared with more.js (and handy from the browser console)
  window.SkyWatch = { S, showTab, openPlane, registerMore, getJSON, esc, store, haversine, compass, fmtAlt, fmtAltShort, altColor, ago, fmtTime,
    openSheet: (html, kind) => { $("sheet-body").innerHTML = html; openSheet(kind || "custom"); }, closeSheet, flash };
  start();
})();
