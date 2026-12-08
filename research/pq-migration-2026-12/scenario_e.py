"""PQM-1208 part B (MODEL): whole-UTXO migration block space by script type.
UTXO counts by script type = cumulative outputs created minus inputs spent, from mainnet-observer's public daily CSVs (formula copied from that
site's own chart script utxo-set-delta-by-type.js), cross-checked against the mempool.space UTXO Set Report snapshot at block 892385 (2025-04-14).
Per-type spend sizes come from model.py (validated types). Everything here is MODEL output; UTXO counts are not owners.
Usage: python3 scenario_e.py            (offline from results/utxo_by_type_cache.json)
       python3 scenario_e.py --refetch  (re-downloads the CSVs, rewrites the cache; needs network)"""
import csv, json, math, os, sys, hashlib, io, time, urllib.request
import model

HERE = os.path.dirname(os.path.abspath(__file__)); RES = HERE + "/results/"
CACHE = RES + "utxo_by_type_cache.json"
BASE = "https://mainnet.observer/csv/"
OUT_T = ["p2pk", "p2pkh", "p2wpkh", "p2ms", "p2sh", "p2wsh", "p2tr", "p2a", "unknown"]
IN_T = ["p2pk", "p2pkh", "p2wpkh", "p2ms", "p2sh", "p2wsh", "p2tr_keypath", "p2tr_scriptpath", "p2a", "unknown", "nested_p2wpkh", "nested_p2wsh"]
DATES = ["2025-04-14", "2026-12-07"]      # snapshot of the cross-check; latest complete UTC day at fetch time (2026-12-08 is partial)
MAX_TX_WU = 400_000; SHARES = [1.0, 0.25, 0.10]; FEES = [1, 10, 50]
LEDGER_SLICE = json.load(open(RES + "scenario_a.json"))["population"]["spendable_unspent_outputs"]
PONT_INPUT_WU = 235                         # Pont et al. per-input assumption (see sources.json prior_work)


