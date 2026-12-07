"""Evidence for the research page on the 4 Dec 2026 liquidation cascade (task R-LIQ-20261204).
Reproducible: python3 evidence.py -> evidence.json. Method pre-registered by the Governor before depth results were seen; follows
research/home-claims-2026-12-07/evidence.py (liquidations deduped by venue+uid; peak fixed UTC quarter + best rolling 15 min; venue-matched
exchange books vs the same book's 06:00-20:00 UTC median; DEX exit-pool depth).
Sources: local ClickHouse defi_chain.cex_liquidations, cex_depth_samples, token_depth_hourly."""
import json, subprocess, datetime, statistics, os
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__))
def ch(q, fmt="JSONEachRow"):
    return subprocess.run(["docker", "exec", "defi-clickhouse", "clickhouse-client", "-q", q + " format " + fmt], capture_output=True, text=True, check=True).stdout
def rows(q): return [json.loads(l) for l in ch(q).splitlines()]
DAY = "2026-12-04"; EVENT_SLOT = "2026-12-04 22:55:00"; EVENT_HOUR = "2026-12-04 23:00:00"
B0, B1 = f"{DAY} 06:00:00", f"{DAY} 20:00:00"
LIQ = "(select * from defi_chain.cex_liquidations where venue in ('binance','bybit','okx') and ts >= toDateTime('{a}','UTC') and ts < toDateTime('{b}','UTC') limit 1 by venue, uid)"
ev = {"generated_by": "research/liquidation-cascade-2026-12-04/evidence.py", "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
      "constants": {"depth_band_pct": 2, "window_minutes": 15, "min_books_per_exchange": 8, "event_slot_utc": EVENT_SLOT, "event_hour_utc": EVENT_HOUR,
                    "baseline_window_utc": f"{B0} to {B1} (half-open)", "event_day": DAY}}

# ---------- 1. liquidations ----------
meta = rows("select toString(max(f)) first_ts_all_three, toString(min(l)) last_ts from (select venue, min(ts) f, max(ts) l from defi_chain.cex_liquidations where venue in ('binance','bybit','okx') group by venue)")[0]
ev["liq_record_first_ts_utc"] = meta["first_ts_all_three"]; ev["liq_record_last_ts_utc"] = meta["last_ts"]
ev["liq_record_first_date"] = meta["first_ts_all_three"][:10]  # first moment all three venues are in the record
ev["liq_all_feed_venues_peak_quarter_usd_m_context"] = round(rows("select sum(usd) usd from (select * from defi_chain.cex_liquidations where ts >= toDateTime('2026-12-04 22:45:00','UTC') and ts < toDateTime('2026-12-04 23:00:00','UTC') limit 1 by venue, uid)")[0]["usd"] / 1e6, 1)
ALL = LIQ.format(a="2000-01-01 00:00:00", b="2100-01-01 00:00:00")
quarters = rows(f"select toString(toStartOfFifteenMinutes(ts)) q, sum(usd) usd, count() n from {ALL} group by q order by usd desc limit 3")
pk, nx = quarters[0], quarters[1]
if pk["q"] != "2026-12-04 22:45:00": print("SURPRISE: peak quarter for the three venues is", pk)
ev["peak_quarter_utc_start"] = pk["q"]; ev["peak_quarter_usd"] = round(pk["usd"]); ev["peak_quarter_usd_m"] = round(pk["usd"] / 1e6, 1)
ev["peak_quarter_events"] = pk["n"]; ev["next_quarter_utc_start"] = nx["q"]; ev["next_quarter_usd_m"] = round(nx["usd"] / 1e6, 1)
ev["peak_quarter_is_largest_in_record"] = True
ev["peak_quarter_rank_second_usd_m"] = ev["next_quarter_usd_m"]
per = rows(f"select venue, sum(usd) usd, count() n from {ALL} where toStartOfFifteenMinutes(ts)=toDateTime('{pk['q']}','UTC') group by venue order by usd desc")
ev["peak_quarter_by_venue_usd_m"] = {p["venue"]: round(p["usd"] / 1e6, 1) for p in per}
ev["peak_quarter_by_venue_events"] = {p["venue"]: p["n"] for p in per}
ev["peak_quarter_by_venue"] = [{"venue": p["venue"], "usd_m": round(p["usd"] / 1e6, 1), "events": p["n"]} for p in per]
ev["venues_in_feed"] = sorted(p["venue"] for p in per)
days = {r["d"]: r for r in rows(f"select toString(toDate(ts)) d, sum(usd) usd, count() n from {ALL} where ts >= toDateTime('2026-12-03 00:00:00','UTC') and ts < toDateTime('2026-12-05 00:00:00','UTC') group by d order by d")}
ev["day_2026_12_03_usd_m"] = round(days["2026-12-03"]["usd"] / 1e6); ev["day_2026_12_04_usd_m"] = round(days["2026-12-04"]["usd"] / 1e6)
ev["day_2026_12_04_events"] = days["2026-12-04"]["n"]
# best rolling 15 minutes on 4 Dec, computed in Python from deduped events (independent of the quarter bucketing)
evs = [(int(a), 0.0 if b == "\\N" else float(b)) for a, b in (l.split("\t") for l in ch(f"select toUnixTimestamp64Milli(ts), usd from {LIQ.format(a='2026-12-04 00:00:00', b='2026-12-05 00:00:00')} order by ts", "TSV").splitlines())]
assert abs(sum(u for _, u in evs) - days["2026-12-04"]["usd"]) < 1
best, j, run = (0, None), 0, 0.0
for i, (t, u) in enumerate(evs):
    run += u
    while t - evs[j][0] >= 15 * 60 * 1000: run -= evs[j][1]; j += 1
    if run > best[0]: best = (run, evs[j][0])
