"""python -m uvah_brief.check : load all 8 briefs and compare natural story with structured ## Story (checklist 3.1, 3.2)."""
import json
import sys

from .loader import STORY_STEMS, BriefError, load_brief


def main() -> int:
    bad = 0
    for sid in STORY_STEMS:
        try:
            s, n = load_brief(sid, "str"), load_brief(sid, "nat")
        except BriefError as e:
            print(f"FAIL {sid}: {e}")
            bad += 1
            continue
        same = " ".join(s.story.split()) == " ".join(n.story.split())
        ok = same and s.title == n.title and n.request and s.n_shots == 10 and s.shot_seconds == 6
        print(("PASS " if ok else "FAIL ") + f"{sid}: story identical={same}, title equal={s.title == n.title}, n_shots={s.n_shots}, shot_seconds={s.shot_seconds}")
        bad += 0 if ok else 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
