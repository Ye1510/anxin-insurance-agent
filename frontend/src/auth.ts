import type { AuthSession } from './types';

const STORAGE_KEY = 'insurance-mall-auth-v3';

const EXPIRY_SKEW_MS = 5000;

function isTokenExpired(token: string): boolean {
  const parts = token.split('.');
  if (parts.length !== 3) return false;
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), '=');
    const payload = JSON.parse(window.atob(padded)) as { exp?: unknown };
    if (typeof payload.exp !== 'number') return false;
    return payload.exp * 1000 <= Date.now() + EXPIRY_SKEW_MS;
  } catch {
    return false;
  }
}

export function readSession(): AuthSession | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    if (!value) return null;
    const session = JSON.parse(value) as AuthSession;
    if (!session || typeof session.access_token !== 'string' || !session.access_token.trim()
      || session.token_type !== 'bearer' || !session.user
      || typeof session.user.id !== 'number'
      || isTokenExpired(session.access_token)) {
      clearSession();
      return null;
    }
    return session;
  } catch {
    window.localStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

export function saveSession(session: AuthSession): void {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
}

export function clearSession(): void {
  window.localStorage.removeItem(STORAGE_KEY);
}