ev["best_rolling_15min_usd_m"] = round(best[0] / 1e6, 1)
ev["best_rolling_15min_start_utc"] = datetime.datetime.fromtimestamp(best[1] / 1000, datetime.UTC).strftime("%Y-%m-%d %H:%M:%S")
# 3 Dec peak (context check; page does not use it unless clean)
q3 = rows(f"select toString(toStartOfFifteenMinutes(ts)) q, sum(usd) usd from {LIQ.format(a='2026-12-03 00:00:00', b='2026-12-04 00:00:00')} group by q order by usd desc limit 2")
ev["dec3_peak_quarter_utc_start"] = q3[0]["q"]; ev["dec3_peak_quarter_usd_m"] = round(q3[0]["usd"] / 1e6, 1); ev["dec3_second_quarter_usd_m"] = round(q3[1]["usd"] / 1e6, 1)

# ---------- 2. exchange books ----------
# path A: SQL
S = (f"(select token, venue, symbol, quote, slot, bid_usd_2, bid_floor_2, bid_levels, cap from defi_chain.cex_depth_samples where toDate(slot)='{DAY}' and status='ok' "
     "and bid_usd_2 is not null order by ver desc limit 1 by token, venue, symbol, quote, slot)")
M = (f"(select b.token token, b.venue venue, b.symbol symbol, b.quote quote, base, nbase, val, fl, atcap, bfl from (select token, venue, symbol, quote, medianExact(bid_usd_2) base, count() nbase, "
     f"max(bid_floor_2) bfl from {S} where slot >= toDateTime('{B0}','UTC') and slot < toDateTime('{B1}','UTC') group by token, venue, symbol, quote) b inner join "
     f"(select token, venue, symbol, quote, bid_usd_2 val, bid_floor_2 fl, (cap>0 and bid_levels>=cap) atcap from {S} where slot = toDateTime('{EVENT_SLOT}','UTC')) v "
     "on b.token=v.token and b.venue=v.venue and b.symbol=v.symbol and b.quote=v.quote where base > 0)")
tot = rows(f"select count() books, uniqExact(token) tokens, sum(base) base, sum(val) val, sum(fl) floor_books, sum(atcap) cap_books, min(nbase) min_nbase, "
           f"countIf(atcap or fl=1) either from {M}")[0]
