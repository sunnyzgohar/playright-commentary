"""Write the title, on-screen hook and context line for a movie/TV clip Short from its subtitles.

No invented facts: the model only gets the official upload title, the channel and what is said in the moment.
Writes work/title.json: {"title", "screen_text", "show", "context", "hashtags"}.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import WORK, chat_json, load, plain, save, search_phrases  # noqa: E402

PROMPT = """You title YouTube Shorts for PLAYRIGHT VAULT, an English entertainment channel that posts the best
moments from OFFICIAL movie trailers and TV clips, with subtitles.

OFFICIAL UPLOAD TITLE: {title}
CHANNEL: {channel}
WHAT IS SAID IN THE MOMENT{tr}:
{said}

WHAT PEOPLE TYPE INTO YOUTUBE SEARCH ABOUT IT (real autocomplete, most searched first):
{search}
Use the most fitting searched phrase naturally inside the title (so the Short shows up in search), and pick
"search_tags": 5-8 of these phrases that truly match this clip.

Write:
- "show": the film or show name only, as fans write it (e.g. "Avengers: Doomsday", "Bigg Boss 20").
- "screen_text": 2-5 punchy words shown big above the clip for the whole Short - the hook, built from what is
  said or the stakes (e.g. "SALMAN LOSES IT", "DOOM IS COMING"). No emojis.
- "title": under 70 characters, starts with or contains the show name, makes people curious, never lies about
  what happens. No hashtags.
- "context": ONE sentence for the description saying what this moment is, using only the facts above.
- "hashtags": 3 hashtags (show name as one word, plus 2 relevant: genre, network or star).

Reply with JSON only: {{"show": "...", "screen_text": "...", "title": "...", "context": "...", "hashtags": ["#..."],
"search_tags": ["..."]}}"""


def main():
    src = load(WORK / "source.json")
    subs = load(WORK / "subs.json", [])
    said = " ".join(s["text"] for s in subs)[:1800] or "(no dialogue - music and action only)"
    tr = " (translated from Hindi)" if src.get("translated") else ""
    # search demand for the film/show: ask with the upload title's first part ("Avengers: Doomsday | Official...")
    topic = re.split(r"[|\-–—(]", src["title"])[0].strip(" :")
    search = search_phrases(topic) + search_phrases(topic + " trailer")
    search = list(dict.fromkeys(search))[:14]
    print("search demand:", search, flush=True)
    t = chat_json(PROMPT.format(title=src["title"], channel=src["channel"], said=said, tr=tr,
                                search="\n".join(f"- {s}" for s in search) or "- (none found)"), temperature=0.6,
                  max_tokens=1500, effort="low")
    out = {
        "show": plain(t.get("show") or "")[:60],
        "screen_text": plain(re.sub(r"[#\U0001F000-\U0001FFFF]", "", t.get("screen_text") or ""))[:40] or "WATCH THIS",
        "title": re.sub(r"\s+([,.!?:])", r"\1", plain(t.get("title") or src["title"]))[:90],
        "context": plain(t.get("context") or "")[:300],
        "hashtags": [h if h.startswith("#") else "#" + h for h in (t.get("hashtags") or [])][:3],
        "search_tags": [s for s in (t.get("search_tags") or []) if s in search][:8],
    }
    save(WORK / "title.json", out)
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()
