"""Step 1 - pick today's topic.

Signals (all free, all reachable from a GitHub runner):
  - Google Trends daily RSS, US and India (India because Bigg Boss/Bollywood trend there first; we still talk English)
  - TMDB trending movies + TV this day (needs TMDB_TOKEN)
  - Wikipedia's most-read English articles yesterday
  - the owner's watchlist in config/niches.json (Avengers: Doomsday, Bigg Boss)
A Groq model sorts the open candidates into niches and drops what is not advertiser-friendly or off-niche. The run
takes the next niche in the rotation; topics used in the last few days are skipped.

Writes work/topic.json. Reddit is NOT a source: it answers scripts with 403 "Blocked".
"""
import datetime
import json
import os
import re
import xml.etree.ElementTree as ET

from common import CONFIG, STATE, WORK, WIKI_UA, chat_json, http, load, save, slug

TRENDS = "https://trends.google.com/trending/rss?geo={geo}"


def google_trends(geo):
    out = []
    try:
        root = ET.fromstring(http(TRENDS.format(geo=geo), raw=True))
    except Exception as e:                     # a missing signal is not fatal; the others still count
        print(f"  google trends {geo}: unavailable ({e})", flush=True)
        return out
    for item in root.iter("item"):
        title = item.findtext("title") or ""
        traffic, news = "", []
        for child in item:
            tag = child.tag.split("}")[-1]
            if tag == "approx_traffic":
                traffic = child.text or ""
            elif tag == "news_item":
                n = {c.tag.split("}")[-1].replace("news_item_", ""): (c.text or "").strip() for c in child}
                news.append({"title": n.get("title", ""), "snippet": n.get("snippet", ""), "url": n.get("url", ""),
                             "source": n.get("source", "")})
        out.append({"title": title.strip(), "signal": f"Google Trends {geo} {traffic}".strip(), "news": news[:3]})
    print(f"  google trends {geo}: {len(out)}", flush=True)
    return out


def tmdb_trending():
    tok = os.environ.get("TMDB_TOKEN", "").strip()
    if not tok:
        print("  tmdb: no TMDB_TOKEN, skipped", flush=True)
        return []
    out = []
    for kind in ("movie", "tv"):
        try:
            res = http(f"https://api.themoviedb.org/3/trending/{kind}/day?language=en-US",
                       {"Authorization": "Bearer " + tok})["results"][:12]
        except Exception as e:
            print(f"  tmdb {kind}: unavailable ({e})", flush=True)
            continue
        for r in res:
            out.append({"title": r.get("title") or r.get("name") or "", "signal": f"TMDB trending {kind}",
                        "news": [{"title": "", "snippet": (r.get("overview") or "")[:300], "url": "", "source": "TMDB"}],
                        "tmdb": {"id": r["id"], "type": kind}})
    print(f"  tmdb: {len(out)}", flush=True)
    return out


def wiki_top():
    day = datetime.date.today() - datetime.timedelta(days=1)
    try:
        arts = http(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/"
                    f"{day:%Y/%m/%d}", {"User-Agent": WIKI_UA})["items"][0]["articles"]
    except Exception as e:
        print(f"  wikipedia top: unavailable ({e})", flush=True)
        return []
    skip = re.compile(r"^(Main_Page|Special:|Wikipedia:|Portal:|File:|Help:|Talk:|Template:|Category:|-)")
    out = [{"title": a["article"].replace("_", " "), "signal": f"Wikipedia most-read ({a['views']:,} views)",
            "news": [], "wiki": a["article"].replace("_", " ")}
           for a in arts if not skip.match(a["article"])][:40]
    print(f"  wikipedia top: {len(out)}", flush=True)
    return out


def classify(cands, cfg):
    lines = []
    for i, c in enumerate(cands):
        ctx = "; ".join(n["title"] or n["snippet"][:120] for n in c["news"] if n["title"] or n["snippet"])[:220]
        lines.append(f"{i}. {c['title']} [{c['signal']}] {ctx}")
    niches = "\n".join(f"- {k}: {v}" for k, v in cfg["niches"].items())
    prompt = f"""You sort trending topics for PLAYRIGHT VAULT, an English entertainment YouTube Shorts channel.
Niches:
{niches}
- skip: anything else.
{cfg['skip_rules']}
Also skip topics too vague to make a 45-second video about (a bare common word, a date, a list page).

For every topic give: niche (one of {', '.join(cfg['niches'])}, or skip), and appeal 1-10 = how likely a broad
English-speaking audience is to stop scrolling for a short commentary about it right now.

TOPICS:
{chr(10).join(lines)}

Reply with JSON only: {{"items": [{{"i": 0, "niche": "...", "appeal": 7}}]}}"""
    res = chat_json(prompt, temperature=0.0, max_tokens=6000)
    for it in res.get("items", []):
        i = it.get("i")
        if isinstance(i, int) and 0 <= i < len(cands):
            cands[i]["niche"] = it.get("niche", "skip")
            cands[i]["appeal"] = int(it.get("appeal") or 0)
    return cands


def recent(state, days):
    cut = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    return {t["key"] for t in state.get("topics", []) if t["date"] >= cut}


def main():
    cfg = load(CONFIG / "niches.json")
    state = load(STATE / "used.json", {"runs": 0, "topics": []})
    rot = cfg["rotation"]
    start = state.get("runs", 0) % len(rot)
    order = rot[start:] + rot[:start]
    force = os.environ.get("FORCE_NICHE", "").strip()
    if force:
        order = [force] + [n for n in order if n != force]
    print("niche order this run:", order, flush=True)

    today = datetime.date.today().isoformat()
    used = recent(state, cfg["repeat_after_days"])
    used_watch = recent(state, cfg["watchlist_repeat_after_days"])
    cands = None
    pick = None
    for niche in order:
        if niche == "watchlist":
            live = [w for w in cfg["watchlist"] if w.get("until", "9999") >= today and slug(w["topic"]) not in used_watch]
            if live:
                # the one used longest ago goes first
                last = {t["key"]: t["date"] for t in state.get("topics", [])}
                w = sorted(live, key=lambda w: last.get(slug(w["topic"]), ""))[0]
                prev = [t["title"] for t in state.get("topics", []) if t["key"] == slug(w["topic"])][-6:]
                pick = {"key": slug(w["topic"]), "title": w["topic"], "niche": w["niche"], "signal": "watchlist",
                        "news": [], "watch": w, "previous_videos": prev}
                break
            continue
        if cands is None:
            print("collecting trend signals:", flush=True)
            raw = google_trends("US") + google_trends("IN") + tmdb_trending() + wiki_top()
            seen, cands = set(), []
            for c in raw:
                k = slug(c["title"])
                if k and k not in seen:
                    seen.add(k)
                    c["key"] = k
                    cands.append(c)
            cands = classify(cands, cfg)
        pool = sorted((c for c in cands if c.get("niche") == niche and c["key"] not in used),
                      key=lambda c: -c.get("appeal", 0))
        if pool and pool[0].get("appeal", 0) >= 5:
            pick = pool[0]
            print(f"top {niche} candidates: " + " | ".join(f"{c['title']} ({c['appeal']})" for c in pool[:5]),
                  flush=True)
            break
        print(f"  {niche}: nothing strong enough", flush=True)
    if not pick:
        raise SystemExit("no usable topic in any niche this run")
    save(WORK / "topic.json", pick)
    print(f"TOPIC: {pick['title']}  [{pick['niche']}, {pick['signal']}]", flush=True)


if __name__ == "__main__":
    main()
