"""PQM-1208 step 2: falsification test of model.py against real mainnet transactions.
Raw tx hex and Esplora JSON are read from TWO independent operators (blockstream.info + mempool.space; mempool.bitaroo.net replaces blockstream for later txs after HTTP 429;
mempool.emzy.de refused connections on 2026-12-08). A tx is used only if hex and API weight agree between operators.
'Actual' weight = independent count from the raw hex (3*stripped + full) and must also equal the API weight.
Predicted weight = model.tx_size() built from structure parsed out of the hex (types + exact sig/key/script lengths).
Network results are cached in results/fetch_cache.json so reruns are offline and identical.
"""
import json, os, sys, time, math, sqlite3, random, hashlib, urllib.request, collections
import model

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results")
CACHE = os.path.join(RES, "fetch_cache.json")
P2PK = os.environ.get("PQM_P2PK_LEDGER_DIR", os.path.join(HERE, "..", "p2pk-ledger-2026-12"))  # only needed for a fresh tx selection; the shipped cache makes it unnecessary
OPS = [("blockstream.info", "https://blockstream.info/api"), ("mempool.space", "https://mempool.space/api")]
# blockstream.info rate-limited (HTTP 429) this client for >30 min after block scanning; txs fetched after that use this pair
OPS_FALLBACK = [("mempool.space", "https://mempool.space/api"), ("mempool.bitaroo.net", "https://mempool.bitaroo.net/api")]
ES_FUNDING_TX = "fc4985f0b4127283b92b6235c54b6ff22b42595b3c2e6d88a648d105ea96fc1e"  # ONBTC split, block 912321


# ---------------- network (cached) ----------------
def _get(url, raw=False, tries=8):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "research-client/1.0"})
            b = urllib.request.urlopen(req, timeout=30).read()
            return b.decode() if raw else json.loads(b)
        except Exception as e:
            if attempt == tries - 1:
                raise
            time.sleep(30 * (attempt + 1) if tries > 3 else 2)


OPS_ACTIVE = OPS
load_cache_ref = [None]


def load_cache():
    return json.load(open(CACHE)) if os.path.exists(CACHE) else {"tx": {}, "selection": {}}


def fetch_tx(cache, txid):
    if txid in cache["tx"]:
        return cache["tx"][txid]
    rec = {}
    global OPS_ACTIVE
    for name, base in OPS_ACTIVE:
        try:
            j = _get(f"{base}/tx/{txid}", tries=3)
            h = _get(f"{base}/tx/{txid}/hex", raw=True, tries=3).strip()
        except Exception:
            if OPS_ACTIVE is OPS_FALLBACK: raise
            OPS_ACTIVE = OPS_FALLBACK
            return fetch_tx(load_cache_ref[0], txid)
        rec[name] = {"hex": h, "weight": j["weight"], "size": j["size"],
                     "height": j.get("status", {}).get("block_height"),
                     "in_types": [v["prevout"]["scriptpubkey_type"] for v in j["vin"]],
                     "out_types": [v["scriptpubkey_type"] for v in j["vout"]]}
        time.sleep(1.0)
    cache["tx"][txid] = rec
    return rec


# ---------------- tx parsing ----------------
def rv(b, p):
    n = b[p]
    if n < 0xfd: return n, p + 1
    if n == 0xfd: return int.from_bytes(b[p+1:p+3], "little"), p + 3
    if n == 0xfe: return int.from_bytes(b[p+1:p+5], "little"), p + 5
    return int.from_bytes(b[p+1:p+9], "little"), p + 9


