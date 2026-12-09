"""Shared helpers: HTTP with retries, Groq chat calls, paths.

Every network call here runs on a GitHub runner. Groq sits behind Cloudflare, which answers urllib's default
User-Agent with 403 "error code: 1010" - so every request sends a browser agent string.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# PLAYRIGHT_WORK lets two jobs run side by side (the clip batch wipes work/ when it ends)
WORK = Path(os.environ.get("PLAYRIGHT_WORK") or ROOT / "work")
STATE = ROOT / "state"
CONFIG = ROOT / "config"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
# Wikimedia asks automated clients for a descriptive agent; a generic one (no personal details) is fine.
WIKI_UA = "PlayrightCommentary/1.0 (automated research for an entertainment channel)"
GROQ = "https://api.groq.com/openai/v1"

# A secret saved from Windows PowerShell can carry an invisible byte-order mark (U+FEFF) in front, which breaks
# HTTP headers and JSON parsing (first test run, 2026-12-06). Strip it from every secret we read.
for _k in ("GROQ_API_KEY", "TMDB_TOKEN", "PEXELS_KEY", "YOUTUBE_TOKEN_JSON"):
    if _k in os.environ:
        os.environ[_k] = os.environ[_k].lstrip("﻿").strip()
TEXT_PREFERENCE = ["openai/gpt-oss-120b", "llama-3.3-70b", "openai/gpt-oss-20b"]


def http(url, headers=None, data=None, tries=4, timeout=60, raw=False):
    h = {"User-Agent": UA}
    h.update(headers or {})
    body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data
    if isinstance(data, (dict, list)):
        h.setdefault("Content-Type", "application/json")
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=timeout) as r:
                payload = r.read()
                return payload if raw else json.loads(payload)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            print(f"  HTTP {e.code} from {urllib.parse.urlsplit(url).netloc} (try {attempt + 1}/{tries}): {detail}",
                  flush=True)
            if e.code not in (400, 429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
            time.sleep(20 if e.code == 429 else 3)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            print(f"  network error {e} (try {attempt + 1}/{tries})", flush=True)
            if attempt == tries - 1:
                raise
            time.sleep(5)


def groq_key():
    k = os.environ.get("GROQ_API_KEY", "").strip()
    if not k:
        raise SystemExit("GROQ_API_KEY is not set")
    return k


_MODEL = None


def text_model():
    """Discovered at run time from /v1/models - Groq retires models without notice."""
    global _MODEL
    if _MODEL is None:
        models = [m["id"] for m in http(GROQ + "/models", {"Authorization": "Bearer " + groq_key()})["data"]]
        for p in TEXT_PREFERENCE:
            hit = [m for m in models if p in m]
            if hit:
                _MODEL = hit[0]
                break
        else:
            raise SystemExit(f"none of {TEXT_PREFERENCE} is served; models now: {models}")
    return _MODEL


def chat_json(prompt, temperature=0.4, max_tokens=3000, effort=None):
    """One JSON-mode chat call; returns the parsed object (retries if the model breaks JSON).
    effort="low" keeps gpt-oss's hidden reasoning short, so it cannot eat the whole token allowance and return an
    empty answer (seen 2026-12-06: json_validate_failed with an empty failed_generation)."""
    body = {"model": text_model(), "temperature": temperature, "max_tokens": max_tokens,
            "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]}
    if effort and "gpt-oss" in body["model"]:
        body["reasoning_effort"] = effort
    for attempt in range(3):
        r = http(GROQ + "/chat/completions", {"Authorization": "Bearer " + groq_key()}, body, timeout=180)
        text = re.sub(r"<think>.*?</think>", "", r["choices"][0]["message"]["content"], flags=re.S).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            print(f"  model returned broken JSON (try {attempt + 1}/3): {e}", flush=True)
    raise SystemExit("model kept returning broken JSON")


def load(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else default


def save(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


def search_phrases(topic, lang="en", n=10):
    """What people actually type into YouTube search for this topic (YouTube's autocomplete). Owner rule
    2026-12-10: titles and tags must use real search demand, so we show up in search as well as the feed."""
    try:
        r = http("https://suggestqueries.google.com/complete/search?" + urllib.parse.urlencode(
            {"client": "firefox", "ds": "yt", "hl": lang, "q": topic.lower()}), tries=2, timeout=20)
        return [s for s in r[1] if s.strip().lower() != topic.strip().lower()][:n]
    except Exception as e:                           # noqa: BLE001 - nice to have, never fatal
        print(f"  search suggestions unavailable: {str(e)[:80]}", flush=True)
        return []


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def plain(text):
    """Typography an English voice model reads cleanly."""
    for a, b in (("‑", "-"), ("‐", "-"), ("—", ", "), ("–", ", "), ("’", "'"),
                 ("‘", "'"), ("“", '"'), ("”", '"'), ("…", "...")):
        text = text.replace(a, b)
    return re.sub(r"\s+", " ", text).strip()