tokk = rows(f"select token, sum(val)/sum(base) r from {M} group by token")
ven = rows(f"select venue, count() books, sum(val)/sum(base) kept, sum(fl) floor_books, sum(atcap) cap_books from {M} group by venue order by kept")
venall = rows(f"select venue, count() books from {M} group by venue")
# books with a baseline but no ok sample at the event slot
base_only = rows(f"select count() n from (select token, venue, symbol, quote from {S} where slot >= toDateTime('{B0}','UTC') and slot < toDateTime('{B1}','UTC') group by token, venue, symbol, quote having medianExact(bid_usd_2) > 0) b "
                 f"left anti join (select token, venue, symbol, quote from {S} where slot = toDateTime('{EVENT_SLOT}','UTC')) v on b.token=v.token and b.venue=v.venue and b.symbol=v.symbol and b.quote=v.quote")[0]["n"]
# path B: full scan in Python from raw rows (dedupe by max ver, quantile as ClickHouse picks sorted[n//2])
raw = ch(f"select token, venue, symbol, quote, toString(slot), ver, bid_usd_2, bid_floor_2, bid_levels, cap from defi_chain.cex_depth_samples where toDate(slot)='{DAY}' and status='ok' and bid_usd_2 is not null", "TSV").splitlines()
best_ver = {}
for l in raw:
    t, v, s, q, sl, ver, b, f, bl, cp = l.split("\t"); k = (t, v, s, q, sl)
    if k not in best_ver or int(ver) > best_ver[k][0]: best_ver[k] = (int(ver), float(b), int(f), int(bl), int(cp))
series = defaultdict(list); evrow = {}
for (t, v, s, q, sl), (ver, b, f, bl, cp) in best_ver.items():
    if B0 <= sl < B1: series[(t, v, s, q)].append(b)
    if sl == EVENT_SLOT: evrow[(t, v, s, q)] = (b, f, bl, cp)