def parse(hexs):
    b = bytes.fromhex(hexs); p = 4
    seg = b[4] == 0 and b[5] != 0
    if seg: p = 6
    nin, p = rv(b, p); ins = []
    for _ in range(nin):
        p += 36; l, p = rv(b, p); ss = b[p:p+l]; p += l + 4; ins.append({"scriptsig": ss, "wit": []})
    nout, p = rv(b, p); outs = []
    for _ in range(nout):
        p += 8; l, p = rv(b, p); outs.append(b[p:p+l]); p += l
    wit_start = p
    if seg:
        for i in ins:
            n, p = rv(b, p)
            for _ in range(n):
                l, p = rv(b, p); i["wit"].append(b[p:p+l]); p += l
    assert p + 4 == len(b), "trailing bytes"
    full = len(b)
    stripped = full - (2 + (p - wit_start) if seg else 0)
    return {"ins": ins, "outs": outs, "segwit": seg, "full": full, "stripped": stripped,
            "weight": 3 * stripped + full}


def pushes(s):
    out, p = [], 0
    while p < len(s):
        op = s[p]; p += 1
        if op == 0: out.append(b"")
        elif op <= 75: out.append(s[p:p+op]); p += op
        elif op == 0x4c: l = s[p]; out.append(s[p+1:p+1+l]); p += 1 + l
        elif op == 0x4d: l = int.from_bytes(s[p:p+2], "little"); out.append(s[p+2:p+2+l]); p += 2 + l
        else: raise ValueError("non-push opcode %x" % op)
    return out


def minimal_ok(s):
    """True if every push in scriptSig s uses the minimal encoding the model assumes."""
    p = 0
    while p < len(s):
        op = s[p]
        if op == 0: p += 1
        elif op <= 75: p += 1 + op
        elif op == 0x4c:
            l = s[p+1]
            if l <= 75: return False
            p += 2 + l
        elif op == 0x4d:
            l = int.from_bytes(s[p+1:p+3], "little")
            if l <= 255: return False
            p += 3 + l
        else: return False
    return True


def multisig(script):
    if not (0x51 <= script[0] <= 0x60 and script[-1] == 0xae and 0x51 <= script[-2] <= 0x60): return None
    m = script[0] - 0x50; n = script[-2] - 0x50; ks = []; p = 1
    while p < len(script) - 2:
        l = script[p]; ks.append(l); p += 1 + l
    return (m, ks) if p == len(script) - 2 and len(ks) == n else None


def in_spec(inp, ptype):
    ss, w = inp["scriptsig"], inp["wit"]
    if ptype == "p2pk":
        ps = pushes(ss)
        return {"type": "p2pk", "sigs": [len(ps[0])]} if len(ps) == 1 and not w else None
    if ptype == "p2pkh":
        ps = pushes(ss)
        return {"type": "p2pkh", "sigs": [len(ps[0])], "pubkey": len(ps[1])} if len(ps) == 2 and not w else None
    if ptype == "v0_p2wpkh":
        return {"type": "p2wpkh", "sigs": [len(w[0])], "pubkey": len(w[1])} if not ss and len(w) == 2 else None
    if ptype == "p2sh":
        ps = pushes(ss); red = ps[-1]
        if len(red) == 22 and red[:2] == b"\x00\x14" and len(w) == 2 and len(ps) == 1:
            return {"type": "p2sh_p2wpkh", "sigs": [len(w[0])], "pubkey": len(w[1])}
        if len(red) == 34 and red[:2] == b"\x00\x20" and len(ps) == 1 and w:
            ms = multisig(w[-1])
            if ms and w[0] == b"" and len(w) == ms[0] + 2:
                return {"type": "p2sh_p2wsh_multisig", "m": ms[0], "key_lens": ms[1], "sigs": [len(x) for x in w[1:-1]]}
            return None
        ms = multisig(red)
        if ms and ps[0] == b"" and len(ps) == ms[0] + 2 and not w:
            return {"type": "p2sh_multisig", "m": ms[0], "key_lens": ms[1], "sigs": [len(x) for x in ps[1:-1]]}
        return None
    if ptype == "v0_p2wsh":
        ms = multisig(w[-1]) if w else None
        if ms and not ss and w[0] == b"" and len(w) == ms[0] + 2:
            return {"type": "p2wsh_multisig", "m": ms[0], "key_lens": ms[1], "sigs": [len(x) for x in w[1:-1]]}
        return None
    if ptype == "v1_p2tr":
        return {"type": "p2tr_key", "sigs": [len(w[0])]} if not ss and len(w) == 1 else None
    return None


