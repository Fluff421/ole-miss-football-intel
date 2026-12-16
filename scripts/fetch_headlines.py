import os
import json
import hashlib
import requests
import feedparser
from bs4 import BeautifulSoup
from datetime import datetime, timezone

CONFIG_PATH = "config/sources.json"
REGISTRY_PATH = "data/state_registry.json"
OUTPUT_DIR = "data/raw_headlines"
LATEST_PATH = os.path.join(OUTPUT_DIR, "latest.json")

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(os.path.dirname(REGISTRY_PATH), exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

VIP_KEYWORDS = ["vip", "on3+", "insider", "premium", "subscriber", "plus"]


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: failed to load {path} ({e}); using default.")
    return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def detect_paywall(text_block, href):
    combined = f"{text_block} {href}".lower()
    return "VIP / On3+" if any(kw in combined for kw in VIP_KEYWORDS) else "Free"


def matches_entities(text, entities):
    if not entities:
        return True
    lower_text = text.lower()
    return any(ent.lower() in lower_text for ent in entities)


def scrape_rss_target(target, entities):
    name = target.get("name", "Unknown")
    url = target.get("url", "")
    filter_ole_miss = target.get("filter_ole_miss", False)
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:30]:
            headline = " ".join(entry.get("title", "").split())
            href = entry.get("link", "").strip()
            summary = " ".join(BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ", strip=True).split())[:300]
            if not headline or not href:
                continue
            if filter_ole_miss and not matches_entities(f"{headline} {summary}", entities):
                continue
            paywall_status = detect_paywall(summary, href)
            item_hash = hashlib.md5(f"{headline}:{href}".encode("utf-8")).hexdigest()[:12]
            results.append({
                "id": item_hash,
                "source": name,
                "headline": headline,
                "url": href,
                "paywall_status": paywall_status,
                "context_snippet": summary,
                "scraped_at": datetime.now(timezone.utc).isoformat()
            })
    except Exception as e:
        print(f"Warning: skipping RSS {name} ({url}) due to error: {e}")
    return results


def scrape_target(target, entities):
    name = target.get("name", "Unknown")
    url = target.get("url", "")
    if not url:
        return []
    if target.get("type") == "rss" or url.endswith(".xml"):
        return scrape_rss_target(target, entities)

    filter_ole_miss = target.get("filter_ole_miss", False)
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        seen_urls = set()
        for a_tag in soup.find_all("a", href=True):
            headline = " ".join(a_tag.get_text(" ", strip=True).split())
            href = a_tag["href"].strip()

            if len(headline) < 28 or len(headline) > 220:
                continue
            if href.startswith("/"):
                base = "/".join(url.split("/")[:3])
                href = base + href
            if not href.startswith("http") or href in seen_urls:
                continue

            parent_text = ""
            if a_tag.parent:
                parent_text = " ".join(a_tag.parent.get_text(" ", strip=True).split())[:300]

            if filter_ole_miss and not matches_entities(f"{headline} {parent_text}", entities):
                continue

            paywall_status = detect_paywall(parent_text, href)
            item_hash = hashlib.md5(f"{headline}:{href}".encode("utf-8")).hexdigest()[:12]

            seen_urls.add(href)
            results.append({
                "id": item_hash,
                "source": name,
                "headline": headline,
                "url": href,
                "paywall_status": paywall_status,
                "context_snippet": parent_text,
                "scraped_at": datetime.now(timezone.utc).isoformat()
            })
    except Exception as e:
        print(f"Warning: skipping {name} ({url}) due to error: {e}")

    return results[:40]


def main():
    sources = load_json(CONFIG_PATH, {})
    entities = sources.get("key_entities", [])
    registry = load_json(REGISTRY_PATH, {"processed_ids": []})
    processed = set(registry.get("processed_ids", []))

    all_new_headlines = []
    for target in sources.get("headline_targets", []):
        items = scrape_target(target, entities)
        for item in items:
            if item["id"] not in processed:
                all_new_headlines.append(item)
                processed.add(item["id"])

    timestamp_slug = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    archive_path = os.path.join(OUTPUT_DIR, f"headlines_{timestamp_slug}.json")

    save_json(LATEST_PATH, all_new_headlines)
    if all_new_headlines:
        save_json(archive_path, all_new_headlines)

    registry["processed_ids"] = list(processed)
    registry["last_headlines_run"] = datetime.now(timezone.utc).isoformat()
    save_json(REGISTRY_PATH, registry)
    print(f"Headline sweep complete. {len(all_new_headlines)} new headlines captured.")


if __name__ == "__main__":
    main()
