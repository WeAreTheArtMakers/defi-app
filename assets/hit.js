/* WATAM site counter (2026-12-04): one cookieless GET per event to our own server. Sends the page path, the event, the referring
   site's host name, a token symbol and ?src= / utm_source. No cookie, no identifier; the server stores no IP address.
   Skipped when the browser sends Do Not Track or Global Privacy Control. */
(function () {
  var URL_ = "https://app.wearetheartmakers.com/api/public/hit";
  var off = navigator.doNotTrack === "1" || window.doNotTrack === "1" || navigator.globalPrivacyControl === true;
  var q = new URLSearchParams(location.search), src = (q.get("src") || q.get("utm_source") || "").toLowerCase().slice(0, 32);
  var ref = ""; try { ref = document.referrer ? new URL(document.referrer).hostname : ""; } catch (_) {}
  var sent = {};
  function hit(e, t, once) {
    if (off) return; var k = e + ":" + (t || ""); if (once && sent[k]) return; sent[k] = 1;
    var u = URL_ + "?p=" + encodeURIComponent(location.pathname) + "&e=" + e + (t ? "&t=" + encodeURIComponent(t) : "") +
      (ref ? "&r=" + encodeURIComponent(ref) : "") + (src ? "&s=" + encodeURIComponent(src) : "");
    try { fetch(u, { mode: "no-cors", keepalive: true, credentials: "omit", referrerPolicy: "no-referrer" }); } catch (_) {}
  }
  window.watamHit = hit;
  hit("view", "", true);
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a[href]"); if (!a) return;
    var h = a.getAttribute("href") || "";
    if (h.indexOf("app.wearetheartmakers.com/checkout") >= 0) hit("buy", a.getAttribute("data-sym") || "");
    else if (/\.pdf($|\?)/.test(h)) hit("sample", (h.match(/sample-([A-Z0-9]+)-/) || [])[1] || "");
    else if (h.indexOf("t.me/") >= 0) hit("tg", h.indexOf("start=trial") >= 0 ? "TRIAL" : "CHANNEL");          // Telegram trial / channel
    else { var m = (a.href || h).match(/(?:^|wearetheartmakers\.com)\/(quantum-readiness|cyber-week|pricing|quantum-check|key-exposure-index)\//);
      if (m) hit("cta", { "quantum-readiness": "QREADY", "cyber-week": "CYBERWEEK", "pricing": "PRICING", "quantum-check": "QCHECK",
                          "key-exposure-index": "KEI" }[m[1]]); }                                                  // on-site product pages
  }, true);
  document.querySelectorAll("video").forEach(function (v) { v.addEventListener("play", function () { hit("play", "", true); }); });
})();
