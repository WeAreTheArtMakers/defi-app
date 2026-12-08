"""PQM-1208 step 3: scenarios. EVERYTHING here is MODEL output (assumptions stated), not observation.
Inputs: P2PK ledger (read-only), sources.json (signature sizes from primary sources), model.py.
Writes results/scenario_a.json, scenario_b.json, scenario_c.json, scenario_d.json.
"""
import json, os, sqlite3, math, collections, datetime
import model

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results")
LEDGER = os.environ.get("PQM_P2PK_LEDGER", os.path.join(HERE, "..", "p2pk-ledger-2026-12", "ledger.sqlite"))   # WATAM P2PK ledger (not distributed)
AS_OF = "2026-12-08"          # fixed reference date for dormancy (research run date)
MAX_STD_TX_WU = 400_000       # Bitcoin Core standardness limit (policy, not consensus)
BLOCKS_PER_DAY = 144          # 600 s average
FEERATES = [1, 10, 50]
SHARES = [1.0, 0.25, 0.10]
SRC = json.load(open(os.path.join(HERE, "sources.json")))
SIZE = {k: v["bytes"] for k, v in SRC["sizes"].items()}


def db():
    return sqlite3.connect(f"file:{LEDGER}?mode=ro", uri=True)


def dump(name, obj):
    json.dump(obj, open(os.path.join(RES, name), "w"), indent=1, sort_keys=True)


def spendable_rows():
    return db().execute("select txid,vout,height,ts,sats,pubkey,key_fmt from outs where status='unspent' "
                        "and key_fmt in ('compressed','uncompressed','hybrid') order by txid,vout").fetchall()


def block_stats(total_wu, ntx):
    out = {"txs": ntx, "weight_wu": total_wu, "vbytes": math.ceil(total_wu / 4)}
    out["full_blocks_4MWU"] = round(total_wu / model.BLOCK_WU, 3)
    out["blocks_ceil"] = math.ceil(total_wu / model.BLOCK_WU)
    out["days_by_block_space_share"] = {f"{int(s*100)}%": round(total_wu / (model.BLOCK_WU * s) / BLOCKS_PER_DAY, 2) for s in SHARES}
    out["fees_btc_by_feerate_sat_per_vb"] = {str(r): round(math.ceil(total_wu / 4) * r / 1e8, 4) for r in FEERATES}
    return out


