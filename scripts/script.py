"""Step 3 - write the 35-50 s commentary Short from the fact sheet, one mood per line.

Two passes, like Kakarotz:
  1. draft: hook, 4-6 commentary lines, a closing either/or question; every line has one of the owner's moods
  2. fact-check: every concrete claim is compared with the fact sheet; anything not in it becomes opinion or goes
Real shows and real people: nothing may be invented. That is both honesty and defamation safety.
Writes work/script.json.
"""
import json
import re

from common import WORK, chat_json, load, plain, save

MOODS = ["calm", "excited", "curious", "intense", "sad", "suspense"]
TAG = re.compile(r"\[[a-z]+(?:-[a-z]+)?\]\s*")
ALLOWED_TAGS = {"[laughter]", "[sigh]", "[question-en]", "[surprise-ah]", "[surprise-oh]", "[surprise-wa]"}


def fact_sheet(f, limit=7000):
    parts = [f"TOPIC: {f['topic']}"]
    t = f.get("tmdb")
    if t:
        parts.append(f"TMDB: {t['title']} ({t['type']}), date {t.get('date')}, status {t.get('status')}. "
                     f"Overview: {t.get('overview')}. Cast: {', '.join(t.get('cast') or [])}")
    heads = [h for h in f.get("headlines", []) if h.get("title") or h.get("snippet")]
    if heads:
        parts.append("RECENT HEADLINES (last 3 days):\n" + "\n".join(
            f"- {h.get('title', '')} {('- ' + h['snippet']) if h.get('snippet') else ''} ({h.get('source', '')})"
            for h in heads[:12]))
    if f.get("wiki_text"):
        parts.append(f"WIKIPEDIA ({f.get('wiki_title')}):\n{f['wiki_text']}")
    return "\n\n".join(parts)[:limit]


PROMPT = """You write YouTube Shorts for PLAYRIGHT VAULT, an English entertainment commentary channel. The owner
narrates with his own voice: a fan talking to a friend about the hottest thing right now. Punchy, opinionated, human.

FACT SHEET (the ONLY facts you may state):
{facts}
{previous}
Write a 40 to 50 second Short (70 to 95 spoken words - the owner speaks about 1.7 words a second) as {n} lines:
1. HOOK (5-12 words): the most surprising, arguable or high-stakes angle from the RECENT HEADLINES if there are any.
   Never start with "In this video", "Did you know", "Hey guys", "Have you ever".
2-{m}. COMMENTARY: what happened / why it matters / the twist, each line 8-16 words, then your hot take.
{n}. QUESTION (8-14 words): one specific either/or question for the comments.

Rules:
- FACTS: state only what the fact sheet says. No invented numbers, dates, quotes, rumours or "insiders say".
  If the sheet is thin, give opinions and questions instead of facts. Never accuse a real person of a crime,
  cheating, or misconduct unless the sheet says it, and then attribute it ("according to reports").
- Speak in present tense about the latest news. Spoken English, contractions, short sentences, a few "!".
- SOUND TAGS make it human, at most ONE per line, at the very start, only where natural: [surprise-oh]
  [surprise-wa] [surprise-ah] (shock), [laughter] (funny), [sigh] (sad/weary), [question-en] (final line only).
- Each line ONE mood from: {moods}. Hook: intense, suspense, excited or curious. Question: curious.
- No hashtags, emojis, stage directions.
- Also give: "title" (under 60 characters, curiosity + the topic's name, no clickbait lies), "screen_text"
  (2-4 punchy words shown above the pictures the whole time), "image_queries" (3 short stock-photo searches that
  fit the mood without showing a specific real person, e.g. "tv studio lights", "shocked audience").

Reply with JSON only:
{{"title": "...", "screen_text": "...", "image_queries": ["...", "...", "..."],
 "lines": [{{"mood": "...", "text": "..."}}]}}"""

