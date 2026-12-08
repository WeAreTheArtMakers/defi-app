"""Evidence for "Published Bitcoin reserves: are the keys still hidden?" (task TREASURY-Q-1208).
For each organisation in entities.json (source_kind page, or wallet_json = the mempool-enterprise wallet widget feed): fetch its own published address source live, extract the addresses (checksum-validated), require the set
to equal the recorded list (unless --refresh-list), classify every address with quantum-assessment-2026-12/assessment.py (btc_row, imported, not
copied), cross-check balance and spent-output count against a second Esplora operator, pin one Bitcoin block (tip hash identical on both operators
before and after), and compute totals in integer satoshis.
usage: ../pqc-2026-12/.venv/bin/python evidence.py [--refresh-list]"""
from __future__ import annotations
import hashlib, html, json, re, sys, time, urllib.error, urllib.request
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "quantum-assessment-2026-12"))
import assessment as A  # noqa: E402  (btc_row = the state logic of the paid assessment)

METHOD = "treasury-quantum/1.0"
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def b58check(a):
    n = 0
    for ch in a:
        if ch not in B58: return False
        n = n * 58 + B58.index(ch)
    pad = len(a) - len(a.lstrip("1"))
    raw = (b"\0" * pad + n.to_bytes((n.bit_length() + 7) // 8, "big")) if n else b"\0" * pad
    return len(raw) == 25 and hashlib.sha256(hashlib.sha256(raw[:-4]).digest()).digest()[:4] == raw[-4:] and a[0] in "13"


def bech32check(a):
    if a != a.lower() or not a.startswith("bc1") or any(c not in BECH for c in a[3:]): return False
    def pm(v):
        g = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3]; c = 1
        for x in v:
            b = c >> 25; c = (c & 0x1ffffff) << 5 ^ x
            for i in range(5): c ^= g[i] if (b >> i) & 1 else 0
        return c
    # hrp "bc" expanded (high bits, 0, low bits) + data incl. checksum
    v = [3, 3, 0, 2, 3] + [BECH.index(c) for c in a[3:]]
    r = pm(v)
    return r in (1, 0x2bc830a3) and len(a) in (42, 62)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 watam-research/treasury"})
    try:
        with A.OPENER.open(req, timeout=30) as r:
            return r.read()
    except urllib.error.URLError as ex:
        # some official hosts (bitcoin.gob.sv) omit their intermediate certificate: Python cannot build the chain, the system TLS stack (curl) can.
        # Certificate verification stays ON; there is no -k.
        if "CERTIFICATE_VERIFY_FAILED" not in str(ex): raise
        import subprocess
        p = subprocess.run(["curl", "-sSf", "--max-time", "30", "-A", "Mozilla/5.0 watam-research/treasury", url], capture_output=True)
        if p.returncode: raise SystemExit(f"FAIL: cannot fetch {url} with verified TLS: {p.stderr.decode()[:200]}")
        return p.stdout


def visible(raw):
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", raw.decode("utf-8", "replace"), flags=re.S | re.I)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", "\n", s)))


def page_addresses(text):
    toks = set(re.findall(r"[A-Za-z0-9]+", text))
    return sorted(t for t in toks if A.BTC_RE.match(t) and (b58check(t) if t[0] in "13" else bech32check(t)))


def num(s): return Fraction(s.replace(",", ""))


def parse_company_page(text):
    t = re.sub(r"\s+", " ", text)
    m1 = re.search(r"Observed ([A-Z][a-z]+ \d{1,2}, \d{4}), (\d{2}:\d{2}) UTC at block ([\d,]+)", t)
    m2 = re.search(r"([\d,]+\.\d{8}) BTC, confirmed", t)
    m3 = re.search(r"The company reported ([\d,]+) BTC held at ([A-Z][a-z]+ \d{1,2}, \d{4}) \( ?Q3 2026 Form 10-Q", t)
    m4 = re.search(r"not the reported total, not a reconciliation and not an audit", t)
    if not (m1 and m2 and m3 and m4): raise SystemExit("company page layout changed: observed/total/10-Q lines not found")
    return {"observed_line": m1.group(0), "observed_block": int(m1.group(3).replace(",", "")), "stated_onchain_total_btc": float(num(m2.group(1))),
            "stated_onchain_total_text": m2.group(0), "reported_10q_btc": int(m3.group(1).replace(",", "")), "reported_10q_date_text": m3.group(2),
            "reported_10q_text": m3.group(0), "not_reconciled_text": "it is not the reported total, not a reconciliation and not an audit"}


