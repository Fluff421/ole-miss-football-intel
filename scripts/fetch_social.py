import os
import json
import hashlib
import urllib.parse
import feedparser
from datetime import datetime, timezone

CONFIG_PATH = "config/sources.json"
REGISTRY_PATH = "data/state_registry.json"
OUTPUT_DIR = "data/raw_headlines"
SOCIAL_LATEST_PATH = os.path.join(OUTPUT_DIR, "social_latest.json")

os.makedirs(OUTPUT_DIR, exist_ok=True)

SOCIAL_QUERIES = [
    '("Ole Miss" OR "Rebels") (football OR recruiting OR "transfer portal") site:x.com',
    '("Ole Miss" OR "Rebels") (football OR recruiting OR "transfer portal") site:instagram.com',
    '("Ole Miss" OR "Rebels") (football OR recruiting OR "transfer portal") site:facebook.com',
    '("Pete Golding" OR "Keith Carter" OR "Glenn Boyce" OR "Grove Collective") "Ole Miss"',
    '("Ole Miss" OR "Rebels") ("On3" OR "247Sports" OR "Crystal Ball" OR "RPM") football',
    'site:reddit.com/r/olemiss football OR recruiting OR portal'
]

def load_json(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def query_google_news_rss(query, max_items=15):
    encoded = urllib.parse.quote(query)
    rss_url = f"https://news.google.com/rss/search?q={encoded}+when:3d&hl=en-US&gl=US&ceid=US:en"
    feed = feedparser.parse(rss_url)
    items = []
    for entry in feed.entries[:max_items]:
        title = entry.get("title", "").strip()
        link = entry.get("link", "").strip()
        published = entry.get("published", "")
        source_name = entry.get("source", {}).get("title", "Social / Web Index")
        item_hash = hashlib.md5(f"{title}:{link}".encode("utf-8")).hexdigest()[:12]

        items.append({
            "id": item_hash,
            "query": query,
            "platform_source": source_name,
            "title": title,
            "url": link,
            "published": published,
            "captured_at": datetime.now(timezone.utc).isoformat()
        })
    return items

def main():
    registry = load_json(REGISTRY_PATH, {"processed_ids": []})
    processed = set(registry.get("processed_ids", []))

    new_signals = []
    for q in SOCIAL_QUERIES:
        results = query_google_news_rss(q, max_items=15)
        for item in results:
            if item["id"] not in processed:
                new_signals.append(item)
                processed.add(item["id"])

    save_json(SOCIAL_LATEST_PATH, new_signals)
    registry["processed_ids"] = list(processed)
    registry["last_social_run"] = datetime.now(timezone.utc).isoformat()
    save_json(REGISTRY_PATH, registry)
    print(f"Social & web index sweep complete. {len(new_signals)} new signals captured.")

if __name__ == "__main__":
    main()