CHECK = """You are a strict fact-checker for an entertainment Short. FACT SHEET:
{facts}

Rewrite a line ONLY if it states a concrete fact (name, number, date, event, quote, accusation) that the fact sheet
does not support. Turn it into an opinion or question, or replace it with a supported fact. Opinions and hype are
fine - leave those lines exactly as they are. Keep moods, sound tags, length and the punchy spoken style. Also fix
the title if it claims something unsupported.

Reply with the full corrected script as JSON only, same shape, plus "changed": [indices of rewritten lines].
SCRIPT:
{script}"""


def shape(lines):
    last = len(lines) - 1
    for i, ln in enumerate(lines):
        text = plain(ln.get("text", ""))
        tags = [t.strip() for t in TAG.findall(text) if t.strip() in ALLOWED_TAGS]
        body = TAG.sub("", text).strip()
        mood = (ln.get("mood") or "calm").lower()
        mood = mood if mood in MOODS else "calm"
        if i == last:
            mood = "curious"
            tags = [t for t in tags if t == "[question-en]"]
        elif i == 0 and mood in ("calm", "sad"):
            mood = "intense"
        ln["mood"] = mood
        ln["text"] = (tags[0] + " " + body) if tags else body
        ln["caption"] = body


def words(lines):
    return sum(len(TAG.sub("", ln["text"]).split()) for ln in lines)


def main():
    f = load(WORK / "facts.json")
    topic = load(WORK / "topic.json")
    facts = fact_sheet(f)
    prev = topic.get("previous_videos") or []
    previous = ("\nEARLIER VIDEOS ON THIS TOPIC (pick a DIFFERENT angle): " + " | ".join(prev) + "\n") if prev else ""
    n = 7
    for attempt in range(3):
        s = chat_json(PROMPT.format(facts=facts, previous=previous, n=n, m=n - 1, moods=", ".join(MOODS)),
                      temperature=0.8)
        lines = [ln for ln in s.get("lines", []) if ln.get("text", "").strip()]
        w = words(lines)
        # first test (2026-12-06): 102 words came out as 59.3 s of voice -> 60.5 s video, over the 60 s gate
        if 60 <= w <= 98 and 5 <= len(lines) <= 9 and s.get("title"):
            s["lines"] = lines
            break
        print(f"attempt {attempt + 1} rejected: {w} words in {len(lines)} lines", flush=True)
    else:
        raise SystemExit("no usable script after 3 attempts")
    draft = {k: s.get(k) for k in ("title", "screen_text", "image_queries", "lines")}
    fixed = chat_json(CHECK.format(facts=facts, script=json.dumps(draft, ensure_ascii=False)), temperature=0.1)
    if len(fixed.get("lines", [])) == len(s["lines"]):
        s["changed_by_factcheck"] = fixed.get("changed", [])
        s["draft_lines"], s["lines"] = s["lines"], fixed["lines"]
        s["title"] = fixed.get("title") or s["title"]
    else:
        print("fact-check pass unusable; keeping the draft", flush=True)
        s["changed_by_factcheck"] = None
    shape(s["lines"])
    s["title"] = re.sub(r"\s+([,.!?:])", r"\1", plain(TAG.sub("", s["title"])))[:70]
    s["screen_text"] = plain(TAG.sub("", s.get("screen_text") or topic["title"]))[:40]
    s["image_queries"] = [plain(q) for q in (s.get("image_queries") or [])][:4]
    s["words"] = words(s["lines"])
    s["sources"] = f.get("sources", [])
    save(WORK / "script.json", s)
    print(f"TITLE: {s['title']}\nSCREEN: {s['screen_text']} ({s['words']} words, fact-check rewrote "
          f"{s.get('changed_by_factcheck')})", flush=True)
    for ln in s["lines"]:
        print(f"  [{ln['mood']:8s}] {ln['text']}", flush=True)


if __name__ == "__main__":
    main()
