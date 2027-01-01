"""Web browsing and live search adapter powered by Obscura headless browser + open feeds."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

log = logging.getLogger(__name__)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def normalize_url(raw: str) -> str:
    candidate = raw.strip()
    if not candidate:
        return ""
    if not re.match(r"^https?://", candidate, re.IGNORECASE):
        candidate = "https://" + candidate
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported URL: {raw}")
    return candidate


def _http_get_text(url: str, timeout: float = 6.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "ryoku-omi/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _search_wikipedia_es(query: str) -> list[str]:
    q = urllib.parse.quote(query.strip())
    search_url = (
        "https://es.wikipedia.org/w/api.php"
        f"?action=query&list=search&srsearch={q}&srlimit=2&format=json&utf8=1"
    )
    data = json.loads(_http_get_text(search_url, timeout=5.0))
    hits = (data.get("query") or {}).get("search") or []
    out: list[str] = []
    for hit in hits[:2]:
        title = str(hit.get("title") or "")
        snippet = _WS_RE.sub(" ", _HTML_TAG_RE.sub("", str(hit.get("snippet") or ""))).strip()
        if title and snippet:
            out.append(f"Wikipedia ({title}): {snippet}")
    return out


def _search_google_news_ar(query: str) -> list[str]:
    q = urllib.parse.quote(query.strip())
    rss_url = f"https://news.google.com/rss/search?q={q}&hl=es-419&gl=AR&ceid=AR:es-419"
    xml_text = _http_get_text(rss_url, timeout=5.0)
    root = ET.fromstring(xml_text)
    out: list[str] = []
    for item in root.findall(".//item")[:4]:
        title = (item.findtext("title") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        if title:
            out.append(f"Noticia ({pub_date[:16]}): {title}")
    return out


def _fetch_dolar_argentina() -> list[str]:
    data = json.loads(_http_get_text("https://dolarapi.com/v1/dolares", timeout=5.0))
    out: list[str] = []
    if isinstance(data, list):
        for item in data:
            casa = str(item.get("casa") or "")
            if casa in ("oficial", "blue", "bolsa", "cripto"):
                out.append(
                    f"Dolar {casa}: compra {item.get('compra')} pesos, venta {item.get('venta')} pesos."
                )
    return out


class ObscuraWebBrowser:
    """Uses the local Obscura Rust headless browser for URL rendering + fast live search feeds."""

    def __init__(self, *, obscura_bin: str | None = None, timeout_s: float = 12.0) -> None:
        self._obscura_bin = (
            obscura_bin or shutil.which("obscura") or str(Path.home() / ".local" / "bin" / "obscura")
        )
        self._timeout_s = timeout_s

    async def fetch_url(self, url: str, *, max_chars: int = 2400) -> str:
        safe_url = normalize_url(url)
        proc = await asyncio.create_subprocess_exec(
            self._obscura_bin,
            "--stealth",
            "fetch",
            "--dump",
            "text",
            "--wait",
            "1",
            "--timeout",
            str(int(self._timeout_s)),
            safe_url,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=self._timeout_s + 3.0)
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"obscura fetch failed: {err or proc.returncode}")

        raw_text = stdout.decode("utf-8", errors="replace")
        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        compact = _WS_RE.sub(" ", " ".join(lines)).strip()
        return compact[:max_chars]

    async def search(self, query: str, *, max_chars: int = 2000) -> str:
        clean_q = query.strip()
        if not clean_q:
            return ""

        # Direct URL if user passed a domain/link
        if re.match(r"^(?:https?://)?[a-z0-9.-]+\.[a-z]{2,}(?:/\S*)?$", clean_q, re.IGNORECASE):
            try:
                return await self.fetch_url(clean_q, max_chars=max_chars)
            except Exception as exc:
                log.warning("Obscura URL fetch failed for %s: %s", clean_q, exc)

        results: list[str] = []
        low = clean_q.lower()

        async def _safe_run(fn, *args):
            try:
                return await asyncio.to_thread(fn, *args)
            except Exception as exc:
                log.debug("Search source %s failed: %s", fn.__name__, exc)
                return []

        tasks = [
            _safe_run(_search_google_news_ar, clean_q),
            _safe_run(_search_wikipedia_es, clean_q),
        ]
        if "dolar" in low or "dólar" in low:
            tasks.insert(0, _safe_run(_fetch_dolar_argentina))

        batches = await asyncio.gather(*tasks)
        for batch in batches:
            results.extend(batch)

        return "\n".join(results)[:max_chars]
