// PivotEye dashboard: plain JS, inline SVG map, no external resources.
(function () {
  "use strict";
  var PE = window.PE, S = PE.strings, L = PE.lang;
  var LAYERS = [["hotspots", "layer_hotspots"], ["cwsi", "layer_cwsi"], ["ndvi", "layer_ndvi"],
                ["disease_score", "layer_disease_score"], ["pest_score", "layer_pest_score"],
                ["canopy", "layer_canopy"], ["water_need", "layer_water_need"]];
  var LOWER_IS_WORSE = { ndvi: true, canopy: true };
  var state = { layer: "cwsi", passes: [], pass: null, hot: [] };

  function $(id) { return document.getElementById(id); }
  function esc(s) {   // safe in text and in double- or single-quoted attributes
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt(tpl, vars) { return tpl.replace(/\{(\w+)\}/g, function (_, k) { return vars[k]; }); }
  function getJSON(url) {
    return fetch(url).then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); });
  }
  function q(extra) {
    var p = ["lang=" + L]; if (state.pass !== null) { p.push("pass_id=" + state.pass); }
    return "?" + p.concat(extra || []).join("&");
  }

  // ---- map ---------------------------------------------------------------
  function pt(r, a) { var t = a * Math.PI / 180; return (r * Math.sin(t)).toFixed(2) + "," + (-r * Math.cos(t)).toFixed(2); }
  function wedge(c) {   // bearing 0 = north (up), clockwise
    var d = "M" + pt(c.r0, c.a0) + " L" + pt(c.r1, c.a0) +
            " A" + c.r1 + " " + c.r1 + " 0 0 1 " + pt(c.r1, c.a1) + " L" + pt(c.r0, c.a1);
    if (c.r0 > 0) { d += " A" + c.r0 + " " + c.r0 + " 0 0 0 " + pt(c.r0, c.a0); }
    return d + " Z";
  }
  function color(v, lo, hi, invert) {
    var f = hi > lo ? (v - lo) / (hi - lo) : 0; f = Math.max(0, Math.min(1, f));
    if (invert) { f = 1 - f; }
    return "hsl(" + Math.round(120 * (1 - f)) + ",70%,45%)";   // green (good) -> red (bad)
  }
  function frame() {
    var h = '<circle r="' + PE.length + '" fill="#e3ebdf" stroke="#789" stroke-width="1"/>';
    PE.towers.forEach(function (r, i) {
      h += '<circle r="' + r + '" fill="none" stroke="#99a" stroke-width="0.4" stroke-dasharray="3 3"/>' +
           '<text x="3" y="' + (-r - 1) + '" font-size="9" fill="#556">' + (i + 1) + "</text>";
    });
    return h;
  }
  function outlines() {
    return state.hot.map(function (h) {
      return h.cells.map(function (c) {
        return '<path d="' + wedge(c) + '" fill="none" stroke="#111" stroke-width="1.6"/>' +
               '<path d="' + wedge(c) + '" fill="none" stroke="#ff1744" stroke-width="0.8"/>';
      }).join("");
    }).join("");
  }
  function drawLayer() {
    var svg = $("map");
    if (state.layer === "hotspots") {
      svg.innerHTML = frame() + outlines(); $("legend").textContent = ""; return;
    }
    getJSON("/api/layers/" + state.layer + q()).then(function (gj) {
      if (gj.message) { svg.innerHTML = frame(); $("legend").textContent = gj.message; return; }
      var vals = gj.features.map(function (f) { return f.properties.value; });
      var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
      var inv = !!LOWER_IS_WORSE[state.layer];
      svg.innerHTML = frame() + gj.features.map(function (f) {
        var p = f.properties;
        return '<path d="' + wedge(p) + '" fill="' + color(p.value, lo, hi, inv) + '"/>';
      }).join("") + outlines();
      var unit = state.layer === "water_need" ? " mm" : "";
      $("legend").textContent = vals.length ? lo.toFixed(2) + unit + "  →  " + hi.toFixed(2) + unit : "";
    }).catch(function () { $("legend").textContent = S.error; });
  }

  // ---- panels ------------------------------------------------------------
  function drawHot() {
    var el = $("hotspots");
    if (!state.hot.length) { el.textContent = S.no_hotspots; return; }
    el.innerHTML = state.hot.map(function (h) {
      var s = '<div class="hot"><b>' + esc(h.metric_label) + "</b> — " + esc(h.kind_label) +
              ' <span class="tag">(' + esc(h.trend_label) + ")</span><div>" + esc(h.directions) + "</div>";
      if (h.suspected) { s += '<div class="susp">' + esc(h.suspected_label) + "</div>"; }
      if (h.photos.length) {
        s += '<div class="thumbs">' + h.photos.map(function (u, i) {
          var th = (h.thumbs && h.thumbs[i]) || u;
          return '<a href="' + esc(u) + '"><img loading="lazy" src="' + esc(th) + '" alt=""></a>';
        }).join("") + "</div>";
      }
      return s + "</div>";
    }).join("");
  }
  function loadHot() {
    return getJSON("/api/hotspots" + q()).then(function (j) { state.hot = j.hotspots; drawHot(); })
      .catch(function () { $("hotspots").textContent = S.error; });
  }
  function loadWater() {
    getJSON("/api/water/today?lang=" + L).then(function (w) {
      if (!w.available) { $("water").textContent = w.reason; return; }
      $("stage").textContent = S.stage + ": " + w.stage_label + (w.stage_estimated ? " *" : "");
      var s = '<div class="big">' + esc(fmt(S.water_give, { mm: w.mm })) + "</div>";
      if (w.pivot_percent) { s += "<div>" + esc(fmt(S.water_pivot, { pct: w.pivot_percent })) + "</div>"; }
      if (w.run_hours) { s += "<div>" + esc(fmt(S.water_run_hours, { h: w.run_hours })) + "</div>"; }
      s += '<div class="muted">' + esc(S.stage + ": " + w.stage_label) + " · ET0 " + w.et0 + " · Kc " + w.kc + "</div>";
      s += '<div class="muted">' + esc(w.reason) + "</div>";
      $("water").innerHTML = s;
    }).catch(function () { $("water").textContent = S.error; });
  }
  function loadBlight() {
    getJSON("/api/blight?lang=" + L).then(function (b) {
      $("blight").innerHTML = '<span class="badge risk-' + esc(String(b.risk).replace(/[^a-z]/g, "")) + '">' + esc(b.label) + "</span>";
    }).catch(function () { $("blight").textContent = S.error; });
  }
  function loadTraps() {
    getJSON("/api/traps").then(function (t) {
      var ids = Object.keys(t.units), W = 280, H = 90, n = t.days.length, max = 1;
      ids.forEach(function (id) { max = Math.max.apply(null, [max].concat(t.units[id])); });
      var cols = ["#2e5d34", "#c62828", "#1565c0", "#ef6c00"];
      var svg = '<svg viewBox="0 0 ' + W + " " + (H + 14) + '" width="100%">';
      ids.forEach(function (id, k) {
        var pts = t.units[id].map(function (v, i) {
          return (n > 1 ? i * W / (n - 1) : 0).toFixed(1) + "," + (H - v / max * H).toFixed(1);
        }).join(" ");
        svg += '<polyline fill="none" stroke="' + cols[k % cols.length] + '" stroke-width="2" points="' + pts + '"/>';
      });
      svg += '<text x="0" y="' + (H + 12) + '" font-size="9" fill="#667">' + esc(t.days[0]) + "</text>";
      svg += '<text x="' + W + '" y="' + (H + 12) + '" font-size="9" text-anchor="end" fill="#667">' + esc(t.days[n - 1]) + "</text></svg>";
      var legend = ids.map(function (id, k) {
        var nt = t.new_today ? t.new_today[id] : null;
        return '<span style="color:' + cols[k % cols.length] + '">■ ' + esc(id) +
               (nt !== null && nt !== undefined ? " (" + esc(S.new_today) + ": " + esc(nt) + ")" : "") + "</span>";
      }).join(" &nbsp; ");
      $("traps").innerHTML = svg + "<div>" + legend + " · max " + max + "</div>";
    }).catch(function () { $("traps").textContent = S.error; });
  }

  function loadHealth() {
    getJSON("/api/health?lang=" + L).then(function (h) {
      var parts = [fmt(S.health_disk, { pct: h.disk_free_pct }),
                   fmt(S.health_backlog, { n: h.backlog }),
                   fmt(S.health_units, { n: Object.keys(h.last_photo).length })];
      if (h.last_weather_ts) { parts.push(fmt(S.health_weather, { ts: String(h.last_weather_ts).slice(0, 16).replace("T", " ") })); }
      var el = $("health");
      el.innerHTML = (h.warning ? '<div class="warn">' + esc(h.warning) + "</div>" : "") +
                     '<div class="muted">' + esc(parts.join(" · ")) + "</div>";
    }).catch(function () { $("health").textContent = S.error; });
  }

  // ---- controls ----------------------------------------------------------
  function buildButtons() {
    $("layers").innerHTML = LAYERS.map(function (l) {
      return '<button type="button" data-layer="' + l[0] + '"' + (l[0] === state.layer ? ' class="on"' : "") +
             ">" + esc(S[l[1]]) + "</button>";
    }).join("");
    $("layers").addEventListener("click", function (e) {
      var b = e.target.closest("button"); if (!b) { return; }
      state.layer = b.getAttribute("data-layer");
      Array.prototype.forEach.call($("layers").children, function (c) { c.classList.toggle("on", c === b); });
      drawLayer();
    });
  }
  function refreshPass() { return loadHot().then(drawLayer); }
  function init() {
    buildButtons();
    getJSON("/api/passes").then(function (all) {
      var ps = all.filter(function (p) { return p.has_cells; });   // hide passes with no map yet
      state.passes = ps;
      var sl = $("pass");
      if (ps.length) {
        sl.max = ps.length - 1; sl.value = ps.length - 1; state.pass = ps[ps.length - 1].pass_id;
        $("passlabel").textContent = S.pass + " " + state.pass;
      }
      sl.addEventListener("input", function () {
        state.pass = ps[+sl.value].pass_id; $("passlabel").textContent = S.pass + " " + state.pass; refreshPass();
      });
    }).catch(function () {}).then(refreshPass);
    loadWater(); loadBlight(); loadTraps(); loadHealth();
  }
  init();
  setInterval(function () { loadWater(); loadBlight(); loadTraps(); loadHealth(); }, 300000);
})();