mb = []
for k, xs in series.items():
    base = sorted(xs)[len(xs) // 2]
    if base > 0 and k in evrow: mb.append((k, base, evrow[k][0], evrow[k][1], evrow[k][2] >= evrow[k][3] > 0))
pyb, pyv = sum(x[1] for x in mb), sum(x[2] for x in mb)
assert len(mb) == int(tot["books"]) and abs(pyb - tot["base"]) < 1e-6 * pyb and abs(pyv - tot["val"]) < 1e-6 * pyv, ("SQL vs Python mismatch", len(mb), tot["books"], pyb, tot["base"], pyv, tot["val"])
assert sum(1 for x in mb if x[3]) == int(tot["floor_books"]) and sum(1 for x in mb if x[4]) == int(tot["cap_books"])
ev["cex_two_path_check"] = "SQL and full-scan Python agree on books, base sum, event sum, floor and cap counts"
ev["cex_books_matched"] = int(tot["books"]); ev["cex_tokens"] = int(tot["tokens"])
ev["cex_bid2_base_usd_m"] = round(tot["base"] / 1e6, 1); ev["cex_bid2_event_usd_m"] = round(tot["val"] / 1e6, 1)
ev["cex_bid2_change_pct"] = round((tot["val"] / tot["base"] - 1) * 100, 1); ev["cex_bid2_drop_pct"] = round(-ev["cex_bid2_change_pct"], 1)
ev["cex_bid2_kept_pct"] = round(tot["val"] / tot["base"] * 100, 1)
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
eb = sum(x[1] for x in mb if x[0][0].lower() == WETH); ev_ = sum(x[2] for x in mb if x[0][0].lower() == WETH)
ev["cex_eth_books"] = sum(1 for x in mb if x[0][0].lower() == WETH)
ev["cex_eth_share_of_baseline_pct"] = round(eb / pyb * 100, 1); ev["cex_eth_kept_pct"] = round(ev_ / eb * 100, 1)
ev["cex_non_eth_tokens"] = int(tot["tokens"]) - 1; ev["cex_non_eth_kept_pct"] = round((pyv - ev_) / (pyb - eb) * 100, 1)
ev["cex_eth_token_note"] = "ETH = the wrapped-ether token 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2 (all its matched books); non-ETH = every other matched token"
ev["cex_tokens_kept_under_half"] = sum(1 for t in tokk if t["r"] < 0.5)
ev["cex_books_floor_at_event"] = int(tot["floor_books"]); ev["cex_books_levels_at_cap_at_event"] = int(tot["cap_books"])
ev["cex_books_floor_or_cap_at_event"] = int(tot["either"]); ev["cex_books_baseline_had_floor_sample"] = int(rows(f"select sum(bfl) s from {M}")[0]["s"])
ev["cex_books_baseline_only_no_event_sample"] = int(base_only)
ev["cex_min_baseline_samples_per_book"] = int(tot["min_nbase"])
ev["cex_exchanges_total"] = len(venall); ev["cex_exchanges_ge8_books"] = sum(1 for v in ven if v["books"] >= 8)
ge8 = [v for v in ven if v["books"] >= 8]
ev["cex_exchange_kept_pct_min"] = round(ge8[0]["kept"] * 100); ev["cex_exchange_kept_pct_max"] = round(ge8[-1]["kept"] * 100)
ev["cex_exchange_min_name"] = ge8[0]["venue"]; ev["cex_exchange_max_name"] = ge8[-1]["venue"]
ev["cex_exchange_table"] = [{"venue": v["venue"], "books": int(v["books"]), "kept_pct": round(v["kept"] * 100), "floor_books": int(v["floor_books"]), "cap_books": int(v["cap_books"])} for v in ge8]
ev["cex_exchanges_under_30_books_n"] = sum(1 for v in ge8 if v["books"] < 30)
ev["cex_exchanges_under_8_books_n"] = len(ven) - len(ge8)
# context only: same combined measure at neighbouring slots (not part of the pre-registered answer)
ctx = {}
for slot in ["2026-12-04 21:55:00", "2026-12-04 22:40:00", "2026-12-04 22:55:00", "2026-12-04 23:10:00", "2026-12-04 23:55:00"]:
    r = rows(f"select count() books, sum(val)/sum(base) kept from (select b.token t, base, val from (select token, venue, symbol, quote, medianExact(bid_usd_2) base from {S} where slot >= toDateTime('{B0}','UTC') and slot < toDateTime('{B1}','UTC') group by token, venue, symbol, quote) b inner join (select token, venue, symbol, quote, bid_usd_2 val from {S} where slot = toDateTime('{slot}','UTC')) v on b.token=v.token and b.venue=v.venue and b.symbol=v.symbol and b.quote=v.quote where base>0)")[0]
    ctx[slot[11:16]] = {"books": int(r["books"]), "kept_pct": round(r["kept"] * 100, 1)}
ev["cex_context_other_slots_kept_pct"] = ctx
ev["cex_context_slots"] = [{"slot_utc": k, "books": v["books"], "kept_pct": v["kept_pct"]} for k, v in ctx.items()]

# time-of-day control: the same rules (baseline 06:00-20:00 that day, slot 22:55) on the four previous days
ctl = []
for d in ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]:
    Sd = S.replace(f"toDate(slot)='{DAY}'", f"toDate(slot)='{d}'")
    r = rows(f"select count() books, sum(base) base, sum(val) val from (select b.token token, base, val from (select token, venue, symbol, quote, medianExact(bid_usd_2) base from {Sd} where slot >= toDateTime('{d} 06:00:00','UTC') and slot < toDateTime('{d} 20:00:00','UTC') group by token, venue, symbol, quote) b inner join (select token, venue, symbol, quote, bid_usd_2 val from {Sd} where slot = toDateTime('{d} 22:55:00','UTC')) v on b.token=v.token and b.venue=v.venue and b.symbol=v.symbol and b.quote=v.quote where base > 0)")[0]
    ctl.append({"date": d, "books": int(r["books"]), "kept_pct": round(r["val"] / r["base"] * 100, 1)})
