import { createClientFromRequest } from '../shims/sdk.ts';
import { secrets } from '../shims/runtime.ts';

export default async function(req) {
  try {
    const base44 = createClientFromRequest(req);
    const user = await base44.auth.me();
    if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });

    const body = await req.json();
    const { category, letter, appealerName, answers = [], recentMessages = '', prompt } = body || {};

    const apiKeyEarly = secrets.get('GEMINI_API_KEY');
    const callGemini = async (text) => {
      const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent?key=${apiKeyEarly}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ contents: [{ parts: [{ text: String(text) }] }] })
      });
      const d = await r.json();
      return { ok: r.ok, data: d };
    };

    // מצב צ'אט חופשי - השופט עונה בצ'אט
    if (typeof prompt === 'string' && prompt.trim()) {
      const { ok, data } = await callGemini(prompt);
      if (!ok) return Response.json({ error: data?.error?.message || 'Gemini request failed' }, { status: 502 });
      return Response.json({ text: (data?.candidates?.[0]?.content?.parts?.[0]?.text || '').trim() });
    }

    if (!category || !letter) {
      return Response.json({ error: 'missing category or letter' }, { status: 400 });
    }

    let answersContext = '';
    for (const a of answers) {
      answersContext += `- משתתף: "${a.name}", המילה שכתב: "${a.answer || '(לא כתב כלום)'}"\n`;
    }

    const promptText = `אתה שופט עוקצני, סרקסטי וקשוח במשחק ארץ עיר. הקטגוריה היא: ${category}. האות של הסיבוב היא: ${letter}.
ערעור נפתח על ידי "${appealerName || ''}". להלן המילים של המשתתפים:
${answersContext}
הדיון בצ'אט:
${recentMessages}
זהה על איזה משתתף מתלוננים בדיון ומהי המילה שלו, והכרע האם המילה תקינה (מתחילה באות הנכונה ומתאימה לקטגוריה).
תחזיר אך ורק תשובת JSON תקינה עם שלושה מפתחות: 1. 'playerName' - שם המשתתף המדויק שעליו הכרעת. 2. 'is_correct' עם הערך true או false. 3. 'chat_message' המכיל משפט ציני, מתנשא או מצחיק בעברית שמסביר את ההחלטה שלך עבור השחקן בצ'אט. אל תחזיר שום טקסט מחוץ ל-JSON.`;

    const { ok: res_ok, data } = await callGemini(promptText);
    if (!res_ok) {
      return Response.json({ error: data?.error?.message || 'Gemini request failed' }, { status: 502 });
    }

    const text = data?.candidates?.[0]?.content?.parts?.[0]?.text || '';
    const match = text.match(/\{[\s\S]*\}/);
    const parsed = JSON.parse(match ? match[0] : '{}');

    return Response.json({
      playerName: parsed.playerName || '',
      is_correct: parsed.is_correct === true,
      chat_message: parsed.chat_message || ''
    });
  } catch (error) {
    return Response.json({ error: error.message }, { status: 500 });
  }
}