"""Real-time Spanish weather adapter backed by Open-Meteo and ipwho.is."""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

_WMO_SPANISH: dict[int, str] = {
    0: "despejado",
    1: "mayormente despejado",
    2: "parcialmente nublado",
    3: "nublado",
    45: "con niebla",
    48: "con niebla helada",
    51: "con llovizna debil",
    53: "con llovizna moderada",
    55: "con llovizna intensa",
    61: "con lluvia debil",
    63: "con lluvia moderada",
    65: "con lluvia intensa",
    66: "con lluvia helada",
    67: "con lluvia helada fuerte",
    71: "con nieve debil",
    73: "con nieve moderada",
    75: "con nieve intensa",
    80: "con chaparrones leves",
    81: "con chaparrones moderados",
    82: "con chaparrones fuertes",
    95: "con tormenta electrica",
    96: "con tormenta y granizo leve",
    99: "con tormenta y granizo fuerte",
}


def describe_wmo_code(code: int) -> str:
    return _WMO_SPANISH.get(code, "con cielo variable")


def _http_get_json(url: str, timeout: float = 6.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "ryoku-omi/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


class OpenMeteoWeather:
    """Zero-API-key live weather adapter with cached IP geolocation and city geocoding."""

    def __init__(self) -> None:
        self._cached_location: tuple[str, float, float] | None = None

    def _resolve_local_sync(self) -> tuple[str, float, float]:
        if self._cached_location is not None:
            return self._cached_location
        data = _http_get_json("https://ipwho.is/", timeout=5.0)
        city = str(data.get("city") or "tu ubicacion")
        lat = float(data["latitude"])
        lon = float(data["longitude"])
        self._cached_location = (city, lat, lon)
        return self._cached_location

    def _resolve_city_sync(self, city: str) -> tuple[str, float, float]:
        q = urllib.parse.quote(city.strip())
        data = _http_get_json(
            f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&language=es&format=json",
            timeout=5.0,
        )
        results = data.get("results") or []
        if not results:
            raise ValueError(f"No encontre la ciudad {city}")
        top = results[0]
        label = str(top.get("name") or city)
        return label, float(top["latitude"]), float(top["longitude"])

    def _fetch_summary_sync(self, *, city: str | None, tomorrow: bool) -> str:
        label, lat, lon = self._resolve_city_sync(city) if city else self._resolve_local_sync()
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat:.4f}&longitude={lon:.4f}"
            "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m"
            "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"
            "&timezone=auto&forecast_days=2"
        )
        data = _http_get_json(url, timeout=6.0)
        current = data.get("current") or {}
        daily = data.get("daily") or {}

        max_list = daily.get("temperature_2m_max") or []
        min_list = daily.get("temperature_2m_min") or []
        rain_list = daily.get("precipitation_probability_max") or []
        code_list = daily.get("weather_code") or []

        if tomorrow and len(max_list) > 1:
            t_min = round(float(min_list[1]))
            t_max = round(float(max_list[1]))
            rain = int(rain_list[1]) if len(rain_list) > 1 else 0
            cond = describe_wmo_code(int(code_list[1])) if len(code_list) > 1 else ""
            rain_part = f" con {rain} por ciento de probabilidad de lluvia" if rain >= 20 else ""
            return f"Mañana en {label} va a estar {cond}, minima de {t_min} y maxima de {t_max} grados{rain_part}."

        temp = round(float(current.get("temperature_2m", 0)))
        feels = round(float(current.get("apparent_temperature", temp)))
        wind = round(float(current.get("wind_speed_10m", 0)))
        cond = describe_wmo_code(int(current.get("weather_code", 0)))

        extra = []
        if abs(feels - temp) >= 2:
            extra.append(f"sensacion termica de {feels}")
        if max_list and min_list:
            extra.append(
                f"minima de {round(float(min_list[0]))} y maxima de {round(float(max_list[0]))}"
            )
        if rain_list and int(rain_list[0]) >= 20:
            extra.append(f"{int(rain_list[0])} por ciento de probabilidad de lluvia")
        elif wind >= 20:
            extra.append(f"viento de {wind} kilometros por hora")

        tail = (", " + ", ".join(extra)) if extra else ""
        return f"En {label} hace {temp} grados y esta {cond}{tail}."

    async def get_summary(self, *, city: str | None = None, tomorrow: bool = False) -> str:
        try:
            return await asyncio.to_thread(self._fetch_summary_sync, city=city, tomorrow=tomorrow)
        except Exception as exc:
            log.warning("Weather fetch failed: %s", exc)
            return "No pude consultar el clima en este momento."
