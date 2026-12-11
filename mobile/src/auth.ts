import {
  AuthRequest,
  ResponseType,
  exchangeCodeAsync,
  makeRedirectUri,
  refreshAsync,
} from 'expo-auth-session';
import * as WebBrowser from 'expo-web-browser';
import { config } from './config';
import { deleteSecret, getSecret, setSecret } from './secureStorage';

WebBrowser.maybeCompleteAuthSession();

// Dropbox OAuth 2: authorization code + PKCE, public client (no app secret).
// files.content.write: save and delete photos in the app's own folder. files.metadata.read: see
// which photos are still there (the laptop may have deleted some). account_info.read: show who is
// signed in. token_access_type=offline gives a refresh token so the user stays signed in.
export const SCOPES = ['account_info.read', 'files.metadata.read', 'files.content.write'];

const REFRESH_KEY = 'dbx.refresh';
const PROFILE_KEY = 'dbx.profile';

export type Profile = { name: string; email: string };

const discovery = {
  authorizationEndpoint: 'https://www.dropbox.com/oauth2/authorize',
  tokenEndpoint: 'https://api.dropboxapi.com/oauth2/token',
  revocationEndpoint: 'https://api.dropboxapi.com/2/auth/token/revoke',
};

export const redirectUri = () => makeRedirectUri({ scheme: 'iglooreceipts', path: 'auth' });

export class SignInRequired extends Error {
  constructor(message = 'Please sign in to Dropbox again.') {
    super(message);
    this.name = 'SignInRequired';
  }
}

// The access token lives in memory only; the refresh token is in the secure store.
let access: { token: string; expiresAt: number } | null = null;
// Bumped on every sign-in and sign-out: a refresh started under an earlier session is thrown away.
let generation = 0;

export async function signIn(): Promise<Profile> {
  const request = new AuthRequest({
    clientId: config.appKey,
    scopes: SCOPES,
    redirectUri: redirectUri(),
    responseType: ResponseType.Code,
    usePKCE: true,
    extraParams: { token_access_type: 'offline' },
  });
  const result = await request.promptAsync(discovery);
  if (result.type !== 'success') {
    if (result.type === 'error') {
      throw new Error(result.params?.error_description || result.error?.message || 'Dropbox sign-in failed.');
    }
    throw new Error('Sign-in was cancelled.');
  }
  const tokens = await exchangeCodeAsync(
    {
      clientId: config.appKey,
      code: result.params.code,
      redirectUri: redirectUri(),
      extraParams: { code_verifier: request.codeVerifier ?? '' },
    },
    discovery,
  );
  // Know whose account this is before storing anything, and never leave one person's
  // profile next to another person's refresh token: drop the old token first, write the
  // profile, then the new token last (an interrupted write just means signing in again).
  const profile = await fetchProfile(tokens.accessToken);
  generation++;
  access = null;
  await deleteSecret(REFRESH_KEY);
  await setSecret(PROFILE_KEY, JSON.stringify(profile));
  await keep(tokens.accessToken, tokens.expiresIn, tokens.refreshToken);
  return profile;
}

async function keep(token: string, expiresIn?: number, refreshToken?: string) {
  access = { token, expiresAt: Date.now() + Math.max(60, (expiresIn ?? 3600) - 120) * 1000 };
  if (refreshToken) await setSecret(REFRESH_KEY, refreshToken);
}

async function fetchProfile(token: string): Promise<Profile> {
  const r = await fetch('https://api.dropboxapi.com/2/users/get_current_account', {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!r.ok) throw new Error(`Couldn't read your Dropbox account (${r.status}).`);
  const me = await r.json();
  return { name: me.name?.display_name ?? '', email: me.email ?? '' };
}

export async function storedProfile(): Promise<Profile | null> {
  if (!(await getSecret(REFRESH_KEY))) return null;
  const raw = await getSecret(PROFILE_KEY);
  try {
    return raw ? (JSON.parse(raw) as Profile) : { name: '', email: '' };
  } catch {
    return { name: '', email: '' };
  }
}

/** The current sign-in session; pass it to `accessToken` so work started under it can't use a later one. */
export const currentSession = () => generation;

/**
 * A valid Dropbox access token, refreshed when needed. `force` skips the cached one (after a 401).
 * With `session`, throws SignInRequired instead of returning a token of a different sign-in.
 */
export async function accessToken(force = false, session?: number): Promise<string> {
  if (session !== undefined && session !== generation) throw new SignInRequired();
  if (!force && access && access.expiresAt > Date.now()) return access.token;
  const gen = generation;
  const refreshToken = await getSecret(REFRESH_KEY);
  if (!refreshToken || gen !== generation) throw new SignInRequired();
  let t;
  try {
    t = await refreshAsync({ clientId: config.appKey, refreshToken }, discovery);
  } catch (e: any) {
    // invalid_grant: expired, revoked or password changed. Anything else (offline) is retried later.
    const code = e?.code ?? e?.params?.error;
    if (gen !== generation) throw new SignInRequired();
    if (code === 'invalid_grant') {
      await signOut();
      throw new SignInRequired();
    }
    throw new Error('Could not reach Dropbox. Check your connection.');
  }
  // Signed out (or someone else signed in) while this refresh was in flight: drop its tokens.
  if (gen !== generation) throw new SignInRequired();
  await keep(t.accessToken, t.expiresIn, t.refreshToken);
  return t.accessToken;
}

export async function signOut(): Promise<void> {
  generation++;
  const token = access?.token;
  access = null;
  if (token) {
    // Best effort: also end the session on Dropbox's side.
    fetch(discovery.revocationEndpoint, { method: 'POST', headers: { Authorization: `Bearer ${token}` } }).catch(() => {});
  }
  await deleteSecret(REFRESH_KEY);
  await deleteSecret(PROFILE_KEY);
}
