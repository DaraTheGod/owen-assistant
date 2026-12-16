"""Web: open sites, play on YouTube, weather (Open-Meteo, free, no key)."""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
import webbrowser

from owen.skills.base import Tool, tool

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/140.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}

SITES = {"youtube": "https://www.youtube.com", "gmail": "https://mail.google.com",
         "google": "https://www.google.com", "github": "https://github.com",
         "facebook": "https://www.facebook.com", "messenger": "https://www.messenger.com",
         "outlook": "https://outlook.live.com/mail", "chatgpt": "https://chatgpt.com",
         "netflix": "https://www.netflix.com", "maps": "https://maps.google.com",
         "telegram web": "https://web.telegram.org", "claude": "https://claude.ai"}


def http_get(url: str, timeout: float = 10) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def open_website(site: str, prefer_app: bool = True) -> str:
    key = site.strip().lower()
    if prefer_app and key in SITES:  # "open youtube" -> the YouTube app if it's installed
        from owen.skills.system import open_installed_app
        try:
            app = open_installed_app(key)
        except Exception:
            log.exception("app lookup failed for %s", key)
            app = None
        if app:
            return f"Opening {app}."
    url = SITES.get(key)
    if not url:
        if re.match(r"^https?://", key):
            url = site.strip()
        elif re.match(r"^[\w-]+(\.[\w-]+)+(/.*)?$", key):
            url = "https://" + site.strip()
        else:
            url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(site)
    webbrowser.open(url)
    return f"Opening {site}."


def first_video_id(html: str) -> str | None:
    m = re.search(r'"videoId":"([\w-]{11})"', html)
    return m.group(1) if m else None


def play_on_youtube(query: str) -> str:
    results = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    try:
        vid = first_video_id(http_get(results))
    except Exception:
        log.exception("youtube search failed")
        vid = None
    if vid:
        webbrowser.open(f"https://www.youtube.com/watch?v={vid}")
        return f"Playing {query} on YouTube."
    webbrowser.open(results)
    return f"Here are YouTube results for {query}."


def web_search(query: str) -> str:
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(query))
    return f"Searching for {query}."


WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain",
       65: "heavy rain", 71: "light snow", 73: "snow", 75: "heavy snow", 80: "rain showers",
       81: "rain showers", 82: "violent rain showers", 95: "thunderstorms", 96: "thunderstorms with hail",
       99: "thunderstorms with hail"}


def locate(city: str) -> tuple[float, float, str] | None:
    if city:
        q = urllib.parse.urlencode({"name": city, "count": 1, "language": "en"})
        data = json.loads(http_get(f"https://geocoding-api.open-meteo.com/v1/search?{q}"))
        if not data.get("results"):
            return None
        r = data["results"][0]
        return r["latitude"], r["longitude"], r["name"]
    data = json.loads(http_get("https://ipapi.co/json/"))  # rough location from IP
    return data["latitude"], data["longitude"], data.get("city", "your area")


def weather(city: str = "", default_city: str = "", units: str = "metric") -> str:
    try:
        loc = locate(city or default_city)
        if not loc:
            return f"I couldn't find a place called {city}."
        lat, lon, name = loc
        imperial = units == "imperial"
        q = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 1,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "temperature_unit": "fahrenheit" if imperial else "celsius",
            "wind_speed_unit": "mph" if imperial else "kmh"})
        d = json.loads(http_get(f"https://api.open-meteo.com/v1/forecast?{q}"))
    except Exception:
        log.exception("weather failed")
        return "I couldn't reach the weather service."
    c, day = d["current"], d["daily"]
    deg = "°F" if units == "imperial" else "°C"
    sky = WMO.get(c["weather_code"], "mixed")
    return (f"{name}: {sky}, {round(c['temperature_2m'])}{deg} (feels like {round(c['apparent_temperature'])}). "
            f"Today {round(day['temperature_2m_min'][0])} to {round(day['temperature_2m_max'][0])}{deg}, "
            f"{day['precipitation_probability_max'][0]}% chance of rain.")


def setup(context: dict) -> list[Tool]:
    cfg = (context.get("cfg") or {}).get("skills", {}) or {}

    def weather_tool(city: str = "") -> str:
        return weather(city, cfg.get("weather_city", ""), cfg.get("units", "metric"))

    return [
        tool("open_website", "Open a website by name or URL in the browser.",
             {"site": {"type": "string"}})(open_website),
        tool("play_on_youtube", "Search YouTube and play the first matching video (music, videos).",
             {"query": {"type": "string"}})(play_on_youtube),
        tool("web_search", "Open a Google search in the browser for the user to look at.",
             {"query": {"type": "string"}})(web_search),
        tool("weather", "Current weather and today's forecast. city is optional (defaults to home).",
             {"city": {"type": "string"}})(weather_tool),
    ]
