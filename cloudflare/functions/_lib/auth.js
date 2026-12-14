// 로그인: 비밀번호는 PBKDF2-SHA256(가입자마다 다른 소금값)로만 D1 에 저장. 세션은 서명한 쿠키(HMAC-SHA256, 비밀 키 SESSION_SECRET).
const enc = new TextEncoder();
const b64 = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const unb64 = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
const ITER = 20000;       // Workers 무료 요금제 CPU 시간(요청당 10ms)에 맞춘 반복 횟수

export async function hashPassword(pw, saltB64) {
  const salt = saltB64 ? unb64(saltB64) : crypto.getRandomValues(new Uint8Array(16));
  const key = await crypto.subtle.importKey('raw', enc.encode(pw), 'PBKDF2', false, ['deriveBits']);
  const bits = await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: ITER }, key, 256);
  return `pbkdf2$${ITER}$${b64(salt)}$${b64(bits)}`;
}
export async function checkPassword(pw, stored) {
  const [, , salt, want] = String(stored).split('$');
  const got = (await hashPassword(pw, salt)).split('$')[3];
  if (got.length !== want.length) return false;
  let d = 0; for (let i = 0; i < got.length; i++) d |= got.charCodeAt(i) ^ want.charCodeAt(i);
  return d === 0;
}
async function hmac(secret, data) {
  const k = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return b64(await crypto.subtle.sign('HMAC', k, enc.encode(data)));
}
export async function makeSession(env, uid) {
  const body = b64(enc.encode(JSON.stringify({ uid, exp: Date.now() + 14 * 864e5 })));
  return `${body}.${await hmac(env.SESSION_SECRET, body)}`;
}
export async function readSession(env, request) {
  const m = (request.headers.get('Cookie') || '').match(/(?:^|;\s*)psid=([^;]+)/);
  if (!m || !env.SESSION_SECRET) return null;
  const [body, sig] = m[1].split('.');
  if (!body || !sig || (await hmac(env.SESSION_SECRET, body)) !== sig) return null;
  try { const j = JSON.parse(new TextDecoder().decode(unb64(body))); return j.exp > Date.now() ? j.uid : null; } catch { return null; }
}
export const cookie = (v, maxAge) => `psid=${v}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${maxAge}`;
