"""אבחון: תוכניות וקליפים אחרונים בארגוני Omny (כאן / גלצ / 103). ORGS = org ids, PROGS = program ids (לפירוט קליפים)."""
import json, os, urllib.request
UA = {"User-Agent": "Mozilla/5.0"}
get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read().decode())
for org in [o for o in (os.environ.get("ORGS") or "").split(",") if o]:
    try:
        d = get(f"https://api.omny.fm/orgs/{org}/programs")
    except Exception as e:
        print("ORGERR", org, e); continue
    ps = d.get("Programs") or d
    print("== ORG", org, len(ps))
    for p in ps:
        print("PROG", p.get("Id"), "|", p.get("Name"), "|", (p.get("Categories") or [""])[:1], "|", p.get("Slug"))
for pid in [p for p in (os.environ.get("PROGS") or "").split(",") if p]:
    org, prog = pid.split(":")
    try:
        d = get(f"https://api.omny.fm/orgs/{org}/programs/{prog}/clips?pageSize=25")
    except Exception as e:
        print("CLIPERR", pid, e); continue
    for c in d.get("Clips", []):
        print("CLIP", prog[:8], "|", c.get("PublishedUtc", "")[:16], "|", round((c.get("DurationSeconds") or 0) / 60, 1), "min |", (c.get("Title") or "")[:80], "|", (c.get("Description") or "")[:80].replace("\n", " "))
