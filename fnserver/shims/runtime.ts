// במקום 'base44:runtime' של בייס44: הסודות נקראים מקובץ הסביבה של השרת (/etc/nosh-fn.env)
export const secrets = { get: (k: string) => Deno.env.get(k) };
