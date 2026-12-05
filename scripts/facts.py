"""Step 2 - build the fact sheet the script is allowed to use.

Commentary about real shows and real people must not invent anything: the script model only gets what is collected
here, and the fact-check pass compares every claim against it.

  - Wikipedia article for the topic (for a show's current season: the newest season page)
  - Google News headlines from the last 3 days (what people are talking about RIGHT NOW = the angle)
  - TMDB details (overview, date, top cast) when the topic is a film or show
Writes work/facts.json.
"""
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

from common import WORK, WIKI_UA, http, load, save

WIKI = "https://en.wikipedia.org/w/api.php"


def wiki_api(**params):
    params.update(format="json", formatversion="2")
    return http(WIKI + "?" + urllib.parse.urlencode(params), {"User-Agent": WIKI_UA})


def wiki_search(q, n=10):
    return [r["title"] for r in wiki_api(action="query", list="search", srsearch=q, srlimit=n)["query"]["search"]]


def resolve_page(topic):
    w = topic.get("watch") or {}
    if w.get("wiki"):
        return w["wiki"]
    if w.get("wiki_search"):
        pat = re.compile(w["wiki_pick_latest"])
        best = None
        for t in wiki_search(w["wiki_search"], 20):
            m = pat.match(t)
            if m and (best is None or int(m.group(1)) > best[0]):
                best = (int(m.group(1)), t)
        return best[1] if best else None
    if topic.get("wiki"):
        return topic["wiki"]
    hits = wiki_search(topic["title"], 3)
    if not hits:
        return None
    # only accept a hit that clearly is the topic (shares most of its words)
    want = set(re.findall(r"[a-z0-9]+", topic["title"].lower()))
    got = set(re.findall(r"[a-z0-9]+", hits[0].lower()))
    return hits[0] if want and len(want & got) >= max(1, len(want) // 2) else None


def wiki_text(title, head=4500, tail=4500):
    page = wiki_api(action="query", prop="extracts", explaintext=1, redirects=1, titles=title)["query"]["pages"][0]
    text = re.sub(r"\n{3,}", "\n\n", page.get("extract") or "")
    # a running season's newest events are at the END of the article (weekly summaries, evictions)
    if len(text) > head + tail:
        text = text[:head] + "\n...\n" + text[-tail:]
    return page.get("title", title), text


def headlines(q, n=10):
    url = ("https://news.google.com/rss/search?" +
           urllib.parse.urlencode({"q": f"{q} when:3d", "hl": "en-US", "gl": "US", "ceid": "US:en"}))
    try:
        root = ET.fromstring(http(url, raw=True))
    except Exception as e:
        print(f"  news: unavailable ({e})", flush=True)
        return []
    out = []
    for item in list(root.iter("item"))[:n]:
        out.append({"title": (item.findtext("title") or "").strip(), "date": item.findtext("pubDate") or "",
                    "source": item.findtext("source") or "", "url": item.findtext("link") or ""})
    return out


def tmdb_details(topic):
    tok = os.environ.get("TMDB_TOKEN", "").strip()
    if not tok:
        return None
    h = {"Authorization": "Bearer " + tok}
    w = topic.get("watch") or {}
    ref = topic.get("tmdb")
    if not ref:
        q = w.get("tmdb_query") or topic["title"]
        kind = w.get("tmdb_type") or "multi"
        res = http(f"https://api.themoviedb.org/3/search/{kind}?" + urllib.parse.urlencode(
            {"query": q, "include_adult": "false", "language": "en-US"}), h).get("results", [])
        res = [r for r in res if kind != "multi" or r.get("media_type") in ("movie", "tv")]
        if not res:
            return None
        # match on the name, not just TMDB's first hit
        ql = q.lower()
        exact = [r for r in res if (r.get("title") or r.get("name") or "").lower() == ql]
        r = (exact or res)[0]
        ref = {"id": r["id"], "type": kind if kind != "multi" else r["media_type"]}
    d = http(f"https://api.themoviedb.org/3/{ref['type']}/{ref['id']}?append_to_response=credits&language=en-US", h)
    cast = [c["name"] + (f" as {c['character']}" if c.get("character") else "")
            for c in (d.get("credits") or {}).get("cast", [])[:8]]
    return {"id": ref["id"], "type": ref["type"], "title": d.get("title") or d.get("name"),
            "overview": d.get("overview"), "date": d.get("release_date") or d.get("last_air_date"),
            "status": d.get("status"), "cast": cast}


def main():
    topic = load(WORK / "topic.json")
    facts = {"topic": topic["title"], "niche": topic["niche"], "sources": []}
    page = None
    try:
        page = resolve_page(topic)
    except Exception as e:
        print(f"  wikipedia: unavailable ({e})", flush=True)
    if page:
        try:
            title, text = wiki_text(page)
            facts["wiki_title"], facts["wiki_text"] = title, text
            facts["sources"].append({"name": f"Wikipedia: {title}",
                                     "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))})
            print(f"  wikipedia: {title} ({len(text)} chars)", flush=True)
        except Exception as e:
            print(f"  wikipedia text: unavailable ({e})", flush=True)
    q = facts.get("wiki_title") or topic["title"]
    q = re.sub(r"\s*\(.*?\)", "", q) if "Bigg Boss" not in q else re.sub(r"\(Hindi season (\d+)\)", r"\1", q)
    facts["headlines"] = topic.get("news", []) + headlines(q)
    print(f"  headlines: {len(facts['headlines'])} for {q!r}", flush=True)
    try:
        facts["tmdb"] = tmdb_details(topic)
        if facts["tmdb"]:
            print(f"  tmdb: {facts['tmdb']['title']} ({facts['tmdb']['type']} {facts['tmdb']['id']})", flush=True)
    except Exception as e:
        print(f"  tmdb: unavailable ({e})", flush=True)
        facts["tmdb"] = None
    if not facts.get("wiki_text") and len(facts["headlines"]) < 3:
        raise SystemExit("not enough facts to talk about this topic without guessing - skipping it")
    save(WORK / "facts.json", facts)


if __name__ == "__main__":
    main()
