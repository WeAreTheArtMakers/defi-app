"""BNB-PQ-1208: what the chain shows of Binance's announced post-quantum cold-wallet migration. Chain data only.

Starting set : Bitcoin addresses DefiLlama attributes to Binance (keys `binance` and `binance2` of the exchange-reserve
               research, ../exchange-reserve-exposure-2026-12/evidence.json), plus Binance's own published destination list
               (X post 2129417642910142687, read through api.fxtwitter.com) as a second, official source.
Operators    : mempool.emzy.de and blockstream.info (Esplora). Every transaction list is read from both; any disagreement stops the
               run (fail closed). The tip is pinned at start (height + hash); the hash is re-checked on both at the end.
Integer sats everywhere. Nothing here proves the destinations belong to Binance (see evidence.definitions.json).

    python3 evidence.py [evidence.json]      (cache: $BNB_CACHE, default ./.cache; delete it to refetch)
"""
from __future__ import annotations

import calendar
import hashlib
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ.get("BNB_CACHE", HERE / ".cache"))
CACHE.mkdir(parents=True, exist_ok=True)
OPS = {"emzy": "https://mempool.emzy.de/api", "blockstream": "https://blockstream.info/api"}
SAT = 100_000_000
THRESHOLD_SATS = 100 * SAT
WINDOW_START_UTC = "2026-12-04T00:00:00Z"
WINDOW_START_EPOCH = calendar.timegm(time.strptime(WINDOW_START_UTC, "%Y-%m-%dT%H:%M:%SZ"))
PRESS_CLAIM = {"btc_hundredths": 34052576, "btc_text": "340,525.76 BTC (reported to 2 decimals)", "addresses": 8, "type": "SegWit",
               "sources": ["https://www.cnbc.com/2026/12/08/binance-bitcoin-quantum-fears.html", "trendingtopics.eu"]}
BOOK_EVIDENCE = HERE.parent / "exchange-reserve-exposure-2026-12" / "evidence.json"
TWEET_API = "https://api.fxtwitter.com/binance/status/2129417642910142687"
ANNOUNCE_API = "https://api.fxtwitter.com/binance/status/2129125792139366437"
MAX_HISTORY_TX = 3000   # destination full-history cap (first-seen block)


class Disagreement(RuntimeError):
    pass


def get(op: str, path: str, raw: bool = False):
    base = OPS[op] if op in OPS else op
    key = hashlib.sha256((base + path).encode()).hexdigest()
    f = CACHE / key
    if f.exists():
        data = f.read_bytes()
    else:
        for t in range(8):
            try:
                req = urllib.request.Request(base + path, headers={"User-Agent": "research-client/1.0"})
                with urllib.request.urlopen(req, timeout=40) as r:
                    data = r.read()
                break
            except Exception as e:  # noqa: BLE001
                if t == 7:
                    raise RuntimeError(f"failed {base}{path}: {e}")
                time.sleep(min(60, 2 ** t * (3 if getattr(e, "code", 0) == 429 else 1)))
        f.write_bytes(data)
        time.sleep(0.25)
    return data.decode() if raw else json.loads(data)


def tip_height(op: str) -> int:
    """Current tip of one operator, never cached; retries on 429. BNB_FROM_CACHE=1 (re-computation from a finished cache) reports the pin instead."""
    if os.environ.get("BNB_FROM_CACHE"):   # recompute-only mode: no live calls; every other URL must already be cached
        return int(os.environ["BNB_PIN_HEIGHT"])
    for t in range(8):
        try:
            req = urllib.request.Request(OPS[op] + "/blocks/tip/height", headers={"User-Agent": "research-client/1.0"})
            return int(urllib.request.urlopen(req, timeout=30).read())
        except Exception:  # noqa: BLE001
            time.sleep(min(60, 3 * 2 ** t))
    raise RuntimeError(f"tip of {op} unavailable")


def both(path: str, raw: bool = False):
    """Fetch from both operators (in parallel) and require identical results."""
    with ThreadPoolExecutor(2) as ex:
        a, b = ex.map(lambda o: get(o, path, raw), list(OPS))
    if a != b:
        raise Disagreement(f"operators disagree on {path}")
    return a


