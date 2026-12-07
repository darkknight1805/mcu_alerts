#!/usr/bin/env python3
"""
MCU / Marvel news alerts.

Polls RSS/Atom feeds, filters for Marvel keywords, dedupes against seen.json,
and pushes new stories via ntfy (phone push) and/or a Discord webhook.

Setup (no dependencies, Python 3.8+):
  export NTFY_TOPIC="pick-a-long-random-name"     # then subscribe in the ntfy app
  export DISCORD_WEBHOOK="https://discord.com/api/webhooks/..."   # optional
  python mcu_alerts.py            # first run seeds history silently
  python mcu_alerts.py --test     # sends one test notification

Schedule it every 10-15 minutes (cron or GitHub Actions).
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

STATE_FILE = Path(os.environ.get("STATE_FILE", "seen.json"))
NTFY_TOPIC = os.environ.get("NTFY_TOPIC")
DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
MAX_ALERTS_PER_RUN = 15

# (name, url, needs_keyword_filter)
# Marvel-specific sources skip the filter; general entertainment sources use it.
FEEDS = [
    ("Google News: Marvel/MCU",
     "https://news.google.com/rss/search?q=Marvel+OR+MCU+OR+%22Marvel+Studios%22+when:1d&hl=en-US&gl=US&ceid=US:en",
     False),
    ("Reddit r/marvelstudios", "https://www.reddit.com/r/marvelstudios/top/.rss?t=day", False),
    ("Variety", "https://variety.com/v/film/feed/", True),
    ("Deadline", "https://deadline.com/feed/", True),
    ("Collider", "https://collider.com/feed/", True),
    ("ScreenRant", "https://screenrant.com/feed/", True),
    ("/Film", "https://www.slashfilm.com/feed/", True),
    ("ComicBook", "https://comicbook.com/feed/", True),
]

KEYWORDS = [
    "marvel", "mcu", "avengers", "x-men", "fantastic four", "spider-man",
    "deadpool", "daredevil", "doomsday", "secret wars", "kevin feige",
    "iron man", "captain america", "thor", "black panther", "loki",
    "guardians of the galaxy", "wolverine", "doctor doom", "shang-chi",
    "ms. marvel", "hawkeye", "ant-man", "disney+ marvel",
]
KW_RE = re.compile("|".join(re.escape(k) for k in KEYWORDS), re.I)

UA = {"User-Agent": "Mozilla/5.0 (mcu-alerts script)"}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def strip_ns(tag):
    return tag.split("}", 1)[-1]


def parse(xml_bytes):
    """Yield (title, link, summary) from RSS or Atom."""
    root = ET.fromstring(xml_bytes)
    for el in root.iter():
        t = strip_ns(el.tag)
        if t not in ("item", "entry"):
            continue
        title = link = summary = ""
        for c in el:
            ct = strip_ns(c.tag)
            if ct == "title":
                title = (c.text or "").strip()
            elif ct == "link":
                link = c.get("href") or (c.text or "").strip()
            elif ct in ("description", "summary", "content") and not summary:
                summary = re.sub(r"<[^>]+>", " ", c.text or "")[:300]
        if title and link:
            yield title, link, summary


def uid(link, title):
    return hashlib.sha1((link or title).encode()).hexdigest()


def notify(title, link, source):
    if NTFY_TOPIC:
        body = json.dumps({
            "topic": NTFY_TOPIC, "title": f"Marvel: {source}",
            "message": title, "click": link, "tags": ["clapper"],
        }).encode()
        urllib.request.urlopen(
            urllib.request.Request("https://ntfy.sh", data=body, headers=UA), timeout=20)
    if DISCORD_WEBHOOK:
        body = json.dumps({"content": f"**{title}**\n{link}\n_{source}_"}).encode()
        h = {**UA, "Content-Type": "application/json"}
        urllib.request.urlopen(
            urllib.request.Request(DISCORD_WEBHOOK, data=body, headers=h), timeout=20)
    if not (NTFY_TOPIC or DISCORD_WEBHOOK):
        print(f"[{source}] {title}\n  {link}")


def main():
    if "--test" in sys.argv:
        notify("Test alert: your MCU news system works", "https://www.marvel.com", "Test")
        return

    first_run = not STATE_FILE.exists()
    seen = set(json.loads(STATE_FILE.read_text())) if not first_run else set()

    new = []
    for name, url, filt in FEEDS:
        try:
            for title, link, summary in parse(fetch(url)):
                if filt and not KW_RE.search(f"{title} {summary}"):
                    continue
                i = uid(link, title)
                if i not in seen:
                    seen.add(i)
                    new.append((title, link, name))
        except Exception as e:
            print(f"warn: {name} failed: {e}", file=sys.stderr)

    if first_run:
        print(f"First run: recorded {len(new)} existing stories, no alerts sent.")
    else:
        for title, link, name in new[:MAX_ALERTS_PER_RUN]:
            try:
                notify(title, link, name)
            except Exception as e:
                print(f"warn: notify failed: {e}", file=sys.stderr)
        if len(new) > MAX_ALERTS_PER_RUN:
            print(f"{len(new) - MAX_ALERTS_PER_RUN} more stories not alerted (cap).")

    STATE_FILE.write_text(json.dumps(sorted(seen)[-5000:]))


if __name__ == "__main__":
    main()