def out_spec(s):
    L = len(s)
    if L == 25 and s[:3] == b"\x76\xa9\x14" and s[-2:] == b"\x88\xac": return "p2pkh"
    if L == 23 and s[0] == 0xa9 and s[-1] == 0x87: return "p2sh"
    if L == 22 and s[:2] == b"\x00\x14": return "p2wpkh"
    if L == 34 and s[:2] == b"\x00\x20": return "p2wsh"
    if L == 34 and s[:2] == b"\x51\x20": return "p2tr"
    if L == 35 and s[0] == 33 and s[-1] == 0xac: return "p2pk_compressed"
    if L == 67 and s[0] == 65 and s[-1] == 0xac: return "p2pk_uncompressed"
    return L  # other scripts (OP_RETURN, nonstandard): exact script length


# ---------------- selection ----------------
def select(cache):
    sel = cache["selection"]
    if sel.get("wave_p2pk_consolidations"):
        return add_multisig_groups(sel)
    ev = json.load(open(P2PK + "/watch/movements.json"))["events"]
    ids = sorted(e["spent_txid"] for e in ev)
    p2wpkh_out = sorted(e["spent_txid"] for e in ev if e["spend"]["fingerprint"]["output_types"] == ["v0_p2wpkh"])
    wave = sorted(set(ids[::3]) | set(p2wpkh_out))
    sel["wave_p2pk_consolidations"] = wave
    db = sqlite3.connect(f"file:{P2PK}/ledger.sqlite?mode=ro", uri=True)
    for fmt in ("compressed", "uncompressed"):
        rows = db.execute("select distinct spent_txid from outs where status='spent' and key_fmt=? and spent_txid is not null "
                          "and spent_txid not in (%s) order by spent_txid" % ",".join("?" * len(ids)), [fmt] + ids).fetchall()
        rows = [r[0] for r in rows]
        random.Random(1208).shuffle(rows)
        sel["historical_p2pk_" + fmt] = sorted(rows[:20])
    sel["el_salvador_onbtc_split"] = [ES_FUNDING_TX]
    # ordinary P2WPKH / P2TR key-path txs from the blocks that hold the ONBTC split and the last wave block
    base = OPS[0][1]
    for height in (912321, 979200):
        bh = _get(f"{base}/block-height/{height}", raw=True).strip()
        found = {"p2wpkh": [], "p2tr": []}
        for start in range(0, 300, 25):
            for t in _get(f"{base}/block/{bh}/txs/{start}"):
                it = [v["prevout"]["scriptpubkey_type"] for v in t["vin"] if v.get("prevout")]
                if not it or len(it) != len(t["vin"]): continue
                k = "p2wpkh" if set(it) == {"v0_p2wpkh"} else "p2tr" if set(it) == {"v1_p2tr"} else None
                if k and len(found[k]) < 8 and len(t["vin"]) <= 3: found[k].append(t["txid"])
            if all(len(v) >= 8 for v in found.values()): break
            time.sleep(1.0)
        for k, v in found.items():
            sel[f"ordinary_{k}_block_{height}"] = v
        sel[f"block_{height}_hash"] = bh
    cache["selection"] = sel
    return add_multisig_groups(sel)