def fetch_all():
    series, hashes = {}, {}
    names = ["date"] + [f"outputs_{k}_sum" for k in OUT_T] + [f"inputs_{k}_sum" for k in IN_T]
    for n in names:
        req = urllib.request.Request(BASE + n + ".csv", headers={"User-Agent": "research-client/1.0"})
        b = urllib.request.urlopen(req, timeout=40).read(); hashes[n] = hashlib.sha256(b).hexdigest()
        rows = list(csv.reader(io.StringIO(b.decode())))[1:]
        series[n] = [r[0] for r in rows] if n == "date" else [float(r[0] or 0) for r in rows]
        time.sleep(0.3)
    d = series["date"]; cum = {}
    for day in DATES:
        i = d.index(day)
        cum[day] = {n: sum(series[n][:i + 1]) for n in names if n != "date"}
    json.dump({"fetched_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "last_date_in_csv": d[-1], "rows": len(d), "csv_sha256_at_fetch": hashes, "cumulative_sums": cum},
              open(CACHE, "w"), indent=1, sort_keys=True)


def counts(cum):
    """formula of the site's own chart script: P2SH inputs include the nested-segwit inputs; P2TR inputs = key path + script path"""
    r = {}
    for k in OUT_T:
        o = cum[f"outputs_{k}_sum"]
        if k == "p2sh": i = cum["inputs_p2sh_sum"] + cum["inputs_nested_p2wpkh_sum"] + cum["inputs_nested_p2wsh_sum"]
        elif k == "p2tr": i = cum["inputs_p2tr_keypath_sum"] + cum["inputs_p2tr_scriptpath_sum"]
        else: i = cum[f"inputs_{k}_sum"]
        r[k] = int(round(o - i))
    return r


def specs(mode):
    ecdsa = {"min": 71, "typical": 72, "max": 73}[mode]; sc = {"min": 64, "typical": 64, "max": 65}[mode]
    kl23 = [33, 33, 33]
    return {  # type -> list of (variant label, input spec for model.tx_size)
        "p2pk": [("P2PK", {"type": "p2pk", "sigs": [ecdsa]})],
        "p2pkh": [("P2PKH compressed key", {"type": "p2pkh", "sigs": [ecdsa], "pubkey": 33}), ("P2PKH uncompressed key", {"type": "p2pkh", "sigs": [ecdsa], "pubkey": 65})],
        "p2wpkh": [("P2WPKH", {"type": "p2wpkh", "sigs": [ecdsa], "pubkey": 33})],
        "p2sh": [("P2SH-P2WPKH", {"type": "p2sh_p2wpkh", "sigs": [ecdsa], "pubkey": 33}), ("P2SH 2-of-3 legacy multisig (illustrative)", {"type": "p2sh_multisig", "m": 2, "key_lens": kl23, "sigs": [ecdsa, ecdsa]})],
        "p2wsh": [("P2WSH 2-of-3 multisig (illustrative)", {"type": "p2wsh_multisig", "m": 2, "key_lens": kl23, "sigs": [ecdsa, ecdsa]})],
        "p2tr": [("P2TR key path", {"type": "p2tr_key", "sigs": [sc]})],
    }


def tx_plan(spec, n):
    """returns (one_tx_per_utxo weight, packed weight, packed txs, max inputs per tx) for n inputs of this spec spending to one P2MR output"""
    one = model.tx_size([spec], ["p2mr"], "exact")["weight"]
    lo, hi = 1, 20000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if model.tx_size([spec] * mid, ["p2mr"], "exact")["weight"] <= MAX_TX_WU: lo = mid
        else: hi = mid - 1
    full, rem = divmod(n, lo)
    w_full = model.tx_size([spec] * lo, ["p2mr"], "exact")["weight"]
    packed = full * w_full + (model.tx_size([spec] * rem, ["p2mr"], "exact")["weight"] if rem else 0)
    return one, packed, full + (1 if rem else 0), lo


def stats(w, ntx):
    return {"txs": ntx, "weight_wu": w, "vbytes": math.ceil(w / 4), "full_blocks": round(w / model.BLOCK_WU, 1),
            "days_by_block_space_share": {f"{int(s*100)}%": round(w / (model.BLOCK_WU * s) / 144, 1) for s in SHARES},
            "fees_btc_by_feerate_sat_per_vb": {str(f): round(math.ceil(w / 4) * f / 1e8, 1) for f in FEES}}


def main():
    if "--refetch" in sys.argv or not os.path.exists(CACHE): fetch_all()
    C = json.load(open(CACHE)); res = {}
    cnt = {d: counts(C["cumulative_sums"][d]) for d in DATES}
    snap, now = cnt[DATES[0]], cnt[DATES[1]]
    tot_s, tot_n = sum(snap.values()), sum(now.values())
    cross = {"snapshot_date": DATES[0], "ours_total": tot_s, "mempool_report_total": 173190861, "total_diff_pct": round(100 * (tot_s - 173190861) / 173190861, 2),
             "shares_pct": {k: round(100 * v / tot_s, 2) for k, v in snap.items()},
             "mempool_report_shares_pct_published": {"p2tr": 34.2, "p2pkh": 28.8, "p2wpkh": 26.5, "p2pk": 0.03, "p2ms": 1.46},
             "note": "mempool.space labels some sub-37-byte scripts as p2ms by mistake (the report says it will be re-run); a gap in p2ms is expected. Date cut-offs (UTC day vs block 892385) explain the small remainder."}
    modelled = ["p2pk", "p2pkh", "p2wpkh", "p2sh", "p2wsh", "p2tr"]
    out_types = {}
    for mode in ("typical", "min", "max"):
        sp = specs(mode)
        for t in modelled:
            n = now[t]
            rows = []
            for lab, spec in sp[t]:
                one, packed, ntx, mx = tx_plan(spec, n)
                inw = 4 * model.input_size(spec, "exact")[0] + model.input_size(spec, "exact")[1]
                rows.append({"variant": lab, "input_weight_wu": inw, "one_tx_per_utxo": stats(one * n, n), "packed_to_400k_wu_lower_bound": stats(packed, ntx), "max_inputs_per_tx": mx})
            out_types.setdefault(t, {})[mode] = rows
    # headline: P2PKH compressed (row 0) in every case; P2SH as P2SH-P2WPKH (row 0) or as an ILLUSTRATIVE 2-of-3 multisig (row 1)
    def tot(mode, p2sh_row, key, p2pkh_row=0):
        w = 0; ntx = 0
        for t in modelled:
            r = out_types[t][mode]
            r = r[p2sh_row] if t == "p2sh" else r[p2pkh_row] if t == "p2pkh" else r[0]
            w += r[key]["weight_wu"]; ntx += r[key]["txs"]
        return stats(w, ntx)
    keys = ("one_tx_per_utxo", "packed_to_400k_wu_lower_bound")
    totals = {m: {"p2sh_as_p2wpkh": {k: tot(m, 0, k) for k in keys}, "p2sh_as_2of3_multisig_illustrative": {k: tot(m, 1, k) for k in keys}} for m in ("typical", "min", "max")}
    sens = {"label": "SENSITIVITY: every unspent P2PKH output assumed to have an uncompressed key (the share of uncompressed keys among unspent P2PKH outputs is NOT measured)",
            "p2pkh_input_weight_wu": out_types["p2pkh"]["typical"][1]["input_weight_wu"],
            "p2sh_as_p2wpkh": {k: tot("typical", 0, k, 1) for k in keys}, "p2sh_as_2of3_multisig_illustrative": {k: tot("typical", 1, k, 1) for k in keys}}
    n_mod = sum(now[t] for t in modelled)
    pont = stats(n_mod * PONT_INPUT_WU, 1); pont["note"] = "Pont et al. per-input assumption (235 WU, one tx, single output, zero per-tx overhead) applied to the same modelled UTXO count"
    pont.pop("txs")
    res = {"label": "MODEL (not observation) built on observed UTXO counts by script type",
           "scope": "all UTXOs of the modelled script types at the count date; UTXO counts are not owners; unknown key availability; dust and uneconomic UTXOs included; bare multisig (p2ms), unknown and p2a counts shown but not modelled",
           "counts_date": DATES[1], "counts_by_type": now, "counts_total_all_types": tot_n, "modelled_types": modelled, "modelled_utxos": n_mod,
           "not_modelled": {k: now[k] for k in ("p2ms", "p2a", "unknown")},
           "count_source": "mainnet.observer daily CSVs (cumulative outputs minus inputs by script type; formula of its utxo-set-delta-by-type chart); see sources_e.json",
           "cross_check_vs_mempool_space_report": cross,
           "per_type": out_types, "totals_by_signature_length": totals, "sensitivity_p2pkh_uncompressed": sens, "pont_same_utxo_count": pont,
           "snapshot_utxo_set_shares_published_by_mempool_space_report_at_892385": {"utxos_under_1000_sats_pct": 49.1, "p2tr_utxos_under_1000_sats_pct": 86, "p2pk_value_pct": 8.7, "p2tr_value_pct": 0.75,
                                                                                    "inscription_related_utxos_pct_of_set": 29.6, "inscription_related_p2tr_pct_of_inscription_related": 72.86, "note": "published for 2025-04-14 only; not applied to today's counts"},
           "not_a_forecast": "These figures are a model of block-space need under stated assumptions. They are not a forecast of whether, when or by whom coins would be migrated.",
           "p2pk_reconciliation": "%s P2PK UTXOs is every unspent P2PK output on the whole chain by script type (mainnet.observer counts); %s is the spendable slice of the WATAM ledger (created in blocks 0-277,999, 2009-2013) used in scenario a, so the two differ by scope, not by error." % (format(now["p2pk"], ","), format(LEDGER_SLICE, ",")),
           "assumptions": ["classical ECDSA/Schnorr spends into one P2MR (BIP-360 draft) output each; typical signature lengths from model.py", "P2SH and P2WSH spend shapes are unknown from counts alone: P2SH is shown as P2SH-P2WPKH and, separately, as an ILLUSTRATIVE 2-of-3 legacy multisig (not an upper bound); P2WSH is an illustrative 2-of-3 multisig; P2PKH uses compressed keys in every headline case and the uncompressed-key effect is a separate sensitivity; the multisig types have small validation samples",
                         "P2TR counted as key-path spends; script-path spends and the large number of inscription dust outputs make this uncertain",
                         "blocks at 4,000,000 WU, no other traffic, 144 blocks/day; packed variant is a block-space lower bound that ignores who owns the inputs"]}
    json.dump(res, open(RES + "scenario_e.json", "w"), indent=1, sort_keys=True)
    print("scenario_e.json written")


if __name__ == "__main__":
    main()
