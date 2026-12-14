#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Snapshot the Robofest event list into _data/robofest_events.json.

    uv run _tools/fetch_robofest_events.py [YEAR]

Reads https://www.robofest.net/rms/sites/YEAR (default 2027) plus each event's
own page, because the list truncates the divisions ("Jr Game, Sr Game, and 16
others"). /robofest/events/ is built from the result, so rerun this and commit
whenever the page needs fresh data.
"""

import html
import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

BASE = "https://www.robofest.net"
OUT = Path(__file__).resolve().parent.parent / "_data" / "robofest_events.json"


def get(path):
    request = Request(BASE + path, headers={"User-Agent": "Mozilla/5.0 (robofest-events-snapshot)"})
    with urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def text(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def find(pattern, source):
    match = re.search(pattern, source, re.S)
    return text(match.group(1)) if match else ""


def iso(day):
    return datetime.strptime(day, "%b %d, %Y").date().isoformat()


def region(location):
    """'Grandville, MI' -> 'MI'; the list gives no state for the other two kinds."""
    if location == "Online Event":
        return "Online"
    state = re.search(r", ([A-Z]{2})$", location)
    return state.group(1) if state else "International"


def division_sort_key(name):
    # Keeps Jr and Sr of one category next to each other.
    level = re.match(r"(Explorer|Jr|Sr) (.+)", name)
    return (level.group(2), level.group(1)) if level else (name, "")


def parse_card(card):
    link = re.search(r'site-card-name">\s*<a href="([^"]+)">(.*?)</a>', card, re.S)
    dates = {title: text(value) for title, value in re.findall(r'<span title="([^"]+)">(.*?)</span>', card, re.S)}
    location = find(r'site-card-sub">(.*?)</div>', card)
    return {
        "id": text(link.group(2)),
        "url": BASE + link.group(1),
        "location": location,
        "region": region(location),
        "date": iso(dates["Competition date"]),
        "time": dates.get("Competition time", ""),
        "registration_closes": iso(dates["Registration closes"]),
        # First pill is Open / Closed / Past; the rest are "Closes in N days".
        "status": find(r'<span class="pill[^"]*">(.*?)</span>', card),
    }


def parse_detail(page):
    maps = re.search(r'href="(https://maps\.google\.com/\?q=[^"]+)"', page)
    table = page[page.find('id="competition-divisions"'):]
    table = table[: table.find("</table>")] if "</table>" in table else ""
    rows = re.findall(r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>", table, re.S)
    return {
        "venue": find(r"<h1>(.*?)</h1>", page),
        "address": parse_qs(urlparse(html.unescape(maps.group(1))).query)["q"][0] if maps else "",
        "note": find(r"<h2>Welcome</h2>\s*<p>(.*?)</p>", page),
        "divisions": [{"name": text(n), "teams": text(t), "fee": text(f)} for n, t, f in rows],
    }


def main():
    year = sys.argv[1] if len(sys.argv) > 1 else "2027"
    listing = get(f"/rms/sites/{year}?order=date")
    cards = listing.split('<div class="site-card">')[1:]

    # The section headings carry their own counts ("Upcoming · 27"), so a
    # template change that breaks the card split fails here, not silently.
    expected = sum(int(n) for n in re.findall(r"<h3>[^<]*?(\d+)\s*</h3>", listing))
    assert cards and len(cards) == expected, f"found {len(cards)} cards, headings say {expected}"

    events = []
    for card in cards:
        event = parse_card(card)
        time.sleep(0.5)
        event |= parse_detail(get(urlparse(event["url"]).path))
        events.append(event)
        print(f'{event["date"]}  {event["id"]}: {len(event["divisions"])} divisions', file=sys.stderr)

    events.sort(key=lambda e: (e["date"], e["id"]))
    assert any(e["region"] == "MI" for e in events), "no Michigan events parsed"
    assert any(e["divisions"] for e in events), "no divisions parsed from any event page"

    names = {d["name"] for e in events for d in e["divisions"]}
    OUT.write_text(json.dumps({
        "year": year,
        "fetched": date.today().isoformat(),
        "source": f"{BASE}/rms/sites/{year}",
        "divisions": sorted(names, key=division_sort_key),
        "events": events,
    }, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(events)} events to {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
