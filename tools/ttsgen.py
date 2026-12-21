"""Generic TTS: reads items from the dispatch payload, writes mp3 files to out/."""
import asyncio, json, os, time
import edge_tts

ev = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
items = ev["client_payload"]["items"]
os.makedirs("out", exist_ok=True)

async def one(it):
    path = f"out/{it['n']}.mp3"
    for a in range(6):
        try:
            await edge_tts.Communicate(it["text"], it.get("voice", "he-IL-HilaNeural"),
                                       rate=it.get("rate", "+0%")).save(path)
            if os.path.getsize(path) > 1000:
                print("ok", it["n"], os.path.getsize(path)); return
        except Exception as e:
            print("retry", it["n"], a, type(e).__name__)
        time.sleep(10 * (a + 1))
    raise SystemExit(f"failed {it['n']}")

async def main():
    for it in items:
        await one(it)
asyncio.run(main())
