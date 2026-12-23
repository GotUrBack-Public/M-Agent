// Thin wrapper around the M-Agent REST + WebSocket API.
const API = (() => {
  async function req(method, path, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    const r = await fetch('/api' + path, opts);
    const text = await r.text();
    let data; try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
    if (!r.ok) throw new Error(data.detail || data.error || ('HTTP ' + r.status));
    return data;
  }
  return {
    get: (p) => req('GET', p),
    post: (p, b) => req('POST', p, b),
    patch: (p, b) => req('PATCH', p, b),
    del: (p) => req('DELETE', p),

    async uploadFiles(pairs) { // pairs: [{path, file}]
      const fd = new FormData();
      for (const { path, file } of pairs) { fd.append('files', file, file.name); fd.append('paths', path); }
      const r = await fetch('/api/install/upload', { method: 'POST', body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || 'upload failed');
      return d;
    },

    ws(path, onMessage) {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws';
      const sock = new WebSocket(`${proto}://${location.host}/api${path}`);
      sock.onmessage = (e) => { try { onMessage(JSON.parse(e.data)); } catch {} };
      return sock;
    },
  };
})();