def get(base, path):
    for n in range(7):
        try:
            with A.OPENER.open(urllib.request.Request(base + path, headers={"User-Agent": "watam-research/treasury"}), timeout=20) as r:
                b = r.read()
            time.sleep(0.25)
            return json.loads(b) if b[:1] in b"[{" else b.decode().strip()
        except urllib.error.HTTPError as ex:
            if ex.code not in (429, 500, 502, 503, 504) or n == 6: raise
            time.sleep(4 * 2 ** n)


def tips():
    return {b: (int(get(b, "/blocks/tip/height")), get(b, "/blocks/tip/hash")) for b in A.ESPLORA[:2]}


def second_view(a, primary):
    base = next(b for b in A.ESPLORA[:2] if b != primary)
    d = get(base, f"/address/{a}")
    cs, ms = d["chain_stats"], d["mempool_stats"]
    return base, cs["funded_txo_sum"] - cs["spent_txo_sum"] + ms["funded_txo_sum"] - ms["spent_txo_sum"], cs["spent_txo_count"] + ms["spent_txo_count"]


def utxos(base, a):
    return sorted((u["txid"], u["vout"], u["value"]) for u in get(base, f"/address/{a}/utxo"))


def received(base, a, stats_funded_count, stats_funded_sum):
    """Every output ever received by the address (confirmed chain), read from one operator; count and sum must equal the operator's own funded totals."""
    outs, seen, last = [], set(), None
    while True:
        page = get(base, f"/address/{a}/txs/chain" + (f"/{last}" if last else ""))
        if not page: break
        for tx in page:
            if tx["txid"] in seen: continue
            seen.add(tx["txid"])
            outs += [(v["value"], tx["status"]["block_height"], tx["status"]["block_time"], tx["txid"], i) for i, v in enumerate(tx["vout"]) if v.get("scriptpubkey_address") == a]
        last = page[-1]["txid"]
        if len(page) < 25: break
    if len(outs) != stats_funded_count or sum(x[0] for x in outs) != stats_funded_sum:
        raise RuntimeError(f"received outputs of {a} do not match funded totals: {len(outs)}/{sum(x[0] for x in outs)} vs {stats_funded_count}/{stats_funded_sum}")
    return outs


def policy_read(a, primary, balance, limit_sats):
    """Unspent outputs of an address holding at least the limit, read from both operators (must be identical)."""
    other = next(b for b in A.ESPLORA[:2] if b != primary)
    u1, u2 = utxos(primary, a), utxos(other, a)
    if u1 != u2: raise RuntimeError("utxo sets differ between operators for " + a)
    if sum(v for _, _, v in u1) != balance: raise RuntimeError("utxo sum != balance for " + a)
    vals = sorted((v for _, _, v in u1), reverse=True)
    largest, rest = vals[0], vals[1:]
    return {"limit_sats": limit_sats, "unspent_outputs": len(vals), "largest_output_sats": largest, "largest_equals_limit": largest == limit_sats,
            "other_outputs_sats": sum(rest), "other_outputs_count": len(rest), "outputs_read_from": [primary, other]}


def classify(addrs, limits=None):
    limits = limits or {}
    for attempt in range(4):
        t0 = tips()
        if len({v for v in t0.values()}) != 1: time.sleep(5); continue
        rows = []
        for a in addrs:
            r = A.btc_row(a, 0.0)
            base, bal2, sp2 = second_view(a, r["source"])
            if (r["balance_sats"], r["spent_outputs"]) != (bal2, sp2):
                rows = None; break
            pol, recv = None, None
            if a in limits:
                cs = get(r["source"], f"/address/{a}")
                if cs["mempool_stats"]["tx_count"]: raise SystemExit("FAIL: unconfirmed transactions on " + a)
                recv = received(r["source"], a, cs["chain_stats"]["funded_txo_count"], cs["chain_stats"]["funded_txo_sum"])
                if r["balance_sats"] >= limits[a]:
                    pol = policy_read(a, r["source"], r["balance_sats"], limits[a])
                    if not r["spent_outputs"] and pol["unspent_outputs"] != r["received_outputs"]:
                        raise SystemExit("FAIL: unspent output count != received outputs for never-spent " + a)
            rows.append({"limit_check": pol, "has_limit_check": pol is not None, "received_above_limit": [{"n": str(k + 1), "sats": x[0], "btc": x[0] / 1e8, "height": x[1], "time": x[2], "txid": x[3], "vout": x[4]} for k, x in enumerate(sorted((y for y in recv if y[0] > limits[a]), key=lambda y: -y[0]))] if recv else None, "received_largest_output_sats": max(x[0] for x in recv) if recv else None, "received_largest_output_height": max(recv)[1] if recv else None, "received_largest_output_time": max(recv)[2] if recv else None, "received_first_height": min(x[1] for x in recv) if recv else None, "received_first_time": min(x[2] for x in recv) if recv else None, "received_outputs_read": len(recv) if recv is not None else None, "address": r["address"], "type": r["type"], "balance_sats": r["balance_sats"], "balance_btc": r["balance_sats"] / 1e8,
                         "received_outputs": r["received_outputs"], "spent_outputs": r["spent_outputs"], "state": r["state"], "why": r["why"],
                         "source": r["source"], "crosscheck_source": base, "crosscheck_balance_sats": bal2, "crosscheck_spent_outputs": sp2})
        t1 = tips()
        if rows is not None and t0 == t1 and len(set(t0.values())) == 1:
            h, hs = next(iter(t0.values()))
            return rows, {"height": h, "hash": hs, "operators": list(t0)}
        time.sleep(5)
    raise SystemExit("FAIL: operators disagree on balances/spent outputs or the tip moved on every attempt (4 tries); nothing written")


