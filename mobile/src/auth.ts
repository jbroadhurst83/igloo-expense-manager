import {
  AuthRequest,
  Prompt,
  ResponseType,
  exchangeCodeAsync,
  makeRedirectUri,
  refreshAsync,
} from 'expo-auth-session';
import * as WebBrowser from 'expo-web-browser';
import { config } from './config';
import { deleteSecret, getSecret, setSecret } from './secureStorage';

WebBrowser.maybeCompleteAuthSession();

// Microsoft identity platform, authorization code + PKCE, public client (no secret).
// Files.ReadWrite: write the receipt photos to the user's own OneDrive.
// offline_access: a refresh token, so the user stays signed in.
export const SCOPES = ['openid', 'profile', 'offline_access', 'User.Read', 'Files.ReadWrite'];

const REFRESH_KEY = 'ms.refresh';
const PROFILE_KEY = 'ms.profile';

export type Profile = { name: string; email: string };

const discovery = () => {
  const base = `https://login.microsoftonline.com/${encodeURIComponent(config.tenantId)}/oauth2/v2.0`;
  return { authorizationEndpoint: `${base}/authorize`, tokenEndpoint: `${base}/token` };
};

export const redirectUri = () => makeRedirectUri({ scheme: 'iglooreceipts', path: 'auth' });

export class SignInRequired extends Error {
  constructor(message = 'Please sign in to Microsoft again.') {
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
    clientId: config.clientId,
    scopes: SCOPES,
    redirectUri: redirectUri(),
    responseType: ResponseType.Code,
    usePKCE: true,
    prompt: Prompt.SelectAccount,
  });
  const result = await request.promptAsync(discovery());
  if (result.type !== 'success') {
    if (result.type === 'error') {
      throw new Error(result.params?.error_description || result.error?.message || 'Microsoft sign-in failed.');
    }
    throw new Error('Sign-in was cancelled.');
  }
  const tokens = await exchangeCodeAsync(
    {
      clientId: config.clientId,
      code: result.params.code,
      redirectUri: redirectUri(),
      scopes: SCOPES,
      extraParams: { code_verifier: request.codeVerifier ?? '' },
    },
    discovery(),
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
  const r = await fetch('https://graph.microsoft.com/v1.0/me?$select=displayName,mail,userPrincipalName', {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!r.ok) throw new Error(`Couldn't read your Microsoft profile (${r.status}).`);
  const me = await r.json();
  return { name: me.displayName ?? '', email: me.mail || me.userPrincipalName || '' };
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

/** A valid Graph access token, refreshed when needed. `force` skips the cached one (after a 401). */
export async function accessToken(force = false): Promise<string> {
  if (!force && access && access.expiresAt > Date.now()) return access.token;
  const gen = generation;
  const refreshToken = await getSecret(REFRESH_KEY);
  if (!refreshToken || gen !== generation) throw new SignInRequired();
  let t;
  try {
    t = await refreshAsync({ clientId: config.clientId, refreshToken, scopes: SCOPES }, discovery());
  } catch (e: any) {
    // invalid_grant: expired, revoked or password changed. Anything else (offline) is retried later.
    const code = e?.code ?? e?.params?.error;
    if (gen !== generation) throw new SignInRequired();
    if (code === 'invalid_grant' || code === 'interaction_required') {
      await signOut();
      throw new SignInRequired();
    }
    throw new Error('Could not reach Microsoft. Check your connection.');
  }
  // Signed out (or someone else signed in) while this refresh was in flight: drop its tokens.
  if (gen !== generation) throw new SignInRequired();
  await keep(t.accessToken, t.expiresIn, t.refreshToken);
  return t.accessToken;
}

export async function signOut(): Promise<void> {
  generation++;
  access = null;
  await deleteSecret(REFRESH_KEY);
  await deleteSecret(PROFILE_KEY);
}
