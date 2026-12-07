/* SkyWatch extra screens (SHIPS, FOLLOW, LOGBOOK, SKY). Register with SkyWatch.registerMore().
   They show what the Pi's SHIPS / FOLLOW / LOGBOOK / SKY tabs show, from api_extra.py's endpoints. */
(function () {
  "use strict";
  const SW = window.SkyWatch;
  if (!SW || !SW.registerMore) return;
  const { esc, getJSON } = SW;

  // ------------------------------------------------------------------ shared helpers
  const CARD16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
  const cardinal = (b) => b == null ? "" : CARD16[Math.floor((((b % 360) + 360) % 360 + 11.25) / 22.5) % 16];   // same as the Pi
  const fmtInt = (n) => n == null ? "—" : Math.round(n).toLocaleString();
  function fmtAge(sec) {               // the Pi's fmt_age
    if (sec == null) return "—";
    if (sec < 90) return "now";
    if (sec < 3600) return Math.round(sec / 60) + "m ago";
    if (sec < 86400) return Math.round(sec / 3600) + "h ago";
    return Math.round(sec / 86400) + "d ago";
  }
  const fmtHour = (h) => ((h % 12) || 12) + (h < 12 ? " AM" : " PM");
  const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  function dayWord(t) {
    const d = new Date(t * 1000), now = new Date();
    if (sameDay(d, now)) return "Today";
    const tm = new Date(now); tm.setDate(now.getDate() + 1);
    if (sameDay(d, tm)) return "Tomorrow";
    const ys = new Date(now); ys.setDate(now.getDate() - 1);
    if (sameDay(d, ys)) return "Yesterday";
    return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  }
  function when(t) {                   // the Pi logbook's "today" / "Dec 5"
    if (!t) return "";
    const d = new Date(t * 1000);
    return sameDay(d, new Date()) ? "today" : d.toLocaleDateString([], { month: "short", day: "numeric" });
  }
  async function postJSON(url, body) {
    const r = await fetch(url, { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    let d = null;
    try { d = await r.json(); } catch (e) { /* not JSON */ }
    if (!r.ok) throw new Error((d && d.error) || "Request failed (" + r.status + ")");
    return d;
  }
  const errText = (e) => e && e.message && !/^\d{3} /.test(e.message) && !/fetch|network/i.test(e.message) ? e.message : "Can't reach the SkyWatch server";

  // Polls fn() every ms (number or function) while a screen is open and the page is visible.
  function poller(fn, ms) {
    let timer = null, gen = 0, on = false;
    async function run(g) {
      if (g !== gen || !on || document.hidden) return;
      try { await fn(); } catch (e) { console.error("SkyWatch screen:", e); }   // fn handles fetch errors itself
      if (g === gen && on && !document.hidden) timer = setTimeout(() => run(g), typeof ms === "function" ? ms() : ms);
    }
    function kick() { clearTimeout(timer); timer = null; gen++; run(gen); }
    function vis() { if (!on) return; if (document.hidden) { clearTimeout(timer); timer = null; gen++; } else kick(); }
    return {
      start() { on = true; document.addEventListener("visibilitychange", vis); kick(); },
      stop() { on = false; gen++; clearTimeout(timer); timer = null; document.removeEventListener("visibilitychange", vis); },
      now() { if (on && !document.hidden) kick(); },
    };
  }
  function sheetEl() { return document.getElementById("sheet"); }
  function sheetBody() { return document.getElementById("sheet-body"); }
  const sheetOpen = () => { const s = sheetEl(); return s && !s.hidden; };

  // ================================================================== SHIPS
  const Ships = (function () {
    let root, map, mapEl, listEl, headEl, srcEl, markers, ro, poll, data = null, sel = null, viewSet = false, err = null;
    let ghosts = SW.store.get("shipGhosts", true);

    function radiusZoom(lat, miles) {
      const sz = map.getSize(), px = Math.min(sz.x, sz.y) / 2 || 200;
      const z = Math.log2(156543.03 * Math.cos(lat * Math.PI / 180) / (miles * 1609.344 / px));
      return Math.max(6, Math.min(16, Math.round(z)));
    }
    function homeView() {
      const c = data && data.center ? data.center : [SW.S.cfg.home.lat, SW.S.cfg.home.lon];
      map.setView(c, radiusZoom(c[0], data && data.range_mi ? data.range_mi : 25), { animate: false });
    }
    function icon(s) {
      const col = s.stale ? "#555c68" : s.color, isSel = s.mmsi === sel;
      let shape;
      if (s.hdg == null) shape = `<circle r="5" fill="${col}" stroke="#000" stroke-width="1"/>`;
      else {
        const k = (s.length || 0) > 120 ? 1.4 : 1;
        const pts = [[0, -11], [5, -3], [5, 9], [-5, 9], [-5, -3]].map(([x, y]) => (x * k).toFixed(1) + "," + (y * k).toFixed(1)).join(" ");
        shape = `<polygon points="${pts}" transform="rotate(${Math.round(s.hdg)})" fill="${col}" stroke="#000" stroke-width="1" stroke-linejoin="round"/>`;
      }
      const ring = isSel ? '<circle r="15" fill="none" stroke="#fff" stroke-width="2"/>' : "";
      const lb = s.moving || isSel ? `<span class="sh-lb${s.stale ? " st" : ""}">${esc(s.name || s.mmsi)}</span>` : "";
      const html = `<svg width="40" height="40" viewBox="-20 -20 40 40">${ring}${shape}</svg>${lb}`;
      return { key: [col, s.hdg == null ? "o" : Math.round(s.hdg), s.length > 120, isSel, lb].join("|"),
               icon: L.divIcon({ className: "sh-mk", html, iconSize: [40, 40], iconAnchor: [20, 20] }) };
    }
    // crowded docks: marker only, no overlapping names (selected first, then live ships, like the Pi's radar)
    function declutter() {
      if (!map || !data) return;
      const items = [];
      for (const s of data.ships) {
        const m = markers.get(s.mmsi), el = m && m.m.getElement(), lb = el && el.querySelector(".sh-lb");
        if (lb) { lb.style.visibility = ""; items.push([s, lb]); }
      }
      items.sort((a, b) => (b[0].mmsi === sel) - (a[0].mmsi === sel) || a[0].stale - b[0].stale);
      const boxes = [];
      for (const [, lb] of items) {
        const r = lb.getBoundingClientRect();
        const hit = boxes.some((q) => r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top);
        if (hit) lb.style.visibility = "hidden"; else boxes.push(r);
      }
    }
    function shipName(s) { return s.name || "MMSI " + s.mmsi; }
    function detailHtml(s) {
      const v = (x) => x == null || x === "" ? "—" : x;
      const size = s.length && s.beam ? `${s.length} × ${s.beam} m` : s.length ? `${s.length} m` : "—";
      const cells = [
        ["Status", s.status], ["Speed", s.sog != null ? s.sog.toFixed(1) + " kn" : "—"],
        ["Course", s.cog != null ? Math.round(s.cog) + "° " + cardinal(s.cog) : "—"],
        ["Destination", v(s.dest)], ["ETA (reported by the ship)", v(s.eta)], ["Size", size],
        ["Draught", s.draught ? s.draught + " m" : "—"], ["Flag", v(s.flag)], ["MMSI", s.mmsi],
        ["IMO", v(s.imo)], ["Call sign", v(s.callsign)], ["Last heard", fmtAge(s.age) + (s.source ? " via " + s.source : "")],
      ];
      return `<div class="sw-sheet" data-ship="${esc(s.mmsi)}"><div class="d-head"><div class="d-cs${s.stale ? " sh-stale" : ""}">${esc(shipName(s))}${s.stale ? ' <span class="tag sh-tag-st">Stale</span>' : ""}</div>
        <div class="d-air" style="color:${s.stale ? "var(--dim)" : esc(s.color)}">${esc(s.kind)}${s.flag ? ", " + esc(s.flag) : ""}${s.dir ? ", " + esc(s.dir.toLowerCase()) : ""}</div></div>
        <div class="d-grid">${cells.map(([k, x]) => `<div class="d-cell"><div class="k">${k}</div><div class="v">${esc(x)}</div></div>`).join("")}</div>
        <div class="d-btns"><button class="btn" data-act="sh-show">Show on map</button></div></div>`;
    }
    function openDetail(s) {
      sel = s.mmsi;
      SW.openSheet(detailHtml(s), "ship");
      render();
    }
    function refreshSheet() {
      if (!sheetOpen() || sel == null || !data) return;
      const body = sheetBody(), cur = body && body.querySelector(".sw-sheet[data-ship]");
      if (!cur || cur.dataset.ship !== String(sel)) return;
      const s = data.ships.find((q) => q.mmsi === sel);
      if (s) { const y = sheetEl().scrollTop; body.innerHTML = detailHtml(s); sheetEl().scrollTop = y; }
    }
    function onSheetClick(e) {
      const b = e.target.closest('[data-act="sh-show"]');
      if (!b || !map || !data) return;
      const s = data.ships.find((q) => String(q.mmsi) === b.closest(".sw-sheet").dataset.ship);
      if (!s) return;
      if (window.innerWidth < 900 || window.innerHeight <= 500) SW.closeSheet();
      mapEl.scrollIntoView({ block: "nearest", behavior: "smooth" });
      map.setView([s.lat, s.lon], Math.max(map.getZoom(), 12));
    }
    function render() {
      if (!root || !data) return;
      const ships = data.ships;
      const live = ships.filter((s) => !s.stale).length;
      headEl.innerHTML = ships.length ? `<b>${ships.length} ship${ships.length === 1 ? "" : "s"}</b> <span class="dim">${live} live, ${ships.length - live} stale</span>` : "<b>Ships</b>";
      const upd = data.last_ok ? "updated " + fmtAge(data.now - data.last_ok) : "";
      srcEl.textContent = err ? err : [data.source, data.error, upd].filter(Boolean).join(", ");
      srcEl.classList.toggle("bad", !!(err || data.error));
      // map
      const seen = new Set();
      for (const s of ships) {
        if (s.stale && !ghosts && s.mmsi !== sel) continue;
        seen.add(s.mmsi);
        const ic = icon(s);
        let m = markers.get(s.mmsi);
        if (!m) {
          const mk = L.marker([s.lat, s.lon], { icon: ic.icon, keyboard: false, title: shipName(s) });
          mk.on("click", (e) => { L.DomEvent.stopPropagation(e); const q = data.ships.find((x) => x.mmsi === s.mmsi); if (q) openDetail(q); });
          mk.addTo(map);
          m = { m: mk, key: ic.key };
          markers.set(s.mmsi, m);
        } else {
          m.m.setLatLng([s.lat, s.lon]);
          if (m.key !== ic.key) { m.m.setIcon(ic.icon); m.key = ic.key; }
        }
        m.m.setZIndexOffset(s.mmsi === sel ? 1000 : s.stale ? 0 : 500);
      }
      for (const [k, m] of markers) if (!seen.has(k)) { m.m.remove(); markers.delete(k); }
      declutter();
      // list (already sorted by the server: live before stale, moving first, then most recently heard)
      if (!ships.length) {
        const msg = err || data.error || (data.last_ok ? "No ships reported" : "Loading ships…");
        listEl.innerHTML = `<div class="empty">${esc(msg)}</div>`;
        return;
      }
      listEl.innerHTML = ships.map((s) => {
        const sub = [s.kind, s.status, s.dest ? "to " + s.dest : ""].filter(Boolean).map(esc).join(", ");
        return `<button class="prow sh-row${s.stale ? " stale" : ""}${s.mmsi === sel ? " sel" : ""}" data-mmsi="${esc(s.mmsi)}">
          <span class="bar" style="background:${s.stale ? "#464c58" : esc(s.color)}"></span>
          <span style="min-width:0"><div class="cs">${esc(shipName(s))}</div><div class="sub">${sub}</div></span>
          <span class="nums"><div class="${s.stale ? "" : "sh-live"}">${esc(fmtAge(s.age))}</div><div>${s.length ? s.length + " m" : "&nbsp;"}</div></span>
        </button>`;
      }).join("");
    }
    async function load() {
      try {
        data = await getJSON("api/ships");
        err = null;
        if (!viewSet && map) { homeView(); viewSet = true; }     // no saved view: the port, as the Pi shows it
      } catch (e) { err = errText(e); if (!data) data = { ships: [], now: Date.now() / 1000, last_ok: null, source: "" }; }
      render();
      refreshSheet();
    }
    function open(c) {
      markers = new Map(); data = null; err = null; viewSet = false;
      root = document.createElement("div");
      root.className = "sw-ships sw-wide";
      root.innerHTML = `<div class="sh-mapbox"><div class="sh-map"></div>
          <div class="sh-ctl"><button class="chip${ghosts ? " on" : ""}" data-act="ghosts" aria-pressed="${ghosts}">Stale ships</button></div>
          <button class="round sh-home" data-act="home" aria-label="Back to the port" title="Back to the port"><svg viewBox="0 0 24 24" width="22" height="22"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5" stroke="currentColor" stroke-width="2"/></svg></button></div>
        <div class="sh-side"><div class="sh-head"><span class="sh-count"></span><span class="sh-src dim"></span></div><div class="sh-list plist"></div></div>`;
      c.appendChild(root);
      mapEl = root.querySelector(".sh-map"); listEl = root.querySelector(".sh-list");
      headEl = root.querySelector(".sh-count"); srcEl = root.querySelector(".sh-src");
      map = L.map(mapEl, { zoomControl: false, maxZoom: 16, minZoom: 5, worldCopyJump: true });
      map.attributionControl.setPrefix(false);
      map.createPane("swlabels").style.zIndex = 380;
      map.getPane("swlabels").style.pointerEvents = "none";
      const urls = SW.S.cfg.layers.basemaps.dark;
      urls.forEach((u, i) => L.tileLayer(u, { pane: i === 0 ? "tilePane" : "swlabels", maxNativeZoom: 16, maxZoom: 16,
        attribution: i === 0 ? esc(SW.S.cfg.credits.map) : "" }).addTo(map));
      const h = SW.S.cfg.home;
      L.marker([h.lat, h.lon], { icon: L.divIcon({ className: "", html: '<div class="home-mk"></div>', iconSize: [14, 14], iconAnchor: [7, 7] }), interactive: false, keyboard: false }).addTo(map);
      const v = SW.store.get("shipsView2", null);
      if (v && isFinite(v.lat) && isFinite(v.lon) && isFinite(v.z)) { map.setView([v.lat, v.lon], v.z, { animate: false }); viewSet = true; }
      else homeView();
      map.on("moveend", () => { if (!map || !viewSet) return; const cc = map.getCenter(); SW.store.set("shipsView2", { lat: +cc.lat.toFixed(4), lon: +cc.lng.toFixed(4), z: map.getZoom() }); });
      map.on("zoomend", declutter);
      map.on("click", () => { if (sel != null) { sel = null; render(); } });
      ro = new ResizeObserver(() => { if (map) map.invalidateSize(); });
      ro.observe(mapEl);
      root.addEventListener("click", (e) => {
        const b = e.target.closest("[data-act], .sh-row");
        if (!b) return;
        if (b.dataset.act === "home") { homeView(); SW.store.set("shipsView2", null); }
        else if (b.dataset.act === "ghosts") {
          ghosts = !ghosts; SW.store.set("shipGhosts", ghosts);
          b.classList.toggle("on", ghosts); b.setAttribute("aria-pressed", ghosts); render();
        } else if (b.dataset.mmsi && data) {
          const s = data.ships.find((q) => String(q.mmsi) === b.dataset.mmsi);
          if (s) { openDetail(s); if (!map.getBounds().pad(-0.1).contains([s.lat, s.lon])) map.panTo([s.lat, s.lon]); }
        }
      });
      sheetEl().addEventListener("click", onSheetClick);
      poll = poller(load, 20000);
      poll.start();
    }
    function close() {
      if (poll) poll.stop();
      if (ro) ro.disconnect();
      sheetEl().removeEventListener("click", onSheetClick);
      const b = sheetBody();
      if (sheetOpen() && b && b.querySelector(".sw-sheet[data-ship]")) SW.closeSheet();
      if (map) map.remove();
      map = null; ro = null; poll = null; root = null; markers = null; sel = null;
    }
    return { open, close };
  })();

  // ================================================================== FOLLOW
  const Follow = (function () {
    let root, listEl, sumEl, errEl, autoEl, input, poll, data = null, armed = {}, armTimer = null, busy = false;

    function info(e) {
      const a = e.ac;
      if (e.state === "checking") return ["Checking…", "dim"];
      if (e.state === "airborne" && a) {
        const bits = ["In the air", a.cs && a.cs !== e.key ? a.cs : "", a.type || "", a.alt != null ? fmtInt(a.alt) + " ft" : "",
          a.mph != null ? a.mph + " mph" : "", e.dist != null ? fmtInt(e.dist) + " mi " + e.dir + " of home" : ""];
        return [bits.filter(Boolean).join(", "), "fo-air"];
      }
      const last = e.last_air ? ", last seen airborne " + fmtAge(data.now - e.last_air) : "";
      if (e.state === "ground" && a) return ["On the ground" + (e.dist != null ? ", " + fmtInt(e.dist) + " mi " + e.dir + " of home" : "") + last, "dim"];
      return ["Not flying" + last, "dim"];
    }
    function render() {
      if (!root || !data) return;
      autoEl.checked = !!data.auto;
      const n = data.entries.length;
      sumEl.textContent = `${n} aircraft, checked worldwide every ${data.poll_s}s`;
      if (!n) {
        listEl.innerHTML = '<div class="empty">Nothing followed yet. Add a tail number above, or tap ☆ FOLLOW on a plane\'s detail card on the SkyWatch screen.</div>';
        return;
      }
      const now = Date.now();
      listEl.innerHTML = data.entries.map((e) => {
        const [txt, cls] = info(e);
        const air = e.state === "airborne" && e.ac;
        const isArmed = armed[e.key] && now - armed[e.key] < 4000;
        const tags = (air && e.near ? '<span class="tag fo-near">Near home</span>' : "") +
          (data.tracking === e.key ? '<span class="tag f" title="The SkyWatch screen is tracking it">Tracking</span>' : "");
        const checked = e.checked ? "checked " + fmtAge(data.now - e.checked).replace("now", "just now") : "";
        return `<div class="card fo-row${air ? " air" : ""}" data-key="${esc(e.key)}">
          <div class="fo-top"><span class="fo-star" aria-hidden="true">★</span><div class="fo-main">
            <div class="fo-key">${esc(e.key)}${tags}</div>
            <div class="fo-info ${cls}">${esc(txt)}</div>${checked ? `<div class="fo-chk dim">${esc(checked)}</div>` : ""}</div></div>
          <div class="fo-btns">${air ? '<button class="btn on" data-act="radar">Show on radar</button>' : ""}
            <button class="btn fo-rm${isArmed ? " armed" : ""}" data-act="rm" aria-label="${isArmed ? "Confirm removing " : "Remove "}${esc(e.key)}">${isArmed ? "Tap to confirm" : "Remove"}</button></div></div>`;
      }).join("");
    }
    function showErr(t) { errEl.textContent = t || ""; errEl.hidden = !t; }
    async function load() {
      try { data = await getJSON("api/follow"); showErr(""); }
      catch (e) { showErr(errText(e)); }
      render();
    }
    async function add(ev) {
      ev.preventDefault();
      const v = input.value.trim().replace(/\s+/g, "").toUpperCase();
      if (!v) { showErr("Enter a tail number (e.g. N942DZ) or 6-character ICAO hex"); input.focus(); return; }
      if (!/^[A-Z0-9][A-Z0-9-]{0,9}$/.test(v)) { showErr("Use letters, digits and dashes only (e.g. N942DZ or G-EUPT)"); input.focus(); return; }
      if (busy) return;
      busy = true;
      try {
        const d = await postJSON("api/follow/add", { reg: v });
        data = d; showErr(""); input.value = "";
        SW.flash(d.added ? "Following " + d.key + ". It'll be tracked whenever it's flying" : "Already following " + d.key);
        render();
        setTimeout(() => poll && poll.now(), 4000);           // its first worldwide check runs in the background
      } catch (e) { showErr(errText(e)); }
      busy = false;
    }
    async function remove(key) {
      try { data = await postJSON("api/follow/remove", { key }); showErr(""); SW.flash("Stopped following " + key); }
      catch (e) { showErr(errText(e)); poll && poll.now(); }
      delete armed[key];
      render();
    }
    function showOnRadar(key) {
      const e = data && data.entries.find((x) => x.key === key);
      if (!e || !e.ac) return;
      const hx = e.hex || e.ac.hex;
      SW.S.views.radar = { lat: e.ac.lat, lon: e.ac.lon, z: 9 };
      SW.store.set("views", SW.S.views);
      SW.showTab("radar");
      if (hx) {                       // open its card once the radar's next poll finds it
        SW.openSheet(`<div class="d-head"><div class="d-cs">${esc(e.ac.cs || key)}</div><div class="d-air">Looking for ${esc(key)} on the radar…</div></div>`, "plane");
        SW.openPlane(hx);
      }
    }
    function open(c) {
      data = null; armed = {};
      root = document.createElement("div");
      root.className = "sw-follow";
      root.innerHTML = `<form class="fo-add" novalidate>
          <input class="fo-in" type="text" inputmode="text" autocomplete="off" autocorrect="off" autocapitalize="characters" spellcheck="false"
            maxlength="12" enterkeyhint="done" placeholder="Tail number or ICAO hex" aria-label="Tail number (e.g. N942DZ) or 6-character ICAO hex">
          <button class="btn on fo-go" type="submit">+ Follow</button></form>
        <div class="fo-err" role="alert" hidden></div>
        <label class="fo-auto"><input type="checkbox"><span>Auto-track on the SkyWatch screen when one is airborne</span></label>
        <div class="fo-sum dim"></div>
        <div class="fo-list"></div>`;
      c.appendChild(root);
      listEl = root.querySelector(".fo-list"); sumEl = root.querySelector(".fo-sum"); errEl = root.querySelector(".fo-err");
      autoEl = root.querySelector(".fo-auto input"); input = root.querySelector(".fo-in");
      root.querySelector(".fo-add").addEventListener("submit", add);
      autoEl.addEventListener("change", async () => {
        const want = autoEl.checked;
        try { data = await postJSON("api/follow/auto", { auto: want }); showErr(""); }
        catch (e) { showErr(errText(e)); autoEl.checked = !want; }
        render();
      });
      listEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-act]");
        if (!b) return;
        const key = b.closest(".fo-row").dataset.key;
        if (b.dataset.act === "radar") showOnRadar(key);
        else if (b.dataset.act === "rm") {
          if (armed[key] && Date.now() - armed[key] < 4000) remove(key);
          else {
            armed = { [key]: Date.now() };
            render();
            clearTimeout(armTimer);
            armTimer = setTimeout(() => { armed = {}; render(); }, 4100);
          }
        }
      });
      poll = poller(load, 10000);
      poll.start();
    }
    function close() {
      if (poll) poll.stop();
      clearTimeout(armTimer);
      poll = null; root = null;
    }
    return { open, close };
  })();

  // ================================================================== LOGBOOK
  const Logbook = (function () {
    let root, poll, data = null, err = null;
    const wait = () => (data && data.ready ? 30000 : 2500);

    function bars(st) {
      const days = st.days || [], mx = Math.max(1, ...days.map((d) => d[1]));
      return `<div class="lb-bars" role="img" aria-label="Aircraft per day, last 14 days">${days.map(([d, c]) => {
        const [y, m, dd] = d.split("-").map(Number), wd = new Date(y, m - 1, dd).toLocaleDateString([], { weekday: "short" });
        const today = d === st.today, show = c && (today || c === mx);
        return `<div class="lb-bar${today ? " today" : ""}" title="${esc(wd + " " + d + ": " + c)}"><div class="n">${show ? fmtInt(c) : "&nbsp;"}</div>
          <div class="col"><div style="height:${(100 * c / mx).toFixed(1)}%"></div></div><div class="d">${esc(wd[0])}</div></div>`;
      }).join("")}</div>`;
    }
    function render() {
      if (!root) return;
      if (!data) { root.innerHTML = `<div class="empty">${esc(err || "Opening the logbook…")}</div>`; return; }
      if (data.demo) { root.innerHTML = '<div class="empty">The logbook is off in demo mode</div>'; return; }
      if (!data.ready) { root.innerHTML = `<div class="empty">${data.running === false ? "The logbook isn't running" : "Opening the logbook…"}</div>`; return; }
      const st = data.stats, cards = [];
      const bits = [`${fmtInt(st.today_types)} types`, `${fmtInt(st.today_mil)} military`];
      if (st.busiest_hour != null) bits.push("busiest hour " + fmtHour(st.busiest_hour));
      cards.push(`<div class="card"><h4>Today</h4><div class="lb-today"><span class="big">${fmtInt(st.today_count)}</span><span class="dim">aircraft overhead</span></div>
        <div class="dim lb-bits">${bits.map(esc).join(", ")}</div><h4 class="lb-h">Last 14 days</h4>${bars(st)}</div>`);
      const recs = [];
      let c = st.closest;
      if (c) recs.push(["Closest pass", `${c.who || "?"}${c.type ? " " + c.type : ""}, ${c.dist != null ? c.dist.toFixed(1) : "?"} mi out, ${fmtInt(c.alt)} ft`, when(c.t)]);
      c = st.far_orig;
      if (c) recs.push(["Farthest origin", `${c.who} from ${c.orig}, ${fmtInt(c.orig_dist)} mi away`, when(c.t)]);
      c = st.far_dest;
      if (c) recs.push(["Farthest destination", `${c.who} to ${c.dest}, ${fmtInt(c.dest_dist)} mi away`, when(c.t)]);
      cards.push(`<div class="card"><h4>Records</h4>${recs.length ? recs.map(([k, v, w]) =>
        `<div class="lb-rec"><div class="k">${esc(k)}</div><div class="v">${esc(v)} <span class="dim">(${esc(w)})</span></div></div>`).join("")
        : '<div class="dim">Records appear as planes pass over.</div>'}</div>`);
      const since = st.since ? new Date(st.since * 1000).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" }) : "—";
      const typeRows = (rows, right, cls) => rows.map((r) => `<div class="lb-type"><b class="${cls}">${esc(r.type)}</b><span class="desc">${esc(r.desc || "")}</span><span class="r">${esc(right(r))}</span></div>`).join("");
      cards.push(`<div class="card"><h4>Types collected</h4><div class="lb-today"><span class="big gold">${fmtInt(st.types_total)}</span><span class="dim">${fmtInt(st.total)} passes logged since ${esc(since)}</span></div>
        ${st.newest.length ? `<h4 class="lb-h">Newest</h4>${typeRows(st.newest, (r) => when(r.t), "gold")}` : ""}
        ${st.top_types.length ? `<h4 class="lb-h">Most seen</h4>${typeRows(st.top_types, (r) => fmtInt(r.n), "")}` : ""}</div>`);
      if (st.top_airlines.length) {
        cards.push(`<div class="card"><h4>Top airlines today</h4>${st.top_airlines.map((a) =>
          `<div class="lb-type"><span class="desc lb-al">${esc(a.name)}</span><span class="r">${fmtInt(a.n)}</span></div>`).join("")}</div>`);
      }
      const rec = data.recent || [];
      cards.push(`<div class="card lb-recent"><h4>Recent passes</h4>${rec.length ? '<div class="lb-list">' + rec.map((p) => {
        const who = p.cs || p.reg || (p.hex || "").toUpperCase();
        const route = p.orig && p.dest ? `${p.orig} → ${p.dest}` : "";
        const sub = [p.desc || p.type, p.airline, route].filter(Boolean).join(", ");
        return `<div class="lb-pass"><div class="m"><div class="w">${esc(who)}${p.mil ? ' <span class="tag m">MIL</span>' : ""}</div><div class="s dim">${esc(sub || " ")}</div></div>
          <div class="r"><div>${esc(SW.fmtTime(p.last))}</div><div class="dim">${p.dist != null ? p.dist.toFixed(1) + " mi" : ""}${p.alt ? ", " + fmtInt(p.alt) + " ft" : ""}</div></div></div>`;
      }).join("") + "</div>" : `<div class="dim">${esc(data.recent_error || "No passes in the last day yet.")}</div>`}
        <div class="dim lb-note">Planes within ${fmtInt(data.log_max_mi)} mi of home, logged while the SkyWatch screen is centered on home.${err ? " " + esc(err) : ""}</div></div>`);
      root.innerHTML = cards.join("");
    }
    async function load() {
      try { data = await getJSON("api/logbook"); err = null; }
      catch (e) { err = errText(e); }
      render();
    }
    function open(c) {
      data = null; err = null;
      root = document.createElement("div");
      root.className = "sw-log lb-grid sw-wide";
      c.appendChild(root);
      render();
      poll = poller(load, wait);
      poll.start();
    }
    function close() { if (poll) poll.stop(); poll = null; root = null; }
    return { open, close };
  })();

  // ================================================================== SKY
  const Sky = (function () {
    let root, box, cv, moonCv, panel, ro, poll, data = null, starsData = null, starsAt = 0, err = null, skew = 0;

    function moonPath(ctx, cx, cy, r, phase, lit, dark) {   // the Pi's draw_moon: terminator for the phase
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 2 * Math.PI); ctx.fillStyle = dark; ctx.fill();
      const c = Math.cos(2 * Math.PI * phase), left = [], right = [];
      const n = Math.max(12, Math.ceil(r * 2));
      for (let j = 0; j <= n; j++) {
        const i = -r + 2 * r * j / n, w = Math.sqrt(Math.max(0, r * r - i * i));
        let a, b;
        if (phase <= 0.5) { a = w * c; b = w; } else { a = -w; b = -w * c; }
        left.push([cx + a, cy + i]); right.push([cx + b, cy + i]);
      }
      const pts = left.concat(right.reverse());
      ctx.beginPath(); pts.forEach(([x, y], k) => (k ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath();
      ctx.fillStyle = lit; ctx.fill();
      ctx.beginPath(); ctx.arc(cx, cy, r, 0, 2 * Math.PI); ctx.strokeStyle = "rgb(90,90,100)"; ctx.lineWidth = 1; ctx.stroke();
    }
    function skyBg(sunAlt) {
      return sunAlt > 0 ? "rgb(25,45,80)" : sunAlt > -6 ? "rgb(18,28,58)" : sunAlt > -12 ? "rgb(10,16,36)" : sunAlt > -18 ? "rgb(5,8,22)" : "rgb(2,3,10)";
    }
    function starColor(bv, mag) {
      const c = bv < 0 ? [175, 195, 255] : bv < 0.4 ? [235, 240, 255] : bv < 0.9 ? [255, 245, 215] : [255, 210, 165];
      const fade = Math.max(90, Math.min(255, 255 - (mag - 1) * 38)) / 255;
      return `rgba(${c[0]},${c[1]},${c[2]},${fade.toFixed(2)})`;
    }
    function draw() {
      if (!cv || !box) return;
      const css = Math.floor(box.clientWidth);
      if (css < 50) return;
      const dpr = Math.min(4, window.devicePixelRatio || 1);
      if (cv.width !== Math.round(css * dpr)) { cv.width = Math.round(css * dpr); cv.height = Math.round(css * dpr); }
      cv.style.width = cv.style.height = css + "px";
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, css, css);
      const fs = Math.max(11, Math.min(14, css / 34));
      const pad = fs + 10, R = css / 2 - pad, cx = css / 2, cy = css / 2, k = Math.max(0.75, Math.min(1.4, R / 218));
      const xy = (alt, az) => { const r = R * (90 - alt) / 90, a = az * Math.PI / 180; return [cx - r * Math.sin(a), cy - r * Math.cos(a)]; };  // N up, E left
      const sunAlt = data ? data.sun.alt : -90;
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, 2 * Math.PI); ctx.fillStyle = skyBg(sunAlt); ctx.fill();
      ctx.strokeStyle = "rgb(30,40,60)"; ctx.lineWidth = 1;
      for (const a of [30, 60]) { ctx.beginPath(); ctx.arc(cx, cy, R * (90 - a) / 90, 0, 2 * Math.PI); ctx.stroke(); }
      ctx.textBaseline = "middle";
      ctx.save();
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, 2 * Math.PI); ctx.clip();
      if (starsData && starsData.stars) {
        ctx.strokeStyle = "rgba(50,80,130,0.8)"; ctx.lineWidth = 1;
        ctx.beginPath();
        for (const [a1, z1, a2, z2] of starsData.lines) { const p = xy(a1, z1), q = xy(a2, z2); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); }
        ctx.stroke();
        ctx.font = `${Math.round(fs * 0.85)}px system-ui, sans-serif`; ctx.fillStyle = "rgb(60,82,122)"; ctx.textAlign = "center";
        for (const [n, a, z] of starsData.names) { const p = xy(a, z); ctx.fillText(n.toUpperCase(), p[0], p[1] + fs * 0.6); }
        for (const [a, z, mag, bv] of starsData.stars) {
          const p = xy(a, z), rad = (mag < 0 ? 3.2 : mag < 1 ? 2.6 : mag < 2 ? 2.0 : mag < 3 ? 1.5 : 0.9) * k;
          ctx.fillStyle = starColor(bv, mag);
          ctx.beginPath(); ctx.arc(p[0], p[1], rad, 0, 2 * Math.PI); ctx.fill();
        }
        ctx.font = `${fs}px system-ui, sans-serif`; ctx.fillStyle = "rgb(150,165,190)"; ctx.textAlign = "left";
        for (const [a, z, , , name] of starsData.stars) if (name) { const p = xy(a, z); ctx.fillText(name, p[0] + 6, p[1] - 6); }
      }
      ctx.restore();
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, 2 * Math.PI); ctx.strokeStyle = "rgb(70,90,120)"; ctx.lineWidth = 2; ctx.stroke();
      ctx.font = `bold ${fs + 2}px system-ui, sans-serif`; ctx.fillStyle = "#00c8ff"; ctx.textAlign = "center";
      for (const [lbl, az] of [["N", 0], ["E", 90], ["S", 180], ["W", 270]]) {
        const r = R + pad / 2 + 1, a = az * Math.PI / 180;
        ctx.fillText(lbl, cx - r * Math.sin(a), cy - r * Math.cos(a));
      }
      if (!data) return;
      if (!data.catalog) {
        ctx.font = `${fs + 2}px system-ui, sans-serif`; ctx.fillStyle = "#7d8c9e"; ctx.textAlign = "center";
        ctx.fillText("Downloading star catalog…", cx, cy);
      }
      if (data.sun.alt > 0) { const p = xy(data.sun.alt, data.sun.az); ctx.beginPath(); ctx.arc(p[0], p[1], 12 * k, 0, 2 * Math.PI); ctx.fillStyle = "rgb(255,220,90)"; ctx.fill(); }
      const m = data.moon;
      ctx.textAlign = "left";
      if (m.alt > 0) {
        const p = xy(m.alt, m.az);
        moonPath(ctx, p[0], p[1], 11 * k, m.phase, "rgb(240,236,220)", "rgb(45,48,60)");
        ctx.font = `${fs}px system-ui, sans-serif`; ctx.fillStyle = "rgb(200,200,210)"; ctx.fillText("Moon", p[0] + 14 * k, p[1] - 6);
      }
      for (const s of data.sats) {
        const p = xy(s.alt, s.az);
        if (s.norad === 25544) continue;
        ctx.beginPath(); ctx.arc(p[0], p[1], 2 * k, 0, 2 * Math.PI); ctx.fillStyle = s.lit ? "rgb(220,230,255)" : "rgb(80,90,110)"; ctx.fill();
      }
      const iss = data.sats.find((s) => s.norad === 25544);
      if (iss) {
        const p = xy(iss.alt, iss.az);
        ctx.beginPath(); ctx.arc(p[0], p[1], 5 * k, 0, 2 * Math.PI); ctx.fillStyle = "#ffd24a"; ctx.fill();
        ctx.font = `bold ${fs}px system-ui, sans-serif`; ctx.fillText("ISS", p[0] + 8, p[1] - 8);
      }
      ctx.font = `${fs}px system-ui, sans-serif`;
      for (const pl of data.planes) {
        const p = xy(pl.el, pl.az);
        ctx.beginPath(); ctx.arc(p[0], p[1], 3 * k, 0, 2 * Math.PI); ctx.fillStyle = "rgb(255,90,90)"; ctx.fill();
        ctx.fillStyle = "rgb(255,150,150)"; ctx.fillText(pl.label, p[0] + 6, p[1] + 8);
      }
    }
    function nextPass(visibleOnly, minEl) {
      const now = Date.now() / 1000 - skew;
      return (data.passes || []).find((p) => p.set > now && p.max_el >= (minEl || 10) && (p.visible || !visibleOnly)) || null;
    }
    function renderPanel() {
      if (!panel) return;
      if (!data) { panel.innerHTML = `<div class="empty">${esc(err || "Loading the sky…")}</div>`; return; }
      const s = data.sun.alt, m = data.moon, now = Date.now() / 1000 - skew;
      const state = s > 0 ? "Daytime" : s > -12 ? "Twilight" : s > -18 ? "Astronomical twilight" : "Full dark";
      let issTxt, issCls = "";
      const up = data.sats.find((x) => x.norad === 25544);
      if (!data.have_sgp4) issTxt = "Install python3-sgp4 for satellites";
      else if (up) { issTxt = `Overhead now: ${Math.round(up.alt)}° up in the ${cardinal(up.az)}`; issCls = "gold"; }
      else if (!data.iss_loaded) issTxt = "Loading orbit data…";
      else {
        const p = nextPass(true) || nextPass(false);
        if (!p) issTxt = "No passes in the next day";
        else {
          const soon = p.rise - now;
          issTxt = soon > 0 && soon < 600
            ? `Rises in ${Math.floor(soon / 60)}:${String(Math.floor(soon % 60)).padStart(2, "0")} in the ${cardinal(p.rise_az)}, max ${Math.round(p.max_el)}°${p.visible ? " (visible!)" : ""}`
            : `${p.visible ? "Visible" : "Next pass"} ${dayWord(p.rise).toLowerCase()} ${SW.fmtTime(p.rise)} from ${cardinal(p.rise_az)}, max ${Math.round(p.max_el)}°`;
        }
      }
      const lit = data.sats.filter((x) => x.lit).length, ns = data.sats.length;
      const bright = starsData && starsData.stars ? starsData.stars.filter((x) => x[4]).sort((a, b) => a[2] - b[2]).slice(0, 5).map((x) => x[4]) : [];
      const passes = (data.passes || []).filter((p) => p.set > now);
      panel.innerHTML = `
        <div class="card"><h4>Night sky <span class="sky-sub">looking straight up, north at the top</span></h4>
          <div class="sky-state">${esc(state)}</div><div class="dim">Sun ${Math.abs(Math.round(s))}° ${s > 0 ? "above" : "below"} the horizon</div>
          <div class="sky-moon"><canvas class="sky-mooncv" width="40" height="40" aria-hidden="true"></canvas><div>
            <div class="b">${esc(m.name)}, ${Math.round(m.illum * 100)}% lit</div>
            <div class="dim">${m.alt > 0 ? `${Math.round(m.alt)}° up in the ${cardinal(m.az)}` : "Below the horizon"}</div></div></div></div>
        <div class="card"><h4>ISS</h4><div class="${issCls}">${esc(issTxt)}</div>
          ${passes.length ? `<div class="sky-passes">${passes.map((p) => {
            const dur = Math.max(1, Math.round((p.set - p.rise) / 60));
            return `<div class="sky-pass${p.visible ? " vis" : ""}"><div class="t"><b>${esc(SW.fmtTime(p.rise))}</b><span class="dim">${esc(dayWord(p.rise))}</span></div>
              <div class="m"><div>${Math.round(p.max_el)}° high, ${dur} min</div><div class="dim">${esc(cardinal(p.rise_az))} → ${esc(cardinal(p.set_az))}</div></div>
              <div class="v">${p.visible ? '<span class="tag sky-vis">Visible</span>' : ""}</div></div>`;
          }).join("")}</div>` : ""}</div>
        <div class="card sky-lines"><h4>Up right now</h4>
          <div>${ns} satellite${ns === 1 ? "" : "s"} above the horizon <span class="dim">(${lit} sunlit, white)</span></div>
          <div>${data.planes.length} aircraft above the horizon <span class="dim">(red)</span></div>
          ${bright.length ? `<div>Bright stars up: ${bright.map(esc).join(", ")}</div>` : ""}
          <div class="dim sky-credit">Stars from d3-celestial (BSD), orbits from CelesTrak and AMSAT.${err ? " " + esc(err) : ""}</div></div>`;
      moonCv = panel.querySelector(".sky-mooncv");
      if (moonCv) {
        const dpr = Math.min(4, window.devicePixelRatio || 1);
        moonCv.width = moonCv.height = Math.round(40 * dpr);
        const mc = moonCv.getContext("2d");
        mc.setTransform(dpr, 0, 0, dpr, 0, 0);
        moonPath(mc, 20, 20, 18, m.phase, "rgb(240,236,220)", "rgb(45,48,60)");
      }
    }
    async function load() {
      const wantStars = !starsData || Date.now() - starsAt > 60000;
      try {
        const d = await getJSON("api/sky" + (wantStars ? "?stars=1" : ""));
        data = d; err = null; skew = Date.now() / 1000 - d.now;
        if (d.stars) { starsData = { stars: d.stars, lines: d.lines, names: d.names }; starsAt = Date.now(); }
        else if (wantStars && !d.catalog) starsData = null;
      } catch (e) { err = errText(e); }
      draw();
      renderPanel();
    }
    // ISS up: every 5 s (it crosses the sky in a few minutes); otherwise every 10 s
    const every = () => (data && data.sats.some((s) => s.norad === 25544) ? 5000 : 10000);
    function open(c) {
      data = null; starsData = null; starsAt = 0; err = null;
      root = document.createElement("div");
      root.className = "sw-sky sw-wide";
      root.innerHTML = `<div class="sky-box"><canvas class="sky-cv" role="img" aria-label="Sky chart: looking straight up, north at the top, east on the left"></canvas></div><div class="sky-panel"></div>`;
      c.appendChild(root);
      box = root.querySelector(".sky-box"); cv = root.querySelector(".sky-cv"); panel = root.querySelector(".sky-panel");
      ro = new ResizeObserver(() => draw());
      ro.observe(box);
      renderPanel();
      draw();
      poll = poller(load, every);
      poll.start();
    }
    function close() {
      if (poll) poll.stop();
      if (ro) ro.disconnect();
      poll = null; ro = null; root = null; box = null; cv = null; panel = null; moonCv = null;
    }
    return { open, close };
  })();

  SW.registerMore({ id: "ships", label: "Ships", desc: "Ships in and around the port", open: Ships.open, close: Ships.close });
  SW.registerMore({ id: "follow", label: "Follow list", desc: "Aircraft you keep an eye on", open: Follow.open, close: Follow.close });
  SW.registerMore({ id: "logbook", label: "Logbook", desc: "Every plane that passed over home", open: Logbook.open, close: Logbook.close });
  SW.registerMore({ id: "sky", label: "Sky", desc: "Stars, moon, the ISS and satellites tonight", open: Sky.open, close: Sky.close });
})();
