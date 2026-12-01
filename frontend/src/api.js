const BASE = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');

const store = {
  get(k) { try { return localStorage.getItem(k) || ''; } catch { return ''; } },
  set(k, v) { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch { /* storage unavailable */ } },
};
export { store };
export const apiUrl = (path) => BASE + path;

const headers = () => ({ 'Content-Type': 'application/json' });

async function send(path, opts) {
  try {
    return await fetch(BASE + path, opts);
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Cannot reach the RDS CRM server. Check that the backend is running and VITE_API_URL is correct.');
  }
}

async function fail(res, path) {
  let msg = `Request failed (${res.status}).`;
  try { const j = await res.json(); if (j.detail) msg = typeof j.detail === 'string' ? j.detail : 'Check the form values and try again.'; } catch { /* not json */ }
  if (res.status === 401 && path !== '/api/auth/login') {
    dispatchEvent(new CustomEvent('rds:unauthorized'));
    msg = 'Your session expired. Sign in again.';
  }
  const err = new Error(msg);
  err.status = res.status;
  throw err;
}

export async function api(path, { method = 'GET', body, signal } = {}) {
  const res = await send(path, { method, credentials: 'include', headers: headers(), body: body ? JSON.stringify(body) : undefined, signal });
  if (!res.ok) await fail(res, path);
  return res.json();
}

export async function uploadImage(path, file) {
  const res = await send(path, { method: 'PUT', credentials: 'include', headers: { 'Content-Type': file.type }, body: file });
  if (!res.ok) await fail(res, path);
  return res.json();
}

export async function uploadDataset(file, fields) {
  const query = new URLSearchParams({ ...fields, filename: file.name });
  const path = `/api/bulk/datasets?${query}`;
  const res = await send(path, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/octet-stream' }, body: file });
  if (!res.ok) await fail(res, path);
  return res.json();
}

export async function downloadExport(payload) {
  const path = '/api/export';
  const res = await send(path, { method: 'POST', credentials: 'include', headers: headers(), body: JSON.stringify(payload) });
  if (!res.ok) await fail(res, path);
  const name = res.headers.get('Content-Disposition')?.match(/filename="([^"\\/]+)"/)?.[1] || `RDS_Leads_${payload.scope}.${payload.format}`;
  const count = Number(res.headers.get('X-Export-Count') || 0);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  return { count, filename: name };
}
