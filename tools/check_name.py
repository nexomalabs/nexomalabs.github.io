#!/usr/bin/env python3
"""First screen for an app name: App Store, Google Play, USPTO and domains.

Usage:  python tools/check_name.py "Everymorrow"

Standard library only. Not legal clearance: it finds matching words, and someone
still has to read what it finds. See "Before naming a new app" in tools/README.md.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140 Safari/537.36"
COUNTRIES = ("us", "gb", "ca", "au", "in", "de")
# The USPTO search page's own endpoint. It is undocumented and may change; the
# control search below is what notices.
USPTO = "https://tmsearch.uspto.gov/prod-stage-v1-0-0/tmsearch"
CONTROL_MARK = "habitica"


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def fetch(url: str, body: dict | None = None) -> str:
    headers = {"User-Agent": UA}
    if body is not None:
        headers.update({"Content-Type": "application/json", "Origin": "https://tmsearch.uspto.gov"})
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=20) as res:
        return res.read().decode("utf-8", "replace")


def app_store(name: str) -> list[str]:
    def search(country: str) -> list[dict]:
        query = urllib.parse.urlencode(
            {"term": name, "country": country, "entity": "software", "limit": 200}
        )
        return json.loads(fetch(f"https://itunes.apple.com/search?{query}"))["results"]

    with ThreadPoolExecutor(3) as pool:
        found = [app for apps in pool.map(search, COUNTRIES) for app in apps]
    # The same app comes back once per country, so keep one line per app id.
    matches = {app["trackId"]: app for app in reversed(found) if squash(name) in squash(app["trackName"])}
    return sorted(
        f"{app['trackName']} | {app['sellerName']} | {app['trackViewUrl'].split('?')[0]}"
        for app in matches.values()
    )


def google_play(name: str) -> list[str]:
    query = urllib.parse.urlencode({"q": name, "c": "apps", "hl": "en", "gl": "US"})
    page = fetch(f"https://play.google.com/store/search?{query}")
    titles = [html.unescape(t) for t in re.findall(r'class="(?:DdYX5|vWM94c)"[^>]*>([^<]+)<', page)]
    if not titles:
        raise RuntimeError("no results could be read; search Google Play by hand")
    return sorted({t for t in titles if squash(name) in squash(t)})


def uspto(name: str) -> list[str]:
    def search(query: dict) -> list[dict]:
        body = {"query": query, "size": 50, "from": 0, "track_total_hits": True}
        return json.loads(fetch(USPTO, body))["hits"]["hits"]

    def phrase(text: str) -> dict:
        return {"match_phrase": {"WM": {"query": text}}}

    if not search(phrase(CONTROL_MARK)):
        raise RuntimeError("the control search found nothing; use https://tmsearch.uspto.gov by hand")

    words = [w for w in re.findall(r"[a-z0-9]+", name.lower())]
    every_word = " AND ".join(f"{w}*" for w in words)
    queries = [phrase(name), phrase("".join(words)), {"query_string": {"query": f"WM:({every_word})"}}]
    marks = {}
    for query in queries:
        for hit in search(query):
            src = hit.get("source") or hit.get("_source") or {}
            state = "LIVE" if src.get("alive") else "dead"
            classes = ", ".join(src.get("internationalClass") or [])
            owner = (src.get("ownerName") or ["?"])[-1]
            marks[hit.get("id")] = f"{state} | {src.get('wordmark')} | {classes} | {owner} | {hit.get('id')}"
    return sorted(marks.values(), key=lambda line: not line.startswith("LIVE"))


def domains(name: str) -> list[str]:
    def look(domain: str) -> str | None:
        answer = json.loads(fetch(f"https://dns.google/resolve?name={domain}&type=NS"))
        if not answer.get("Answer"):
            return None
        try:
            title = re.search(r"<title[^>]*>([^<]*)", fetch(f"https://{domain}/"), re.IGNORECASE)
            about = html.unescape(title.group(1)).strip() if title else "live, no title"
        except (OSError, ValueError) as exc:
            about = f"registered, site not reachable ({type(exc).__name__})"
        return f"{domain} | {about}"

    with ThreadPoolExecutor(4) as pool:
        found = pool.map(look, [squash(name) + tld for tld in (".com", ".app", ".io", ".co")])
    return [line for line in found if line]


def main() -> int:
    if len(sys.argv) != 2 or not squash(sys.argv[1]):
        print(__doc__, file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    name = sys.argv[1].strip()
    checks = {
        "Apple App Store": app_store,
        "Google Play": google_play,
        "USPTO trademarks": uspto,
        "Domains in use": domains,
    }
    failed = False
    with ThreadPoolExecutor(len(checks)) as pool:
        jobs = {title: pool.submit(check, name) for title, check in checks.items()}
    for title, job in jobs.items():
        print(f"\n{title}")
        try:
            lines = job.result()
        except Exception as exc:  # report the check as not done, never as clear
            failed = True
            print(f"  NOT CHECKED: {exc}")
            continue
        print("\n".join(f"  {line}" for line in lines) if lines else f'  nothing matching "{name}"')
    print("\nNow read each result, and search the web for the name in quotes. This is not legal clearance.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
