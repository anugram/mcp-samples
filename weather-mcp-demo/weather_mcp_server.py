from typing import Any, Dict

import httpx
from mcp.server.fastmcp import FastMCP  # <-- key change

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

mcp = FastMCP("weather-mcp")  # <-- key change

async def _geocode(location: str) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(GEOCODE_URL, params={"name": location, "count": 1})
        r.raise_for_status()
        data = r.json()
        if not data.get("results"):
            raise ValueError(f"Location not found: {location}")
        return data["results"][0]

async def _forecast(lat: float, lon: float, days: int) -> Dict[str, Any]:
    days = max(1, min(int(days), 7))
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,wind_speed_10m,precipitation",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
        "forecast_days": days,
        "timezone": "auto",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.get(FORECAST_URL, params=params)
        r.raise_for_status()
        return r.json()

@mcp.tool()
async def get_weather(location: str, days: int = 3) -> Dict[str, Any]:
    """Get current conditions + daily forecast for a city (Open-Meteo, no API key)."""
    place = await _geocode(location)
    data = await _forecast(place["latitude"], place["longitude"], days)
    return {
        "query": {"location": location, "days": max(1, min(int(days), 7))},
        "resolved_location": {
            "name": place.get("name"),
            "admin1": place.get("admin1"),
            "country": place.get("country"),
            "latitude": place.get("latitude"),
            "longitude": place.get("longitude"),
        },
        "current": data.get("current", {}),
        "daily_units": data.get("daily_units", {}),
        "daily": data.get("daily", {}),
        "source": "open-meteo",
    }

@mcp.tool()
async def weather_summary(location: str, days: int = 3) -> str:
    """3-bullet summary (good for demos)."""
    w = await get_weather(location, days)
    cur = w.get("current", {})
    name = w["resolved_location"].get("name") or location
    t = cur.get("temperature_2m")
    wind = cur.get("wind_speed_10m")
    precip = cur.get("precipitation")
    d = w["query"]["days"]
    return (
        f"- **{name}** now: {t}°C, wind {wind} km/h, precip {precip} mm\n"
        f"- **{d}-day** forecast returned as structured JSON (daily highs/lows + precipitation)\n"
        f"- Source: **Open-Meteo**"
    )

if __name__ == "__main__":
    # FastMCP run pattern from official docs
    mcp.run(transport="stdio")
