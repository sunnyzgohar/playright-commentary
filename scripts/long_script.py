"""Long video, step 2: the script, chapter by chapter - every fact sourced, then fact-checked.

Reads WORK/plan.json (the angle and chapters, chosen from YouTube search research) and WORK/sources.json
(long_research.py). Writes WORK/script.json and, with --review PATH, a Markdown copy for the owner. Nothing is voiced
until the owner approves the script.

Per chapter: one writing call that sees only that chapter's sources (plus what earlier chapters already said, so
nothing is repeated), then one strict fact-check call that sees the FULL text of every cited source and keeps, fixes
or drops each line. Style follows the owner's voice feedback (2026-12-12): a YouTuber talking to a friend, not
someone reading a script.

    PLAYRIGHT_WORK=<video folder> python scripts/long_script.py --review <path.md>
Env: GROQ_API_KEY. Free-tier Groq allows ~8k tokens a minute, so calls are spaced out (~10 min in total).
"""
import argparse
import re
import time

from common import WORK, chat_json, load, save
from long_research import iso_seconds

WRITE = """You write ONE chapter of a {minutes}-minute YouTube explainer for the channel Playright Vault. The channel
owner's voice reads it aloud, so it must sound like a real YouTuber talking to a friend - NOT like someone reading.
Audience: {audience}.

VIDEO: {video}
CHAPTER {i} of {total}: {ctitle}
GOAL: {goal}
LENGTH: about {words} words (it's fine to be a little shorter; never pad).
ALL CHAPTERS (don't cover another chapter's topic): {chapter_list}

STYLE
- Contractions, short sentences, a few natural asides ("okay, so", "honestly", "here's the thing"), the odd
  rhetorical question. Vary sentence length. No formal narration, no "In this video", no hype words in a row.
- Write numbers and dates the way they are SPOKEN: "December eighteenth", "over four hundred million dollars".
- Each line = one or two sentences, max 35 words.
- Flow on from what was just said: "{prev}"

FACTS - STRICT
- Every factual claim must come from the SOURCES below and list their numbers in "src". Do NOT add anything from
  memory, even if you are sure it is true.
- Trailer dialogue: quote only short lines that appear in [dialogue] sources, word for word, and never say WHO says
  a line unless a source says so.
- Leave out deaths, illness, scandals and private lives. No spoilers beyond what the official trailers/clips show.
- Opinions and predictions are fine when clearly framed as yours ("I think", "my guess") - type "opinion", no src.

ALREADY SAID IN EARLIER CHAPTERS (don't repeat these facts):
{already}

FOOTAGE we may show (official uploads only) - for each line pick the number that fits best in "show", or null:
{footage}

SOURCES:
{sources}

Return JSON: {{"lines": [{{"say": "...", "type": "fact|opinion|question|transition", "src": [numbers],
"show": number or null}}]}}"""

CHECK = """You are a strict fact-checker for a YouTube script. Below are the script lines of one chapter and the FULL
text of the sources they cite. For EVERY line decide:
- "ok": every factual claim is directly supported by its cited sources (spoken-style numbers/dates are fine).
- "fix": a claim is slightly off or overstated - return the corrected line in "say", same casual style.
- "drop": a claim is not supported by the cited sources, a quote is not in a [dialogue] source, a speaker is named
  without a source saying so, or an opinion line slips in an unsupported fact.
Lines of type opinion/question/transition with no factual claim are "ok".

LINES:
{lines}

SOURCES:
{sources}

Return JSON: {{"verdicts": [{{"i": line number, "verdict": "ok|fix|drop", "say": "corrected line if fix",
"why": "max 12 words"}}]}}"""

META = """Write the YouTube title options, description and tags for this explainer.
People search YouTube for these phrases (most searched first): {searches}
Chapters: {chapters}
Opening lines: {hook}

Rules: titles max 70 characters, front-load the most searched phrase, no clickbait lies, no ALL CAPS words;
description 3 short paragraphs in the same friendly voice (no facts beyond the opening lines), then a line
"Footage: official Marvel Entertainment uploads, used for commentary."; tags = up to 15 search phrases.
Return JSON: {{"titles": [5 strings], "description": "...", "tags": [...]}}"""


