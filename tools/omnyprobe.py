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
if os.environ.get("RECENT"):  # כל תוכניות החדשות שעלה בהן משהו ביומיים האחרונים
    import datetime as D
    since = (D.datetime.utcnow() - D.timedelta(days=2)).isoformat()
    for org in [o for o in (os.environ.get("RECENT") or "").split(",") if o]:
        ps = get(f"https://api.omny.fm/orgs/{org}/programs").get("Programs", [])
        for p in ps:
            cats = " ".join(p.get("Categories") or [])
            if not any(k in cats for k in ("News", "Politic")) and cats:
                continue
            try:
                cl = get(f"https://api.omny.fm/orgs/{org}/programs/{p['Id']}/clips?pageSize=6").get("Clips", [])
            except Exception:
                continue
            rec = [c for c in cl if (c.get("PublishedUtc") or "") >= since]
            if rec:
                print("RECENT", org[:6], p["Id"], "|", p.get("Name"), "|", len(rec), "|",
                      "; ".join(f'{c["PublishedUtc"][5:16]} {round((c.get("DurationSeconds") or 0)/60)}m {c.get("Title","")[:40]}' for c in rec[:4]))
