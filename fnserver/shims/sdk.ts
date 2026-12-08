// תחליף קטן ל-createClientFromRequest של בייס44, כדי שקוד הפונקציות ירוץ על השרת שלנו כמעט בלי שינוי.
// המשתמש מזוהה לפי הטוקן שהאתר שולח (Authorization: Bearer ...) - בודקים אותו מול בייס44.
// asServiceRole (הרשאות מנהל) עובד רק אם הוגדר BASE44_API_KEY בקובץ הסביבה (שלב הבא).
const APP_ID = Deno.env.get('BASE44_APP_ID') || '69519597f53c7bd92a68be0f';
const BASE = (Deno.env.get('BASE44_URL') || 'https://base44.app').replace(/\/$/, '');
const API_KEY = Deno.env.get('BASE44_API_KEY') || '';

class HttpError extends Error {
  status: number;
  constructor(status: number, msg: string) { super(msg); this.status = status; }
}

async function call(method: string, path: string, headers: Record<string, string>, body?: unknown) {
  const r = await fetch(`${BASE}/api/apps/${APP_ID}${path}`, {
    method,
    headers: { 'X-App-Id': APP_ID, 'Content-Type': 'application/json', ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await r.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!r.ok) throw new HttpError(r.status, (data && (data.message || data.detail || data.error)) || `HTTP ${r.status}`);
  return data;
}

function entities(headers: Record<string, string>) {
  return new Proxy({}, {
    get: (_t, name: string) => ({
      list: (sort?: string, limit?: number) =>
        call('GET', `/entities/${name}?${new URLSearchParams({ ...(sort ? { sort } : {}), ...(limit ? { limit: String(limit) } : {}) })}`, headers),
      filter: (q: unknown, sort?: string, limit?: number) =>
        call('GET', `/entities/${name}?${new URLSearchParams({ q: JSON.stringify(q || {}), ...(sort ? { sort } : {}), ...(limit ? { limit: String(limit) } : {}) })}`, headers),
      get: (id: string) => call('GET', `/entities/${name}/${id}`, headers),
      create: (data: unknown) => call('POST', `/entities/${name}`, headers, data),
      bulkCreate: (rows: unknown[]) => call('POST', `/entities/${name}/bulk`, headers, rows),
      update: (id: string, data: unknown) => call('PUT', `/entities/${name}/${id}`, headers, data),
      delete: (id: string) => call('DELETE', `/entities/${name}/${id}`, headers),
    }),
  });
}

export function createClientFromRequest(req: Request) {
  const auth = req.headers.get('authorization') || '';
  const userHeaders: Record<string, string> = auth ? { Authorization: auth } : {};
  const svcHeaders: Record<string, string> = API_KEY ? { api_key: API_KEY } : {};
  return {
    auth: {
      me: async () => {
        if (!auth) return null;
        try { return await call('GET', '/entities/User/me', userHeaders); }
        catch (e) { if ((e as HttpError).status === 401 || (e as HttpError).status === 403) return null; throw e; }
      },
      updateMe: (data: unknown) => call('PUT', '/entities/User/me', userHeaders, data),
    },
    entities: entities(userHeaders),
    asServiceRole: {
      entities: API_KEY ? entities(svcHeaders) : new Proxy({}, { get: () => { throw new Error('BASE44_API_KEY not configured on the server'); } }),
    },
  };
}
