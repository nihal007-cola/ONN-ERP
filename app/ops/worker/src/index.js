export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const originBase = env.ORIGIN_URL.replace(/\/$/, "");
    const target = originBase + url.pathname + url.search;
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 5000);
      const resp = await fetch(target, {
        method: request.method,
        headers: request.headers,
        body: ["GET","HEAD"].includes(request.method) ? undefined : request.body,
        redirect: "manual",
        signal: ctrl.signal,
      });
      clearTimeout(t); if (resp.status >= 500) throw new Error("Origin 5xx");
      return resp;
    } catch (e) {
      const html = `<!doctype html><html><head><meta charset="utf-8"><title>${env.FALLBACK_TITLE}</title><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font-family:system-ui,sans-serif;background:#0f172a;color:#e6edf7;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:24px;text-align:center}.card{max-width:480px;background:#1b2740;padding:36px;border-radius:16px;box-shadow:0 10px 40px rgba(0,0,0,.4)}h1{font-size:1.4rem;margin:0 0 12px}p{opacity:.85;line-height:1.5;margin:0 0 20px}a{display:inline-block;background:#2563eb;color:#fff;padding:10px 20px;border-radius:8px;text-decoration:none;font-weight:600}</style></head><body><div class="card"><img src="https://onnerp.officesofnawnitnihal.com/assets/images/logo.png" style="max-width:150px;margin-bottom:20px;" onerror="this.style.display='none'" /><h1>${env.FALLBACK_TITLE}</h1><p>${env.FALLBACK_BODY}</p><a href="mailto:nawnit@officesofnawnitnihal.com">Contact OfficesONN</a></div></body></html>`;
      return new Response(html, { status: 503, headers: { "content-type": "text/html; charset=utf-8" } });
    }
  },
};