def typ(addr: str) -> str:
    if addr.startswith("bc1p"):
        return "p2tr"
    if addr.startswith("bc1q"):
        return "p2wpkh" if len(addr) == 42 else "p2wsh"
    return "p2pkh" if addr.startswith("1") else "p2sh"


def norm(tx: dict) -> dict:
    return {"txid": tx["txid"], "height": tx["status"].get("block_height"), "time": tx["status"].get("block_time"),
            "vin": [[v["prevout"].get("scriptpubkey_address") if v.get("prevout") else None,
                     v["prevout"]["value"] if v.get("prevout") else 0] for v in tx["vin"]],
            "vout": [[v.get("scriptpubkey_address"), v["value"], v.get("scriptpubkey_type")] for v in tx["vout"]]}


def history(addr: str, stop_height: int | None, cap: int | None = None) -> list[dict]:
    """Confirmed txs of addr, newest first, paged until a tx below stop_height (or the end). Both operators; must be identical."""
    out: dict[str, list[dict]] = {}
    for op in OPS:
        txs, last = [], None
        while True:
            page = get(op, f"/address/{addr}/txs/chain" + (f"/{last}" if last else ""))
            if not page:
                break
            txs += [norm(t) for t in page]
            last = page[-1]["txid"]
            if len(page) < 25 or (stop_height is not None and min(t["height"] for t in txs[-len(page):]) < stop_height):
                break
            if cap and len(txs) > cap:
                raise RuntimeError(f"history of {addr} exceeds cap {cap}")
        if stop_height is not None:
            txs = [t for t in txs if t["height"] >= stop_height]
        out[op] = {t["txid"]: t for t in txs}
    a, b = out["emzy"], out["blockstream"]
    if a != b:
        raise Disagreement(f"operators disagree on tx history of {addr}: {len(a)} vs {len(b)} txs; "
                           f"diff {sorted(set(a) ^ set(b))[:5]}")
    return sorted(a.values(), key=lambda t: (-t["height"], t["txid"]))


def net(tx: dict, addr: str) -> tuple[int, int]:
    return (sum(v[1] for v in tx["vout"] if v[0] == addr), sum(v[1] for v in tx["vin"] if v[0] == addr))  # (received, spent)