ev["cex_control_days"] = ctl
ev["cex_control_kept_pct_min"] = min(c["kept_pct"] for c in ctl); ev["cex_control_kept_pct_max"] = max(c["kept_pct"] for c in ctl)

# ---------- 2b. per-token table (task R-LIQ-PERTOKEN): every token with >= 8 matched books at the event slot ----------
# Same rules as the combined measure, grouped by token (lowercase address): kept = sum(event)/sum(baseline) over the token's matched books.
# Two paths: SQL (M above, group by token) and the Python full scan (mb above). Control: same slot on 30 Nov-3 Dec, each day's own baseline,
# only days on which the token has >= 1 matched book (the same logic as sales/outreach/followups-20261208-liq/evidence.py).
MIN_TOKEN_BOOKS = 8
tsql = {r["t"]: r for r in rows(f"select lower(token) t, count() books, sum(base) base, sum(val) val from {M} group by t")}
tpy = defaultdict(lambda: [0, 0.0, 0.0])
for k, b, v, *_ in mb:
    a = tpy[k[0].lower()]; a[0] += 1; a[1] += b; a[2] += v
assert set(tsql) == set(tpy), "per-token SQL vs Python: token sets differ"
for t, a in tpy.items():
    r = tsql[t]
    assert int(r["books"]) == a[0] and abs(r["base"] - a[1]) < 1e-6 * a[1] and abs(r["val"] - a[2]) < 1e-6 * a[2], ("per-token SQL vs Python mismatch", t)