def scenario_a():
    rows = spendable_rows()
    n = len(rows)
    per_key = collections.Counter(r[5] for r in rows)
    k_hist = collections.Counter(per_key.values())
    c = db()
    excl = {st: c.execute("select count(*),coalesce(sum(sats),0) from outs where status=?", (st,)).fetchone() for st in ("unverified", "unspendable")}
    excl_rows = c.execute("select status,txid,vout,sats,status_reason from outs where status in ('unverified','unspendable') order by status,txid").fetchall()
    chk = c.execute("select min(checked_at),max(checked_at) from outs where status='unspent'").fetchone()
    wave = c.execute("select count(*),sum(sats),min(spent_height),max(spent_height),max(checked_at) from outs where status='spent' and spent_height>=978000").fetchone()
    res = {"label": "MODEL (not observation)",
           "scope_statement": "ONLY the unspent P2PK outputs created in blocks 0-277,999 (2009-2013) per the WATAM P2PK ledger. NOT covered: P2TR outputs (key always public), "
                              "reused or already-spent-from P2PKH/P2WPKH/P2SH addresses, P2PK outputs created after block 277,999, and any other output class. A whole exposed-UTXO migration is larger.",
           "ledger": "p2pk-ledger-2026-12/ledger.sqlite (status='unspent', created blocks 0-277,999)",
           "ledger_basis": {"unspent_status_checked_utc_min": chk[0], "unspent_status_checked_utc_max": chk[1],
                            "source": "two Electrum servers in agreement (2026-12-04), then Movement Watch spends applied",
                            "watch_spends_applied": {"outputs": wave[0], "sats": wave[1], "first_spent_height": wave[2], "last_spent_height": wave[3], "last_applied_utc": wave[4]}},
           "population": {"spendable_unspent_outputs": n, "sats": sum(r[4] for r in rows),
                          "by_key_fmt": dict(collections.Counter(r[6] for r in rows)), "distinct_pubkey_strings": len(per_key),
                          "outputs_per_key_histogram": {str(k): v for k, v in sorted(k_hist.items())},
                          "max_outputs_per_key": max(per_key.values()),
                          "excluded_nonstandard_unspent": c.execute("select count(*),coalesce(sum(sats),0) from outs where status='unspent' and key_fmt='nonstandard'").fetchone(),
                          "excluded_unverified": {"outputs": excl["unverified"][0], "sats": excl["unverified"][1]},
                          "excluded_unspendable": {"outputs": excl["unspendable"][0], "sats": excl["unspendable"][1]},
                          "excluded_rows": [{"status": r[0], "txid": r[1], "vout": r[2], "sats": r[3], "reason": r[4]} for r in excl_rows],
                          "note": "key format does not change the SPENDING size of a P2PK input (scriptSig = one signature push); "
                                  "distinct keys are counted on the pubkey string (a compressed and an uncompressed form of one key count as two)."},
           "exposure_class": "P2PK outputs show their public key in the output script itself: LONG exposure. Spending them reveals nothing new, so there is no mempool front-running (short-exposure) window specific to them. "
                             "Once a cryptographically relevant quantum computer exists, an attacker could derive these keys at any time; the migration must be confirmed before that. "
                             "Short-exposure risk applies to hash-protected outputs (P2PKH, P2WPKH, P2SH, ...) at the moment they are spent and reveal the key in the mempool.",
           "assumptions": ["migrating spend uses a CLASSICAL ECDSA signature (it must confirm before a quantum adversary exists); the PQ signature size does not enter this step",
                           "target output P2MR (BIP-360 draft) 34 B scriptPubKey, one output per migration tx; P2TR/P2WPKH differ by <=12 B per tx",
                           "blocks counted at the full 4,000,000 WU with no coinbase/other-traffic reservation; 144 blocks/day",
                           "tx limited to %d WU (Bitcoin Core standardness)" % MAX_STD_TX_WU]}
    var = {}
    for mode in ("min", "typical", "max"):
        one = model.tx_size([{"type": "p2pk"}], ["p2mr"], mode)["weight"]
        # one tx per output
        v1 = block_stats(one * n, n)
        # one tx per key (split at the standardness limit)
        in_w = model.input_size({"type": "p2pk"}, mode)[0] * 4
        base_w = model.tx_size([], ["p2mr"], mode)["weight"]
        maxin = (MAX_STD_TX_WU - base_w) // in_w
        tot, ntx = 0, 0
        for k in per_key.values():
            for chunk in [maxin] * (k // maxin) + ([k % maxin] if k % maxin else []):
                tot += model.tx_size([{"type": "p2pk"}] * chunk, ["p2mr"], mode)["weight"]; ntx += 1
        v2 = block_stats(tot, ntx)
        # fully packed: every tx filled to the limit, any keys (lower bound)
        full, rem = divmod(n, maxin)
        tot3 = full * model.tx_size([{"type": "p2pk"}] * maxin, ["p2mr"], mode)["weight"] + (model.tx_size([{"type": "p2pk"}] * rem, ["p2mr"], mode)["weight"] if rem else 0)
        v3 = block_stats(tot3, full + (1 if rem else 0))
        var[mode] = {"ecdsa_sig_bytes_incl_sighash": model.ECDSA_SIG[mode], "input_vbytes": in_w / 4, "max_inputs_per_tx": maxin,
                     "one_tx_per_output": v1, "one_tx_per_key": v2, "packed_to_standard_limit_lower_bound": v3}
    res["variants_by_signature_length"] = var
    # economics: marginal cost of spending one P2PK output (typical) vs its value
    mv = model.input_size({"type": "p2pk"}, "typical")[0] / 1.0  # bytes == vbytes (no witness)
    res["economics"] = {"marginal_input_vbytes_typical": mv, "by_feerate_sat_per_vb": {}}
    for r in FEERATES:
        cost = mv * r
        un = [x for x in rows if x[4] <= cost]
        res["economics"]["by_feerate_sat_per_vb"][str(r)] = {"input_cost_sats": cost, "outputs_with_value_le_cost": len(un), "sats_in_those_outputs": sum(x[4] for x in un)}
    dump("scenario_a.json", res)
    return res


def pq_tx(S, P, depth=1, nin=1, nout=2):
    spec = {"type": "p2mr", "sig_len": S, "pk_len": P, "depth": depth}
    return model.tx_size([spec] * nin, ["p2mr"] * nout)


def scenario_b():
    schemes = [  # key -> (sig key, pk key or None, pk assumption)
        ("Schnorr (BIP-340, as leaf script)", "schnorr_sig", 32, "x-only key 32 B (BIP-360 example)"),
        ("SLH-DSA-SHA2-128s", "slh_dsa_128s_sig", "slh_dsa_128s_pk", "FIPS 205 Table 2 pk 32 B"),
        ("SHRINCS stateful, 1st signature", "shrincs_stateful_first", 32, "ASSUMPTION: 32 B commitment (not given in sources read)"),
        ("SHRINCS compact path", "shrincs_compact", 32, "ASSUMPTION: 32 B commitment (not given in sources read)"),
        ("Stateless hash-based candidate C1 (parameter-search post; not the SHRINCS fallback)", "shrincs_stateless_c1", 32, "ASSUMPTION: 32 B commitment"),
        ("SHRINCS stateless fallback, 2^32 budget (opcode post, Toy Proposal)", "shrincs_fallback_2_32", 32, "ASSUMPTION: 32 B commitment"),
        ("Optimized stateless SLH-DSA-style (opcode post, end of 'Optimizing the Fallback Path' chain, 2^40 budget; not the SHRINCS fallback)", "shrincs_optimized", 32, "ASSUMPTION: 32 B commitment"),
        ("ML-DSA-44", "ml_dsa_44_sig", "ml_dsa_44_pk", "FIPS 204 Table 2"),
        ("ML-DSA-65", "ml_dsa_65_sig", "ml_dsa_65_pk", "FIPS 204 Table 2"),
    ]
    rows = []
    for name, sk, pk, pnote in schemes:
        if sk not in SIZE:
            rows.append({"scheme": name, "status": "UNVERIFIED (size not in sources.json)"}); continue
        S = SIZE[sk]; P = pk if isinstance(pk, int) else SIZE[pk]
        t = pq_tx(S, P)
        rows.append({"key": sk, "scheme": name, "sig_bytes": S, "pk_or_commitment_bytes": P, "pk_note": pnote, "exceeds_520B_tapscript_stack_element_limit": max(S, P) > 520, "tx": "1 input (P2MR script path, depth 1) -> 2 P2MR outputs",
                     "weight_wu": t["weight"], "vbytes": t["vsize"], "tps": round(model.tps(t["weight"]), 3),
                     "tx_per_block": round(model.BLOCK_WU / t["weight"], 1),
                     "tps_depth_4": round(model.tps(pq_tx(S, P, 4)["weight"]), 3),
                     "tps_avg_shape_p2mr_layout": round(model.tps(shape_weight(2.27, 2.64, model.witness_bytes([S, model.push(P) + 1, 33]))), 3)})
    dump("scenario_b.json", {"label": "MODEL (not observation)", "assumptions": ["steady state: every tx is 1-input-2-output spending a P2MR output", "TPS = 4,000,000 / weight / 600 (full blocks, no other traffic)",
        "consensus details of PQ opcodes (sigops/validation weight) are NOT modelled",
        "BIP-342 keeps the 520-byte limit per stack element (initial stack and pushes): every row with exceeds_520B_tapscript_stack_element_limit=true needs a future consensus change; all PQ rows are size estimates under that assumption", "pk/commitment sits in the leaf script (committed in the output), so it is in the witness"], "rows": rows})


def shape_weight(nin, nout, in_wit_bytes, out_script=34, in_nonwit=41):
    """Fractional average-shape weight: 4*10 (version, counts, locktime) + 2 (marker/flag) + inputs + outputs."""
    return 40 + 2 + nin * (4 * in_nonwit + in_wit_bytes) + nout * 4 * (8 + 1 + out_script)


def scenario_c():
    NIN, NOUT = 2.27, 2.64   # Blockstream: 90-day average 2026-03-30 (transactionfee.info), op_checkshrincs post
    wb = model.witness_bytes
    items = [  # figure, published TPS, sig bytes, pk in witness bytes (or 0)
        ("Schnorr key path", 6.5, 64, 0, "p2tr", 0.05),
        ("SLH-DSA 2^64 budget (7,872 B as printed in the opcode post)", 0.36, 7872, 0, "sig", 0.005),
        ("SLH-DSA budget 2^40 (5,792 B)", 0.48, 5792, 0, "sig", 0.005),
        ("SPHINCS+ drop-in optimizations (5,060 B)", 0.54, 5060, 0, "sig", 0.005),
        ("further optimization (4,496 B)", 0.60, 4496, 0, "sig", 0.005),
        ("optimized stateless SLH-DSA-style chain end (3,896 B)", 0.69, 3896, 0, "sig", 0.005),
        ("SHRINCS compact path (580 B)", 3.0, 580, 0, "sig", 0.05),
        ("ML-DSA level 3 (ML-DSA-65: 3,309 B sig)", 0.5, 3309, 1952, "sig", 0.05),
    ]
    out = []
    for name, pub, S, PK, kind, tol in items:
        if kind == "p2tr":
            w_sigonly = wb([S])
        else:
            w_sigonly = wb([S] + ([PK] if PK else []))
        # our P2MR layout: sig, leaf script (push(P)+1), control block (depth 1)
        P = PK if PK else 32
        w_p2mr = wb([S, model.push(P) + 1, 33])
        a = model.tps(shape_weight(NIN, NOUT, w_sigonly)); b = model.tps(shape_weight(NIN, NOUT, w_p2mr))
        out.append({"key": name.split(" (")[0].lower().replace(" ", "_").replace("+", "plus").replace("^", ""), "figure": name, "published_tps": pub, "sig_bytes": S, "pk_bytes_in_witness_if_any": PK,
                    "tps_blockstream_assumptions_sig_in_witness": round(a, 3), "tps_our_p2mr_layout": round(b, 3), "tolerance_used": tol,
                    "matches_within_published_rounding": abs(a - pub) <= tol})
    dump("scenario_c.json", {"label": "MODEL cross-check vs Blockstream published figures", "tx_shape": {"avg_inputs": NIN, "avg_outputs": NOUT, "source": "op_checkshrincs post, Standard Candidates"},
        "method": "fractional average shape: weight = 42 + 2.27*(164 + witness) + 2.64*172; witness = count + length prefix + signature [+ public key]",
        "rows": out,
        "note": "Layouts are inferred by reproduction: the posts state only the 2.27/2.64 shape, not the witness layout."})


def scenario_d():
    con = db()
    cur = con.execute("select o.txid,o.vout,o.height,o.ts,o.sats,o.pubkey,o.key_fmt from outs o where o.status='unspent' and o.key_fmt in ('compressed','uncompressed','hybrid')")
    rows = cur.fetchall()
    last = {}
    for pk, st in con.execute("select pubkey, max(spent_time) from outs where status='spent' and spent_time is not null group by pubkey"):
        last[pk] = st
    asof = datetime.datetime.strptime(AS_OF, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp()
    yr = 365.25 * 86400
    def sz(s):
        b = s / 1e8
        return "a_<0.01 BTC" if b < 0.01 else "b_0.01-<1 BTC" if b < 1 else "c_1-<10 BTC" if b < 10 else "d_10-<50 BTC" if b < 50 else "e_exactly 50 BTC" if s == 5_000_000_000 else "f_>50 BTC" if s > 5_000_000_000 else "d_10-<50 BTC"
    cells = collections.defaultdict(lambda: [0, 0]); by_dorm = collections.defaultdict(lambda: [0, 0]); by_size = collections.defaultdict(lambda: [0, 0])
    keyvals = collections.Counter(); touched = 0
    for txid, vout, h, ts, sats, pk, fmt in rows:
        since = max(ts or 0, last.get(pk, 0)); touched += pk in last
        y = int((asof - since) / yr)
        dk = f"{y} full years" if y < 18 else "18+"
        for d in (cells[(dk, sz(sats))], by_dorm[dk], by_size[sz(sats)]):
            d[0] += 1; d[1] += sats
        keyvals[pk] += sats
    top = sorted(keyvals.values(), reverse=True)
    tot = sum(top)
    dump("scenario_d.json", {
        "label": "Descriptive statistics of the ledger (observation) - dormant, not 'lost': ownership and key availability are unknown; no attribution",
        "dormancy_reference_date": AS_OF, "population": "unspent P2PK outputs, ledger blocks 0-277,999 only (2009-2013), key_fmt compressed/uncompressed/hybrid",
        "dormancy_definition": "years from max(output creation time, last spend of any ledger output with the same public key string) to dormancy_reference_date; same-key spend history only covers P2PK outputs in this ledger",
        "outputs": len(rows), "sats": tot, "outputs_whose_key_has_a_ledger_spend": touched,
        "by_dormancy_years": {k: {"outputs": v[0], "sats": v[1]} for k, v in sorted(by_dorm.items(), key=lambda kv: int(kv[0].split()[0].rstrip('+')))},
        "by_size": {k: {"outputs": v[0], "sats": v[1]} for k, v in sorted(by_size.items())},
        "by_dormancy_and_size": {f"{a} | {b}": {"outputs": v[0], "sats": v[1]} for (a, b), v in sorted(cells.items())},
        "key_concentration": {"distinct_keys": len(top), "top10_keys_sats": sum(top[:10]), "top100_keys_sats": sum(top[:100]),
                              "top10_share_pct": round(100 * sum(top[:10]) / tot, 3), "top100_share_pct": round(100 * sum(top[:100]) / tot, 3)}})


if __name__ == "__main__":
    os.makedirs(RES, exist_ok=True)
    scenario_a(); scenario_b(); scenario_c(); scenario_d()
    print("scenarios written")
