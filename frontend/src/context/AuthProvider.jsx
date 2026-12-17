import { useCallback, useEffect, useRef, useState } from 'react';
import { AuthContext } from './AuthContext';
import api, {
  acceptAccess, checkSession, clearSession, cookieRequest,
  refreshAccess, sessionId, subscribeToExpiry,
} from '../api/axios';

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [phoneWarning, setPhoneWarning] = useState(null);
  const [recovery, setRecovery] = useState(null);
  const [notice, setNotice] = useState('');
  const restoration = useRef(null);

  const reset = () => {
    setUser(null);
    setPhoneWarning(null);
    setRecovery(null);
  };

  useEffect(() => {
    let active = true;
    const unsubscribe = subscribeToExpiry(() => {
      reset();
      setNotice('auth.expired');
    });
    const id = sessionId();
    // Strict Mode mounts the effect twice. Share the entire restoration.
    restoration.current ??= refreshAccess().then(() => {
      checkSession(id);
      return api.get('/auth/me/', { retried: true }).catch(err => {
        if (id === sessionId()) clearSession();
        throw err;
      });
    });
    restoration.current.then(({ data }) => {
      if (active && id === sessionId()) setUser(data);
    }).catch(err => {
      if (active && err.response?.status !== 401 && id === sessionId()) setNotice('request.load_failed');
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; unsubscribe(); };
  }, []);

  // Django signs these for 15 minutes. Drop unused recovery credentials too.
  useEffect(() => {
    if (!recovery) return;
    const timer = setTimeout(() => {
      setRecovery(null);
      setNotice('auth.recovery_expired');
    }, 15 * 60 * 1000);
    return () => clearTimeout(timer);
  }, [recovery]);

  const login = async (username, password) => {
    clearSession();
    reset();
    setNotice('');
    const id = sessionId();
    try {
      // Switching accounts must not leave the previous user's refresh cookie.
      if (user) await cookieRequest('logout');
      checkSession(id);
      const { data } = await cookieRequest('login', { username, password });
      acceptAccess(id, data.access);
      const me = await api.get('/auth/me/', { retried: true });
      checkSession(id);
      if (data.warning === 'phone_pending') setPhoneWarning({ hours_remaining: data.hours_remaining });
      setUser(me.data);
      return me.data;
    } catch (err) {
      checkSession(id);
      const { status, data } = err.response || {};
      if (status === 403 && data?.error === 'phone_not_verified' &&
          typeof data.verification_token === 'string' && data.verification_token) {
        setRecovery({ token: data.verification_token, phone: username });
        return null;
      }
      clearSession();
      throw err;
    }
  };

  const logout = (message = '') => {
    clearSession();
    reset();
    setNotice(message);
    const id = sessionId();
    return cookieRequest('logout').catch(() => {
      if (id === sessionId()) setNotice(message || 'auth.logout_failed');
    });
  };

  const finishRecovery = useCallback(message => {
    setRecovery(null);
    setNotice(message);
  }, []);

  const updateProfile = async (fields, photo) => {
    const id = sessionId();
    let body = fields;
    if (photo) {
      body = new FormData();
      for (const [key, value] of Object.entries(fields)) body.append(key, value);
      body.append('profile_photo', photo);
    }
    const { data } = fields ? await api.patch('/auth/me/', body) : await api.get('/auth/me/');
    checkSession(id);
    setUser(data);
    if (data.is_phone_verified) setPhoneWarning(null);
  };

  const register = async (formData, username, password) => {
    await api.post('/auth/register/', formData);
    return login(username, password);
  };

  const clearPhoneWarning = () => setPhoneWarning(null);
  return (
    <AuthContext.Provider value={{
      user, loading, login, logout, register, phoneWarning, clearPhoneWarning,
      recovery, finishRecovery, updateProfile, notice,
    }}>
      {children}
    </AuthContext.Provider>
  );
}