def add_multisig_groups(sel):
    """Extra input classes found in the same two blocks (needed so every modelled input type meets real txs)."""
    if "ordinary_p2sh_p2wpkh_block_912321" in sel:
        return sel
    base = OPS[0][1]
    for height in (912321, 979200):
        bh = sel[f"block_{height}_hash"]
        found = {k: [] for k in ("p2sh_p2wpkh", "p2sh_multisig", "p2wsh_multisig", "p2sh_p2wsh_multisig")}
        for start in range(0, 2500, 25):
            try: page = _get(f"{base}/block/{bh}/txs/{start}")
            except Exception: break
            if not page: break
            for t in page:
                if not all(v.get("prevout") for v in t["vin"]) or len(t["vin"]) > 4: continue
                kinds = set()
                for v_ in t["vin"]:
                    inp = {"scriptsig": bytes.fromhex(v_["scriptsig"]), "wit": [bytes.fromhex(x) for x in v_.get("witness", [])]}
                    try: sp = in_spec(inp, v_["prevout"]["scriptpubkey_type"]) if minimal_ok(inp["scriptsig"]) else None
                    except Exception: sp = None
                    kinds.add(sp["type"] if sp else None)
                if len(kinds) == 1 and None not in kinds:
                    k = kinds.pop()
                    if k in found and len(found[k]) < 6: found[k].append(t["txid"])
            if all(len(x) >= 6 for x in found.values()): break
            time.sleep(1.0)
        for k, x in found.items(): sel[f"ordinary_{k}_block_{height}"] = x
    return sel


