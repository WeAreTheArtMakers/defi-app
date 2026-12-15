#!/usr/bin/env python3
"""Build research/feed.xml (Atom 1.0) so news aggregators and feed readers can list WATAM research as a source (DIST-1215).

Standard library only. Source of truth: sitemap.xml (only pages already listed there; English research pages, no /tr/ copies).
Per entry: the page's own <title> (site suffix removed), its URL, the sitemap <lastmod> as <updated> and the page's
article:published_time / datePublished as <published> when present. No summaries or other text: the feed repeats nothing
but approved page titles, so it cannot drift from a corrected page body. Output is deterministic.

  python3 scripts/build_feed.py            write research/feed.xml
  python3 scripts/build_feed.py --check    exit 1 if research/feed.xml is not what the pages produce now
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://defi.wearetheartmakers.com/"
FEED_URL = SITE + "research/feed.xml"
OUT = ROOT / "research" / "feed.xml"
SUFFIX = re.compile(r"\s*[—|-]\s*WATAM\b.*$")


def entries() -> list[dict]:
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    out = []
    for block in re.findall(r"<url>(.*?)</url>", sm, re.S):
        loc = re.search(r"<loc>(.*?)</loc>", block).group(1).strip()
        if not loc.startswith(SITE + "research/") or loc.rstrip("/").endswith("/tr"):
            continue
        lastmod = re.search(r"<lastmod>(.*?)</lastmod>", block)
        page = ROOT / loc[len(SITE):] / "index.html"
        h = page.read_text(encoding="utf-8")
        if re.search(r'name="robots" content="[^"]*noindex', h):
            continue
        title = html.unescape(re.search(r"<title>(.*?)</title>", h, re.S).group(1)).strip()
        title = SUFFIX.sub("", title).strip()
        pub = re.search(r'article:published_time" content="([^"]+)"|"datePublished":\s*"([^"]+)"', h)
        published = (pub.group(1) or pub.group(2)) if pub else None
        if published and len(published) == 10:
            published += "T00:00:00Z"
        if not lastmod:
            raise SystemExit(f"{loc}: sitemap entry has no <lastmod>")
        out.append({"url": loc, "title": title, "updated": lastmod.group(1).strip(), "published": published})
    out.sort(key=lambda e: (e["updated"], e["url"]), reverse=True)
    return out


def render(items: list[dict]) -> str:
    updated = max(e["updated"] for e in items)
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<feed xmlns="http://www.w3.org/2005/Atom">',
             "  <title>WATAM Intelligence: on-chain research</title>",
             "  <subtitle>Reproducible on-chain research. Every page links its data.</subtitle>",
             f'  <link rel="self" type="application/atom+xml" href="{FEED_URL}"/>',
             f'  <link rel="alternate" type="text/html" href="{SITE}"/>',
             f"  <id>{FEED_URL}</id>",
             f"  <updated>{updated}</updated>",
             "  <author><name>WATAM Intelligence</name><uri>https://defi.wearetheartmakers.com/</uri></author>"]
    for e in items:
        lines += ["  <entry>",
                  f"    <title>{escape(e['title'])}</title>",
                  f'    <link rel="alternate" type="text/html" href="{escape(e["url"])}"/>',
                  f"    <id>{escape(e['url'])}</id>",
                  f"    <updated>{e['updated']}</updated>"]
        if e["published"]:
            lines.append(f"    <published>{e['published']}</published>")
        lines.append("  </entry>")
    lines.append("</feed>")
    return "\n".join(lines) + "\n"


def main() -> int:
    text = render(entries())
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text(encoding="utf-8") == text
        print("feed up to date" if ok else "feed is stale: run python3 scripts/build_feed.py")
        return 0 if ok else 1
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({text.count('<entry>')} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
