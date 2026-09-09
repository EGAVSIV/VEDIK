import os
import json
import math
import datetime
from collections import defaultdict

import pytz
import swisseph as swe
from flask import Flask, jsonify, request, render_template

app = Flask(__name__, static_folder="static", template_folder="templates")

# =========================================================
# EPHEMERIS SETUP
# =========================================================
# Put your Swiss Ephemeris .se1 files inside an "ephe" folder
# next to this file (or set the EPHE_PATH env var on Render).
# If no files are found, we silently fall back to the built-in
# Moshier analytical ephemeris (slightly less precise, but needs
# no data files at all, so the app still works out of the box).
EPHE_PATH = os.environ.get("EPHE_PATH", os.path.join(os.path.dirname(__file__), "ephe"))
swe.set_ephe_path(EPHE_PATH)
swe.set_sid_mode(swe.SIDM_LAHIRI)

_has_ephe_files = any(
    f.lower().endswith((".se1", ".se2"))
    for f in (os.listdir(EPHE_PATH) if os.path.isdir(EPHE_PATH) else [])
)
CALC_FLAG = swe.FLG_SWIEPH if _has_ephe_files else swe.FLG_MOSEPH
FLAGS = CALC_FLAG | swe.FLG_SIDEREAL

IST = pytz.timezone("Asia/Kolkata")

# =========================================================
# STATIC ASTROLOGICAL TABLES
# =========================================================
SIGNS = ["मेष", "वृषभ", "मिथुन", "कर्क", "सिंह", "कन्या",
         "तुला", "वृश्चिक", "धनु", "मकर", "कुंभ", "मीन"]

SIGNS_EN = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
            "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]

NAKSHATRAS = [
    ("अश्विनी", "केतु"), ("भरणी", "शुक्र"), ("कृत्तिका", "सूर्य"),
    ("रोहिणी", "चन्द्र"), ("मृगशिरा", "मंगल"), ("आर्द्रा", "राहु"),
    ("पुनर्वसु", "बृहस्पति"), ("पुष्य", "शनि"), ("आश्लेषा", "बुध"),
    ("मघा", "केतु"), ("पूर्व फाल्गुनी", "शुक्र"), ("उत्तर फाल्गुनी", "सूर्य"),
    ("हस्त", "चन्द्र"), ("चित्रा", "मंगल"), ("स्वाति", "राहु"),
    ("विशाखा", "बृहस्पति"), ("अनुराधा", "शनि"), ("ज्येष्ठा", "बुध"),
    ("मूला", "केतु"), ("पूर्वाषाढा", "शुक्र"), ("उत्तराषाढा", "सूर्य"),
    ("श्रवण", "चन्द्र"), ("धनिष्ठा", "मंगल"), ("शतभिषा", "राहु"),
    ("पूर्वभाद्रपदा", "बृहस्पति"), ("उत्तरभाद्रपदा", "शनि"), ("रेवती", "बुध"),
]

PLANETS = [
    ("सूर्य", swe.SUN, "सू."),
    ("चन्द्र", swe.MOON, "च."),
    ("मंगल", swe.MARS, "मं."),
    ("बुध", swe.MERCURY, "बु."),
    ("बृहस्पति", swe.JUPITER, "बृह"),
    ("शुक्र", swe.VENUS, "शु"),
    ("शनि", swe.SATURN, "शनि"),
    ("राहु", swe.MEAN_NODE, "रा."),
]

TITHI_NAMES = ["प्रतिपदा", "द्वितीया", "तृतीया", "चतुर्थी", "पंचमी", "षष्ठी", "सप्तमी",
               "अष्टमी", "नवमी", "दशमी", "एकादशी", "द्वादशी", "त्रयोदशी", "चतुर्दशी",
               "पूर्णिमा", "प्रतिपदा", "द्वितीया", "तृतीया", "चतुर्थी", "पंचमी", "षष्ठी",
               "सप्तमी", "अष्टमी", "नवमी", "दशमी", "एकादशी", "द्वादशी", "त्रयोदशी",
               "चतुर्दशी", "अमावस्या"]

CHOGHADIYA_DAY = ["उद्वेग", "चर", "लाभ", "अमृत", "काल", "शुभ", "रोग", "उद्वेग"]

NAK_SIZE = 13 + 1 / 3

# =========================================================
# LOCATION DATA  (INDIALL.json expected in project root)
# =========================================================
_LOCATIONS_CACHE = None


