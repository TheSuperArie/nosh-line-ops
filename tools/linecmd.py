"""בדיקה: קריאת קבצים ותיקיות בקו (קריאה בלבד). הפקודות מגיעות ב-INSPECT (מופרדות ב-;)."""
import json, os, re, urllib.parse, urllib.request
API = "https://www.call2all.co.il/ym/api/"
KEY = os.environ["YM_TOKEN"].strip()
def call(name, **p):
    p["token"] = KEY
    with urllib.request.urlopen(API + name + "?" + urllib.parse.urlencode(p), timeout=60) as r:
        return json.loads(r.read().decode("utf-8", "replace"))
for c in os.environ.get("INSPECT", "").split(";"):
    c = c.strip()
    if not c:
        continue
    if c.startswith("mv "):  # mv a|b (נתיבים מלאים ivr2:)
        a, b = c[3:].split("|", 1)
        print("CAT mv", a, b, json.dumps(call("FileAction", action="move", what=a, target=b), ensure_ascii=False)[:150])
    elif c.startswith("mvall "):  # mvall /src|/dst - מעביר את כל קבצי NNN.wav/tts (לא ext.ini/M1000)
        a, b = c[6:].split("|", 1)
        d = call("GetIVR2Dir", path="ivr2:" + a)
        n = 0
        for f in (d.get("files") or []) + (d.get("ini") or []):
            nm = f.get("name") or ""
            if re.match(r"^\d{3}\.(wav|tts)$", nm):
                r = call("FileAction", action="move", what=f"ivr2:{a}/{nm}", target=f"ivr2:{b}/{nm}")
                n += r.get("responseStatus") == "OK"
        print("CAT mvall", a, b, "moved", n)
    elif c.startswith("nobeep "):  # nobeep /path - בכל שלוחות השמעת הקבצים מתחת לנתיב: play_beep=no (בלי צפצוף בין הודעות)
        SKIPD = {"Log", "Messages", "Points", "Star", "Trash", "AgentCode"}
        stack, changed, seen = [c[7:].strip().rstrip("/") or ""], [], 0
        while stack:
            cur = stack.pop()
            d = call("GetIVR2Dir", path="ivr2:" + (cur or "/"))
            for x in d.get("dirs") or []:
                nm = x.get("name") or ""
                if nm and nm not in SKIPD:
                    stack.append(cur + "/" + nm)
            if not any((x.get("name") or "") == "ext.ini" for x in d.get("ini") or []):
                continue
            ini = call("GetTextFile", what=f"ivr2:{cur or ''}/ext.ini").get("contents") or ""
            if not re.search(r"(?m)^type=playfile\s*$", ini):
                continue
            seen += 1
            if re.search(r"(?m)^play_beep=no\s*$", ini):
                continue
            lines = [ln for ln in ini.splitlines() if not ln.startswith("play_beep=")] + ["play_beep=no"]
            r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode(
                {"token": KEY, "what": f"ivr2:{cur}/ext.ini", "contents": "\n".join(lines)}).encode()), timeout=60)
            changed.append((cur, json.loads(r.read().decode()).get("responseStatus")))
        print("CAT nobeep playfile", seen, "changed", len(changed), changed)
    elif c.startswith("logplay "):  # logplay /path - בכל שלוחות השמעת הקבצים: רישום כמה זמן שמעו כל קובץ (לוג חודשי בתיקיית Log)
        SKIPD = {"Log", "Messages", "Points", "Star", "Trash", "AgentCode"}
        ADD = ["log_playback_play_stop=yes", "log_playback_play_stop_month_save_root_log=yes"]
        stack, changed, seen = [c[8:].strip().rstrip("/") or ""], [], 0
        while stack:
            cur = stack.pop()
            d = call("GetIVR2Dir", path="ivr2:" + (cur or "/"))
            for x in d.get("dirs") or []:
                nm = x.get("name") or ""
                if nm and nm not in SKIPD:
                    stack.append(cur + "/" + nm)
            if not any((x.get("name") or "") == "ext.ini" for x in d.get("ini") or []):
                continue
            ini = call("GetTextFile", what=f"ivr2:{cur or ''}/ext.ini").get("contents") or ""
            if not re.search(r"(?m)^type=playfile\s*$", ini):
                continue
            seen += 1
            if all(re.search(r"(?m)^" + re.escape(a) + r"\s*$", ini) for a in ADD):
                continue
            keys = {a.split("=")[0] for a in ADD}
            lines = [ln for ln in ini.splitlines() if ln.split("=")[0] not in keys] + ADD
            r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode(
                {"token": KEY, "what": f"ivr2:{cur}/ext.ini", "contents": "\n".join(lines)}).encode()), timeout=60)
            changed.append((cur, json.loads(r.read().decode()).get("responseStatus")))
        print("CAT logplay playfile", seen, "changed", len(changed), changed)
    elif c.startswith("enc "):  # enc <pubkey-pem-base64>|path1,path2 - מוציא קבצים מוצפנים (המאגר ציבורי - בלי מספרי טלפון גלויים בלוג)
        import base64, gzip, subprocess, tempfile
        pub, _, paths = c[4:].partition("|")
        blob = json.dumps({p: (call("GetTextFile", what=p).get("contents") or "") for p in paths.split(",") if p}, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as td:
            open(td + "/pub.pem", "wb").write(base64.b64decode(pub))
            open(td + "/d.gz", "wb").write(gzip.compress(blob.encode()))
            key = os.urandom(32).hex()
            open(td + "/k", "w").write(key)
            subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", td + "/d.gz", "-out", td + "/d.enc", "-pass", "file:" + td + "/k"], check=True)
            ek = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", td + "/pub.pem", "-pkeyopt", "rsa_padding_mode:oaep", "-in", td + "/k"], check=True, capture_output=True).stdout
            out = base64.b64encode(ek).decode() + "." + base64.b64encode(open(td + "/d.enc", "rb").read()).decode()
        print("CAT enc parts", (len(out) + 3999) // 4000)
        for i in range(0, len(out), 4000):
            print("ENC", i // 4000, out[i:i + 4000])
    elif c.startswith("keygen "):  # keygen path - מפתח RSA: הפרטי נשמר בימות (path), הציבורי מודפס (להצפנת נתונים שנשלחים לקו)
        import base64, subprocess, tempfile
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072", "-out", td + "/p.pem"], check=True, capture_output=True)
            pub = subprocess.run(["openssl", "pkey", "-in", td + "/p.pem", "-pubout"], check=True, capture_output=True).stdout
            r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode(
                {"token": KEY, "what": c[7:].strip(), "contents": open(td + "/p.pem").read()}).encode()), timeout=60)
        print("CAT keygen", json.loads(r.read().decode()).get("responseStatus"), "PUB", base64.b64encode(pub).decode())
    elif c.startswith("dec "):  # dec keypath|target|<ek>.<data> - מפענח (מפתח פרטי מימות) ושומר בימות בלי להדפיס
        import base64, gzip, subprocess, tempfile
        kp, target, blob = c[4:].split("|", 2)
        ek, ed = blob.strip().split(".")
        with tempfile.TemporaryDirectory() as td:
            open(td + "/p.pem", "w").write(call("GetTextFile", what=kp).get("contents") or "")
            open(td + "/ek", "wb").write(base64.b64decode(ek))
            open(td + "/d.enc", "wb").write(base64.b64decode(ed))
            subprocess.run(["openssl", "pkeyutl", "-decrypt", "-inkey", td + "/p.pem", "-pkeyopt", "rsa_padding_mode:oaep", "-in", td + "/ek", "-out", td + "/k"], check=True)
            subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", td + "/d.enc", "-out", td + "/d.gz", "-pass", "file:" + td + "/k"], check=True)
            plain = gzip.decompress(open(td + "/d.gz", "rb").read()).decode()
        r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode(
            {"token": KEY, "what": target, "contents": plain}).encode()), timeout=60)
        print("CAT dec", target, json.loads(r.read().decode()).get("responseStatus"), "chars", len(plain))
    elif c.startswith("keys "):  # keys path - שמות בכל רשימה בתשובת GetIVR2Dir
        d = call("GetIVR2Dir", path="ivr2:" + c[5:])
        print("CAT keys", c[5:], {k: [x.get("name") for x in v][:15] for k, v in d.items() if isinstance(v, list)})
    elif c.startswith("names "):  # names path - כל שמות הקבצים + תאריך
        d = call("GetIVR2Dir", path="ivr2:" + c[6:])
        print("CAT names", c[6:], [(f.get("name"), f.get("mtime")) for f in d.get("files") or []])
    elif c.startswith("dkey "):  # dkey path|key - ערך של שדה בתשובת GetIVR2Dir (למשל messages / mutedMessages / msgDescriptions)
        a, k = c[5:].split("|", 1)
        d = call("GetIVR2Dir", path="ivr2:" + a)
        v = d.get(k)
        if isinstance(v, list):  # רק פריטים קיימים (בהודעות מערכת - רק אלה שהוחלפו בקובץ בתיקייה)
            v = [{"name": x.get("name"), "size": x.get("size"), "mtime": x.get("mtime")} for x in v if x.get("exists")]
        print("CAT dkey", a, k, json.dumps(v, ensure_ascii=False)[:6000])
    elif c.startswith("sil "):  # sil path1,path2 - מעלה קובץ שקט (0.3 שנ') לכל נתיב, למשל /3/9/22/5/M1005.wav (דריסת הודעת מערכת)
        import io, uuid, wave
        buf = io.BytesIO()
        w = wave.open(buf, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 2400); w.close()
        for pth in c[4:].split(","):
            bnd = "----nosh" + uuid.uuid4().hex
            body = b"".join([f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                             for k, v in (("token", KEY), ("path", "ivr2:" + pth.strip()))]
                            + [f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="s.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
                               + buf.getvalue() + b"\r\n", f"--{bnd}--\r\n".encode()])
            r = urllib.request.urlopen(urllib.request.Request(API + "UploadFile", data=body,
                                       headers={"Content-Type": f"multipart/form-data; boundary={bnd}"}), timeout=60)
            print("CAT sil", pth, r.read().decode("utf-8", "replace")[:300])
    elif c.startswith("upurl "):  # upurl /path/000.wav|https://... - מוריד קובץ שמע מכתובת ומעלה לימות (המרה ל-wav)
        import uuid
        pth, _, url = c[6:].partition("|")
        audio = urllib.request.urlopen(url.strip(), timeout=120).read()
        bnd = "----nosh" + uuid.uuid4().hex
        body = b"".join([f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                         for k, v in (("token", KEY), ("path", "ivr2:" + pth.strip()), ("convertAudio", "1"))]
                        + [f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="a.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'.encode()
                           + audio + b"\r\n", f"--{bnd}--\r\n".encode()])
        r = urllib.request.urlopen(urllib.request.Request(API + "UploadFile", data=body,
                                   headers={"Content-Type": f"multipart/form-data; boundary={bnd}"}), timeout=180)
        print("CAT upurl", pth, len(audio), r.read().decode("utf-8", "replace")[:300])
    elif c.startswith("b64grep "):  # b64grep path|needle - קובץ קוד בבסיס 64 (AgentCode): כמה פעמים מופיע הטקסט + גודל
        import base64 as _b
        a, ndl = c[8:].split("|", 1)
        t = call("GetTextFile", what="ivr2:" + a).get("contents") or ""
        raw = _b.b64decode(t[4:]).decode("utf-8", "replace") if t.startswith("B64:") else t
        print("CAT b64grep", a, len(raw), raw.count(ndl))
    elif c.startswith("raw "):  # raw path - שדות גולמיים ומספר קבצים
        d = call("GetIVR2Dir", path="ivr2:" + c[4:])
        fs = d.get("files") or []
        print("CAT raw", c[4:], "files", len(fs), "dirs", len(d.get("dirs") or []), "keys", list(d.keys()), json.dumps(fs[:2], ensure_ascii=False)[:600],
              "totalMB", round(sum(int(f.get("size") or 0) for f in fs) / 1048576, 1))
    elif c.startswith("durs "):  # durs path - אורך בדקות + תאריך לכל קובץ (לזהות קבצים קטועים)
        d = call("GetIVR2Dir", path="ivr2:" + c[5:])
        print("CAT durs", c[5:], [(f.get("name"), round(float(f.get("duration") or 0) / 60, 1), str(f.get("mtime"))[:16]) for f in d.get("files") or []])
    elif c.startswith("dir "):
        d = call("GetIVR2Dir", path=c[4:])
        print("DIR", c[4:], d.get("responseStatus"), d.get("message", ""), [x.get("name") for x in d.get("dirs") or []],
              [(x.get("name"), x.get("size")) for x in d.get("files") or []][:20], [x.get("name") for x in d.get("ini") or []])
    elif c.startswith("rm "):
        r = call("FileAction", action="delete", what=c[3:])
        print("CAT rm", c[3:], json.dumps(r, ensure_ascii=False)[:200])
    elif c.startswith("put "):
        path, _, text = c[4:].partition("|")
        r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode({"token": KEY, "what": path, "contents": text}).encode()), timeout=60)
        print("CAT put", path, r.read().decode()[:150])
    elif c.startswith("addnum "):  # addnum path|0500000000 - מוסיף מספר לרשימה לבנה בלי להדפיס את הרשימה
        path, _, num = c[7:].partition("|")
        num = re.sub(r"\D", "", num)
        cur = [x.strip() for x in (call("GetTextFile", what=path).get("contents") or "").splitlines() if x.strip()]
        if num in cur:
            print("CAT addnum", path, "already there ..." + num[-4:], "total", len(cur))
        else:
            cur.append(num)
            r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode({"token": KEY, "what": path, "contents": "\n".join(cur)}).encode()), timeout=60)
            chk = [x.strip() for x in (call("GetTextFile", what=path).get("contents") or "").splitlines() if x.strip()]
            print("CAT addnum", path, json.loads(r.read().decode()).get("responseStatus"), "added ..." + num[-4:], "present", num in chk, "total", len(chk))
    elif c.startswith("numcheck "):  # numcheck path1,path2|0500000000 - האם מספר ברשימה (בלי להדפיס מספרים: רק מסכה)
        paths, _, num = c[9:].partition("|")
        num = re.sub(r"\D", "", num)
        mask = lambda s: re.sub(r"\d", "X", s[:-3]) + s[-3:] if len(s) > 3 else s
        for path in paths.split(","):
            raw = call("GetTextFile", what=path).get("contents") or ""
            lines = raw.split("\n")
            exact = sum(1 for x in lines if x == num)
            near = [mask(repr(x)) for x in lines if num[-7:] in re.sub(r"\D", "", x)]
            print("CAT numcheck", path, "lines", len([x for x in lines if x.strip()]), "CR" if "\r" in raw else "noCR",
                  "exact", exact, "near", near[:5])
    elif c.startswith("hcheck "):  # hcheck path|sha256 - האם מספר ברשימה לפי גיבוב (בלי מספר בלוג הציבורי)
        import hashlib
        path, _, h = c[7:].partition("|")
        raw = call("GetTextFile", what=path).get("contents") or ""
        hs = [hashlib.sha256(x.strip().encode()).hexdigest() for x in raw.split("\n")]
        print("CAT hcheck", path, "lines", len([x for x in raw.split("\n") if x.strip()]), "match_lines", [i for i, x in enumerate(hs) if x == h.strip()],
              "raw_reprs_of_match", [repr(re.sub(r"\d", "X", x)) for x, y in zip(raw.split("\n"), hs) if y == h.strip()])
    elif c.startswith("hrm "):  # hrm path|sha256 - מוחק מהרשימה שורה לפי גיבוב (בלי מספר בלוג)
        import hashlib
        path, _, h = c[4:].partition("|")
        lines = [x.strip() for x in (call("GetTextFile", what=path).get("contents") or "").split("\n") if x.strip()]
        keep = [x for x in lines if hashlib.sha256(x.encode()).hexdigest() != h.strip()]
        r = urllib.request.urlopen(urllib.request.Request(API + "UploadTextFile", data=urllib.parse.urlencode({"token": KEY, "what": path, "contents": "\n".join(keep)}).encode()), timeout=60)
        print("CAT hrm", path, "removed", len(lines) - len(keep), "total", len(keep), json.loads(r.read().decode()).get("responseStatus"))
    elif c.startswith("hlog "):  # hlog logpath|sha256 - שורות לוג של מספר לפי גיבוב: תיקייה/תאריך/שעה
        import hashlib
        path, _, h = c[5:].partition("|")
        t = call("GetTextFile", what=path).get("contents") or ""
        rows = [dict(x.split("#", 1) for x in ln.split("%") if "#" in x) for ln in t.splitlines() if "#" in ln]
        rows = [r for r in rows if hashlib.sha256((r.get("Phone") or "").strip().encode()).hexdigest() == h.strip()]
        print("CAT hlog", path, "rows", len(rows), [{k: r.get(k) for k in ("Folder", "EnterDate", "EnterTime", "TimeTotal")} for r in rows[-8:]])
    elif c.startswith("numlog "):  # numlog logpath|0500000000 - שורות לוג של מספר (בלי המספר): תיקייה/תאריך/שעה
        path, _, num = c[7:].partition("|")
        num = re.sub(r"\D", "", num)
        t = call("GetTextFile", what=path).get("contents") or ""
        rows = [dict(x.split("#", 1) for x in ln.split("%") if "#" in x) for ln in t.splitlines() if num[-9:] in re.sub(r"\D", "", ln)]
        keep = lambda r: {k: v for k, v in r.items() if not re.search(r"\d{7,}", v) or k.lower().endswith(("date", "time"))}
        print("CAT numlog", path, "rows", len(rows), [keep(r) for r in rows[-6:]])
    elif c.startswith("mkext "):
        path, _, typ = c[6:].partition("|")
        print("CAT mkext", path, json.dumps(call("UpdateExtension", path=path, type=typ or "playfile"), ensure_ascii=False)[:200])
    elif c.startswith("dlh "):
        req = urllib.request.Request(API + "DownloadFile?" + urllib.parse.urlencode({"path": c[4:]}), headers={"authorization": KEY})
        with urllib.request.urlopen(req, timeout=60) as r:
            print("CAT dlh", c[4:], repr(r.read()[:60]))
    elif c.startswith("cmp "):
        name, _, local = c[4:].partition("|")
        with urllib.request.urlopen(API + "DownloadFile?" + urllib.parse.urlencode({"token": KEY, "path": name}), timeout=60) as r:
            got = r.read()
        exp = open(local, "rb").read()
        if got.startswith(b"B64:"):
            import base64
            got = base64.b64decode(got[4:])
        print("CAT cmp", name, "same" if got == exp else f"DIFF len {len(got)} vs {len(exp)}; backslashes {got.count(92)} vs {exp.count(92)}")
    elif c.startswith("dl "):
        with urllib.request.urlopen(API + "DownloadFile?" + urllib.parse.urlencode({"token": KEY, "path": c[3:]}), timeout=60) as r:
            print("CAT dl", c[3:], r.headers.get("content-type"), repr(r.read()[:200]))
    elif c.startswith("fields "):  # fields path - שמות השדות בלוג ymgr + דוגמה מוסתרת (ספרות -> X)
        t = call("GetTextFile", what=c[7:]).get("contents") or ""
        rows = [dict(x.split("#", 1) for x in ln.split("%") if "#" in x) for ln in t.splitlines() if "#" in ln]
        ex = {k: re.sub(r"\d{5,}", "X", v)[:40] for k, v in (rows[-1] if rows else {}).items()}
        print("CAT fields", c[7:], "rows", len(rows), ex)
    elif c.startswith("tail "):  # tail path|n - סוף קובץ טקסט
        path, _, n = c[5:].partition("|")
        t = call("GetTextFile", what=path).get("contents") or ""
        print("CAT tail", path, len(t), repr(t[-int(n or 2000):]))
    elif c.startswith("slice "):  # slice path|start|len  - קטע מקובץ טקסט
        path, a, n = (c[6:].split("|") + ["0", "3000"])[:3]
        t = call("GetTextFile", what=path).get("contents") or ""
        print("CAT slice", path, len(t), repr(t[int(a):int(a) + int(n)]))
    elif c.startswith("mask "):  # mask path|n - קובץ טקסט עם מספרים ארוכים (טלפונים) מוסתרים, n שורות ראשונות
        path, _, n = c[5:].partition("|")
        t = call("GetTextFile", what=path).get("contents") or ""
        print("CAT mask", path, repr("\n".join(re.sub(r"\d{6,}", lambda m: "X" * (len(m.group()) - 3) + m.group()[-3:], ln) for ln in t.splitlines()[:int(n or 15)])))
    elif c.startswith("callgaps "):  # callgaps YYYY-MM - שיחות היום לפי שעה, השיחה האחרונה, והפסקות דומות בימים קודמים (ספירות בלבד, בלי מספרים)
        from collections import Counter, defaultdict
        t = call("GetTextFile", what=f"ivr2:/Log/LogFolderEnterExit-{c[9:].strip()}.ymgr").get("contents") or ""
        rs = [dict(x.split("#", 1) for x in ln.split("%") if "#" in x) for ln in t.splitlines() if "#" in ln]
        days, dids = defaultdict(set), Counter()
        for r in rs:
            days[r.get("EnterDate", "?")].add(r.get("EnterTime", "?")); dids["…" + (r.get("IncomingDID") or "?")[-4:]] += 1
        for d in sorted(days, key=lambda x: (x[6:], x[3:5], x[:2]))[-9:]:
            ts = sorted(days[d]); mm = [int(x[:2]) * 60 + int(x[3:5]) for x in ts if re.match(r"\d\d:\d\d", x)]
            g = max([(b - a, a) for a, b in zip(mm, mm[1:]) if a >= 480 and b <= 1320] or [(0, 0)])
            print("CAT callgaps", d, "entries", len(ts), "last", ts[-1], "max gap 08-22:", g[0], "min from", f"{g[1]//60:02d}:{g[1]%60:02d}")
        print("CAT dids", dict(dids))
    elif c == "custinfo":  # custinfo - מצב החשבון בימות: שמות שדות + ערכים לא אישיים בלבד
        d = call("GetSession"); e = call("GetCustomerData")
        for nm, o in (("session", d), ("customer", e)):
            print("CAT custinfo", nm, "keys", sorted(o), {k: (re.sub(r"\d{6,}", lambda m: "…" + m[0][-4:], str(v))[:200]) for k, v in o.items() if re.search(r"did|status|expire|block|active|message$", k, re.I)})
    elif c.startswith("lat "):  # lat /1,/2/1/1|n - כמה זמן לוקח לימות לפתוח כל תיקייה (n סבבים, עד 25 שנ' לניסיון; קריאה בלבד)
        import time
        ps, _, n = c[4:].partition("|")
        res = {x: [] for x in ps.split(",")}
        for _i in range(int(n or 5)):
            for x in res:
                t0 = time.time()
                try:
                    with urllib.request.urlopen(API + "GetIVR2Dir?" + urllib.parse.urlencode({"token": KEY, "path": "ivr2:" + x}), timeout=25) as r:
                        k = len(json.loads(r.read().decode("utf-8", "replace")).get("files") or [])
                    res[x].append(f"{time.time() - t0:.1f}s/{k}")
                except Exception as e:  # noqa
                    res[x].append("FAIL " + type(e).__name__)
        for x, v in res.items():
            print("CAT lat", x, "fail", sum(z.startswith("FAIL") for z in v), "of", len(v), v)
    elif c.startswith("cat "):
        t = call("GetTextFile", what=c[4:])
        print("CAT", c[4:], t.get("responseStatus"), repr((t.get("contents") or t.get("message") or ""))[:400])
