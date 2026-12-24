"""(24/12) כמה ההקראה של מיקרוסופט יציבה עכשיו: אחוז הצלחה לפי קול ואורך קטע."""
import asyncio, os, re, time
import edge_tts
T = "שלום לכולם. זהו קטע בדיקה קצר של הקראה בעברית, כדי לבדוק אם השירות עובד כמו שצריך. " 
async def one(v, n):
    t0 = time.time()
    try:
        await asyncio.wait_for(edge_tts.Communicate((T * 40)[:n], v).save("/tmp/p.mp3"), 60)
        return f"OK{time.time()-t0:.0f}s/{os.path.getsize('/tmp/p.mp3')//6000}"
    except Exception as e:
        return f"{type(e).__name__}{time.time()-t0:.0f}s"
for v in ["he-IL-AvriNeural", "he-IL-HilaNeural", "en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural"]:
    for n in (80, 300, 700):
        print("CAT", v, n, [asyncio.run(one(v, n)) for _ in range(6)], flush=True)