def load_locations():
    global _LOCATIONS_CACHE
    if _LOCATIONS_CACHE is not None:
        return _LOCATIONS_CACHE

    path_json = os.path.join(os.path.dirname(__file__), "INDIALL.json")
    locations = []

    if os.path.exists(path_json):
        with open(path_json, "r", encoding="utf-8") as f:
            raw = json.load(f)
        for row in raw:
            row = {k.strip(): v for k, v in row.items()}
            district = row.get("District")
            state = row.get("State")
            lat = row.get("Latitude")
            lon = row.get("Longitude")
            if district is None or state is None or lat is None or lon is None:
                continue
            locations.append({
                "label": f"{district} – {state}",
                "lat": float(lat),
                "lon": float(lon),
            })
    else:
        # Fallback so the app still boots even without the data file.
        locations = [
            {"label": "Mumbai City – MAHARASHTRA", "lat": 18.9750, "lon": 72.8258},
            {"label": "New Delhi – DELHI", "lat": 28.6139, "lon": 77.2090},
            {"label": "Jaipur – RAJASTHAN", "lat": 26.9124, "lon": 75.7873},
        ]

    _LOCATIONS_CACHE = locations
    return locations


# =========================================================
# CORE ASTRO CALCULATIONS  (ported from the Streamlit app)
# =========================================================
def nakshatra_pada(lon):
    pada_size = NAK_SIZE / 4
    idx = int(lon // NAK_SIZE) % 27
    pada = int((lon % NAK_SIZE) // pada_size) + 1
    return NAKSHATRAS[idx][0], NAKSHATRAS[idx][1], pada


def get_positions(dt_utc):
    jd = swe.julday(dt_utc.year, dt_utc.month, dt_utc.day,
                     dt_utc.hour + dt_utc.minute / 60)

    pos, retro = {}, {}
    ay = swe.get_ayanamsa_ut(jd)

    for name, code, sym in PLANETS:
        r, _ = swe.calc_ut(jd, code, FLAGS)
        lon = (r[0] - ay) % 360
        pos[name] = lon
        retro[name] = r[3] < 0

    pos["केतु"] = (pos["राहु"] + 180) % 360
    retro["केतु"] = retro["राहु"]

    return pos, retro, jd


def get_sun_moon_times(date, lat, lon):
    jd = swe.julday(date.year, date.month, date.day, 0)
    geopos = (lon, lat, 0)

    rs = swe.rise_trans(jd, swe.SUN, swe.CALC_RISE | swe.BIT_DISC_CENTER, geopos)
    ss = swe.rise_trans(jd, swe.SUN, swe.CALC_SET | swe.BIT_DISC_CENTER, geopos)
    mr = swe.rise_trans(jd, swe.MOON, swe.CALC_RISE, geopos)
    ms = swe.rise_trans(jd, swe.MOON, swe.CALC_SET, geopos)

    def jd_to_time(res):
        try:
            if res[0] != 0:
                return "—"
            y, m, d, h = swe.revjul(res[1][0])
            hour = int(h)
            minute = int((h - hour) * 60)
            dt_utc = datetime.datetime(y, m, d, hour, minute, tzinfo=pytz.utc)
            dt_ist = dt_utc.astimezone(IST)
            return dt_ist.strftime("%H:%M")
        except Exception:
            return "—"

    return (jd_to_time(rs), jd_to_time(ss), jd_to_time(mr), jd_to_time(ms))


def get_tithi(moon_lon, sun_lon):
    diff = (moon_lon - sun_lon) % 360
    tithi_index = int(diff / 12)
    return TITHI_NAMES[tithi_index]


def get_running_choghadiya(current_time, sunrise, sunset):
    try:
        sr = datetime.datetime.strptime(sunrise, "%H:%M")
        ss = datetime.datetime.strptime(sunset, "%H:%M")
        now = datetime.datetime.strptime(current_time, "%H:%M")
        day_duration = (ss - sr).seconds / 8

        for i in range(8):
            start = sr + datetime.timedelta(seconds=i * day_duration)
            end = start + datetime.timedelta(seconds=day_duration)
            if start <= now <= end:
                return CHOGHADIYA_DAY[i]
    except Exception:
        pass
    return "रात्रि चोघड़िया"


# ---------------------------------------------------------
# SVG chart generator (same visual layout as the Streamlit app)
# ---------------------------------------------------------
def generate_svg(pos, retro):
    cx, cy = 350, 350
    OUTER_R = 340
    INNER_R = 330
    LINE_R = 330
    RASHI_R = 298
    BASE_PLANET_R = 235
    STACK_GAP = 36

    moon_nak, _, moon_pada = nakshatra_pada(pos["चन्द्र"])

    svg = f"""
    <svg width="700" height="700" viewBox="0 0 700 700" style="margin:auto;display:block">
    <defs>
        <radialGradient id="glow">
            <stop offset="70%" stop-color="#0a1e3a"/>
            <stop offset="100%" stop-color="#3fa9f5"/>
        </radialGradient>
    </defs>
    <circle cx="{cx}" cy="{cy}" r="{OUTER_R}" fill="url(#glow)"/>
    <circle cx="{cx}" cy="{cy}" r="{INNER_R}" fill="#050b18" stroke="#88c9ff" stroke-width="3"/>
    <text x="{cx}" y="{cy - 12}" fill="#ffd700" font-size="15" font-weight="bold" text-anchor="middle">नक्षत्र: {moon_nak}</text>
    <text x="{cx}" y="{cy + 12}" fill="#00e6ff" font-size="13" font-weight="bold" text-anchor="middle">(पद {moon_pada})</text>
    """

    for i in range(12):
        ang = math.radians(90 - i * 30)
        x = cx + LINE_R * math.cos(ang)
        y = cy - LINE_R * math.sin(ang)
        svg += f'<line x1="{cx}" y1="{cy}" x2="{x}" y2="{y}" stroke="#ffd700" stroke-opacity="0.6" stroke-width="1.5"/>'

    for i in range(12):
        ang = math.radians(90 - (i * 30 + 15))
        x = cx + RASHI_R * math.cos(ang)
        y = cy - RASHI_R * math.sin(ang)
        svg += f'<text x="{x}" y="{y}" fill="#00e6ff" font-size="18" font-weight="bold" text-anchor="middle" dominant-baseline="middle">{SIGNS[i]}</text>'

    groups = defaultdict(list)
    for name, code, sym in PLANETS:
        rashi = int(pos[name] // 30)
        groups[rashi].append((name, sym, pos[name]))

    ketu_deg = pos["केतु"]
    groups[int(ketu_deg // 30)].append(("केतु", "के.", ketu_deg))

    for rashi, plist in groups.items():
        sector_deg = 90 - (rashi * 30 + 15)
        ang = math.radians(sector_deg)
        raw_rot = -sector_deg
        norm_rot = raw_rot % 360
        rot_angle = raw_rot + 180 if 90 < norm_rot < 270 else raw_rot

        for i, (name, sym, lon) in enumerate(plist):
            r = BASE_PLANET_R - i * STACK_GAP
            px = cx + r * math.cos(ang)
            py = cy - r * math.sin(ang)
            deg_in_sign = lon % 30
            p_nak, _, p_pada = nakshatra_pada(lon)
            color = "#ff4d4d" if retro.get(name, False) else "#79e887"

            svg += f"""
            <circle cx="{px}" cy="{py}" r="11" fill="{color}" stroke="#0b3d1f" stroke-width="1"/>
            <text x="{px}" y="{py}" font-size="10" font-weight="bold" fill="black" text-anchor="middle" dominant-baseline="middle">{sym}</text>
            <text x="{px}" y="{py + 16}" font-size="9" font-weight="bold" fill="#ffd700" text-anchor="middle">{deg_in_sign:.1f}°</text>
            """

            nak_r = r - 26
            tx = cx + nak_r * math.cos(ang)
            ty = cy - nak_r * math.sin(ang)
            svg += f"""
            <text x="{tx}" y="{ty}" font-size="9" font-weight="bold" fill="#9bf6ff" text-anchor="middle"
                  dominant-baseline="middle" transform="rotate({rot_angle}, {tx}, {ty})">{p_nak} ({p_pada})</text>
            """

    svg += "</svg>"
    return svg


# ---------------------------------------------------------
# Angular helpers for aspects / transitions
# ---------------------------------------------------------
def angular_diff(a, b):
    d = abs(a - b) % 360
    return min(d, 360 - d)


def moon_sun_diff(moon_deg, sun_deg):
    diff = (moon_deg - sun_deg) % 360
    return min(diff, 360 - diff)


def zodiac_name(deg):
    return SIGNS[int(deg // 30)]


def nakshatra_name(deg):
    return NAKSHATRAS[int(deg // NAK_SIZE) % 27][0]


def build_timeline(start_dt_utc, days, step_minutes):
    """Precompute planet positions once; reused by every detector below
    so we don't recompute swisseph calls three separate times."""
    total_steps = int((days * 24 * 60) / step_minutes)
    timeline = []
    for step in range(total_steps + 1):
        dt = start_dt_utc + datetime.timedelta(minutes=step * step_minutes)
        pos, retro, _ = get_positions(dt)
        timeline.append((dt, pos, retro))
    return timeline


def find_upcoming_aspects(timeline, max_days=10):
    events = []
    seen = set()
    cutoff = timeline[0][0] + datetime.timedelta(days=max_days)
    prev_pos = None

    for dt, pos, _ in timeline:
        if dt > cutoff:
            break
        if prev_pos is None:
            prev_pos = pos
            continue

        planets = list(pos.keys())
        for i in range(len(planets)):
            for j in range(i + 1, len(planets)):
                p1, p2 = planets[i], planets[j]
                prev_diff = angular_diff(prev_pos[p1], prev_pos[p2])
                curr_diff = angular_diff(pos[p1], pos[p2])

                if prev_diff > 1 and curr_diff <= 1:
                    key = (p1, p2, "Conjunction")
                    if key not in seen:
                        seen.add(key)
                        events.append({"aspect": "Conjunction", "planets": f"{p1} ☌ {p2}", "time": dt})

                if prev_diff < 179 and curr_diff >= 179:
                    key = (p1, p2, "Opposition")
                    if key not in seen:
                        seen.add(key)
                        events.append({"aspect": "Opposition", "planets": f"{p1} ☍ {p2}", "time": dt})
        prev_pos = pos

    events.sort(key=lambda e: e["time"])
    return events


def find_amavasya_purnima(timeline, max_days=30):
    events = {
        "Amavasya": {"start": None, "end": None},
        "Purnima": {"start": None, "end": None},
    }
    cutoff = timeline[0][0] + datetime.timedelta(days=max_days)
    prev_diff = None

    for dt, pos, _ in timeline:
        if dt > cutoff:
            break
        diff = moon_sun_diff(pos["चन्द्र"], pos["सूर्य"])

        if prev_diff is not None:
            if prev_diff > 12 and diff <= 12 and events["Amavasya"]["start"] is None:
                events["Amavasya"]["start"] = dt
            if (events["Amavasya"]["start"] and prev_diff > 0.5 and diff <= 0.5
                    and events["Amavasya"]["end"] is None):
                events["Amavasya"]["end"] = dt
            if prev_diff < 168 and diff >= 168 and events["Purnima"]["start"] is None:
                events["Purnima"]["start"] = dt
            if (events["Purnima"]["start"] and prev_diff < 179.5 and diff >= 179.5
                    and events["Purnima"]["end"] is None):
                events["Purnima"]["end"] = dt

        prev_diff = diff
        if all(v["end"] for v in events.values()):
            break

    return events


def find_transitions(timeline, max_days=10):
    events = []
    FAST_PLANETS = ["चन्द्र", "बुध", "शुक्र", "सूर्य"]
    cutoff = timeline[0][0] + datetime.timedelta(days=max_days)
    prev_pos = None

    for dt, pos, _ in timeline:
        if dt > cutoff:
            break
        if prev_pos is None:
            prev_pos = pos
            continue

        for planet in FAST_PLANETS:
            prev_sign = zodiac_name(prev_pos[planet])
            curr_sign = zodiac_name(pos[planet])
            if prev_sign != curr_sign:
                events.append({"type": "Zodiac Change", "planet": planet,
                                "from": prev_sign, "to": curr_sign, "time": dt})

            prev_nak = nakshatra_name(prev_pos[planet])
            curr_nak = nakshatra_name(pos[planet])
            if prev_nak != curr_nak:
                events.append({"type": "Nakshatra Change", "planet": planet,
                                "from": prev_nak, "to": curr_nak, "time": dt})
        prev_pos = pos

    return events


# =========================================================
# ROUTES
# =========================================================
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/locations")
def api_locations():
    return jsonify(load_locations())


@app.route("/api/full")
def api_full():
    """
    One call, everything the dashboard needs:
      ?date=YYYY-MM-DD&time=HH:MM&lat=..&lon=..
    """
    try:
        date_str = request.args.get("date")
        time_str = request.args.get("time")
        lat = float(request.args.get("lat", 18.9750))
        lon = float(request.args.get("lon", 72.8258))

        date = datetime.date.fromisoformat(date_str) if date_str else datetime.date.today()
        if time_str:
            hh, mm = time_str.split(":")
            time = datetime.time(int(hh), int(mm))
        else:
            time = datetime.datetime.now(IST).time()

        dt_ist = IST.localize(datetime.datetime.combine(date, time))
        dt_utc = dt_ist.astimezone(pytz.utc)

        pos, retro, jd = get_positions(dt_utc)

        ascmc, _ = swe.houses_ex(jd, lat, lon, b'P', FLAGS)
        lagna_deg = ascmc[0] % 360
        lagna_sign = SIGNS[int(lagna_deg // 30)]

        moon_nak, moon_lord, moon_pada = nakshatra_pada(pos["चन्द्र"])
        sunrise, sunset, moonrise, moonset = get_sun_moon_times(date, lat, lon)
        tithi = get_tithi(pos["चन्द्र"], pos["सूर्य"])
        current_time_str = dt_ist.strftime("%H:%M")
        choghadiya = get_running_choghadiya(current_time_str, sunrise, sunset)

        summary = {
            "चन्द्र नक्षत्र": moon_nak,
            "नक्षत्र पद": moon_pada,
            "नक्षत्र स्वामी": moon_lord,
            "लग्न": lagna_sign,
            "लग्न अंश": f"{lagna_deg:.2f}°",
            "तिथि": tithi,
            "चोघड़िया (चल रहा)": choghadiya,
            "सूर्योदय": sunrise,
            "सूर्यास्त": sunset,
            "चंद्र उदय": moonrise,
            "चंद्र अस्त": moonset,
            "समय (IST)": dt_ist.strftime("%d-%b-%Y %H:%M"),
        }

        planet_rows = []
        for p, code, sym in PLANETS:
            nak, lord, pada = nakshatra_pada(pos[p])
            planet_rows.append({
                "planet": p,
                "degree": f"{pos[p]:.2f}°",
                "sign": SIGNS[int(pos[p] // 30)],
                "nakshatra": f"{nak} (पद {pada})",
                "status": "↺🔴 वक्री" if retro[p] else "↻🟢 मार्गी",
            })
        nak, lord, pada = nakshatra_pada(pos["केतु"])
        planet_rows.append({
            "planet": "केतु",
            "degree": f"{pos['केतु']:.2f}°",
            "sign": SIGNS[int(pos['केतु'] // 30)],
            "nakshatra": f"{nak} (पद {pada})",
            "status": "↺🔴 वक्री" if retro["केतु"] else "↻🟢 मार्गी",
        })

        # One shared 30-day / 30-min timeline feeds aspects, transitions
        # (10 days) and amavasya/purnima (30 days).
        timeline = build_timeline(dt_utc, days=30, step_minutes=30)

        aspects = find_upcoming_aspects(timeline, max_days=10)
        transitions = find_transitions(timeline, max_days=10)
        amavasya_purnima = find_amavasya_purnima(timeline, max_days=30)

        def fmt_events(evts):
            out = []
            for e in evts:
                t_ist = e["time"].astimezone(IST)
                row = dict(e)
                row["date"] = t_ist.strftime("%d-%b-%Y")
                row["time_ist"] = t_ist.strftime("%H:%M")
                del row["time"]
                out.append(row)
            return out

        def fmt_ap(evts):
            out = {}
            for name, data in evts.items():
                if data["start"] and data["end"]:
                    out[name] = {
                        "start": data["start"].astimezone(IST).strftime("%d-%b-%Y %H:%M IST"),
                        "end": data["end"].astimezone(IST).strftime("%d-%b-%Y %H:%M IST"),
                    }
                else:
                    out[name] = None
            return out

        return jsonify({
            "svg": generate_svg(pos, retro),
            "summary": summary,
            "planets": planet_rows,
            "aspects": fmt_events(aspects),
            "transitions": fmt_events(transitions),
            "amavasya_purnima": fmt_ap(amavasya_purnima),
            "resolved_date": date.isoformat(),
            "resolved_time": time.strftime("%H:%M"),
        })

    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