# ---------------- run ----------------
def main():
    os.makedirs(RES, exist_ok=True)
    cache = load_cache(); load_cache_ref[0] = cache
    sel = select(cache)
    cache["selection"] = sel
    txids = {}
    for g, v in sel.items():
        if isinstance(v, list):
            for t in v: txids.setdefault(t, g)
    for i, t in enumerate(txids):
        fetch_tx(cache, t)
        if i % 20 == 0: json.dump(cache, open(CACHE, "w"))
    json.dump(cache, open(CACHE, "w"), sort_keys=True)

    rows, excluded = [], []
    for t, g in sorted(txids.items()):
        a, b = list(cache["tx"][t].values())[:2]
        if a["hex"] != b["hex"] or a["weight"] != b["weight"] or a["in_types"] != b["in_types"]:
            excluded.append({"txid": t, "group": g, "reason": "operators disagree"}); continue
        tx = parse(a["hex"])
        if hashlib.sha256(bytes.fromhex(a["hex"])).hexdigest() is None: pass
        if tx["weight"] != a["weight"]:
            excluded.append({"txid": t, "group": g, "reason": "own hex weight %d != api weight %d" % (tx["weight"], a["weight"])}); continue
        specs, bad = [], None
        for inp, pt in zip(tx["ins"], a["in_types"]):
            try:
                sp = in_spec(inp, pt) if minimal_ok(inp["scriptsig"]) else None
            except Exception:
                sp = None
            if sp is None: bad = pt; break
            specs.append(sp)
        if bad:
            excluded.append({"txid": t, "group": g, "reason": "input shape not modelled (prevout %s)" % bad}); continue
        outs = [out_spec(s) for s in tx["outs"]]
        ex = model.tx_size(specs, outs, "exact")
        r = {"txid": t, "group": g, "height": a["height"], "n_in": len(specs), "n_out": len(outs),
             "in_types": collections.Counter(s["type"] for s in specs), "actual_weight": a["weight"],
             "actual_hex_weight": tx["weight"], "pred_exact": ex["weight"], "exact_match": ex["weight"] == a["weight"],
             "pred_min": model.tx_size(specs, outs, "min")["weight"], "pred_typical": model.tx_size(specs, outs, "typical")["weight"],
             "pred_max": model.tx_size(specs, outs, "max")["weight"]}
        r["in_types"] = dict(r["in_types"])
        r["typical_err_pct"] = round(100.0 * (r["pred_typical"] - a["weight"]) / a["weight"], 4)
        r["within_min_max"] = min(r["pred_min"], r["pred_max"]) <= a["weight"] <= max(r["pred_min"], r["pred_max"])
        rows.append(r)

    mism = [r for r in rows if not r["exact_match"]]
    def dist(rs):
        e = sorted(r["typical_err_pct"] for r in rs)
        if not e: return None
        q = lambda f: e[min(len(e) - 1, int(f * len(e)))]
        return {"n": len(e), "mean_pct": round(sum(e) / len(e), 4), "median_pct": q(0.5), "p05_pct": q(0.05), "p95_pct": q(0.95),
                "min_pct": e[0], "max_pct": e[-1], "share_within_1pct": round(sum(abs(x) <= 1 for x in e) / len(e), 4),
                "share_within_2pct": round(sum(abs(x) <= 2 for x in e) / len(e), 4)}
    groups = sorted({r["group"] for r in rows})
    by_type = collections.Counter(t for r in rows for t, n in r["in_types"].items() for _ in range(n))
    out = {
        "label": "VALIDATION of MODEL vs observed mainnet transactions",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) if os.environ.get("PQM_TS") else "see fetch_cache",
        "operators": sorted({n for rec in cache["tx"].values() for n in rec}), "operator_note": "mempool.emzy.de refused connections on 2026-12-08, so blockstream.info + mempool.space were the pair; blockstream.info then rate-limited this client (HTTP 429), so the %d txs fetched afterwards used mempool.space + mempool.bitaroo.net (two independent operators; hex and weight must agree)" % sum(1 for rec in cache["tx"].values() if "blockstream.info" not in rec),
        "es_split_tx": next((r for r in rows if r["group"] == "el_salvador_onbtc_split"), None),
        "outside_min_max": [{"txid": r["txid"], "group": r["group"], "actual": r["actual_weight"], "pred_min": r["pred_min"], "pred_max": r["pred_max"]} for r in rows if not r["within_min_max"]],
        "selection": {k: (v if not isinstance(v, list) else len(v)) for k, v in sel.items()},
        "txs_selected": len(txids), "txs_excluded": excluded, "txs_validated": len(rows),
        "exact_matches": len(rows) - len(mism), "exact_mismatches": mism,
        "falsified": bool(mism),
        "input_counts_by_model_type": dict(by_type),
        "by_input_type": {t: {"inputs": by_type[t], "txs_containing": sum(1 for r in rows if t in r["in_types"]),
                              "small_sample_lt_30_txs": sum(1 for r in rows if t in r["in_types"]) < 30} for t in sorted(by_type)},
        "largest_single_event": {"group": "wave_p2pk_consolidations", "txs": sum(1 for r in rows if r["group"] == "wave_p2pk_consolidations"),
                                 "share_of_validated_txs": round(sum(1 for r in rows if r["group"] == "wave_p2pk_consolidations") / len(rows), 4)},
        "sample_filter_note": "Selection of the extra multisig/P2SH classes and the P2WPKH/P2TR blocks used the model's own parser (in_spec/minimal_ok); txs the parser cannot read were never sampled, so 'excluded 0' does not mean every shape fits. Exact match checks the serialization formulas given lengths parsed from the same tx (structural check); it does not test signature-length behaviour.",
        "inputs_validated_total": sum(by_type.values()),
        "typical_sig_error_all": dist(rows),
        "typical_sig_error_by_group": {g: dist([r for r in rows if r["group"] == g]) for g in groups},
        "actual_within_min_max_all": sum(r["within_min_max"] for r in rows),
        "typical_assumptions": {"ecdsa_sig_bytes_incl_sighash": model.ECDSA_SIG, "schnorr_sig_bytes": model.SCHNORR_SIG,
                                "pubkey_and_script_lengths": "exact from tx (format is known from the output being spent)"},
        "rows": rows,
    }
    json.dump(out, open(os.path.join(RES, "validation.json"), "w"), indent=1, sort_keys=True)
    print("validated", len(rows), "exact matches", len(rows) - len(mism), "excluded", len(excluded), "mismatches", len(mism))
    print(json.dumps(out["typical_sig_error_all"]))


if __name__ == "__main__":
    main()