def fmt(s, n=900):
    return f"[{s['n']}] ({s['kind']}, {s.get('date', '')}) {s['title']} - {s.get('text', '')[:n]}"


def pick(srcs, rules, budget=9000):
    chosen = []
    for kind, word in rules:
        for s in srcs:
            if s in chosen or s["kind"] != kind:
                continue
            hay = s["title"].lower() if kind == "wiki" else (s["title"] + " " + s.get("text", "")).lower()
            if word.lower() in hay:
                chosen.append(s)
    out, used = [], 0
    for s in chosen:
        t = len(fmt(s))
        if used + t <= budget:
            out.append(s)
            used += t
    return out


def footage_list(srcs):
    seen, out = set(), []
    for s in srcs:
        if s["kind"] in ("official", "dialogue") and s.get("id") and s["id"] not in seen:
            if s["kind"] == "official" and not 0 < iso_seconds(s.get("duration")) <= 240:
                continue                              # 40-minute podcasts are not footage
            seen.add(s["id"])
            out.append(s)
    return out


def online():
    import socket
    try:
        socket.getaddrinfo("api.groq.com", 443)
        return True
    except OSError:
        return False


def call(prompt, max_tokens=3500):
    """One model call. The home line drops for minutes at a time (2026-12-12: DNS gone mid-run, two chapters
    lost), so on a network error wait for the internet - up to 30 minutes - instead of failing."""
    import urllib.error
    for attempt in range(4):
        try:
            out = chat_json(prompt, temperature=0.5, max_tokens=max_tokens, effort="low")
            time.sleep(30)                            # free tier: ~8k tokens a minute
            return out
        except (urllib.error.URLError, OSError) as e:
            if isinstance(e, urllib.error.HTTPError) or attempt == 3:
                raise
            print(f"  network down ({e}); waiting for the internet", flush=True)
            for _ in range(60):
                if online():
                    break
                time.sleep(30)
            time.sleep(10)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--review", help="write a Markdown copy for the owner here")
    ap.add_argument("--fresh", action="store_true", help="rewrite every chapter (default: keep finished ones)")
    a = ap.parse_args()
    plan, pack = load(WORK / "plan.json"), load(WORK / "sources.json")
    srcs = pack["sources"]
    by_n = {s["n"]: s for s in srcs}
    foot = footage_list(srcs)
    foot_txt = "\n".join(f"[{s['n']}] {s['title'][:90]}" for s in foot)
    foot_ns = {s["n"] for s in foot}
    total_words = sum(c["words"] for c in plan["chapters"])
    minutes = round(total_words / plan.get("wpm", 142))
    chapter_list = "; ".join(c["title"] or c["id"] for c in plan["chapters"])
    out, said = [], []
    parts = WORK / "script_parts"
    parts.mkdir(exist_ok=True)
    if a.fresh:
        for f in parts.glob("*.json"):
            f.unlink()
    for i, ch in enumerate(plan["chapters"], 1):
        done = load(parts / f"{i:02d}_{ch['id']}.json")
        if done:                                      # finished on an earlier run: keep it, don't pay for it twice
            out.append(done)
            said += [ln["say"] for ln in done["lines"]]
            print(f"chapter {i} '{ch['title'] or ch['id']}': kept from the last run", flush=True)
            continue
        mine = pick(srcs, ch["pick"])
        allowed = {s["n"] for s in mine}
        prompt = WRITE.format(minutes=minutes, audience=plan["audience"], video=plan["video"], i=i,
                              total=len(plan["chapters"]), ctitle=ch["title"] or ch["id"], goal=ch["goal"],
                              words=ch["words"], chapter_list=chapter_list,
                              prev=(said[-1] if said else "(this is the very start of the video)"),
                              already=("\n".join("- " + x for x in said[-24:]) or "(nothing yet)"),
                              footage=foot_txt, sources=("\n".join(fmt(s) for s in mine) or "(none - no facts)"))
        lines = (call(prompt).get("lines") or [])
        # a fact line may only cite this chapter's sources
        clean = []
        for ln in lines:
            ln["src"] = [n for n in (ln.get("src") or []) if n in allowed]
            ln["show"] = ln.get("show") if ln.get("show") in foot_ns else None
            if ln.get("type") == "fact" and not ln["src"]:
                print(f"  dropped (no valid source): {ln.get('say', '')[:70]}", flush=True)
                continue
            if ln.get("say", "").strip():
                clean.append(ln)
        if any(ln.get("type") == "fact" for ln in clean):
            cited = sorted({n for ln in clean for n in ln["src"]})
            check = call(CHECK.format(
                lines="\n".join(f"{k}. ({ln.get('type')}, src {ln['src']}) {ln['say']}" for k, ln in enumerate(clean)),
                sources="\n".join(fmt(by_n[n], 2200) for n in cited)))
            verdicts = {v.get("i"): v for v in (check.get("verdicts") or []) if isinstance(v, dict)}
            kept = []
            for k, ln in enumerate(clean):
                v = verdicts.get(k, {"verdict": "ok" if ln.get("type") != "fact" else "drop", "why": "not checked"})
                if v.get("verdict") == "drop":
                    print(f"  fact-check dropped: {ln['say'][:70]} ({v.get('why', '')})", flush=True)
                    continue
                if v.get("verdict") == "fix" and v.get("say"):
                    print(f"  fact-check fixed: {ln['say'][:50]} -> {v['say'][:50]}", flush=True)
                    ln["say"] = v["say"]
                kept.append(ln)
            clean = kept
        said += [ln["say"] for ln in clean]
        words = sum(len(ln["say"].split()) for ln in clean)
        print(f"chapter {i} '{ch['title'] or ch['id']}': {len(clean)} lines, {words} words", flush=True)
        out.append({"id": ch["id"], "title": ch["title"], "lines": clean})
        save(parts / f"{i:02d}_{ch['id']}.json", out[-1])

    meta = call(META.format(searches="; ".join(pack.get("searches", [])[:20]),
                            chapters="; ".join(c["title"] for c in plan["chapters"] if c["title"]),
                            hook=" ".join(ln["say"] for ln in out[0]["lines"][:3])), max_tokens=2500)
    words = sum(len(ln["say"].split()) for c in out for ln in c["lines"])
    script = {"video": plan["video"], "words": words, "minutes": round(words / plan.get("wpm", 142), 1),
              "chapters": out, "meta": meta}
    save(WORK / "script.json", script)
    print(f"script: {words} words = about {script['minutes']} minutes at {plan.get('wpm', 142)} words/min", flush=True)
    if a.review:
        write_review(script, by_n, a.review)


