import { Platform } from 'react-native';
import { File } from 'expo-file-system';
import { SignInRequired, accessToken } from './auth';

const GRAPH = 'https://graph.microsoft.com/v1.0';
const BAD_CHARS = /["*:<>?|\\]/;

/** Normalise a user-entered OneDrive folder path ("Receipts/Inbox"); null if OneDrive won't accept it. */
export function cleanFolder(input: string): string | null {
  const parts = input
    .split('/')
    .map((p) => p.trim())
    .filter(Boolean);
  if (!parts.length || parts.some((p) => BAD_CHARS.test(p) || p === '.' || p === '..' || p.endsWith('.'))) {
    return null;
  }
  return parts.join('/');
}

/** Graph URL that creates (or renames on clash) `folder/name` in the user's OneDrive. */
export function uploadUrl(folder: string, name: string): string {
  const path = [...folder.split('/'), name].map(encodeURIComponent).join('/');
  return `${GRAPH}/me/drive/root:/${path}:/content?@microsoft.graph.conflictBehavior=rename`;
}

export class UploadError extends Error {
  constructor(
    message: string,
    readonly retryable: boolean,
  ) {
    super(message);
    this.name = 'UploadError';
  }
}

function explain(status: number): UploadError {
  if (status === 403) return new UploadError("OneDrive refused the upload. Your account may not have OneDrive.", false);
  if (status === 404) return new UploadError("Couldn't find your OneDrive. Open OneDrive once on the web, then retry.", true);
  if (status === 507) return new UploadError('Your OneDrive is full.', false);
  if (status === 429 || status >= 500) return new UploadError(`OneDrive is busy (${status}). Will retry.`, true);
  return new UploadError(`Upload failed (${status}).`, true);
}

async function put(localUri: string, url: string, token: string): Promise<{ status: number; body: string }> {
  const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'image/jpeg' };
  if (Platform.OS === 'web') {
    const blob = await (await fetch(localUri)).blob();
    const r = await fetch(url, { method: 'PUT', headers, body: blob });
    return { status: r.status, body: await r.text() };
  }
  const r = await new File(localUri).upload(url, { httpMethod: 'PUT', headers, sessionType: 'foreground' });
  return { status: r.status, body: r.body };
}

const ensured = new Set<string>();   // `${account}|${folder}` already known to exist

/** Create the folder path in OneDrive if it isn't there yet (once per folder per app run). */
async function ensureFolder(account: string, folder: string, token: string): Promise<void> {
  const key = `${account}|${folder}`;
  if (ensured.has(key)) return;
  const parts = folder.split('/');
  for (let i = 0; i < parts.length; i++) {
    const parent = parts.slice(0, i).map(encodeURIComponent).join('/');
    const url = parent ? `${GRAPH}/me/drive/root:/${parent}:/children` : `${GRAPH}/me/drive/root/children`;
    const r = await fetch(url, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: parts[i], folder: {}, '@microsoft.graph.conflictBehavior': 'fail' }),
    });
    if (r.status === 401) throw new SignInRequired();
    if (!r.ok && r.status !== 409) throw explain(r.status);   // 409: already exists
  }
  ensured.add(key);
}

/** Upload one photo. Returns the OneDrive file name (OneDrive may add " 1" on a clash). */
export async function uploadReceipt(localUri: string, folder: string, name: string, account: string): Promise<string> {
  const url = uploadUrl(folder, name);
  let res: { status: number; body: string };
  try {
    let token = await accessToken();
    try {
      await ensureFolder(account, folder, token);
    } catch (e) {
      if (!(e instanceof SignInRequired)) throw e;
      token = await accessToken(true);
      await ensureFolder(account, folder, token);
    }
    res = await put(localUri, url, token);
    if (res.status === 401) res = await put(localUri, url, await accessToken(true));
  } catch (e) {
    if (e instanceof SignInRequired || e instanceof UploadError) throw e;
    throw new UploadError('No connection. It will upload when you are back online.', true);
  }
  if (res.status === 401) throw new SignInRequired();
  if (res.status !== 200 && res.status !== 201) throw explain(res.status);
  try {
    return JSON.parse(res.body).name ?? name;
  } catch {
    return name;
  }
}
