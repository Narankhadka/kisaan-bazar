import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import axios from 'axios';
import api, {
  acceptAccess, clearSession, cookieRequest, refreshAccess, sessionId, subscribeToExpiry,
} from '../src/api/axios.js';
import { errorKey, retrySeconds, safeNext } from '../src/api/feedback.js';

const originalAdapter = api.defaults.adapter;
const originalPost = axios.post;
const ok = config => ({ status: 200, data: {}, config });
const unauthorized = config => Promise.reject(new axios.AxiosError(
  'Unauthorized', 'ERR_BAD_REQUEST', config, null, { status: 401, config },
));

beforeEach(() => {
  globalThis.window = { location: { origin: 'http://localhost' } };
  clearSession();
  acceptAccess(sessionId(), 'old');
  axios.post = () => assert.fail('Unexpected cookie request');
  api.defaults.adapter = () => assert.fail('Unexpected API request');
});

afterEach(() => {
  api.defaults.adapter = originalAdapter;
  axios.post = originalPost;
  delete globalThis.window;
});

test('concurrent 401 responses share a single cookie rotation and retry once', async () => {
  let rotations = 0;
  let calls = 0;
  axios.post = async (url, body, options) => {
    assert.equal(url, '/api/auth/refresh/');
    assert.deepEqual(body, {});
    assert.equal(options.withCredentials, true);
    rotations++;
    return { data: { access: 'new' } };
  };
  api.defaults.adapter = async config => {
    calls++;
    if (config.headers.get('Authorization') === 'Bearer old') return unauthorized(config);
    assert.equal(config.headers.get('Authorization'), 'Bearer new');
    return ok(config);
  };
  await Promise.all([api.get('/orders/my/'), api.get('/auth/me/'), api.get('/alerts/my/')]);
  assert.equal(rotations, 1);
  assert.equal(calls, 6);
});

test('a second 401 ends the session without a refresh loop', async () => {
  let rotations = 0;
  let expired = 0;
  const unsubscribe = subscribeToExpiry(() => expired++);
  axios.post = async () => {
    rotations++;
    return { data: { access: 'still-invalid' } };
  };
  api.defaults.adapter = unauthorized;
  await assert.rejects(api.get('/auth/me/'), /Unauthorized/);
  unsubscribe();
  assert.equal(rotations, 1);
  assert.equal(expired, 1);
});

test('logout supersedes an unfinished rotation, including its cookie', async () => {
  const events = [];
  const pending = Promise.withResolvers();
  axios.post = async url => {
    events.push(url);
    if (url.endsWith('refresh/')) return pending.promise;
    return {};
  };
  const restoring = refreshAccess();
  assert.equal(refreshAccess(), restoring);
  await Promise.resolve();
  clearSession();
  const loggedOut = cookieRequest('logout');
  pending.resolve({ data: { access: 'late' } });
  await assert.rejects(restoring, axios.isCancel);
  await loggedOut;
  assert.deepEqual(events, ['/api/auth/refresh/', '/api/auth/logout/']);
  api.defaults.adapter = async config => {
    assert.equal(config.headers.get('Authorization'), undefined);
    return ok(config);
  };
  await api.get('/listings/');
});

test('recovery uses only the explicit OTP header and never refreshes', async () => {
  const headers = { authorization: 'Verification sample' };
  api.defaults.adapter = async config => {
    assert.equal(config.headers.get('Authorization'), 'Verification sample');
    return unauthorized(config);
  };
  for (const url of ['/auth/send-otp/', '/auth/verify-otp/']) {
    await assert.rejects(api.post(url, {}, { headers }), /Unauthorized/);
  }
  await assert.rejects(api.get('/auth/me/', { headers }), /Invalid verification route/);
  await assert.rejects(api.get('https://outside.invalid/api/orders/'), /Invalid API destination/);
});

test('failed public authentication and guest requests never refresh', async () => {
  api.defaults.adapter = unauthorized;
  for (const url of ['/auth/login/', '/auth/register/', '/auth/refresh/']) {
    await assert.rejects(api.post(url), /Unauthorized/);
  }
  clearSession();
  await assert.rejects(api.get('/profile/'), /Unauthorized/);
});

test('redirects are limited to known internal routes', () => {
  assert.equal(safeNext('/prices?q=tomato'), '/prices?q=tomato');
  for (const path of ['//external.invalid', '/\\external.invalid', 'https://outside.invalid',
    '/api/auth/me/', 'javascript:alert(1)', '/%2fexternal.invalid', '/login', null]) {
    assert.equal(safeNext(path), null);
  }
});

test('retry delay and errors are safe even for HTML or unexpected data', () => {
  assert.equal(retrySeconds('120'), 120);
  assert.equal(retrySeconds('invalid'), 0);
  const later = new Date(Date.now() + 60000).toUTCString();
  assert.ok(retrySeconds(later) > 55 && retrySeconds(later) <= 60);
  assert.equal(errorKey({ response: { status: 403, data: '<html>private</html>' } }), 'auth.denied');
  assert.equal(errorKey({ response: { status: 400, data: { detail: 'private' } } }), 'auth.invalid');
  assert.equal(errorKey({ response: { status: 400, data: { profile_photo: ['private'] } } }), 'auth.photo');
});
