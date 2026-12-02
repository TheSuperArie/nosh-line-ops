"""בדיקת מבטא: Remy רגיל / Remy עם תגית שפה עברית / אברי - קבצים לענף samples."""
import asyncio, os, re
import edge_tts, edge_tts.communicate as C
print("edge-tts", getattr(edge_tts, "__version__", "?"), flush=True)
T = "בשעה 10:45, הגזרה: ראש הממשלה נפגש הבוקר עם שר הביטחון לדיון על המצב בצפון. בהמשך היום צפויה הודעה רשמית."
orig = C.mkssml
def patched(mode):
    def f(*a, **k):
        s = orig(*a, **k)
        if mode in ("speak", "both"):
            s = s.replace("xml:lang='en-US'", "xml:lang='he-IL'")
        if mode in ("lang", "both"):
            s = re.sub(r"(<prosody[^>]*>)", r"\1<lang xml:lang='he-IL'>", s, 1).replace("</prosody>", "</lang></prosody>")
        print(mode, s[:260], flush=True)
        return s
    return f
os.makedirs("out", exist_ok=True)
for name, voice, mode in [("1_remy_now", "fr-FR-RemyMultilingualNeural", None),
                          ("2_remy_speak_he", "fr-FR-RemyMultilingualNeural", "speak"),
                          ("3_remy_lang_he", "fr-FR-RemyMultilingualNeural", "lang"),
                          ("4_remy_both", "fr-FR-RemyMultilingualNeural", "both"),
                          ("5_avri", "he-IL-AvriNeural", None)]:
    C.mkssml = patched(mode) if mode else orig
    try:
        asyncio.run(asyncio.wait_for(edge_tts.Communicate(T, voice, rate="+12%").save(f"out/{name}.mp3"), 60))
        print("OK", name, os.path.getsize(f"out/{name}.mp3"), flush=True)
    except Exception as e:
        print("FAIL", name, e, flush=True)
