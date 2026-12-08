// שרת הפונקציות של אתר נווה שלום (במקום פונקציות השרת של בייס44 - לפני המעבר למסלול החינמי ב-10/1/2027)
// רץ על maxi-server, נגיש מבחוץ דרך Tailscale Funnel. כתובות: GET /health, POST /fn/<name>
import { createClientFromRequest } from './shims/sdk.ts';
import askGemini from './functions/askGemini.ts';
import judgeGame from './functions/judgeGame.ts';
import transcribeSong from './functions/transcribeSong.ts';

// בדיקת חיבור: מחזיר מי המשתמש לפי הטוקן שהאתר שלח
async function whoami(req: Request) {
  const user = await createClientFromRequest(req).auth.me();
  if (!user) return Response.json({ error: 'Unauthorized' }, { status: 401 });
  return Response.json({ email: user.email, name: user.full_name, role: user.role });
}

const FNS: Record<string, (req: Request) => Promise<Response>> = { whoami, askGemini, judgeGame, transcribeSong };
const PORT = Number(Deno.env.get('PORT') || 8787);

function corsHeaders(origin: string) {
  const ok = /^https:\/\/([a-z0-9-]+\.)*base44\.app$/.test(origin) || /^https:\/\/([a-z0-9-]+\.)*base44\.com$/.test(origin);
  return {
    'Access-Control-Allow-Origin': ok ? origin : 'https://app-2a68be0f.base44.app',
    'Access-Control-Allow-Headers': 'authorization, content-type',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Max-Age': '86400',
    'Vary': 'Origin',
  };
}

Deno.serve({ port: PORT, hostname: '127.0.0.1' }, async (req) => {
  const url = new URL(req.url);
  const cors = corsHeaders(req.headers.get('origin') || '');
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: cors });
  if (url.pathname === '/health') {
    return Response.json({ ok: true, fns: Object.keys(FNS), gemini: !!Deno.env.get('GEMINI_API_KEY'), service_role: !!Deno.env.get('BASE44_API_KEY') }, { headers: cors });
  }
  const m = url.pathname.match(/^\/fn\/(\w+)$/);
  const fn = m && FNS[m[1]];
  if (!fn || req.method !== 'POST') return Response.json({ error: 'not found' }, { status: 404, headers: cors });
  const t0 = Date.now();
  let res: Response;
  try { res = await fn(req); } catch (e) { res = Response.json({ error: (e as Error).message }, { status: 500 }); }
  console.log(`${new Date().toISOString()} ${m![1]} ${res.status} ${Date.now() - t0}ms`);
  const h = new Headers(res.headers);
  for (const [k, v] of Object.entries(cors)) h.set(k, v);
  return new Response(res.body, { status: res.status, headers: h });
});
console.log(`nosh-fn listening on 127.0.0.1:${PORT}`);