def pct(n, d): return float(round(Fraction(n * 100, d), 6)) if d else 0.0


def read_source(e):
    """Fetch the organisation's own published address source; return (raw, fetched_at, addresses, extra)."""
    raw = fetch(e["source_url"]); fetched = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if e.get("source_kind") == "wallet_json":
        d = json.loads(raw)
        bad = [k for k, v in d.items() if v.get("address") != k or not (b58check(k) if k[0] in "13" else bech32check(k))]
        if bad: raise SystemExit(f"FAIL: {e['id']} wallet feed has keys that are not valid addresses / do not match: {bad}")
        return raw, fetched, sorted(d), {}
    text = visible(raw)
    return raw, fetched, page_addresses(text), {"company_page": parse_company_page(text)}


def check_quote(st):
    """The office's post, read through a public mirror of X (x.com itself is not fetchable): every listed phrase must be present."""
    if not st.get("mirror_url"): return None
    raw = fetch(st["mirror_url"]); d = json.loads(raw)["tweet"]
    txt = re.sub(r"\s+", " ", d["text"])
    missing = [q for q in st["mirror_phrases"] if q not in txt]
    if missing: raise SystemExit(f"FAIL: post text no longer contains {missing}")
    return {"mirror_url": st["mirror_url"], "post_created_at": d["created_at"], "sha256": hashlib.sha256(raw).hexdigest(), "phrases_found": st["mirror_phrases"]}


