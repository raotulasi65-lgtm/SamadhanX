const SMX_API = (() => {
  const TOKEN_KEY = 'samadhanx_token';
  const USER_KEY = 'samadhanx_user';

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || '';
  }

  function getUser() {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function setSession(token, user) {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  }

  function clearSession() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  async function request(path, options = {}) {
    const token = getToken();
    const headers = Object.assign({}, options.headers || {});
    if (token && !headers.Authorization) {
      headers.Authorization = `Bearer ${token}`;
    }
    if (options.body && !(options.body instanceof FormData) && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }
    const resp = await fetch(path, {
      ...options,
      headers,
      credentials: 'same-origin',
    });

    const contentType = resp.headers.get('content-type') || '';
    const isJson = contentType.includes('application/json');
    const data = isJson ? await resp.json() : await resp.text();

    if (!resp.ok) {
      let msg = `Request failed (${resp.status})`;
      if (isJson && data) {
        if (typeof data.detail === 'string') msg = data.detail;
        else if (Array.isArray(data.detail) && data.detail.length) msg = data.detail.map(d => d.msg || d).join('; ');
      }
      const err = new Error(msg);
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  const get = (path) => request(path, { method: 'GET' });
  const post = (path, body) => request(path, { method: 'POST', body: body instanceof FormData ? body : JSON.stringify(body) });
  const put = (path, body) => request(path, { method: 'PUT', body: JSON.stringify(body) });
  const patch = (path, body) => request(path, { method: 'PATCH', body: JSON.stringify(body) });

  async function logout() {
    try { await post('/api/auth/logout', {}); } catch {}
    clearSession();
    window.location.href = '/login';
  }

  async function requireAuth(allowedRoles = []) {
    try {
      const me = await get('/api/auth/me');
      setSession(getToken(), me);
      if (allowedRoles.length && !allowedRoles.includes(me.role)) {
        const home = me.role === 'admin' ? '/admin/dashboard' : me.role === 'officer' ? '/officer/dashboard' : '/citizen/dashboard';
        window.location.href = home;
        return null;
      }
      return me;
    } catch {
      clearSession();
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      window.location.href = `/login?next=${next}`;
      return null;
    }
  }

  async function downloadFile(url, fallbackName = 'download') {
    const token = getToken();
    const resp = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      credentials: 'same-origin',
    });
    if (!resp.ok) throw new Error('Download failed.');
    const blob = await resp.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = fallbackName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(a.href);
  }

  return { getToken, getUser, setSession, clearSession, request, get, post, put, patch, logout, requireAuth, downloadFile };
})();
