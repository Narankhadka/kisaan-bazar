import axios from 'axios';

const api = axios.create({ baseURL: '/api', withCredentials: true });
let access = null;
let generation = 0;
let refreshing = null;
let cookieTask = Promise.resolve();
let onExpired;

export function subscribeToExpiry(handler) {
  onExpired = handler;
  return () => { onExpired = undefined; };
}

export function sessionId() { return generation; }

export function clearSession() {
  generation += 1;
  access = null;
  refreshing = null;
}

export function checkSession(id) {
  if (id !== generation) throw new axios.CanceledError('Session changed');
}

// Serialize cookie writers so a late rotation cannot undo a logout.
export function cookieRequest(action, body = {}) {
  const request = cookieTask.then(() =>
    axios.post('/api/auth/' + action + '/', body, { withCredentials: true })
  );
  cookieTask = request.then(() => undefined, () => undefined);
  return request;
}

export function acceptAccess(id, token) {
  checkSession(id);
  if (!token || typeof token !== 'string') throw new Error('Missing access token');
  access = token;
}

export function refreshAccess() {
  if (refreshing) return refreshing;
  const id = generation;
  refreshing = cookieRequest('refresh')
    .then(({ data }) => acceptAccess(id, data.access))
    .finally(() => { if (id === generation) refreshing = null; });
  return refreshing;
}

const otpRoutes = ['/auth/send-otp/', '/auth/verify-otp/'];
const publicAuth = ['/auth/login/', '/auth/register/', '/auth/logout/', '/auth/refresh/'];

api.interceptors.request.use(config => {
  const url = new URL(api.getUri(config), window.location.origin);
  if (url.origin !== window.location.origin || !url.pathname.startsWith('/api/')) {
    throw new Error('Invalid API destination');
  }
  const path = url.pathname.slice(4);
  config.session ??= generation;
  checkSession(config.session);
  config.recovery = /^Verification /i.test(config.headers.get('Authorization') || '');
  if (config.recovery && !otpRoutes.includes(path)) throw new Error('Invalid verification route');
  config.skipRefresh = config.recovery || publicAuth.includes(path);
  if (!config.skipRefresh && access) config.headers.set('Authorization', 'Bearer ' + access);
  return config;
}, error => { throw error; }, { synchronous: true });

api.interceptors.response.use(response => {
  checkSession(response.config.session);
  return response;
}, async error => {
  const request = error.config;
  if (error.response?.status !== 401 || !request || request.skipRefresh ||
      request.session !== generation || !request.headers.get('Authorization') || !access) throw error;

  try {
    if (request.retried) throw error;
    request.retried = true;
    // A later 401 may belong to the token we already replaced.
    if (request.headers.get('Authorization') === 'Bearer ' + access) await refreshAccess();
    checkSession(request.session);
  } catch (failure) {
    if (request.session === generation && [400, 401, 403].includes(failure.response?.status)) {
      clearSession();
      onExpired?.();
    }
    throw failure;
  }
  return api(request);
});

export default api;