def main(argv):
    ents = json.loads((HERE / "entities.json").read_text())
    srcs, limits = {}, {}
    for e in ents:
        raw, fetched, found, extra = read_source(e)
        if found != sorted(e["addresses"]):
            if "--refresh-list" in argv:
                e["addresses"] = found; (HERE / "entities.json").write_text(json.dumps(ents, indent=1)); print("address list refreshed:", e["id"], len(found))
            else:
                raise SystemExit(f"FAIL: {e['id']} address list changed on the live source. added={sorted(set(found)-set(e['addresses']))} removed={sorted(set(e['addresses'])-set(found))}; review then rerun with --refresh-list")
        srcs[e["id"]] = (raw, fetched, found, extra)
        if e.get("policy"):
            for a in found: limits[a] = e["policy"]["limit_btc"] * 10**8
    allrows, blocks = classify(sorted({a for v in srcs.values() for a in v[2]}), limits)
    byaddr = {r["address"]: r for r in allrows}
    out_e = []
    for e in ents:
        raw, fetched, found, extra = srcs[e["id"]]
        rows = [dict(byaddr[a]) for a in found]
        tot = {s: sum(r["balance_sats"] for r in rows if r["state"] == s) for s in ("hidden", "exposed", "exposed (empty)", "unused")}
        total = sum(r["balance_sats"] for r in rows)
        cnt = {s: sum(1 for r in rows if r["state"] == s) for s in tot}
        st = e["statement"]
        for r in rows:
            r["state_key"] = r["state"].replace(" (empty)", "_empty")
            if not r["has_limit_check"]: r.pop("limit_check")
        o = {"id": e["id"], "name": e["name"], "type": e["type"],
             "source": {"url": e["source_url"], "kind": e.get("source_kind", "page"), "fetched_at": fetched, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "note": e["source_note"],
                        "addresses_found": len(found), **extra},
             "statement": {k: v for k, v in st.items() if k not in ("url", "release_url", "mirror_phrases", "mirror_url")} | {"report_url": st["url"], "release_url": st["release_url"]},
             "addresses": rows,
             "totals": {"addresses": len(rows), "total_sats": total, "total_btc": total / 1e8,
                        "hidden_sats": tot["hidden"], "hidden_btc": tot["hidden"] / 1e8, "hidden_addresses": cnt["hidden"],
                        "exposed_sats": tot["exposed"], "exposed_btc": tot["exposed"] / 1e8, "exposed_addresses": cnt["exposed"],
                        "exposed_empty_addresses": cnt["exposed (empty)"], "unused_addresses": cnt["unused"],
                        "holding_addresses": sum(1 for r in rows if r["balance_sats"] > 0)},
             "exposed_share_pct": pct(tot["exposed"], total), "hidden_share_pct": pct(tot["hidden"], total)}
        q = check_quote(st)
        if q: o["statement"]["post_check"] = q
        if "stated_btc" in st:
            sb = st["stated_btc"] * 10**8; tolsats = st["tolerance_btc"] * 10**8; diff = tot["exposed"] - sb
            cp = extra["company_page"]
            o["statement_check"] = {"rule": f"consistent if the on-chain exposed balance is within +/-{st['tolerance_btc']} BTC of the stated {st['stated_btc']} BTC "
                                        "(the statement says 'approximately 88 BTC' and was made on 3 December; the on-chain read is later)",
                                "difference_sats": diff, "difference_btc": diff / 1e8, "tolerance_sats": tolsats, "consistent": abs(diff) <= tolsats,
                                "company_page_total_minus_ours_sats": int(cp["stated_onchain_total_btc"] * 10**8 + Fraction(1, 2)) - total}
        if e.get("policy"):
            p = e["policy"]; lim = p["limit_btc"] * 10**8
            pc = o["statement"]["post_check"]; from email.utils import parsedate_to_datetime
            _d = parsedate_to_datetime(pc["post_created_at"]); post_unix = int(_d.timestamp()); post_utc = _d.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
            near = [r for r in rows if r["has_limit_check"]]
            groups = {}
            for r in near:
                c = r["limit_check"]
                if c["other_outputs_count"]: groups.setdefault((c["other_outputs_sats"], c["other_outputs_count"]), []).append(r["address"])
            o["policy"] = {"limit_btc": p["limit_btc"], "limit_sats": lim, "rule": p["rule"],
                           "addresses_read": sum(1 for r in rows if r["received_outputs_read"] is not None),
                           "received_outputs_read": sum(r["received_outputs_read"] or 0 for r in rows),
                           "max_received_output_sats": max(r["received_largest_output_sats"] for r in rows),
                           "addresses_with_output_above_limit": sum(1 for r in rows if r["received_above_limit"]),
                           "outputs_above_limit": sum(len(r["received_above_limit"]) for r in rows),
                           "outputs_above_limit_before_post": sum(1 for r in rows for x in r["received_above_limit"] if x["time"] < post_unix),
                           "post_time_unix": post_unix, "post_time_utc": post_utc,
                           
                           "other_addresses_first_received_before_post": sum(1 for r in rows if not r["received_above_limit"] and r["received_first_time"] < post_unix),
                           "other_addresses_earliest_first_received_unix": min(r["received_first_time"] for r in rows if not r["received_above_limit"]),
                           "other_addresses_earliest_first_received_height": min((r["received_first_time"], r["received_first_height"]) for r in rows if not r["received_above_limit"])[1],
                           "addresses_holding_limit_or_more": len(near),
                           "largest_output_equals_limit": sum(1 for r in near if r["limit_check"]["largest_equals_limit"]),
                           "addresses_with_extra_outputs": sum(len(v) for v in groups.values()),
                           "largest_balance_btc": max(r["balance_sats"] for r in rows) / 1e8,
                           "extra_output_groups": [{"group": f"{sats}x{n}", "other_outputs_sats": sats, "other_outputs_count": n, "addresses": len(v)}
                                                   for (sats, n), v in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))]}
        out_e.append(o)
    ev = {"module": "watam-treasury-quantum/1", "method": METHOD, "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
          "blocks": {"bitcoin": blocks}, "unit": "satoshi (integer) and BTC = sats / 1e8; shares computed from sats",
          "summary": {"entities": len(out_e), "smallest_entity_addresses": min(x["totals"]["addresses"] for x in out_e)}, "entities": out_e}
    (HERE / "evidence.json").write_text(json.dumps(ev, indent=1))
    for x in out_e:
        t = x["totals"]; print(x["id"], "block", blocks["height"], "addresses", t["addresses"], "hidden", t["hidden_sats"], "exposed", t["exposed_sats"], "hidden%", x["hidden_share_pct"],
              "consistent", x.get("statement_check", {}).get("consistent"), "policy", x.get("policy"))


if __name__ == "__main__":
    main(sys.argv[1:])
