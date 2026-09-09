# वेदिक ग्रह घड़ी — द्रिक पंचांग (Render deployment)

This is the Flask + HTML/JS rewrite of the original Streamlit app.
All the astrology math (planet positions, tithi, choghadiya, sunrise/set,
upcoming conjunctions/oppositions, Amavasya/Purnima, sign & nakshatra
transitions, and the SVG "grah ghadi" chart) runs **server-side in
`app.py`**, exposed as one JSON API endpoint. The page in
`templates/index.html` is a plain HTML/CSS/JS dashboard that calls that
API and renders the same chart and tables you had in Streamlit.

## Project layout

```
vedic-app/
├── app.py                 # Flask backend – all calculations + API
├── templates/
│   └── index.html         # Dashboard UI (fetches /api/full)
├── static/                # (empty – reserved for extra JS/CSS if you split it out)
├── ephe/                  # put Swiss Ephemeris .se1 files here (optional)
├── INDIALL.json           # your location list (copy from the GitHub repo)
├── requirements.txt
├── Procfile
├── render.yaml
└── .gitignore
```

## 1. Add your data file

Copy your existing `INDIALL.json` (District / State / Latitude / Longitude
records) from the GitHub repo into the project root, next to `app.py`.
If you only have `INDIALL.parquet`, convert it once locally:

```python
import pandas as pd
pd.read_parquet("INDIALL.parquet").to_json("INDIALL.json", orient="records", force_ascii=False)
```

If this file is missing, the app still boots with 3 fallback cities
(Mumbai, Delhi, Jaipur) so you can verify the deploy first.

## 2. (Optional but recommended) Add Swiss Ephemeris files

The original app used `swe.FLG_SWIEPH`, which needs `.se1` data files.
Download the ones you need (covering your date range) from
`https://www.astro.com/ftp/swisseph/ephe/` and drop them into the `ephe/`
folder. If you don't add them, `app.py` automatically detects that and
falls back to `FLG_MOSEPH` (Swiss Ephemeris's built-in analytical model,
no files needed, accuracy is still good for personal/astrology use — a
few arcseconds off vs. the full JPL-based files).

## 3. Push to GitHub

```bash
cd vedic-app
git init
git add .
git commit -m "Flask + HTML panchang dashboard"
git branch -M main
git remote add origin <your-repo-url>
git push -u origin main
```

## 4. Deploy on Render

**Option A — using `render.yaml` (one click):**
1. Go to [Render Dashboard](https://dashboard.render.com) → **New** → **Blueprint**.
2. Point it at your GitHub repo. Render reads `render.yaml` and creates
   the web service automatically.

**Option B — manual setup:**
1. Render Dashboard → **New** → **Web Service** → connect your repo.
2. Runtime: **Python 3**.
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 60`
5. Plan: Free (or Starter for no cold-starts).
6. Click **Create Web Service**.

Render will build and give you a URL like
`https://vedic-panchang.onrender.com` — open it and the dashboard loads.

## 5. Using the dashboard

- Pick a location from the dropdown (populated from `/api/locations`).
- Pick a date/time, or click **अब** (Now) to jump to the current IST time.
- The page calls `GET /api/full?date=...&time=...&lat=...&lon=...` and
  renders:
  - the SVG "grah ghadi" wheel (same layout/colors as the Streamlit version)
  - ज्योतिष सार (summary: nakshatra, pada, lagna, tithi, choghadiya, sunrise/set, moonrise/set)
  - ग्रह स्थिति (planet table with sign, nakshatra, retrograde status)
  - Amavasya & Purnima windows in the next 30 days
  - Upcoming conjunctions/oppositions in the next 10 days
  - Upcoming sign/nakshatra transitions (Sun, Moon, Mercury, Venus) in the next 10 days

## Notes / things you may want to tweak

- **Performance:** `/api/full` builds one shared 30-day timeline (every
  30 minutes) and reuses it for aspects, transitions, and
  Amavasya/Purnima detection, so a single request typically finishes in
  1–3 seconds. If you want it faster, increase `step_minutes` in
  `build_timeline(...)` inside `app.py` (at the cost of precision on
  exact event timestamps).
- **Caching:** if many people load the same date/time/location, you
  could add a simple in-memory or Redis cache keyed by
  `(date, time, lat, lon)` — not included here to keep the code simple.
- **Streamlit-only extras** (background image, rotating name-style
  banner, `Assets/Raosaab.png` logo) were left out since they were purely
  decorative; the header/quote box in `index.html` is a simplified
  version. Feel free to add your images to `static/` and reference them
  with `<img src="/static/yourfile.png">` in `index.html`.
- **CORS:** not enabled, since the frontend and API are served from the
  same Flask app. If you later split the frontend onto a different
  domain, add `flask-cors`.
