// קריאת AI כללית דרך מפתח Gemini של האתר - מחזירה JSON לפי סכמה (חידות / אישיות / גיא)
import { createClientFromRequest } from '../shims/sdk.ts';
import { secrets } from '../shims/runtime.ts';

// בשכבה החינמית לכל מודל יש מכסה יומית נפרדת (במודלי Flash בערך 20 בקשות ביום), אז מחזיקים כמה מודלים ברשימה.
// מודלי Lite מהירים יותר ובעלי מכסה גדולה יותר.
const MODELS = ['gemini-3.5-flash', 'gemini-3.6-flash', 'gemini-3.7-flash', 'gemini-flash-latest', 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest', 'gemini-3.1-flash-lite'];
// מצב מהיר (גיא, שאלות כן/לא באישיות): קודם המודלים הקלים
const FAST_MODELS = ['gemini-3.5-flash-lite', 'gemini-flash-lite-latest', 'gemini-3.1-flash-lite', 'gemini-3.5-flash', 'gemini-3.6-flash', 'gemini-3.7-flash'];
const MAX_PROMPT = 24000;
const REQUEST_TIMEOUT_MS = 25000;

// זיכרון קצר של מודלים שנכשלו (נשמר כל עוד השרת "חם") - כדי לא לבזבז זמן על מודל עמוס / שנגמרה לו המכסה
const skipUntil: Record<string, number> = {};
const markBad = (model: string, status: number, msg: string) => {
  let ms = 60_000;                                   // עומס זמני - דקה
  if (status === 429) {
    const m = msg.match(/retry in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s/i);
    ms = m ? ((+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0)) * 1000 : 3600_000;
  }
  if (status === 404 || /no longer available|not found/i.test(msg)) ms = 24 * 3600_000;
  skipUntil[model] = Date.now() + ms;
};

// המרת JSON Schema רגיל לפורמט של Gemini (סוגים באותיות גדולות)
function toGeminiSchema(s: any): any {
  if (!s || typeof s !== 'object') return undefined;
  const out: any = {};
  if (s.type) out.type = String(s.type).toUpperCase();
  if (s.description) out.description = String(s.description);
  if (Array.isArray(s.enum)) out.enum = s.enum.map(String);
  if (s.properties && typeof s.properties === 'object') {
    out.properties = {};
    for (const [k, v] of Object.entries(s.properties)) out.properties[k] = toGeminiSchema(v);
  }
  if (s.items) out.items = toGeminiSchema(s.items);
  if (Array.isArray(s.required)) out.required = s.required.map(String);
  return out;
}

async function callModel(apiKey: string, model: string, prompt: string, cfg: any) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), REQUEST_TIMEOUT_MS);
  try {
    const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: cfg }),
      signal: ctrl.signal
    });
    const d = await r.json().catch(() => ({}));
    return { ok: r.ok, status: r.status, d };
  } catch (e) {
    return { ok: false, status: 504, d: { error: { message: `timeout/network: ${(e as Error).message}` } } };
  } finally { clearTimeout(timer); }
}

export default async function (req: Request) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me();
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const apiKey = secrets.get('GEMINI_API_KEY');
    if (!apiKey) return Response.json({ error: 'missing GEMINI_API_KEY' }, { status: 500 });

    const { prompt, schema, fast = false } = (await req.json()) || {};
    if (typeof prompt !== 'string' || !prompt.trim()) return Response.json({ error: 'missing prompt' }, { status: 400 });
    if (prompt.length > MAX_PROMPT) return Response.json({ error: 'prompt too long' }, { status: 400 });

    const base: any = { responseMimeType: 'application/json', temperature: fast ? 0.7 : 1 };
    const gSchema = toGeminiSchema(schema);
    if (gSchema) base.responseSchema = gSchema;
    // "חשיבה" מינימלית - חוסכת הרבה זמן. אם מודל לא מכיר את ההגדרה, ננסה אותו שוב בלעדיה
    const thinking = { thinkingConfig: { thinkingLevel: fast ? 'minimal' : 'low' } };

    let lastError = 'Gemini request failed';
    const list = fast ? FAST_MODELS : MODELS;
    const ordered = [...list.filter(m => !(skipUntil[m] > Date.now())), ...list.filter(m => skipUntil[m] > Date.now())];
    for (const model of ordered) {
      let res = await callModel(apiKey, model, prompt, { ...base, ...thinking });
      if (!res.ok && res.status === 400 && /thinking/i.test(res.d?.error?.message || '')) {
        res = await callModel(apiKey, model, prompt, base);
      }
      if (!res.ok) {
        lastError = res.d?.error?.message || lastError;
        console.error(`Gemini ${model} ${res.status}: ${lastError.slice(0, 200)}`);
        markBad(model, res.status, lastError);
        continue;
      }
      const text = res.d?.candidates?.[0]?.content?.parts?.filter((p: any) => !p.thought).map((p: any) => p.text || '').join('') || '';
      let result: any = null;
      try { result = JSON.parse(text); } catch {
        const m = text.match(/\{[\s\S]*\}/);
        if (m) { try { result = JSON.parse(m[0]); } catch { /* */ } }
      }
      if (result && typeof result === 'object') return Response.json({ result, model });
      lastError = 'invalid JSON from model';
    }
    console.error('all models failed:', lastError.slice(0, 300));
    const busy = /high demand|overloaded|unavailable|quota|exhausted|timeout/i.test(lastError);
    return Response.json({ error: busy ? 'ה-AI עמוס כרגע או שנגמרה המכסה היומית החינמית (Gemini).' : lastError }, { status: 502 });
  } catch (error) {
    console.error('function error:', (error as Error).message);
    return Response.json({ error: (error as Error).message }, { status: 500 });
  }
}
