"""Step 4 - collect the pictures for the Short.

  1. TMDB official stills: backdrops first (scenes, faces), then posters - for films and shows (needs TMDB_TOKEN)
  2. Pexels stock photos for the script's image_queries - mood shots that show no specific real person (PEXELS_KEY)
  3. the topic's Wikipedia lead image, if the others came up short
Content ID matches video and audio, not still images, which is why official stills are usable in commentary.
Writes work/images/NN.jpg and work/images.json (file, source, credit) - credits go into the description.
"""
import os
import urllib.parse

from PIL import Image

from common import WORK, WIKI_UA, http, load, save

TARGET = 12
MIN_W = 900


def tmdb_images(t):
    tok = os.environ.get("TMDB_TOKEN", "").strip()
    if not (tok and t):
        return []
    imgs = http(f"https://api.themoviedb.org/3/{t['type']}/{t['id']}/images?include_image_language=en,null",
                {"Authorization": "Bearer " + tok})
    out = []
    for kind, size in (("backdrops", "w1280"), ("posters", "w780")):
        for im in sorted(imgs.get(kind, []), key=lambda i: -(i.get("vote_average") or 0))[:8]:
            out.append({"url": f"https://image.tmdb.org/t/p/{size}{im['file_path']}", "source": "TMDB",
                        "credit": "Image: TMDB", "kind": kind[:-1]})
    # backdrops lead; posters fill in (a poster is busy with text, so at most 3)
    back = [o for o in out if o["kind"] == "backdrop"]
    post = [o for o in out if o["kind"] == "poster"][:3]
    return back[:8] + post


def pexels(queries, per=4):
    key = os.environ.get("PEXELS_KEY", "").strip()
    if not key:
        return []
    out, seen = [], set()
    for q in queries:
        try:
            res = http("https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
                {"query": q, "per_page": per, "orientation": "portrait"}), {"Authorization": key})
        except Exception as e:
            print(f"  pexels '{q}': unavailable ({e})", flush=True)
            continue
        for p in res.get("photos", []):
            if p["id"] in seen:
                continue
            seen.add(p["id"])
            out.append({"url": p["src"]["large2x"], "source": "Pexels",
                        "credit": f"Photo: {p['photographer']} / Pexels", "kind": "stock"})
    return out


def wiki_lead(title):
    if not title:
        return []
    try:
        r = http("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "prop": "pageimages", "piprop": "original", "titles": title, "format": "json",
             "formatversion": "2"}), {"User-Agent": WIKI_UA})
        src = (r["query"]["pages"][0].get("original") or {}).get("source")
    except Exception:
        return []
    return [{"url": src, "source": "Wikipedia", "credit": f"Image: Wikipedia ({title})", "kind": "wiki"}] if src else []


def main():
    facts = load(WORK / "facts.json")
    script = load(WORK / "script.json")
    cands = tmdb_images(facts.get("tmdb"))
    print(f"  tmdb: {len(cands)}", flush=True)
    need = max(4, TARGET - len(cands))
    stock = pexels(script.get("image_queries") or [facts["topic"]], per=max(2, need // 3 + 1))
    print(f"  pexels: {len(stock)}", flush=True)
    cands += stock[:need]
    if len(cands) < 6:
        cands += wiki_lead(facts.get("wiki_title"))
    out_dir = WORK / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    kept = []
    for c in cands:
        if len(kept) >= TARGET:
            break
        p = out_dir / f"{len(kept):02d}.jpg"
        try:
            p.write_bytes(http(c["url"], {"User-Agent": WIKI_UA} if c["source"] == "Wikipedia" else None,
                               raw=True, timeout=60))
            with Image.open(p) as im:
                im = im.convert("RGB")
                if max(im.size) < MIN_W:
                    raise ValueError(f"too small {im.size}")
                im.save(p, "JPEG", quality=92)
        except Exception as e:
            print(f"  skipped {c['source']} image: {e}", flush=True)
            p.unlink(missing_ok=True)
            continue
        kept.append({"file": p.name, **c})
    if len(kept) < 3:
        raise SystemExit(f"only {len(kept)} usable pictures - not enough for a Short")
    save(WORK / "images.json", kept)
    print(f"pictures: {len(kept)} ({', '.join(sorted({k['source'] for k in kept}))})", flush=True)


if __name__ == "__main__":
    main()
