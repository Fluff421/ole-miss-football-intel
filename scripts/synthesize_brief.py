import os
import re
import glob
import json
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types

HEADLINES_PATH = "data/raw_headlines/latest.json"
SOCIAL_PATH = "data/raw_headlines/social_latest.json"
TRANSCRIPT_DIR = "data/transcripts"
DAILY_DIR = "briefings/daily"
MASTER_TRACKER_PATH = "briefings/MASTER_TRACKER.md"

os.makedirs(DAILY_DIR, exist_ok=True)


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Warning: failed to load {path} ({e}); using default.")
    return default


def gather_recent_transcripts(limit=12):
    files = sorted(glob.glob(os.path.join(TRANSCRIPT_DIR, "*.json")), key=os.path.getmtime, reverse=True)
    transcripts = []
    for fp in files[:limit]:
        data = load_json(fp, {})
        text = data.get("transcript", "")[:25000]
        transcripts.append({
            "source": data.get("source"),
            "title": data.get("title"),
            "published": data.get("published"),
            "url": data.get("url"),
            "transcript_excerpt": text
        })
    return transcripts


def parse_json_response(raw_text):
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is missing.")

    client = genai.Client(api_key=api_key)

    headlines = load_json(HEADLINES_PATH, [])[:120]
    social_posts = load_json(SOCIAL_PATH, [])
    transcripts = gather_recent_transcripts(limit=12)
    existing_tracker = ""
    if os.path.exists(MASTER_TRACKER_PATH):
        with open(MASTER_TRACKER_PATH, "r", encoding="utf-8") as f:
            existing_tracker = f.read()

    now_utc = datetime.now(timezone.utc)
    now_ct = now_utc.astimezone(ZoneInfo("America/Chicago"))
    now_str = now_utc.strftime("%Y-%m-%d-%H%M")
    now_ct_label = now_ct.strftime("%B %d, %Y (%I:%M %p %Z)")
    now_utc_label = now_utc.strftime("%Y-%m-%d %H:%M UTC")

    prompt = f"""
You are the Lead Intelligence Analyst for Ole Miss Rebels Football.
Analyze the newly scraped headlines (including locked VIP / On3+ headlines), social media intel, and full beat-writer podcast/YouTube transcripts provided below.

### YOUR CORE OBJECTIVES:
1. **Reconstruct Paywalled VIP / On3+ Stories:** Match every locked VIP/On3+ headline against the free beat-writer podcast and YouTube transcripts. Extract the exact details, timelines, names, and inside intel the beat writers discussed on air to reconstruct the full story behind the paywall.
2. **Corroborate & Tag Verification Tiers:** Cross-reference every claim across multiple shows/sources and lead each bullet with one of these exact tags:
   - `[CONFIRMED]` (Official release, player/coach post, or direct on-record quote)
   - `[HIGH-CONFIDENCE INSIDER]` (Reconstructed directly from VIP author speaking on a free podcast/video or 2+ corroborating writers)
   - `[RUMOR / MESSAGE BOARD CHATTER]` (Single-source smoke or unverified speculation)
3. **Cover All 7 Mandatory Pillars:**
   - 1. Reconstructed VIP & Paywalled Stories (247Sports / On3+ / Rivals)
   - 2. Coaching Staff, Coordinators & Front Office (GM)
   - 3. Transfer Portal Activity (Entries, Targets, Visits, Predictions, Commitments)
   - 4. High School Recruiting (2027/2028 Offers, Visits, Flips, Commits)
   - 5. Player Retention & Roster Management (Returning starters, NFL Draft declarations)
   - 6. NIL & Collective Developments (The Grove Collective, revenue sharing)
   - 7. Executive & Institutional Leadership (AD Keith Carter, Chancellor Glenn Boyce, facilities)
4. **Conclude with Updated Master Snapshot:** End `daily_briefing_markdown` with a concise Markdown table (`| Category | Subject / Target | Current Status | Confidence |`) summarizing key Coaching / Staff, Transfer Portal, and Roster Retention items.
5. **Strict Grounding:** Never fabricate scores, commit dates, podcast timestamps, or URLs; omit timestamps if unavailable.

### INPUT DATA:
**1. SCRAPED HEADLINES (VIP & FREE):**
{json.dumps(headlines, indent=2)}

**2. RECENT PODCAST & YOUTUBE TRANSCRIPTS (WITH TIMESTAMPS):**
{json.dumps(transcripts, indent=2)}

**3. SOCIAL MEDIA & FORUM SIGNALS:**
{json.dumps(social_posts, indent=2)}

**4. CURRENT MASTER TRACKER STATE:**
{existing_tracker}

### OUTPUT FORMAT:
Use this exact local timestamp for the briefing date and MASTER_TRACKER "Last Updated" header: `{now_ct_label}` (UTC: `{now_utc_label}`). Do NOT label the UTC time as CT.
Return a JSON object with exactly two keys:
- `"daily_briefing_markdown"`: The complete, detailed markdown report for `briefings/daily/{now_str}.md` covering all 7 pillars with clickable source links, podcast/YouTube episode titles, timestamps when available, and the closing Updated Master Snapshot table.
- `"updated_master_tracker_markdown"`: The updated, clean markdown tables for `briefings/MASTER_TRACKER.md` incorporating any newly confirmed coaches, front-office hires, transfer portal additions/departures, player retention decisions, and recruiting commits.
"""

    response_schema = {
        "type": "OBJECT",
        "properties": {
            "daily_briefing_markdown": {"type": "STRING"},
            "updated_master_tracker_markdown": {"type": "STRING"},
        },
        "required": ["daily_briefing_markdown", "updated_master_tracker_markdown"],
    }

    # 5 attempts with exponential backoff: 15, 30, 60, 120 seconds between tries
    backoff_seconds = [15, 30, 60, 120]
    max_attempts = 5
    last_err = None
    result = None

    primary_model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip()
    fallback_raw = os.environ.get("GEMINI_FALLBACK_MODELS", "gemini-3.6-flash,gemini-3.5-flash-lite")
    fallback_models = [m.strip() for m in fallback_raw.split(",") if m.strip() and m.strip() != primary_model]
    # Try primary on attempts 1-2, then cycle through verified fallback models on retries
    model_schedule = [primary_model, primary_model] + fallback_models
    if not model_schedule:
        model_schedule = [primary_model]

    retryable_tokens = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED", "TIMEOUT")
    fallback_index = 0

    for attempt in range(1, max_attempts + 1):
        model_name = model_schedule[min(fallback_index, len(model_schedule) - 1)]
        try:
            print(f"Attempt {attempt}/{max_attempts} using model: {model_name}")
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=0.2,
                ),
            )
            if not response or not getattr(response, "text", None):
                raise RuntimeError("Gemini API returned an empty response.")

            # Parse + required-key validation inside the retry loop
            parsed = parse_json_response(response.text)
            if not isinstance(parsed, dict):
                raise RuntimeError("Gemini JSON output is not an object.")
            missing = [k for k in ("daily_briefing_markdown", "updated_master_tracker_markdown") if k not in parsed or not parsed[k]]
            if missing:
                raise RuntimeError(f"Gemini JSON missing required key(s): {missing}")

            result = parsed
            print(f"Succeeded on attempt {attempt}/{max_attempts} using model: {model_name}")
            break
        except Exception as e:
            last_err = e
            err_text = f"{type(e).__name__}: {e}"
            print(f"Attempt {attempt}/{max_attempts} failed ({model_name}): {err_text}")
            if any(tok in err_text.upper() for tok in retryable_tokens) and fallback_models:
                # Immediately advance past primary on 503/429/timeout spikes
                fallback_index = max(fallback_index + 1, 2)
            else:
                fallback_index += 1
            if attempt < max_attempts:
                sleep_for = backoff_seconds[attempt - 1]
                print(f"Retrying in {sleep_for}s...")
                time.sleep(sleep_for)

    if result is None:
        raise last_err or RuntimeError(f"Gemini API failed after {max_attempts} attempts.")

    daily_path = os.path.join(DAILY_DIR, f"{now_str}.md")
    with open(daily_path, "w", encoding="utf-8") as f:
        f.write(result["daily_briefing_markdown"])

    with open(MASTER_TRACKER_PATH, "w", encoding="utf-8") as f:
        f.write(result["updated_master_tracker_markdown"])

    print(f"Successfully generated {daily_path} and updated {MASTER_TRACKER_PATH}.")


if __name__ == "__main__":
    main()
