"""אילו קולות עדיין קוראים עברית (משך ~10 שניות = קורא; ~2 = רק מספרים)."""
import asyncio, os
import edge_tts
T = "בשעה 10:45, הגזרה: ראש הממשלה נפגש הבוקר עם שר הביטחון לדיון על המצב בצפון. בהמשך היום צפויה הודעה רשמית."
os.makedirs("out", exist_ok=True)
vs = asyncio.run(edge_tts.list_voices())
names = [v["ShortName"] for v in vs if "Multilingual" in v["ShortName"] or v["ShortName"].startswith("he-")]
print("voices:", names, flush=True)
for v in names:
    try:
        asyncio.run(asyncio.wait_for(edge_tts.Communicate(T, v, rate="+12%").save(f"out/{v}.mp3"), 60))
        print("SIZE", v, os.path.getsize(f"out/{v}.mp3"), flush=True)
    except Exception as e:
        print("FAIL", v, str(e)[:80], flush=True)