def derive(ev: dict) -> dict:
    """Page-ready values derived from the measured fields (BTC = sats / 1e8, states, quote checks). Reads only ev and the cached mirror
    responses; adds ev["derived"]. Run alone with:  python3 evidence.py --derive evidence.json"""
    b = lambda x: round(x / SAT, 8)
    P = ev["press_claim_test"]; new = P["new_unspent_destinations"]; D = ev["destinations"]; T = ev["totals_attributed"]["all_40"]
    off = ev["sources"]["binance_destination_list"]["addresses"]
    ann = json.loads(get(ANNOUNCE_API, "", raw=True))["tweet"]
    post = json.loads(get(TWEET_API, "", raw=True))["tweet"]
    ann_text = "\n".join(x["text"] for x in ann["article"]["content"]["blocks"])
    sent = ("Binance will make precautionary adjustments to its cold wallets, consolidating assets in batches into new addresses whose public keys "
            "have never appeared on-chain.")
    sent2 = "During this process, large transfers between Binance cold wallet addresses will appear on-chain."
    sent3 = "Once the adjustments are complete, we will update our Proof of Reserves so that users can verify the backing of their assets."
    std = "This is also standard address management practice across the industry."
    for q in (sent, sent2, sent3):
        assert q in ann_text, q
    assert sent + " " + std in ann_text and sent2 + " " + sent3 in ann_text and ann_text.index(sent + " " + std) < ann_text.index(sent2), "quote layout changed"
    assert post["text"].startswith("As part of the cold wallet security enhancements announced on Dec 5") and "Verified destination addresses:" in post["text"]
    funding = []
    for a in sorted(new["addresses"]):
        for t in D[a]["funding_txids_from_attributed"]:
            funding.append({"txid": t, "address": a, "btc": None})
    txs = {}
    for t in ev["window_outgoing_transactions"]:
        txs[t["txid"]] = t
    funding = [{"txid": f["txid"], "address": f["address"], "height": txs[f["txid"]]["height"], "time": txs[f["txid"]]["time"],
                "btc": b(next(o["sats"] for o in txs[f["txid"]]["large_outputs_to_other"] if o["address"] == f["address"]))} for f in funding]
    funding.sort(key=lambda f: (f["height"], f["txid"]))
    assert len(funding) == len({f["txid"] for f in funding}) == new["count"]
    stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
    rows = []
    for a in off:
        d = D[a]
        st = ("no transactions" if d["tx_count_to_pin"] == 0 else "never spent" if not d["ever_spent"] else "has spent, now empty" if d["balance_pin_sats"] == 0 else "has spent")
        rows.append({"address": a, "total_received_btc": b(d["total_received_sats"]), "balance_btc": b(d["balance_pin_sats"]), "state": st,
                     "first_seen_block": d["first_seen_block"], "first_seen_time_utc": stamp(d["first_seen_time"]) if d["first_seen_time"] else None})
    # the address that received a test-size amount: where did it spend it?
    test = [a for a in off if D[a]["received_from_attributed_spends_sats"] == 0 and D[a]["ever_spent"]]
    assert len(test) == 1
    ta = test[0]
    sp = D[ta]["spend_txids"]
    assert len(sp) == 1
    stx = next(t for t in history(ta, None) if t["txid"] == sp[0])
    outs = [(v[0], v[1]) for v in stx["vout"]]
    rem = ev["exposure"]["remaining_attributed_at_pin"]
    rem["note"] = "remaining DefiLlama-attributed balance at the pin; every funded address has spent by the pin (for some, the first spend is inside the window)"
    h0, pin_h = ev["window"]["first_block_height"], ev["pin"]["height"]
    first_in_window = []
    for a, r in ev["attributed"].items():
        if r["balance_pin_sats"] > 0:
            win_vins = sum(1 for t in history(a, h0) if h0 <= t["height"] <= pin_h for v in t["vin"] if v[0] == a)
            assert win_vins <= r["spent_txo_count_at_pin"]
            if r["spent_txo_count_at_pin"] > 0 and r["spent_txo_count_at_pin"] - win_vins == 0:
                first_in_window.append(a)
    fund_ids = {f["txid"] for f in funding}
    other_ids = {t for v in P["large_destinations_not_new"] for t in D[v]["funding_txids_from_attributed"]}
    assert other_ids and not (other_ids & fund_ids), "the two other addresses share a funding tx with the 8"
    all_spent = all(r["spent_txo_count_at_pin"] > 0 for r in ev["attributed"].values() if r["balance_pin_sats"] > 0)
    ev["derived"] = {
        "new_received_btc": b(new["received_from_attributed_spends_sats"]), "new_balance_btc": b(new["balance_pin_sats"]),
        "new_never_spent_count": sum(1 for a in new["addresses"] if not D[a]["ever_spent"]), "funding_tx_count": len(funding),
        "funding_first_utc": stamp(funding[0]["time"]), "funding_last_utc": stamp(funding[-1]["time"]),
        "funding_first_block": funding[0]["height"], "funding_last_block": funding[-1]["height"], "funding": funding,
        "attributed_pre_btc": b(T["balance_pre_window_sats"]), "attributed_scan_btc": b(T["scan_balance_sats"]), "attributed_pin_btc": b(T["balance_pin_sats"]),
        "wrapped_reserve_btc": b(ev["totals_attributed"]["binance2_1"]["balance_pin_sats"]),
        "remaining_addresses_with_balance": rem["addresses_with_balance"], "remaining_all_have_spent": all_spent,
        "remaining_first_spend_in_window_count": len(first_in_window), "remaining_first_spend_in_window": sorted(first_in_window),
        "new_extra_btc": b(new["balance_pin_sats"] - new["received_from_attributed_spends_sats"]),
        "other_large_funding_txs_overlap_new_funding_txs": False,
        "press_btc": round(P["btc_hundredths"] / 100, 2), "press_addresses": P["addresses"],
        "official": rows,
        "test_address": {"address": ta, "received_btc": b(D[ta]["total_received_sats"]), "first_seen_block": D[ta]["first_seen_block"], "spend_block": stx["height"],
                         "spend_outputs": [{"address": x, "btc": b(v)} for x, v in outs], "spend_goes_to_published_address": [x for x, _ in outs if x in off and x != ta]},
        "large_not_published": {"count": len(P["large_destinations_not_new"]), "btc": b(sum(v["received_from_attributed_spends_sats"] for v in P["large_destinations_not_new"].values()))},
        "quote_checks": {"omitted_between_first_and_second": std, "cold_wallet_sentence": sent, "transfers_sentence": sent2, "por_sentence": sent3, "all_found_in_article_text": True,
                         "announcement_created_at": ann["created_at"], "destination_post_created_at": post["created_at"], "destination_post_epoch": post["created_timestamp"],
                         "destination_post_first_line": post["text"].splitlines()[0]},
    }
    return ev


