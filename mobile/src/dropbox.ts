import { Platform } from 'react-native';
import { File } from 'expo-file-system';
import { SignInRequired, accessToken, currentSession } from './auth';

// The Dropbox app uses "App folder" access: it can only see Dropbox/Apps/<app name>/,
// and "/" in the API means that folder. Photos go straight into it.
const UPLOAD = 'https://content.dropboxapi.com/2/files/upload';
const API = 'https://api.dropboxapi.com/2/files';

export class UploadError extends Error {
  constructor(
    message: string,
    readonly retryable: boolean,
  ) {
    super(message);
    this.name = 'UploadError';
  }
}

/** Dropbox-API-Arg must be ASCII: escape anything else as \uXXXX. */
export function apiArg(arg: object): string {
  return JSON.stringify(arg).replace(/[\u007f-￿]/g, (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
}

export function explain(status: number, body: string): UploadError {
  if (status === 409 && body.includes('insufficient_space')) return new UploadError('Your Dropbox is full.', false);
  if (status === 409) return new UploadError("Dropbox couldn't save this file.", false);
  if (status === 403) return new UploadError('Dropbox refused the upload for this account.', false);
  if (status === 429 || status >= 500) return new UploadError(`Dropbox is busy (${status}). Will retry.`, true);
  return new UploadError(`Upload failed (${status}).`, true);
}

async function post(localUri: string, name: string, token: string): Promise<{ status: number; body: string }> {
  const headers = {
    Authorization: `Bearer ${token}`,
    'Content-Type': 'application/octet-stream',
    'Dropbox-API-Arg': apiArg({ path: `/${name}`, mode: 'overwrite', autorename: false, mute: true }),
  };
  if (Platform.OS === 'web') {
    const blob = await (await fetch(localUri)).blob();
    const r = await fetch(UPLOAD, { method: 'POST', headers, body: blob });
    return { status: r.status, body: await r.text() };
  }
  const r = await new File(localUri).upload(UPLOAD, { httpMethod: 'POST', headers, sessionType: 'foreground' });
  return { status: r.status, body: r.body };
}

/**
 * Upload one photo to the app folder. Each receipt has its own unique name, so `overwrite`
 * makes retries idempotent: a retry after a lost response replaces the same file rather than
 * adding a copy. `session` is the sign-in the receipt's queue belongs to.
 */
export async function uploadReceipt(localUri: string, name: string, session = currentSession()): Promise<string> {
  let res: { status: number; body: string };
  try {
    // Every token is taken for `session`: if the user signed out meanwhile, nothing is sent.
    res = await post(localUri, name, await accessToken(false, session));
    if (res.status === 401) res = await post(localUri, name, await accessToken(true, session));
  } catch (e) {
    if (e instanceof SignInRequired) throw e;
    throw new UploadError('No connection. It will upload when you are back online.', true);
  }
  if (res.status === 401) throw new SignInRequired();
  if (res.status !== 200) throw explain(res.status, res.body);
  try {
    return JSON.parse(res.body).name ?? name;
  } catch {
    return name;
  }
}

async function rpc(endpoint: string, body: object, session = currentSession()): Promise<{ status: number; json: any; text: string }> {
  const call = async (token: string) => {
    const r = await fetch(`${API}/${endpoint}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const text = await r.text();
    let json: any = null;
    try {
      json = JSON.parse(text);
    } catch {
      // error bodies can be plain text
    }
    return { status: r.status, json, text };
  };
  let res;
  try {
    res = await call(await accessToken(false, session));
    if (res.status === 401) res = await call(await accessToken(true, session));
  } catch (e) {
    if (e instanceof SignInRequired) throw e;
    throw new UploadError('No connection. Try again when you are back online.', true);
  }
  if (res.status === 401) throw new SignInRequired();
  return res;
}

/**
 * Every file in the app folder, including project and "Submitted" subfolders the laptop files
 * receipts into, as lower-cased name → path. Null if Dropbox couldn't be asked.
 */
export async function listFiles(session = currentSession()): Promise<Map<string, string> | null> {
  const out = new Map<string, string>();
  let res = await rpc('list_folder', { path: '', recursive: true, limit: 2000 }, session);
  for (;;) {
    if (res.status !== 200 || !res.json) return null;
    for (const e of res.json.entries ?? []) {
      if (e['.tag'] === 'file') out.set(String(e.name).toLowerCase(), e.path_lower);
    }
    if (!res.json.has_more) return out;
    res = await rpc('list_folder/continue', { cursor: res.json.cursor }, session);
  }
}

/** Delete a receipt from Dropbox wherever the laptop filed it. Already gone counts as done. */
export async function deleteReceipt(name: string, session = currentSession()): Promise<void> {
  const files = await listFiles(session);
  if (!files) throw new UploadError("Couldn't reach Dropbox to delete it. Try again.", true);
  const path = files.get(name.toLowerCase());
  if (!path) return;
  const res = await rpc('delete_v2', { path }, session);
  if (res.status === 200 || (res.status === 409 && res.text.includes('not_found'))) return;
  throw explain(res.status, res.text);
}
