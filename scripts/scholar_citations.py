"""Render only verified Google Scholar citation counts, fetched via Apify."""
import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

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
    if not isinstance(response, list) or len(response) != 1 or response[0].get("authorId") != AUTHOR:
        raise ValueError("Wrong or missing Scholar author profile")
    counts = {}
    for row in response[0].get("publications", []):
        link = urlparse(row.get("citedByUrl") or "")
        if link.scheme != "https" or link.hostname != "scholar.google.com":
            continue
        keys = set(parse_qs(link.query).get("cites", [""])[0].split(",")) & TITLES.keys()
        if not keys:
            continue
        if len(keys) != 1:
            raise ValueError("Ambiguous citation clusters")
        key = keys.pop()
        normalize = lambda text: " ".join(text.casefold().split())
        if normalize(row.get("title") or "") != normalize(TITLES[key]):
            raise ValueError("Mismatched publication title")
        count = row.get("citedBy")
        if type(count) is not int or count < 0 or key in counts:
            raise ValueError("Invalid or duplicated count")
        counts[key] = count
    if set(counts) != set(TITLES):
        raise ValueError("Not all tracked papers matched")
    return counts


def fetch_counts(token):
    actor = "aboo.script~google-scholar-authors-scraper"
    params = urlencode(dict(timeout=90, maxItems=1, maxTotalChargeUsd="0.05",
                            forcePermissionLevel="LIMITED_PERMISSIONS"))
    url = f"https://api.apify.com/v2/actors/{actor}/run-sync-get-dataset-items?{params}"
    options = {
        "startUrls": [{"url": f"https://scholar.google.com/citations?user={AUTHOR}&hl=en"}],
        "maxResults": 1,
        "maxPublications": 20,
        "sortPublicationsBy": "citations",
    }
    request = Request(url, data=json.dumps(options).encode(), headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=105) as response:
        return exact_counts(json.load(response))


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
        token = os.environ.get("APIFY_API_TOKEN", "").strip()
        if not token:
            raise SystemExit("Add the APIFY_API_TOKEN repository secret before syncing.")
        try:
            counts = fetch_counts(token)
        except HTTPError as exc:
            raise SystemExit(f"Scholar sync skipped: Apify returned HTTP {exc.code}.") from None
        except Exception as exc:
            # Never emit the provider payload, headers or credentials.
            safe = {
                "Wrong or missing Scholar author profile", "Ambiguous citation clusters",
                "Mismatched publication title", "Invalid or duplicated count",
                "Not all tracked papers matched",
            }
            reason = str(exc) if type(exc) is ValueError and str(exc) in safe else "provider request failed"
            raise SystemExit(f"Scholar sync skipped: {reason}.") from None
        print("Verified Google Scholar citations: " +
              ", ".join(f"{title}: {counts[k]}" for k, title in TITLES.items()))
        day = datetime.now(timezone.utc).date().isoformat()
        snapshot = {k: {"count": v, "checked": day} for k, v in counts.items()}
    else:
        snapshot = previous_snapshot()
    render(args.folder, snapshot)


if __name__ == "__main__":
    main()
