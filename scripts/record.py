"""After a successful upload: remember the topic (so it is not repeated for a few days) and advance the rotation."""
import datetime

from common import STATE, WORK, load, save


def main():
    state = load(STATE / "used.json", {"runs": 0, "topics": []})
    topic = load(WORK / "topic.json")
    up = load(WORK / "uploaded.json", {})
    state["runs"] = state.get("runs", 0) + 1
    state["topics"].append({"key": topic["key"], "title": load(WORK / "script.json")["title"],
                            "topic": topic["title"], "niche": topic["niche"], "signal": topic["signal"],
                            "date": datetime.date.today().isoformat(), "video_id": up.get("video_id"),
                            "publish_at": up.get("publish_at")})
    state["topics"] = state["topics"][-300:]
    save(STATE / "used.json", state)
    print(f"recorded run {state['runs']}: {topic['title']}", flush=True)


if __name__ == "__main__":
    main()
