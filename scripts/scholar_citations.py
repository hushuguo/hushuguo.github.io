"""Render only verified Google Scholar citation counts, fetched via SerpApi."""
import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import urlopen

AUTHOR = "zjNU6b8AAAAJ"
PREVIOUS = "https://hushuguo.github.io/scholar-citations.json"
TITLES = {
    "962991953654726092": "Synergizing LLMs with Global Label Propagation for Multimodal Fake News Detection",
    "16809083166899758510": "Cross-domain Rumor Detection via Test-Time Adaptation and Large Language Models",
}
INITIAL = {
    k: {"count": n, "checked": "2026-11-12"}
    for k, n in zip(TITLES, (45, 14))
}


def request_json(url):
    with urlopen(url, timeout=25) as response:
        return json.load(response)


def previous_snapshot():
    try:
        data = request_json(PREVIOUS)
    except HTTPError as exc:
        if exc.code == 404:
            return INITIAL
        raise
    if not isinstance(data, dict) or set(data) != set(TITLES):
        raise ValueError("Unexpected published snapshot")
    for record in data.values():
        if not isinstance(record, dict) or type(record.get("count")) is not int or record["count"] < 0:
            raise ValueError("Invalid published count")
        datetime.strptime(record["checked"], "%Y-%m-%d")
    return data


def exact_counts(response):
    if response.get("search_metadata", {}).get("status") != "Success":
        raise ValueError("SerpApi did not confirm success")
    if response.get("search_parameters", {}).get("author_id") != AUTHOR:
        raise ValueError("Wrong author profile")
    counts = {}
    for row in response.get("articles", []):
        cited = row.get("cited_by") or {}
        links = urlparse(cited.get("link", ""))
        ids = parse_qs(links.query).get("cites", [])
        if links.scheme != "https" or links.hostname != "scholar.google.com" or len(ids) != 1:
            continue
        key = ids[0]
        if key not in TITLES:
            continue
        compare = lambda text: " ".join(text.casefold().split())
        if compare(row.get("title", "")) != compare(TITLES[key]):
            raise ValueError("Mismatched publication title")
        value = cited.get("value")
        if type(value) is not int or value < 0 or key in counts:
            raise ValueError("Missing, invalid or duplicated count")
        counts[key] = value
    if set(counts) != set(TITLES):
        raise ValueError("Not all tracked papers matched; preserve previous counts")
    return counts


def render(folder, snapshot):
    path = folder / "index.html"
    page = path.read_text(encoding="utf-8")
    for key, row in snapshot.items():
        count, checked = row["count"], date.fromisoformat(row["checked"]).isoformat()
        pattern = r'(<a class="paper-citations" href="https://scholar\.google\.com/scholar\?cites=' + key + r'&amp;hl=en"[^>]* title=")[^"]+(">)[^<]+(</a>)'
        page, n = re.subn(pattern, lambda m: f'{m[1]}Google Scholar citations, checked {checked}{m[2]}citations ({count:,}){m[3]}', page)
        if n != 1:
            raise ValueError("Could not identify the paper badge exactly once")
    path.write_text(page, encoding="utf-8")
    (folder / "scholar-citations.json").write_text(json.dumps(snapshot, indent=2) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    if args.refresh:
        key = os.environ.get("SERPAPI_API_KEY")
        if not key:
            raise SystemExit("Add the SERPAPI_API_KEY repository secret before syncing.")
        params = urlencode(dict(engine="google_scholar_author", author_id=AUTHOR, hl="en", num=100, api_key=key))
        try:
            counts = exact_counts(request_json("https://serpapi.com/search.json?" + params))
        except HTTPError as exc:
            raise SystemExit(
                f"Scholar sync skipped: SerpApi returned HTTP {exc.code}. "
                "Previously published counts remain online."
            ) from None
        except Exception as exc:
            # Don't print provider exceptions or request URLs: they may contain the key.
            msg = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else ""
            safe = msg if msg in {"SerpApi did not confirm success", "Wrong author profile", "Mismatched publication title", "Missing, invalid or duplicated count", "Not all tracked papers matched; preserve previous counts"} else "provider request failed"
            raise SystemExit("Scholar sync skipped: " + safe + ". Previously published counts remain online.") from None
        day = datetime.now(timezone.utc).date().isoformat()
        snapshot = {k: {"count": v, "checked": day} for k, v in counts.items()}
    else:
        snapshot = previous_snapshot()
    render(args.folder, snapshot)


if __name__ == "__main__":
    main()
