"""Evidence for "Published Bitcoin reserves: are the keys still hidden?" (task TREASURY-Q-1208).
For each organisation in entities.json: fetch its own published address page live, extract the addresses (checksum-validated), require the set
to equal the recorded list (unless --refresh-list), classify every address with quantum-assessment-2026-12/assessment.py (btc_row, imported, not
copied), cross-check balance and spent-output count against a second Esplora operator, pin one Bitcoin block (tip hash identical on both operators
before and after), and compute totals in integer satoshis.
usage: ../pqc-2026-12/.venv/bin/python evidence.py [--refresh-list]"""
from __future__ import annotations
import hashlib, html, json, re, sys, time, urllib.request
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
    with A.OPENER.open(req, timeout=30) as r:
        return r.read()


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
    with A.OPENER.open(urllib.request.Request(base + path, headers={"User-Agent": "watam-research/treasury"}), timeout=20) as r:
        b = r.read()
    return json.loads(b) if b[:1] in b"[{" else b.decode().strip()


def tips():
    return {b: (int(get(b, "/blocks/tip/height")), get(b, "/blocks/tip/hash")) for b in A.ESPLORA[:2]}


def second_view(a, primary):
    base = next(b for b in A.ESPLORA[:2] if b != primary)
    d = get(base, f"/address/{a}")
    cs, ms = d["chain_stats"], d["mempool_stats"]
    return base, cs["funded_txo_sum"] - cs["spent_txo_sum"] + ms["funded_txo_sum"] - ms["spent_txo_sum"], cs["spent_txo_count"] + ms["spent_txo_count"]


def classify(addrs):
    for attempt in range(4):
        t0 = tips()
        if len({v for v in t0.values()}) != 1: time.sleep(5); continue
        rows = []
        for a in addrs:
            r = A.btc_row(a, 0.0)
            base, bal2, sp2 = second_view(a, r["source"])
            if (r["balance_sats"], r["spent_outputs"]) != (bal2, sp2):
                rows = None; break
            rows.append({"address": r["address"], "type": r["type"], "balance_sats": r["balance_sats"], "balance_btc": r["balance_sats"] / 1e8,
                         "received_outputs": r["received_outputs"], "spent_outputs": r["spent_outputs"], "state": r["state"], "why": r["why"],
                         "source": r["source"], "crosscheck_source": base, "crosscheck_balance_sats": bal2, "crosscheck_spent_outputs": sp2})
        t1 = tips()
        if rows is not None and t0 == t1 and len(set(t0.values())) == 1:
            h, hs = next(iter(t0.values()))
            return rows, {"height": h, "hash": hs, "operators": list(t0)}
        time.sleep(5)
    raise SystemExit("FAIL: operators disagree on balances/spent outputs or the tip moved on every attempt (4 tries); nothing written")


def pct(n, d): return float(round(Fraction(n * 100, d), 6)) if d else 0.0


def main(argv):
    ents = json.loads((HERE / "entities.json").read_text())
    out_e = []
    blocks = None
    for e in ents:
        raw = fetch(e["source_url"]); fetched = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        text = visible(raw)
        found = page_addresses(text)
        if found != sorted(e["addresses"]):
            if "--refresh-list" in argv:
                e["addresses"] = found; (HERE / "entities.json").write_text(json.dumps(ents, indent=1)); print("address list refreshed:", len(found))
            else:
                raise SystemExit(f"FAIL: {e['id']} address list changed on the live page. added={sorted(set(found)-set(e['addresses']))} removed={sorted(set(e['addresses'])-set(found))}; review then rerun with --refresh-list")
        cp = parse_company_page(text)
        rows, blk = classify(found)
        blocks = blk
        tot = {s: sum(r["balance_sats"] for r in rows if r["state"] == s) for s in ("hidden", "exposed", "exposed (empty)", "unused")}
        total = sum(r["balance_sats"] for r in rows)
        cnt = {s: sum(1 for r in rows if r["state"] == s) for s in tot}
        st = e["statement"]; sb = st["stated_btc"] * 10**8; tolsats = st["tolerance_btc"] * 10**8
        diff = tot["exposed"] - sb
        for r in rows: r["state_key"] = r["state"].replace(" (empty)", "_empty")
        out_e.append({
            "id": e["id"], "name": e["name"], "type": e["type"],
            "source": {"url": e["source_url"], "fetched_at": fetched, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "note": e["source_note"],
                       "addresses_found": len(found), "company_page": cp},
            "statement": {"date": st["date"], "kind": st["kind"], "text": st["text"], "report_url": st["url"], "release_url": st["release_url"], "note": st["note"],
                          "stated_btc": st["stated_btc"], "tolerance_btc": st["tolerance_btc"]},
            "addresses": rows,
            "totals": {"addresses": len(rows), "total_sats": total, "total_btc": total / 1e8,
                       "hidden_sats": tot["hidden"], "hidden_btc": tot["hidden"] / 1e8, "hidden_addresses": cnt["hidden"],
                       "exposed_sats": tot["exposed"], "exposed_btc": tot["exposed"] / 1e8, "exposed_addresses": cnt["exposed"],
                       "exposed_empty_addresses": cnt["exposed (empty)"], "unused_addresses": cnt["unused"],
                       "holding_addresses": sum(1 for r in rows if r["balance_sats"] > 0)},
            "exposed_share_pct": pct(tot["exposed"], total), "hidden_share_pct": pct(tot["hidden"], total),
            "statement_check": {"rule": f"consistent if the on-chain exposed balance is within +/-{st['tolerance_btc']} BTC of the stated {st['stated_btc']} BTC "
                                        "(the statement says 'approximately 88 BTC' and was made on 3 December; the on-chain read is later)",
                                "difference_sats": diff, "difference_btc": diff / 1e8, "tolerance_sats": tolsats, "consistent": abs(diff) <= tolsats,
                                "company_page_total_minus_ours_sats": int(cp["stated_onchain_total_btc"] * 10**8 + Fraction(1, 2)) - total},
        })
    ev = {"module": "watam-treasury-quantum/1", "method": METHOD, "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
          "blocks": {"bitcoin": blocks}, "unit": "satoshi (integer) and BTC = sats / 1e8; shares computed from sats",
          "summary": {"entities": len(out_e), "smallest_entity_addresses": min(x["totals"]["addresses"] for x in out_e)}, "entities": out_e}
    (HERE / "evidence.json").write_text(json.dumps(ev, indent=1))
    for x in out_e:
        t = x["totals"]; print(x["id"], "block", blocks["height"], "hidden", t["hidden_sats"], "exposed", t["exposed_sats"], "share%", x["exposed_share_pct"], "consistent", x["statement_check"]["consistent"])


if __name__ == "__main__":
    main(sys.argv[1:])