def main(out: str) -> None:
    t_start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # ---- pin tip (uncached; both operators must agree)
    tips = {}
    for op in OPS:
        tips[op] = tip_height(op)
    pin_h = int(os.environ.get("BNB_PIN_HEIGHT") or min(tips.values()))   # BNB_PIN_HEIGHT re-runs a past pin
    assert pin_h <= min(tips.values())
    pin_hash = both(f"/block-height/{pin_h}", raw=True)
    # ---- window start block: first height with block time >= window start (binary search on header times, both operators)

    def btime(h: int) -> int:
        return both(f"/block/{both(f'/block-height/{h}', raw=True)}")["timestamp"]
    lo, hi = pin_h - 3000, pin_h
    assert btime(lo) < WINDOW_START_EPOCH <= btime(hi)
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if btime(mid) < WINDOW_START_EPOCH:
            lo = mid
        else:
            hi = mid
    h0 = hi
    window = {"start_utc": WINDOW_START_UTC, "start_epoch": WINDOW_START_EPOCH, "first_block_height": h0,
              "first_block_hash": both(f"/block-height/{h0}", raw=True), "first_block_time": btime(h0),
              "previous_block_height": h0 - 1, "previous_block_time": btime(h0 - 1),
              "rule": "first height whose header time >= start (binary search; header times are not strictly monotonic)"}

    # ---- sources
    book = json.load(open(BOOK_EVIDENCE))
    start = {}
    for row in book["addresses"]:
        if row[0] in ("binance", "binance2"):
            start[row[1]] = {"group": "binance" if row[0] == "binance" else "binance2 (DefiLlama project binance-btc, wrapped-BTC reserve)",
                             "type": row[2], "scan_balance_sats": row[3], "scan_spent_txo_count": row[4]}
    assert len(start) == 40, len(start)
    tw_raw = get(TWEET_API, "", raw=True)
    tw = json.loads(tw_raw)["tweet"]
    ann_raw = get(ANNOUNCE_API, "", raw=True)
    ann = json.loads(ann_raw)["tweet"]
    official = [ln.strip() for ln in tw["text"].splitlines() if ln.strip().startswith("bc1")]
    assert len(official) == 10, official
    ann_text = " ".join(b["text"] for b in ann["article"]["content"]["blocks"])
    assert "new addresses whose public keys have never appeared on-chain" in ann_text
    sources = {
        "attributed_set": {"label": "Bitcoin addresses DefiLlama attributes to Binance", "from": "commercial-audit/research/exchange-reserve-exposure-2026-12/evidence.json",
                           "defillama_commit": book["source"]["commit"], "scan_started_at": book["scan_started_at"], "scan_tip_heights": book["tip_heights"],
                           "count": len(start), "count_key_binance": sum(1 for v in start.values() if v["group"] == "binance"), "count_key_binance2": 1},
        "binance_announcement": {"url": "https://x.com/binance/status/2129125792139366437", "read_via": ANNOUNCE_API, "article_title": ann["article"]["title"],
                                 "created_at": ann["created_at"], "sha256_of_article_text": hashlib.sha256(ann_text.encode()).hexdigest(),
                                 "quoted_statement": "consolidating assets in batches into new addresses whose public keys have never appeared on-chain"},
        "binance_destination_list": {"url": "https://x.com/binance/status/2129417642910142687", "read_via": TWEET_API, "created_at": tw["created_at"],
                                     "sha256_of_post_text": hashlib.sha256(tw["text"].encode()).hexdigest(), "addresses": official,
                                     "label": "Binance's own post, headed 'Verified destination addresses' (10 bc1q addresses)"},
        "binance_por_address_list": {"fetchable": False,
                                     "note": "binance.com/en/proof-of-reserves returned an empty HTTP 202 to a plain client (script-rendered) and no public API path was found; "
                                             "the only official BTC list found is the 2022 blog table (4 addresses: 34xp4v..., 3LYJfc..., 3M219K..., bc1qm34l...), "
                                             "all four already inside the DefiLlama-attributed set. The PoR will be updated by Binance after the adjustments (its words)."},
        "press_claim": PRESS_CLAIM,
    }
    S = set(start)

    # ---- step 1: histories of attributed addresses since window start
    attributed = {}
    txs: dict[str, dict] = {}
    for a in start:
        hist = history(a, h0)
        s_emzy, s_bs = get("emzy", f"/address/{a}")["chain_stats"], get("blockstream", f"/address/{a}")["chain_stats"]
        # chain_stats are "now"; correct to the pinned height with txs above the pin (we hold every tx since h0 <= pin... and above)
        above = [t for t in hist if t["height"] > pin_h]
        since = [t for t in hist if t["height"] >= h0]
        def bal(s): return s["funded_txo_sum"] - s["spent_txo_sum"]
        corr = sum(net(t, a)[0] - net(t, a)[1] for t in above)
        bal_pin_e, bal_pin_b = bal(s_emzy) - corr, bal(s_bs) - corr
        if bal_pin_e != bal_pin_b:
            raise Disagreement(f"chain_stats balance of {a} disagrees across operators: {bal_pin_e} vs {bal_pin_b}")
        sp_e = s_emzy["spent_txo_count"] - sum(1 for t in above for v in t["vin"] if v[0] == a)
        sp_b = s_bs["spent_txo_count"] - sum(1 for t in above for v in t["vin"] if v[0] == a)
        if sp_e != sp_b:
            raise Disagreement(f"spent count of {a} disagrees: {sp_e} vs {sp_b}")
        win = [t for t in hist if h0 <= t["height"] <= pin_h]
        bal_pre = bal_pin_e - sum(net(t, a)[0] - net(t, a)[1] for t in win)
        out_txs = [t for t in win if net(t, a)[1] > 0]
        for t in win:
            txs[t["txid"]] = t
        attributed[a] = {**start[a], "balance_pre_window_sats": bal_pre, "balance_pin_sats": bal_pin_e, "spent_txo_count_at_pin": sp_e,
                         "window_txs": len(win), "window_outgoing_txs": len(out_txs), "window_outgoing_txids": [t["txid"] for t in out_txs],
                         "window_spent_from_address_sats": sum(net(t, a)[1] for t in out_txs),
                         "window_received_incl_internal_sats": sum(net(t, a)[0] for t in win)}
        print("attributed", a, bal_pre, bal_pin_e, len(out_txs), flush=True)

    # ---- step 2: outputs of outgoing txs not back to the attributed set
    out_txs_all = {}
    for a, r in attributed.items():
        for txid in r["window_outgoing_txids"]:
            out_txs_all[txid] = txs[txid]
    tx_rows, dest_in = [], {}
    small_n = small_sats = 0
    for txid, t in sorted(out_txs_all.items(), key=lambda kv: (kv[1]["height"], kv[0])):
        in_att = sum(v[1] for v in t["vin"] if v[0] in S)
        in_other = sum(v[1] for v in t["vin"] if v[0] not in S)
        outs = []
        for i, (addr, val, ty) in enumerate(t["vout"]):
            if addr in S:
                continue
            if addr is not None and val >= THRESHOLD_SATS:
                outs.append({"vout": i, "address": addr, "sats": val, "script_type": ty})
                d = dest_in.setdefault(addr, {"received_from_attributed_spends_sats": 0, "funding_txids": [], "script_type": ty})
                d["received_from_attributed_spends_sats"] += val
                d["funding_txids"].append(txid)
            else:
                small_n += 1
                small_sats += val
        to_att = sum(v[1] for v in t["vout"] if v[0] in S)
        tx_rows.append({"txid": txid, "height": t["height"], "time": t["time"], "inputs_from_attributed_sats": in_att, "inputs_from_other_sats": in_other,
                        "outputs_back_to_attributed_sats": to_att, "large_outputs_to_other": outs})

    # ---- destinations (large) + the 10 official addresses regardless of threshold
    dests = {}
    for addr in sorted(set(dest_in) | set(official)):
        stats_e, stats_b = get("emzy", f"/address/{addr}"), get("blockstream", f"/address/{addr}")
        cs_e, cs_b = stats_e["chain_stats"], stats_b["chain_stats"]
        long_hist = max(cs_e["tx_count"], cs_b["tx_count"]) > MAX_HISTORY_TX
        hist = history(addr, pin_h + 1 if long_hist else None)   # long history: only the txs above the pin are needed (stats correction)
        above = [t for t in hist if t["height"] > pin_h]
        fin_s = cs_e["funded_txo_sum"] - sum(net(t, addr)[0] for t in above)
        spn_s = cs_e["spent_txo_sum"] - sum(net(t, addr)[1] for t in above)
        if (fin_s, spn_s) != (cs_b["funded_txo_sum"] - sum(net(t, addr)[0] for t in above), cs_b["spent_txo_sum"] - sum(net(t, addr)[1] for t in above)):
            raise Disagreement(f"chain_stats of {addr} disagree across operators")
        if long_hist:
            fin, spn, spend_txs, fund_txs = fin_s, spn_s, None, []
            n_tx, first_blk, first_t = None, None, None
        else:
            fin = sum(net(t, addr)[0] for t in hist if t["height"] <= pin_h)
            spn = sum(net(t, addr)[1] for t in hist if t["height"] <= pin_h)
            if (fin, spn) != (fin_s, spn_s):
                raise Disagreement(f"history and chain_stats of {addr} disagree: {(fin, spn)} vs {(fin_s, spn_s)}")
            spend_txs = [t["txid"] for t in hist if t["height"] <= pin_h and net(t, addr)[1] > 0]
            fund_txs = [t for t in hist if t["height"] <= pin_h and net(t, addr)[0] > 0]
            n_tx, first_blk, first_t = sum(1 for t in hist if t["height"] <= pin_h), min((t["height"] for t in hist), default=None), min((t["time"] for t in hist), default=None)
        ty = (dest_in.get(addr) or {}).get("script_type") or next((v[2] for t in hist for v in t["vout"] if v[0] == addr), None)
        if ty is None:   # never funded: take the type from the address format
            ty = {"p2tr": "v1_p2tr", "p2wpkh": "v0_p2wpkh", "p2wsh": "v0_p2wsh"}[typ(addr)]
        d = {"in_official_list": addr in official, "script_type": ty, "type_from_prefix": typ(addr),
             "received_from_attributed_spends_sats": (dest_in.get(addr) or {}).get("received_from_attributed_spends_sats", 0),
             "funding_txids_from_attributed": (dest_in.get(addr) or {}).get("funding_txids", []),
             "total_received_sats": fin, "total_spent_sats": spn, "balance_pin_sats": fin - spn, "ever_spent": spn > 0, "spend_txids": spend_txs,
             "tx_count_to_pin": n_tx, "first_seen_block": first_blk, "first_seen_time": first_t,
             "long_history_over_cap": long_hist,
             "unconfirmed_tx_count_now": stats_e["mempool_stats"]["tx_count"] if stats_e["mempool_stats"]["tx_count"] == stats_b["mempool_stats"]["tx_count"] else None,
             "funded_from_non_attributed_txs": None if long_hist else [t["txid"] for t in fund_txs if t["txid"] not in dest_in.get(addr, {}).get("funding_txids", [])]}
        dests[addr] = d
        print("dest", addr, d["balance_pin_sats"], d["ever_spent"], ty, flush=True)

    # ---- step 3: test of the press claim
    big = {a: d for a, d in dests.items() if d["received_from_attributed_spends_sats"] > 0}
    sum_big = sum(d["received_from_attributed_spends_sats"] for d in big.values())
    # "new" = first seen on chain inside the window, never spent, history short enough to know (the press description of the destinations)
    new = {a: d for a, d in big.items() if not d["long_history_over_cap"] and d["first_seen_block"] is not None and d["first_seen_block"] >= h0 and not d["ever_spent"]}
    sum_new = sum(d["received_from_attributed_spends_sats"] for d in new.values())
    other_big = {a: d for a, d in big.items() if a not in new}
    off = {a: d for a, d in dests.items() if d["in_official_list"]}
    claim = {**PRESS_CLAIM,
             "large_destinations_all": {"count": len(big), "received_from_attributed_spends_sats": sum_big, "addresses": sorted(big)},
             "new_unspent_destinations": {"count": len(new), "received_from_attributed_spends_sats": sum_new, "balance_pin_sats": sum(d["balance_pin_sats"] for d in new.values()),
                                          "script_types": sorted({d["script_type"] for d in new.values()}), "addresses": sorted(new),
                                          "all_in_official_list": all(d["in_official_list"] for d in new.values())},
             "large_destinations_not_new": {a: {"received_from_attributed_spends_sats": d["received_from_attributed_spends_sats"], "balance_pin_sats": d["balance_pin_sats"],
                                                "ever_spent": d["ever_spent"], "first_seen_block": d["first_seen_block"], "long_history_over_cap": d["long_history_over_cap"]} for a, d in other_big.items()},
             "official_list": {"count": len(off), "with_large_receipt_from_attributed": sum(1 for d in off.values() if d["received_from_attributed_spends_sats"] > 0),
                               "received_large_from_attributed_sats": sum(d["received_from_attributed_spends_sats"] for d in off.values()),
                               "balance_pin_sats": sum(d["balance_pin_sats"] for d in off.values()),
                               "not_large_receipt": {a: {"balance_pin_sats": d["balance_pin_sats"], "ever_spent": d["ever_spent"], "tx_count_to_pin": d["tx_count_to_pin"]} for a, d in off.items() if d["received_from_attributed_spends_sats"] == 0}},
             "new_sum_hundredths_btc_rounded_half_up": (sum_new + 500_000) // 1_000_000,
             "count_match": len(new) == PRESS_CLAIM["addresses"],
             "sum_match_to_2_decimals": (sum_new + 500_000) // 1_000_000 == PRESS_CLAIM["btc_hundredths"],
             "type_match_segwit": all(d["script_type"].startswith("v0_") for d in new.values()),
             "funding_after_destination_post": all(t["time"] >= tw["created_timestamp"] for d in new.values() for t in [txs[x] for x in d["funding_txids_from_attributed"]]),
             "destination_post_epoch": tw["created_timestamp"]}

    # ---- step 4: exposure of BTC in the large destinations (+ official-list addresses, separately)
    def expo(group):
        r = {"addresses": len(group), "balance_sats": sum(d["balance_pin_sats"] for d in group.values())}
        hidden = {a: d for a, d in group.items() if not d["ever_spent"] and d["script_type"] != "v1_p2tr"}
        r["hidden_never_spent_non_taproot_sats"] = sum(d["balance_pin_sats"] for d in hidden.values())
        r["hidden_addresses"] = len(hidden)
        r["exposed_taproot_sats"] = sum(d["balance_pin_sats"] for d in group.values() if d["script_type"] == "v1_p2tr")
        r["exposed_spent_before_sats"] = sum(d["balance_pin_sats"] for d in group.values() if d["ever_spent"] and d["script_type"] != "v1_p2tr")
        r["exposed_taproot_and_spent_overlap_sats"] = sum(d["balance_pin_sats"] for d in group.values() if d["ever_spent"] and d["script_type"] == "v1_p2tr")
        r["by_script_type_sats"] = {}
        for d in group.values():
            r["by_script_type_sats"][d["script_type"]] = r["by_script_type_sats"].get(d["script_type"], 0) + d["balance_pin_sats"]
        return r
    rem = {"addresses_with_balance": sum(1 for r in attributed.values() if r["balance_pin_sats"] > 0),
           "balance_sats": sum(r["balance_pin_sats"] for r in attributed.values()),
           "balance_on_addresses_that_spent_sats": sum(r["balance_pin_sats"] for r in attributed.values() if r["spent_txo_count_at_pin"] > 0),
           "note": "remaining DefiLlama-attributed balance at the pin; every funded address has spent by the pin (for some, the first spend is inside the window)"}
    exposure = {"large_destinations": expo(big), "new_unspent_destinations": expo(new), "official_list_10": expo(off), "union_large_or_official": expo(dests),
                "remaining_attributed_at_pin": rem}

    # ---- attributed totals
    totals = {}
    for name, g in (("all_40", None), ("key_binance_39", "binance"), ("binance2_1", "binance2")):
        sel = {a: r for a, r in attributed.items() if (g is None) or (r["group"] == "binance" if g == "binance" else r["group"].startswith("binance2"))}
        totals[name] = {"addresses": len(sel), "scan_balance_sats": sum(r["scan_balance_sats"] for r in sel.values()),
                        "balance_pre_window_sats": sum(r["balance_pre_window_sats"] for r in sel.values()),
                        "balance_pin_sats": sum(r["balance_pin_sats"] for r in sel.values()),
                        "window_spent_from_address_sats": sum(r["window_spent_from_address_sats"] for r in sel.values()),
                        "window_received_incl_internal_sats": sum(r["window_received_incl_internal_sats"] for r in sel.values())}
    big_total = sum(o["sats"] for t in tx_rows for o in t["large_outputs_to_other"])

    # ---- end-of-run checks: pin still canonical on both, tips
    end_hash = both(f"/block-height/{pin_h}", raw=True)
    if end_hash != pin_hash:
        raise Disagreement("pinned block no longer canonical (reorg during run)")
    end_tips = {op: tip_height(op) for op in OPS}

    ev = {"title": "Binance post-quantum cold-wallet migration: what the chain shows", "task": "BNB-PQ-1208",
          "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "run_started_at": t_start,
          "pin": {"height": pin_h, "hash": pin_hash, "operator_tips_at_start": tips, "operator_tips_at_end": end_tips, "hash_recheck_at_end": end_hash == pin_hash},
          "window": window, "threshold_sats": THRESHOLD_SATS, "sources": sources, "totals_attributed": totals,
          "attributed": attributed, "window_outgoing_transactions": tx_rows,
          "non_attributed_outputs_below_threshold": {"count": small_n, "sats": small_sats},
          "large_outputs_to_other_total_sats": big_total, "destinations": dests, "press_claim_test": claim, "exposure": exposure,
          "agreement": {"operators": list(OPS), "method": "every address history and tx list read from both operators and compared field by field; chain_stats-derived pinned balances compared; any difference raises", "result": "all agree (a disagreement aborts the run)"},
          "caveats": [
              "Destination addresses are linked to Binance only by 'funded by transactions that spend from addresses DefiLlama attributes to Binance, during the announced migration window' (and, for 10 addresses, by Binance's own post). This is not proof of ownership.",
              "Confirmed transactions only, up to the pinned block; unconfirmed transactions are ignored.",
              "'Hidden' means: never spent from, not Taproot, as of the pinned block. The same key could have appeared on chain through another address type; that is not checked.",
              "A large output is >= 100 BTC (integer 10^10 sats); smaller outputs to non-attributed addresses are counted only in aggregate.",
              "Second-hop movements out of destinations are listed (spend_txids) but not followed.",
              "A visible public key matters only if a cryptographically relevant quantum computer exists; nothing here says any key was attacked."]}
    derive(ev)
    Path(out).write_text(json.dumps(ev, indent=1, sort_keys=True) + "\n")
    print("wrote", out)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--derive":     # add/refresh the derived block of a finished evidence.json (cache only)
        _e = json.load(open(sys.argv[2])); derive(_e); Path(sys.argv[2]).write_text(json.dumps(_e, indent=1, sort_keys=True) + "\n"); sys.exit(0)
    main(sys.argv[1] if len(sys.argv) > 1 else str(HERE / "evidence.json"))
