// זיהוי מילים אוטומטי לשיר קריוקי (Gemini) - מחזיר שורות עם זמני התחלה וסיום בשניות
import { createClientFromRequest } from '../shims/sdk.ts';
import { secrets } from '../shims/runtime.ts';

// מודלים עדכניים (אוקטובר 2026). "latest" מתעדכן לבד אצל גוגל, והשאר גיבוי. מודלי 2.5 כבר לא זמינים למפתחות חדשים
const MODELS = ['gemini-3.5-flash', 'gemini-3.6-flash', 'gemini-3.7-flash', 'gemini-flash-latest', 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest'];
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));
// שגיאות זמניות (עומס / מכסה / תקלה) - מנסים שוב ואז עוברים למודל הבא
const isTransient = (status: number) => status === 429 || status === 500 || status === 503 || status === 504;
const COST_POINTS = 10; // מחיר זיהוי בנקודות האתר (מנהלים פטורים). יורד רק אחרי הצלחה
const MAX_BYTES = 10 * 1024 * 1024; // מגבלת גודל קובץ לזיהוי

// "1:07.5" / "01:07" / 67.5 -> שניות
function toSec(v: any): number {
  if (typeof v === 'number') return v;
  const str = String(v || '').trim();
  if (!str) return NaN;
  const parts = str.split(':').map(Number);
  if (parts.some(isNaN)) return NaN;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}

export default async function (req: Request) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me();
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const isAdmin = user.role === 'admin';
    const balance = Number(user.points || 0);
    if (!isAdmin && balance < COST_POINTS) {
      return Response.json({ error: `זיהוי מילים עולה ${COST_POINTS} נקודות, ויש לך ${balance}. צוברים נקודות בסקרים ובאירועים באתר.` }, { status: 402 });
    }

    const apiKey = secrets.get('GEMINI_API_KEY');
    if (!apiKey) return Response.json({ error: 'חסר מפתח GEMINI_API_KEY' }, { status: 500 });

    // הקובץ מגיע ישירות מהמחשב של המשתמש (base64) - לא נשמר באתר בשום שלב
    const { audio_base64, mime_type, hint_lyrics = '', duration = 0 } = (await req.json()) || {};
    const dur = Number(duration) || 0;
    const mmss = (x: number) => `${Math.floor(x / 60)}:${String(Math.floor(x % 60)).padStart(2, '0')}`;
    if (!audio_base64 || typeof audio_base64 !== 'string') return Response.json({ error: 'missing audio' }, { status: 400 });
    const approxBytes = Math.floor(audio_base64.length * 3 / 4);
    if (approxBytes > MAX_BYTES) {
      return Response.json({ error: `הקובץ גדול מדי לזיהוי אוטומטי (${Math.round(approxBytes / 1048576)}MB, עד ${Math.round(MAX_BYTES / 1048576)}MB). נסו קובץ MP3 דחוס יותר.` }, { status: 413 });
    }
    const mime = String(mime_type || 'audio/mpeg').split(';')[0] || 'audio/mpeg';

    const prompt = `תמלל את המילים המושרות בשיר הזה, בשפה המקורית שבה הן מושרות.
${hint_lyrics ? `אלה המילים כפי שהמשתמש הקליד (השתמש בהן לכתיב נכון, ותזמן אותן לפי השירה):\n${hint_lyrics}\n` : ''}
חלק לשורות קצרות כמו בשיר (בערך 3–9 מילים בשורה), לפי סדר השירה, כולל חזרות של הפזמון.
לכל שורה תן start ו-end בפורמט "M:SS.s" (דקות:שניות, למשל "1:07.5") מתחילת הקובץ - בדיוק כשהשירה של השורה מתחילה ונגמרת.
${dur ? `אורך הקובץ המדויק: ${mmss(dur)} (${Math.round(dur)} שניות). כל הזמנים חייבים להיות בתוך האורך הזה.` : ''}
הקשב היטב לתזמון לאורך כל השיר - גם בסוף השיר הזמנים צריכים להתאים לשירה בפועל.
התעלם מקטעים אינסטרומנטליים. אל תוסיף כותרות, הסברים או סימנים כמו [פזמון].`;

    const body = {
      contents: [{ parts: [{ inline_data: { mime_type: mime, data: audio_base64 } }, { text: prompt }] }],
      generationConfig: {
        responseMimeType: 'application/json',
        responseSchema: {
          type: 'OBJECT',
          properties: {
            lines: {
              type: 'ARRAY',
              items: {
                type: 'OBJECT',
                properties: { text: { type: 'STRING' }, start: { type: 'STRING' }, end: { type: 'STRING' } },
                required: ['text', 'start', 'end']
              }
            }
          },
          required: ['lines']
        }
      }
    };

    let lastError = 'Gemini request failed';
    for (const model of MODELS) {
      const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        lastError = d?.error?.message || lastError;
        console.error(`Gemini ${model} ${r.status}: ${lastError}`);
        if (r.status === 404 || r.status === 400 || isTransient(r.status)) continue; // מודל לא זמין או עמוס - ננסה את הבא
        return Response.json({ error: lastError }, { status: 502 });
      }
      const text = d?.candidates?.[0]?.content?.parts?.map((p: any) => p.text || '').join('') || '';
      let parsed: any = {};
      try { parsed = JSON.parse(text); } catch {
        const m = text.match(/\{[\s\S]*\}/);
        if (m) { try { parsed = JSON.parse(m[0]); } catch { /* */ } }
      }
      const lines = (Array.isArray(parsed?.lines) ? parsed.lines : [])
        .map((l: any) => ({ text: String(l.text || '').trim(), start: toSec(l.start), end: toSec(l.end) }))
        .filter((l: any) => l.text && Number.isFinite(l.start) && Number.isFinite(l.end) && l.end > l.start)
        .sort((a: any, b: any) => a.start - b.start);
      if (!lines.length) { lastError = 'לא זוהו מילים בשיר'; continue; }
      const maxEnd = Math.max(...lines.map((l: any) => l.end));
      if (dur && maxEnd > dur + 1) {
        const f = (dur - 0.5) / maxEnd;
        lines.forEach((l: any) => { l.start = Math.round(l.start * f * 100) / 100; l.end = Math.round(l.end * f * 100) / 100; });
      }
      // הזיהוי הצליח - רק עכשיו מורידים נקודות
      let pointsLeft = balance;
      if (!isAdmin) {
        pointsLeft = balance - COST_POINTS;
        try { await base44.auth.updateMe({ points: pointsLeft }); }
        catch { try { await base44.asServiceRole.entities.User.update(user.id, { points: pointsLeft }); } catch (e) { console.error('points update failed', (e as Error).message); } }
      }
      return Response.json({ lines, model, cost: isAdmin ? 0 : COST_POINTS, points_left: pointsLeft });
    }
    console.error('all models failed:', lastError);
    const busy = /high demand|overloaded|unavailable|quota|exhausted/i.test(lastError);
    return Response.json({ error: busy ? 'ה-AI עמוס כרגע (Gemini). נסו שוב בעוד דקה.' : lastError }, { status: 502 });
  } catch (error) {
    console.error('function error:', (error as Error).message);
    return Response.json({ error: (error as Error).message }, { status: 500 });
  }
}