def write_review(script, by_n, path):
    m = script.get("meta") or {}
    md = [f"# {script['video']}", "",
          f"**Script for your approval.** {script['words']} words, about **{script['minutes']} minutes** in your "
          "voice (style B). Every factual line ends with its source numbers [n] (list at the bottom). Lines marked "
          "*(opinion)* are framed as the channel's own view. Footage = official Marvel uploads only.", "",
          "## Title options", ""] + [f"{k}. {t}" for k, t in enumerate(m.get("titles", []), 1)] + ["", "## Script", ""]
    cited = set()
    for c in script["chapters"]:
        md += [f"### {c['title'] or ('Opening' if c['id'] == 'hook' else 'Closing')}", ""]
        for ln in c["lines"]:
            if ln.get("type") == "moment":
                vid, a0, a1 = ln["clip"]
                md.append(f"- ▶ **TRAILER MOMENT** (plays with its own sound, {a1 - a0:.0f} s): *\"{ln['say']}\"* "
                          f"[{', '.join(map(str, ln['src']))}]")
                cited |= set(ln.get("src") or [])
                continue
            tag = f" [{', '.join(map(str, ln['src']))}]" if ln.get("src") else (
                " *(opinion)*" if ln.get("type") == "opinion" else "")
            show = f"  \n  <sub>on screen: {by_n[ln['show']]['title'][:70]}</sub>" if ln.get("show") else ""
            md.append(f"- {ln['say']}{tag}{show}")
            cited |= set(ln.get("src") or [])
        md.append("")
    md += ["## Description", "", m.get("description", ""), "", "## Tags", "", ", ".join(m.get("tags", [])), "",
           "## Sources", ""]
    md += [f"[{n}] {by_n[n]['title']} - {by_n[n].get('url', '')}" for n in sorted(cited)]
    from pathlib import Path
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"review copy -> {path}", flush=True)


if __name__ == "__main__":
    main()
