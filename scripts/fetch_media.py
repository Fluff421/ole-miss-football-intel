import os
import json
import time
import hashlib
import feedparser
import requests
from datetime import datetime, timedelta, timezone
from youtube_transcript_api import YouTubeTranscriptApi
import yt_dlp
import whisper

CONFIG_PATH = "config/sources.json"
REGISTRY_PATH = "data/state_registry.json"
TRANSCRIPT_DIR = "data/transcripts"
TEMP_AUDIO_DIR = "data/temp_audio"

os.makedirs(TRANSCRIPT_DIR, exist_ok=True)
os.makedirs(TEMP_AUDIO_DIR, exist_ok=True)
os.makedirs(os.path.dirname(REGISTRY_PATH), exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}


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


def is_recent(published_parsed, hours=72):
    if not published_parsed:
        return True
    pub_dt = datetime.fromtimestamp(time.mktime(published_parsed), tz=timezone.utc)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    return pub_dt >= cutoff


def fetch_feed(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        return feedparser.parse(resp.content)
    except Exception as e:
        print(f"Warning: failed to fetch feed {url}: {e}")
        return None


def get_youtube_transcript(video_id):
    try:
        transcript_list = YouTubeTranscriptApi.get_transcript(video_id)
        formatted = []
        for entry in transcript_list:
            mins = int(entry["start"] // 60)
            secs = int(entry["start"] % 60)
            formatted.append(f"[{mins:02d}:{secs:02d}] {entry['text']}")
        return "\n".join(formatted)
    except Exception as e:
        print(f"YouTube transcript unavailable for {video_id}: {e}")
        return None


def transcribe_podcast_audio(audio_url, item_hash):
    audio_path = os.path.join(TEMP_AUDIO_DIR, f"{item_hash}.mp3")
    try:
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": audio_path,
            "quiet": True,
            "no_warnings": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([audio_url])

        model = whisper.load_model("base")
        result = model.transcribe(audio_path)
        formatted = []
        for seg in result.get("segments", []):
            mins = int(seg["start"] // 60)
            secs = int(seg["start"] % 60)
            formatted.append(f"[{mins:02d}:{secs:02d}] {seg['text'].strip()}")
        return "\n".join(formatted)
    except Exception as e:
        print(f"Whisper transcription failed for {audio_url}: {e}")
        return None
    finally:
        if os.path.exists(audio_path):
            os.remove(audio_path)


def main():
    sources = load_json(CONFIG_PATH, {})
    registry = load_json(REGISTRY_PATH, {"processed_ids": []})
    processed = set(registry.get("processed_ids", []))
    new_transcripts = []

    for feed_info in sources.get("youtube_rss_feeds", []):
        feed = fetch_feed(feed_info.get("url", ""))
        if not feed:
            continue
        for entry in feed.entries:
            try:
                video_id = entry.get("yt_videoid") or entry.get("id", "").split(":")[-1]
                if not video_id or video_id in processed:
                    continue
                if not is_recent(entry.get("published_parsed"), hours=72):
                    continue

                print(f"Fetching YouTube captions: {entry.title}")
                text = get_youtube_transcript(video_id)
                if text:
                    record = {
                        "id": video_id,
                        "source": feed_info["name"],
                        "type": "youtube",
                        "title": entry.title,
                        "published": entry.get("published", ""),
                        "url": entry.link,
                        "transcript": text
                    }
                    out_file = os.path.join(TRANSCRIPT_DIR, f"yt_{video_id}.json")
                    save_json(out_file, record)
                    processed.add(video_id)
                    new_transcripts.append(out_file)
            except Exception as e:
                print(f"Warning: skipping YouTube entry due to error: {e}")

    for pod_info in sources.get("podcast_rss_feeds", []):
        feed = fetch_feed(pod_info.get("url", ""))
        if not feed:
            continue
        for entry in feed.entries[:3]:
            try:
                item_hash = hashlib.md5(entry.link.encode("utf-8")).hexdigest()[:12]
                if item_hash in processed:
                    continue
                if not is_recent(entry.get("published_parsed"), hours=72):
                    continue

                audio_url = None
                for link in entry.get("links", []):
                    if link.get("type", "").startswith("audio/") or link.get("href", "").endswith(".mp3"):
                        audio_url = link.get("href")
                        break
                if not audio_url:
                    continue

                print(f"Downloading & transcribing podcast: {entry.title}")
                text = transcribe_podcast_audio(audio_url, item_hash)
                if text:
                    record = {
                        "id": item_hash,
                        "source": pod_info["name"],
                        "type": "podcast",
                        "title": entry.title,
                        "published": entry.get("published", ""),
                        "url": entry.link,
                        "transcript": text
                    }
                    out_file = os.path.join(TRANSCRIPT_DIR, f"pod_{item_hash}.json")
                    save_json(out_file, record)
                    processed.add(item_hash)
                    new_transcripts.append(out_file)
            except Exception as e:
                print(f"Warning: skipping podcast entry due to error: {e}")

    registry["processed_ids"] = list(processed)
    registry["last_media_run"] = datetime.now(timezone.utc).isoformat()
    save_json(REGISTRY_PATH, registry)
    print(f"Completed media ingestion. {len(new_transcripts)} new transcripts saved.")


if __name__ == "__main__":
    main()
