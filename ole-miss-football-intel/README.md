# Ole Miss Football Intelligence (`ole-miss-football-intel`)

Automated end-to-end intelligence pipeline monitoring **Ole Miss Rebels Football** across coaching searches, transfer portal activity, high school recruiting, player retention, NIL collectives, front office moves, and institutional leadership—including paywalled VIP/On3+ story reconstruction via free beat-writer podcasts and YouTube broadcasts.

## Architecture

- `config/sources.json`: Registry of YouTube RSS feeds, podcast RSS feeds, public/VIP headline targets, and key entities.
- `config/roster_and_staff.json`: Living baseline of coaching staff, front office, leadership, and key players.
- `config/paywall_reconstruction_skill.md`: Analyst methodology for reconstructing 247Sports VIP & On3+ stories from free audio/video.
- `scripts/fetch_headlines.py`: Scrapes public headlines & VIP tags from On3, 247Sports, Rivals, and OleMissSports.com.
- `scripts/fetch_social.py`: Queries public Google News / social web indexes for X, Instagram, Facebook, and Reddit chatter.
- `scripts/fetch_media.py`: Extracts YouTube captions (`youtube-transcript-api`) and transcribes podcast RSS audio (`yt-dlp` + `openai-whisper`).
- `scripts/synthesize_brief.py`: Uses Gemini (`gemini-2.5-pro`) to cross-reference headlines, transcripts, and social signals into `briefings/daily/` and `briefings/MASTER_TRACKER.md`.
- `.github/workflows/intel_pipeline.yml`: Automated GitHub Actions cron running every 4 hours.

## Setup & Deployment

1. Create a private GitHub repository `Fluff421/ole-miss-football-intel` and push this directory:
   ```bash
   git remote add origin https://github.com/Fluff421/ole-miss-football-intel.git
   git push -u origin main
   ```
2. Add your Gemini API key in GitHub under **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `GEMINI_API_KEY`
3. Trigger the workflow manually via **Actions → Ole Miss Football Intelligence Pipeline → Run workflow**, or let the 4-hour cron execute automatically.

## Manual Local Run

```bash
pip install -r requirements.txt
export GEMINI_API_KEY="your-api-key"
python scripts/fetch_headlines.py
python scripts/fetch_social.py
python scripts/fetch_media.py
python scripts/synthesize_brief.py
```
