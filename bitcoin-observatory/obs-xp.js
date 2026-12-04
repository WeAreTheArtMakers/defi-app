/* WATAM Observatory experience layer: sound engine (Web Audio, off by default), the P2PK constellation (hero canvas), count-up tiles,
   the narrated journey, discovery chips and the reconciliation gauge. Data only from data/*.json; narration audio generated at build. */
(function () {
  "use strict";
  var OBS = window.OBS = window.OBS || {};
  var RM = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function $(i) { return document.getElementById(i); }
  function n(x) { return Number(x).toLocaleString("en-US"); }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (_) { return null; } }

  /* ------------------------------------------------ sound ------------------------------------------------ */
  var S = OBS.snd = { on: false, ctx: null, master: null, amb: null };
  function ctx() {
    if (S.ctx) return S.ctx;
    var C = window.AudioContext || window.webkitAudioContext; if (!C) return null;
    S.ctx = new C(); S.master = S.ctx.createGain(); S.master.gain.value = 0.0001; S.master.connect(S.ctx.destination);
    return S.ctx;
  }
  function ambient() {
    var c = ctx(); if (!c || S.amb) return;
    var g = c.createGain(); g.gain.value = 0.05; var lp = c.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 520; lp.Q.value = 0.6;
    var lfo = c.createOscillator(), lg = c.createGain(); lfo.frequency.value = 0.05; lg.gain.value = 160; lfo.connect(lg); lg.connect(lp.frequency); lfo.start();
    [[55, "sine", 1], [82.41, "triangle", 0.5], [110.3, "sine", 0.35], [164.8, "sine", 0.12]].forEach(function (o) {
      var osc = c.createOscillator(), og = c.createGain(); osc.type = o[1]; osc.frequency.value = o[0]; osc.detune.value = (Math.random() - 0.5) * 8; og.gain.value = o[2];
      osc.connect(og); og.connect(lp); osc.start();
    });
    lp.connect(g); g.connect(S.master); S.amb = g;
  }
  S.duck = function (d) { if (S.amb && S.ctx) S.amb.gain.setTargetAtTime(d ? 0.015 : 0.05, S.ctx.currentTime, 0.4); };
  S.set = function (on) {
    S.on = on; store("watam-obs-sound", on ? "1" : "0");
    document.querySelectorAll("[data-snd]").forEach(function (b) { b.setAttribute("aria-pressed", on ? "true" : "false"); b.textContent = on ? "♪ Sound on" : "♪ Sound off"; });
    if (on) { var c = ctx(); if (!c) return; c.resume(); ambient(); S.master.gain.setTargetAtTime(0.9, c.currentTime, 0.6); S.chord([392, 523.25, 659.25]); }
    else if (S.ctx) { S.master.gain.setTargetAtTime(0.0001, S.ctx.currentTime, 0.2); if (OBS.voice) OBS.voice.pause(); }
  };
  S.tone = function (f, dur, type, gain, when) {
    if (!S.on || !S.ctx) return; var c = S.ctx, t = c.currentTime + (when || 0), o = c.createOscillator(), g = c.createGain();
    o.type = type || "sine"; o.frequency.value = f; g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(gain || 0.12, t + 0.015);
    g.gain.exponentialRampToValueAtTime(0.0001, t + (dur || 0.5)); o.connect(g); g.connect(S.master); o.start(t); o.stop(t + (dur || 0.5) + 0.05);
  };
  S.chord = function (fs) { fs.forEach(function (f, i) { S.tone(f, 1.4, "sine", 0.06, i * 0.07); }); };
  var lastScrub = 0;
  S.scrub = function (frac) { var t = performance.now(); if (t - lastScrub < 45) return; lastScrub = t; S.tone(196 + 588 * Math.max(0, Math.min(1, frac)), 0.18, "triangle", 0.05); };
  S.chime = function (z) { var f = 523.25 * Math.pow(2, Math.min(z, 8) / 6); S.tone(f, 0.9, "sine", 0.09); if (z >= 5) S.tone(f * 1.5, 1.1, "sine", 0.05, 0.06); };
  S.found = function () { S.tone(659.25, 0.35, "sine", 0.1); S.tone(987.77, 0.6, "sine", 0.08, 0.12); };
  S.none = function () { S.tone(174.6, 0.5, "triangle", 0.08); };
  var fab = document.createElement("button"); fab.className = "ob-btn ob-snd"; fab.type = "button"; fab.setAttribute("data-snd", ""); fab.setAttribute("aria-pressed", "false"); fab.textContent = "♪ Sound off";
  document.body.appendChild(fab); $("sndHero").setAttribute("data-snd", "");
  document.querySelectorAll("[data-snd]").forEach(function (b) { b.addEventListener("click", function () { S.set(!S.on); }); });
  if (store("watam-obs-sound") === "1") document.addEventListener("pointerdown", function once() { document.removeEventListener("pointerdown", once); if (!S.on) S.set(true); });

  /* ------------------------------------------------ constellation ------------------------------------------------ */
  function sky(data) {
    var cv = $("obSky"), c = cv.getContext("2d"), dpr = Math.min(2, window.devicePixelRatio || 1), W, H;
    var pts = data.series, maxDay = Math.floor((Date.now() - Date.UTC(2009, 0, 3)) / 864e5), clock = $("obClock");
    var stars = pts.map(function (p, i) { var h = Math.sin(i * 12.9898 + p[0] * 78.233) * 43758.5453; h -= Math.floor(h);
      var h2 = Math.sin(i * 39.3468 + 11.135) * 24634.6345; h2 -= Math.floor(h2); return { c: p[0], s: p[1], b: p[2], u: h, v: h2 }; });
    function size() { var r = cv.getBoundingClientRect(); W = r.width; H = r.height; cv.width = W * dpr; cv.height = H * dpr; c.setTransform(dpr, 0, 0, dpr, 0, 0); }
    size(); window.addEventListener("resize", size);
    var t0 = performance.now(), dur = RM ? 0 : 14000, mx = -1, my = -1;
    cv.parentElement.addEventListener("pointermove", function (e) { var r = cv.getBoundingClientRect(); mx = e.clientX - r.left; my = e.clientY - r.top; });
    function X(day) { var lin = day / maxDay; var early = Math.min(1, day / 730); return W * (0.08 + 0.86 * (0.62 * early + 0.38 * lin)); }   // 2009-2010 get most of the width
    function frame(now) {
      var k = dur ? Math.min(1, (now - t0) / dur) : 1, ease = 1 - Math.pow(1 - k, 3), cur = ease * maxDay;
      c.clearRect(0, 0, W, H);
      var cx = X(cur); c.strokeStyle = "rgba(143,216,238,.18)"; c.lineWidth = 1; c.beginPath(); c.moveTo(cx, 0); c.lineTo(cx, H); c.stroke();
      for (var i = 0; i < stars.length; i++) {
        var s = stars[i]; if (s.c > cur) continue;
        var x = X(s.c) + (s.u - 0.5) * 18, y = H * (0.08 + 0.84 * s.v), gone = (s.s >= 0 && s.s <= cur) || s.s === -2;
        var r = 0.7 + s.b * 0.32, tw = RM ? 1 : 0.75 + 0.25 * Math.sin(now / 900 + i);
        if (mx >= 0) { var d = Math.hypot(x - mx, y - my); if (d < 90) { r *= 1 + (90 - d) / 90; } }
        c.fillStyle = gone ? "rgba(196,134,42," + (0.22 * tw) + ")" : "rgba(80,200,235," + (0.75 * tw) + ")";
        c.beginPath(); c.arc(x, y, r, 0, 6.283); c.fill();
      }
      var d = new Date(Date.UTC(2009, 0, 3) + cur * 864e5);
      if (clock) clock.textContent = d.toISOString().slice(0, 10) + (k < 1 ? "  ·  replaying the ledger" : "  ·  today");
      if (!RM) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }
  fetch("data/constellation.json").then(function (r) { return r.json(); }).then(sky).catch(function () {});

  /* ------------------------------------------------ count-up tiles ------------------------------------------------ */
  OBS.countUp = function (el, to, fmt) {
    if (RM) { el.textContent = fmt(to); return; }
    var t0 = performance.now(), d = 1600; (function st(now) { var k = Math.min(1, (now - t0) / d), e = 1 - Math.pow(1 - k, 3); el.textContent = fmt(to * e); if (k < 1) requestAnimationFrame(st); })(t0);
  };

  /* ------------------------------------------------ journey ------------------------------------------------ */
  var CH = window.OBS_CHAPTERS || [], list = $("jrList"), cap = $("jrCap"), playing = -1, auto = false;
  OBS.voice = new Audio(); OBS.voice.preload = "none";
  CH.forEach(function (ch, i) {
    var b = document.createElement("button"); b.className = "ob-ch"; b.type = "button";
    b.innerHTML = '<span class="d">' + ch.date + '</span><h3>' + ch.title + '</h3><p>' + ch.short + '</p><div class="bar"><i></i></div>';
    b.addEventListener("click", function () { auto = false; go(i); }); list.appendChild(b);
  });
  function go(i) {
    playing = i; var ch = CH[i], btns = list.querySelectorAll(".ob-ch");
    btns.forEach(function (b, j) { b.classList.toggle("on", j === i); b.querySelector("i").style.width = "0"; });
    cap.textContent = ch.text;
    if (OBS.tmSet) OBS.tmSet(ch.date);
    if (ch.scroll && auto) { var el = document.getElementById(ch.scroll); if (el) el.scrollIntoView({ behavior: RM ? "auto" : "smooth", block: "start" }); }
    if (ch.lookup && OBS.resolve) OBS.resolve(ch.lookup, true);
    S.chord([261.63 * Math.pow(2, i / 12), 329.63 * Math.pow(2, i / 12), 392 * Math.pow(2, i / 12)]);
    var bar = btns[i].querySelector("i"), v = OBS.voice, start = performance.now(), est = (ch.secs || 9) * 1000;
    if (S.on && ch.audio) { v.src = ch.audio; v.currentTime = 0; S.duck(true); v.play().catch(function () {}); }
    (function prog() { if (playing !== i) return; var k = S.on && ch.audio && v.duration ? v.currentTime / v.duration : (performance.now() - start) / est;
      bar.style.width = Math.min(100, k * 100) + "%"; if (k < 1) requestAnimationFrame(prog); else done(i); })();
  }
  function done(i) { S.duck(false); if (auto && i + 1 < CH.length) setTimeout(function () { go(i + 1); }, 700); else if (auto) { auto = false; $("jrStart").textContent = "▶ Replay the journey"; } }
  $("jrStart").addEventListener("click", function () {
    if (!S.on) S.set(true);
    auto = true; document.getElementById("journey").scrollIntoView({ behavior: RM ? "auto" : "smooth" }); setTimeout(function () { go(0); }, RM ? 0 : 600);
  });

  /* ------------------------------------------------ discoveries + reconciliation ------------------------------------------------ */
  OBS.onEvidence = function (e) {
    var ul = $("obChips"), h = e.highlights || {}, items = [];
    (h.top_unspent_keys || []).slice(0, 3).forEach(function (k, i) { items.push(["Key #" + (i + 1) + " by unspent BTC (first seen block " + n(k.first_block) + ")", k.pubkey]); });
    if (h.earliest_unspent) items.push(["Earliest unspent reward (block " + n(h.earliest_unspent.height) + ")", h.earliest_unspent.pubkey]);
    (e.exceptions || []).filter(function (x) { return x.height > 0; }).forEach(function (x) { items.push(["BIP30 duplicate, block " + n(x.height), x.txid]); });
    items.forEach(function (it) { var li = document.createElement("li"), b = document.createElement("button"); b.type = "button"; b.textContent = it[0];
      b.addEventListener("click", function () { $("lkIn").value = it[1]; OBS.resolve(it[1]); }); li.appendChild(b); ul.appendChild(li); });
    var rc = e.reconciliation; if (!rc) return;
    $("recNote").innerHTML = "Our unspent P2PK by year of creation, against " + rc.reference + " at block " + n(rc.reference_block) + " (" + rc.reference_date + "). " + rc.note.charAt(0).toUpperCase() + rc.note.slice(1) + ".";
    $("recTbl").innerHTML = '<table><thead><tr><th>Year</th><th>WATAM ledger (BTC)</th><th>Reference (BTC)</th><th>Ratio</th><th style="text-align:left">Share of reference</th></tr></thead><tbody>' +
      rc.by_year.map(function (r) { var p = r.ratio == null ? 0 : Math.min(1, r.ratio);
        return "<tr><td>" + r.year + "</td><td>" + n(Math.round(r.watam_unspent_sats / 1e8)) + "</td><td>" + n(Math.round(r.reference_unspent_sats / 1e8)) + "</td><td>" +
          (r.ratio == null ? "" : (100 * r.ratio).toFixed(2) + "%") + '</td><td style="text-align:left"><div class="ob-gauge" title="' + (100 * p).toFixed(1) + '%"><i style="width:' + (100 * p) + '%"></i></div></td></tr>'; }).join("") + "</tbody></table>";
  };
})();
