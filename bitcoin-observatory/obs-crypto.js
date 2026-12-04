/* WATAM Observatory: key-identity helpers, run in the browser (no library). hash160 = RIPEMD-160(SHA-256(x)); Base58Check P2PKH;
   Bech32 P2WPKH (compressed keys only); secp256k1 point compression/decompression for showing both encodings of one key. */
(function (root) {
  "use strict";
  var KL = [0x00000000, 0x5a827999, 0x6ed9eba1, 0x8f1bbcdc, 0xa953fd4e], KR = [0x50a28be6, 0x5c4dd124, 0x6d703ef3, 0x7a6d76e9, 0x00000000];
  var RL = [0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,7,4,13,1,10,6,15,3,12,0,9,5,2,14,11,8,3,10,14,4,9,15,8,1,2,7,0,6,13,11,5,12,1,9,11,10,0,8,12,4,13,3,7,15,14,5,6,2,4,0,5,9,7,12,2,10,14,1,3,8,11,6,15,13];
  var RR = [5,14,7,0,9,2,11,4,13,6,15,8,1,10,3,12,6,11,3,7,0,13,5,10,14,15,8,12,4,9,1,2,15,5,1,3,7,14,6,9,11,8,12,2,10,0,4,13,8,6,4,1,3,11,15,0,5,12,2,13,9,7,10,14,12,15,10,4,1,5,8,7,6,2,13,14,0,3,9,11];
  var SL = [11,14,15,12,5,8,7,9,11,13,14,15,6,7,9,8,7,6,8,13,11,9,7,15,7,12,15,9,11,7,13,12,11,13,6,7,14,9,13,15,14,8,13,6,5,12,7,5,11,12,14,15,14,15,9,8,9,14,5,6,8,6,5,12,9,15,5,11,6,8,13,12,5,12,13,14,11,8,5,6];
  var SR = [8,9,9,11,13,15,15,5,7,7,8,11,14,14,12,6,9,13,15,7,12,8,9,11,7,7,12,7,6,15,13,11,9,7,15,11,8,6,6,14,12,13,5,14,13,13,7,5,15,5,8,11,14,14,6,14,6,9,12,9,12,5,15,8,8,5,12,9,12,5,14,6,8,13,6,5,15,13,11,11];
  function f(j, x, y, z) { return j < 16 ? x ^ y ^ z : j < 32 ? (x & y) | (~x & z) : j < 48 ? (x | ~y) ^ z : j < 64 ? (x & z) | (y & ~z) : x ^ (y | ~z); }
  function rol(x, n) { return (x << n) | (x >>> (32 - n)); }
  function ripemd160(msg) {
    var l = msg.length, nb = ((l + 8) >> 6) + 1, w = new Uint32Array(nb * 16), i;
    for (i = 0; i < l; i++) w[i >> 2] |= msg[i] << ((i % 4) * 8);
    w[l >> 2] |= 0x80 << ((l % 4) * 8); w[nb * 16 - 2] = (l * 8) >>> 0; w[nb * 16 - 1] = Math.floor(l / 0x20000000);
    var h0 = 0x67452301, h1 = 0xefcdab89, h2 = 0x98badcfe, h3 = 0x10325476, h4 = 0xc3d2e1f0;
    for (var b = 0; b < nb; b++) {
      var al = h0, bl = h1, cl = h2, dl = h3, el = h4, ar = h0, br = h1, cr = h2, dr = h3, er = h4, t;
      for (var j = 0; j < 80; j++) {
        t = (rol((al + f(j, bl, cl, dl) + w[b * 16 + RL[j]] + KL[j >> 4]) | 0, SL[j]) + el) | 0; al = el; el = dl; dl = rol(cl, 10); cl = bl; bl = t;
        t = (rol((ar + f(79 - j, br, cr, dr) + w[b * 16 + RR[j]] + KR[j >> 4]) | 0, SR[j]) + er) | 0; ar = er; er = dr; dr = rol(cr, 10); cr = br; br = t;
      }
      t = (h1 + cl + dr) | 0; h1 = (h2 + dl + er) | 0; h2 = (h3 + el + ar) | 0; h3 = (h4 + al + br) | 0; h4 = (h0 + bl + cr) | 0; h0 = t;
    }
    var out = new Uint8Array(20), hs = [h0, h1, h2, h3, h4];
    for (i = 0; i < 20; i++) out[i] = (hs[i >> 2] >>> ((i % 4) * 8)) & 0xff;
    return out;
  }
  function hex(b) { return Array.prototype.map.call(b, function (x) { return (x < 16 ? "0" : "") + x.toString(16); }).join(""); }
  function unhex(s) { var o = new Uint8Array(s.length / 2); for (var i = 0; i < o.length; i++) o[i] = parseInt(s.substr(i * 2, 2), 16); return o; }
  var subtle = (root.crypto && root.crypto.subtle) || (typeof require === "function" ? require("crypto").webcrypto.subtle : null);
  function sha256(b) { return subtle.digest("SHA-256", b).then(function (d) { return new Uint8Array(d); }); }
  function hash160(b) { return sha256(b).then(ripemd160); }
  var A58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  function b58check(payload) {
    return sha256(payload).then(sha256).then(function (c) {
      var p = new Uint8Array(payload.length + 4); p.set(payload); p.set(c.slice(0, 4), payload.length);
      var n = BigInt("0x" + hex(p)), s = ""; while (n > 0n) { s = A58[Number(n % 58n)] + s; n /= 58n; }
      for (var i = 0; i < p.length && p[i] === 0; i++) s = "1" + s;
      return s;
    });
  }
  function p2pkh(key) { return hash160(key).then(function (h) { var p = new Uint8Array(21); p.set(h, 1); return b58check(p); }); }
  var CS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l";
  function polymod(v) { var G = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3], c = 1; v.forEach(function (x) { var b = c >> 25; c = ((c & 0x1ffffff) << 5) ^ x; for (var i = 0; i < 5; i++) if ((b >> i) & 1) c ^= G[i]; }); return c; }
  function p2wpkh(key) {
    return hash160(key).then(function (h) {
      var d = [0], acc = 0, bits = 0; h.forEach(function (x) { acc = (acc << 8) | x; bits += 8; while (bits >= 5) { bits -= 5; d.push((acc >> bits) & 31); } });
      if (bits) d.push((acc << (5 - bits)) & 31);
      var hrp = [3, 3, 0, 2, 3], chk = polymod(hrp.concat(d).concat([0, 0, 0, 0, 0, 0])) ^ 1, s = "bc1";
      d.forEach(function (x) { s += CS[x]; }); for (var i = 0; i < 6; i++) s += CS[(chk >> (5 * (5 - i))) & 31];
      return s;
    });
  }
  var P = 0xfffffffffffffffffffffffffffffffffffffffffffffffffffffffefffffc2fn;
  function modpow(b, e, m) { var r = 1n; b %= m; while (e > 0n) { if (e & 1n) r = r * b % m; b = b * b % m; e >>= 1n; } return r; }
  function compress(u) { var o = new Uint8Array(33); o[0] = 2 + (u[64] & 1); o.set(u.slice(1, 33), 1); return o; }
  function decompress(c) {
    var x = BigInt("0x" + hex(c.slice(1))), y = modpow((x * x * x + 7n) % P, (P + 1n) / 4n, P);
    if ((y * y) % P !== (x * x * x + 7n) % P) return null;            // not a point on secp256k1
    if (Number(y & 1n) !== (c[0] & 1)) y = P - y;
    var ys = y.toString(16).padStart(64, "0"), o = new Uint8Array(65); o[0] = 4; o.set(c.slice(1), 1); o.set(unhex(ys), 33); return o;
  }
  var api = { ripemd160: ripemd160, sha256: sha256, hash160: hash160, p2pkh: p2pkh, p2wpkh: p2wpkh, compress: compress, decompress: decompress, hex: hex, unhex: unhex };
  if (typeof module !== "undefined") module.exports = api; else root.WatamKeys = api;
})(typeof window !== "undefined" ? window : globalThis);