def day_tokens(day, slot_t="22:55:00"):
    """per lowercase token: (books, sum base, sum event) on `day`, baseline 06-20 of that day, slot day+slot_t; full scan, ties by max ver"""
    rawd = ch(f"select lower(token), venue, symbol, quote, toString(slot), ver, bid_usd_2 from defi_chain.cex_depth_samples where toDate(slot)='{day}' and status='ok' and bid_usd_2 is not null", "TSV").splitlines()
    bst = {}
    for l in rawd:
        t, v, s, q, sl, ver, b = l.split("\t"); k = (t, v, s, q, sl)
        if k not in bst or int(ver) > bst[k][0]: bst[k] = (int(ver), float(b))
    ser = defaultdict(list); evd = {}
    for (t, v, s, q, sl), (ver, b) in bst.items():
        if f"{day} 06:00:00" <= sl < f"{day} 20:00:00": ser[(t, v, s, q)].append(b)
        if sl == f"{day} {slot_t}": evd[(t, v, s, q)] = b
    out = defaultdict(lambda: [0, 0.0, 0.0])
    for k, xs in ser.items():
        base = sorted(xs)[len(xs) // 2]
        if base > 0 and k in evd: o = out[k[0]]; o[0] += 1; o[1] += base; o[2] += evd[k]
    return out
CTRL_DAYS = ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
ctl_tok = {d: day_tokens(d) for d in CTRL_DAYS}
# symbol resolution: tokens table (chain_id, address) when it has exactly one symbol; else the exchange-symbol base when every exchange symbol of the token
# on 4 Dec reduces to the same base after removing the quote suffix; else None (page shows the short address)
tsyms = {}
for r in rows("select c.token t, groupUniqArray(tk.symbol) ts from (select distinct chain_id, lower(token) token from defi_chain.cex_depth_samples where toDate(slot)='2026-12-04') c "
              "left join (select chain_id, lower(address) a, symbol from defi_chain.tokens where symbol is not null and symbol != '') tk on tk.chain_id=c.chain_id and tk.a=c.token group by c.token"):
    tsyms[r["t"]] = [x for x in r["ts"] if x]
cexs = defaultdict(set)
for l in ch(f"select distinct lower(token), symbol from defi_chain.cex_depth_samples where toDate(slot)='{DAY}'", "TSV").splitlines():
    t, s = l.split("\t"); cexs[t].add(s)
import re as _re
def cex_base(s):
    s = s.upper().replace("-", "_")
    for q in ("_USDT", "_USDC", "_USD1", "_FDUSD", "_USD", "USDT", "USDC", "USD1", "FDUSD", "USD"):
        if s.endswith(q) and len(s) > len(q): return s[: -len(q)].rstrip("_")
    return s
def resolve_symbol(t):
    ts = tsyms.get(t, [])
    if len(ts) == 1: return ts[0], "tokens table"
    bases = {cex_base(s) for s in cexs.get(t, [])}
    if not ts and len(bases) == 1: return next(iter(bases)), "exchange symbol base"
    return None, "unresolved"
ev["cex_token_min_books"] = MIN_TOKEN_BOOKS
first_seen = {}
for l in ch("select lower(token), toString(min(toDate(slot))) from defi_chain.cex_depth_samples where status='ok' and bid_usd_2 is not null group by lower(token)", "TSV").splitlines():
    t, d = l.split("\t"); first_seen[t] = d
# composition of the whole-market control days (added 8 Dec 2026): ETH books per control day, and the range over the days that include ETH
ctl_comp = []
for c in ev["cex_control_days"]:
    d = c["date"]; eb = ctl_tok[d][WETH][0] if WETH in ctl_tok[d] else 0
    ctl_comp.append({"date": d, "books": c["books"], "eth_books": eb, "eth_present": eb > 0, "kept_pct": c["kept_pct"]})
ev["cex_control_composition"] = ctl_comp
wi = [c["kept_pct"] for c in ctl_comp if c["eth_present"]]
ev["cex_control_days_with_eth_count"] = len(wi); ev["cex_control_days_without_eth_count"] = len(ctl_comp) - len(wi)
ev["cex_control_with_eth_kept_pct_min"] = min(wi); ev["cex_control_with_eth_kept_pct_max"] = max(wi)
ev["cex_control_books_min_without_eth"] = min(c["books"] for c in ctl_comp if not c["eth_present"]); ev["cex_control_books_max_without_eth"] = max(c["books"] for c in ctl_comp if not c["eth_present"])
ev["cex_eth_first_sampled_date"] = first_seen[WETH]
tbl = []
for t, a in tpy.items():
    if a[0] < MIN_TOKEN_BOOKS: continue
    cd = {d: ctl_tok[d][t][2] / ctl_tok[d][t][1] * 100 for d in CTRL_DAYS if t in ctl_tok[d] and ctl_tok[d][t][1] > 0}
    sym, src = resolve_symbol(t)
    tbl.append({"token": t, "short_address": t[:6] + "\u2026" + t[-4:], "symbol": sym or (t[:6] + "\u2026" + t[-4:]), "symbol_source": src, "books": a[0], "kept_pct": round(a[2] / a[1] * 100),
                "kept_pct_exact": round(a[2] / a[1] * 100, 2), "small_sample": a[0] < 30,
                "control_days_count": len(cd), "control_days_used": sorted(cd), "control_kept_pct_min": round(min(cd.values())) if cd else None, "control_kept_pct_max": round(max(cd.values())) if cd else None,
                "control_books_by_day": {d: ctl_tok[d][t][0] for d in sorted(cd)},
                "control_books_min": min(ctl_tok[d][t][0] for d in cd) if cd else None, "control_books_max": max(ctl_tok[d][t][0] for d in cd) if cd else None,
                "first_sampled_date": first_seen[t], "control_days_limited_by_sampler_start": len(cd) < 4 and first_seen[t] > min(CTRL_DAYS)})
tbl.sort(key=lambda r: (r["kept_pct_exact"], r["token"]))
for i, r in enumerate(tbl): r["rank"] = i + 1
ev["cex_token_table"] = tbl
ev["cex_tokens_ge8_books"] = len(tbl)
ev["cex_tokens_under_8_books_n"] = sum(1 for a in tpy.values() if a[0] < MIN_TOKEN_BOOKS)
ev["cex_tokens_under_8_books_books"] = sum(a[0] for a in tpy.values() if a[0] < MIN_TOKEN_BOOKS)
ev["cex_tokens_ge8_books_small_n"] = sum(1 for r in tbl if r["small_sample"])
ev["cex_token_table_note"] = ("per token (lowercase address), combined dollar-weighted kept share at the 22:55 UTC slot over the token's matched exchange books; tokens with >= 8 matched books only; "
                              "control = same slot and rules on the previous days 30 Nov-3 Dec (each day's own 06:00-20:00 baseline), counting only days on which the token has at least one matched book")
ev["cex_token_two_path_check"] = "SQL (group by token) and the full-scan Python agree on books, baseline sum and event sum for every token"

# ---------- 3. DEX ----------
D2 = f"(select chain_id, token, hour, sell_token_2 v from defi_chain.token_depth_hourly where toDate(hour)='{DAY}' and complete=1 and sell_token_2 > 0 limit 1 by chain_id, token, hour)"
dexr = rows(f"select chain_id, token, v/base r from (select chain_id, token, median(v) base from {D2} where hour >= toDateTime('{B0}','UTC') and hour < toDateTime('{B1}','UTC') group by chain_id, token) b "
            f"inner join (select chain_id, token, v from {D2} where hour = toDateTime('{EVENT_HOUR}','UTC')) x using (chain_id, token)")
rs = [d["r"] for d in dexr]
ev["dex_tokens"] = len(rs); ev["dex_kept_median_pct"] = round(statistics.median(rs) * 100); ev["dex_kept_mean_pct"] = round(statistics.mean(rs) * 100)
ev["dex_tokens_kept_under_half"] = sum(1 for r in rs if r < 0.5)
ev["dex_tokens_kept_over_300pct"] = sum(1 for r in rs if r > 3)
ev["dex_top_token_x"] = round(max(rs)); ev["dex_tokens_distinct"] = len({d["token"] for d in dexr})
ev["dex_chains"] = len({d["chain_id"] for d in dexr})
sqlmed = rows(f"select median(v/base) m from (select chain_id, token, median(v) base from {D2} where hour >= toDateTime('{B0}','UTC') and hour < toDateTime('{B1}','UTC') group by chain_id, token) b inner join (select chain_id, token, v from {D2} where hour = toDateTime('{EVENT_HOUR}','UTC')) x using (chain_id, token)")[0]["m"]
ev["dex_median_sql_check_pct"] = round(sqlmed * 100)

# ---------- 4. price context: ETH/USDT book mid on Binance from our samples ----------
mids = {}
for slot in ["2026-12-04 22:40:00", "2026-12-04 22:55:00", "2026-12-04 23:55:00"]:
    r = rows(f"select mid from defi_chain.cex_depth_samples where venue='binance' and symbol='ETHUSDT' and quote='USDT' and status='ok' and slot=toDateTime('{slot}','UTC') order by ver desc limit 1")
    mids[slot[11:16]] = r[0]["mid"] if r else None
ev["eth_binance_ethusdt_mid"] = mids
if all(v for v in mids.values()):
    ev["eth_mid_change_2240_to_2255_pct"] = round((mids["22:55"] / mids["22:40"] - 1) * 100, 1)
    ev["eth_mid_change_2240_to_2355_pct"] = round((mids["23:55"] / mids["22:40"] - 1) * 100, 1)
if all(v for v in mids.values()):
    ev["eth_mid_2240_usd"] = mids["22:40"]; ev["eth_mid_2255_usd"] = mids["22:55"]; ev["eth_mid_drop_2240_to_2255_pct"] = round(-ev["eth_mid_change_2240_to_2255_pct"], 1)
ev["btc_price_context"] = "not available: no BTC book in our depth samples on 4 Dec (Binance BTCUSDT absent)"
json.dump(ev, open(os.path.join(HERE, "evidence.json"), "w"), indent=1)
print(json.dumps(ev, indent=1))
