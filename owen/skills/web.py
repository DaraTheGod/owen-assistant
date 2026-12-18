"""Web: open sites, play on YouTube, weather (Open-Meteo, free, no key)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
import time
import urllib.parse
import urllib.request
import webbrowser

from owen.skills import _ads, _input, _win, _youtube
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
TITLES = {"youtube": "YouTube", "facebook": "Facebook", "messenger": "Messenger",
          "outlook": "Outlook", "netflix": "Netflix", "claude": "Claude", "gmail": "Gmail", "google": "Google", "maps": "Google Maps", "telegram web": "Telegram",
          "chatgpt": "ChatGPT", "github": "GitHub"}  # window-title text for each site


def http_get(url: str, timeout: float = 10) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def open_in_chrome(url: str, new_window: bool = False) -> None:
    """Open a URL with Chrome (a new tab in the open window); fall back to the default browser."""
    chrome = _win.chrome_path()
    if chrome:
        args = [chrome] + (["--new-window"] if new_window else []) + [url]
        try:
            subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return
        except OSError:
            log.exception("chrome launch failed")
    webbrowser.open(url, new=1 if new_window else 2)


def navigate_window(hwnd: int, url: str) -> bool:
    """Bring a browser window to the front and load url in its current tab."""
    if not _win.focus(hwnd):
        return False
    time.sleep(0.25)
    _input.hotkey("ctrl", "l")
    time.sleep(0.1)
    _input.type_text(url)
    _input.tap("enter")
    return True


def site_key(site: str) -> str:
    return site.strip().lower().removeprefix("www.").removesuffix(".com")


def open_website(site: str, new: bool = False, prefer_app: bool = True) -> str:
    key = site_key(site)
    known = key in SITES
    if known and prefer_app and not new:      # the app is open already: that, not a tab
        from owen.skills import _apps
        if found := _apps.find(key):
            _win.focus(found[0].hwnd)
            return f"Switching to {_apps.label(found[0])}."
    if known and not new:  # reuse a window that already shows it
        win = _win.find_window(TITLES.get(key, key))
        if win and _win.focus(win[0]):
            return f"Switching to {TITLES.get(key, site.strip())}."
    if known and prefer_app and not new:  # "open youtube" -> the YouTube app if it's installed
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
        raw = site.strip()
        if re.match(r"^https?://", raw, re.I):
            url = raw
        elif re.match(r"^[\w-]+(\.[\w-]+)+(/.*)?$", raw):
            url = "https://" + raw
        else:
            url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(raw)
    open_in_chrome(url)  # Chrome adds a new tab to the open window
    return f"Opening {site.strip()}" + (" in a new tab." if new else ".")


def first_video_id(html: str) -> str | None:
    m = re.search(r'"videoId":"([\w-]{11})"', html)
    return m.group(1) if m else None


def play_on_youtube(query: str, new: bool = False) -> str:
    """Play the best match, in the YouTube window that is open. Says what really plays, and whether an ad comes first."""
    results = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    try:
        vid = first_video_id(http_get(results))
    except Exception:
        log.exception("youtube search failed")
        vid = None
    _ads.watch()                                  # ads before the video and in the middle of it
    hwnd = 0 if new else (_youtube.window() or _youtube_app())
    if hwnd:
        _win.focus(hwnd)
    tab = bool(hwnd) and _win.is_browser_tab(_input.window_title(hwnd))
    # The app may still be loading: give it a second, longer try before leaving it for a browser tab.
    if hwnd and (_youtube.search(hwnd, query) or (not tab and _youtube.search(hwnd, query, seconds=12))):
        if title := _youtube.start(hwnd, vid or ""):
            return f"Playing {title}." + (" An ad comes first; I'll skip it as soon as it lets me." if _ads.showing(hwnd) else "")
        return f"Searching YouTube for {query}."
    url = f"https://www.youtube.com/watch?v={vid}" if vid else results
    if tab and navigate_window(hwnd, url):
        return f"Playing {query} on YouTube." if vid else f"Here are YouTube results for {query}."
    open_in_chrome(url)
    where = " in Chrome, because the YouTube app didn't take the search" if hwnd else ""
    return (f"Playing {query} on YouTube{where}." if vid else f"Here are YouTube results for {query}{where}.")


def _youtube_app(seconds: float = 12) -> int:
    """No YouTube open: start the YouTube app when it is installed (the user prefers it to a browser tab). Its window."""
    from owen.skills import _apps
    from owen.skills.system import open_installed_app
    try:
        if not open_installed_app("youtube"):
            return 0
    except Exception:  # noqa: BLE001
        log.exception("youtube app")
        return 0
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.4)
        if found := _apps.find("youtube"):
            return found[0].hwnd
    return 0


def search_youtube(query: str) -> str:
    """Show the results, play nothing."""
    hwnd = _youtube.window() or _youtube_app()
    if hwnd:
        _win.focus(hwnd)
    if not (hwnd and _youtube.search(hwnd, query)):
        open_in_chrome("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query))
    return f"Here are the YouTube results for {query}."


def play_on_spotify(query: str) -> str:
    """Open the Spotify app on a search for the query (web player if the app isn't installed)."""
    query = query.strip()
    if not query:
        return "What should I play on Spotify?"
    q = urllib.parse.quote(query)
    from owen.skills import system  # local import: system imports nothing from web
    try:
        system.launch(f"spotify:search:{q}")
    except OSError:
        open_in_chrome(f"https://open.spotify.com/search/{q}")
        return f"Spotify app not found, so I opened {query} in the Spotify web player."
    return f"Searching Spotify for {query}. Pick a result and it'll play."


def app_window(process: str) -> int:
    from owen.skills import _input
    return next((h for h, _ in _win.windows() if _input.process_name(h).lower() == process), 0)


def bring_up(process: str, again: str = "", seconds: float = 20) -> bool:
    """Wait for an app's own window and put it in front. An app that had to start first forgets what it was asked
    to show, so `again` is opened once more when it is up."""
    hwnd, cold, end = app_window(process), False, time.monotonic() + seconds
    while not hwnd and time.monotonic() < end:
        cold = True
        time.sleep(0.3)
        hwnd = app_window(process)
    if not hwnd:
        return False
    if cold and again:
        from owen.skills import system
        time.sleep(2.0)                           # its window is there before it listens
        system.launch(again)
    _win.focus(app_window(process) or hwnd)
    return True


def web_search(query: str) -> str:
    open_in_chrome("https://www.google.com/search?q=" + urllib.parse.quote_plus(query))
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

    if context.get("background") is not None and (cfg.get("skip_ads", True)):
        async def ad_guard() -> None:             # also for videos the user started
            _ads.watch()
        context["background"].append(ad_guard)

    async def youtube_tool(query: str, new: bool = False) -> str:
        """Same here: a list of results is not a playing video."""
        out = await asyncio.to_thread(play_on_youtube, query, new)
        if out.startswith("Searching YouTube") and context.get("llm"):
            from owen.skills._operator import operate
            await asyncio.sleep(1.5)
            return await operate(context, f"YouTube shows the search results for '{query}'. Start playing the best match and "
                                          "check that it is playing.")
        return out

    async def spotify_tool(query: str) -> str:
        """Search, then really press play: showing the results is only half the job."""
        out = await asyncio.to_thread(play_on_spotify, query)
        if not query.strip() or not context.get("llm"):
            return out
        from owen.skills._operator import operate
        where = "Spotify"
        if "web player" not in out and await asyncio.to_thread(bring_up, "spotify.exe",
                                                               f"spotify:search:{urllib.parse.quote(query.strip())}"):
            where = "The Spotify desktop app (its window may be named after a song)"
        await asyncio.sleep(1.5)
        return await operate(context, f"{where} is open on a search for '{query}'. Start playing the best match and "
                                      "check that it is playing. Stay in this window; don't open another one.")

    return [
        tool("open_website", "Open a website by name or URL (reuses an open window; new=true for a new tab).",
             {"site": {"type": "string"}, "new": {"type": "boolean"}})(open_website),
        tool("search_youtube", "Show YouTube's results for a query without playing anything.", {"query": {"type": "string"}})(search_youtube),
        tool("play_on_youtube", "Play the best YouTube match for a query, in the open YouTube window (new=true for a new tab). "
             "When the user leaves the choice to you ('any song'), choose a real song they would like and name it here.",
             {"query": {"type": "string"}, "new": {"type": "boolean"}})(youtube_tool),
        tool("skip_ad", "Skip the ad on YouTube now, or as soon as it can be skipped.", {})(_ads.skip_now),
        tool("play_on_spotify", "Find a song, artist or playlist in Spotify and play it.",
             {"query": {"type": "string"}})(spotify_tool),
        tool("web_search", "Only opens the Google results page for the user to read themselves; nothing is read or answered. Use it only when "
             "they ask to open Google. To search and find something out, use research.",
             {"query": {"type": "string"}})(web_search),
        tool("weather", "Current weather and today's forecast. city is optional (defaults to home).",
             {"city": {"type": "string"}})(weather_tool),
    ]
