import { Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { Directory, File, Paths } from 'expo-file-system';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';

// Receipts waiting to upload survive app restarts: the photo is copied into the app's
// documents folder and the list is saved, then uploaded in order when online.

export type Status = 'waiting' | 'uploading' | 'uploaded' | 'failed';
export type Receipt = {
  id: string;
  fileName: string;
  localUri: string;
  createdAt: number;
  status: Status;
  error?: string;
  uploadedAt?: number;
  uploadedName?: string;
  owner: string;           // Dropbox account that took it; only uploaded to that account's Dropbox
};

const KEY = 'receipts.queue.v1';
const KEEP_UPLOADED = 20;      // recent uploads kept on the phone for the list's thumbnails
const LONG_EDGE = 2400;        // plenty for Perk's OCR, keeps files around 0.5-1.5 MB (Perk limit 10 MB)

const dir = () => {
  const d = new Directory(Paths.document, 'receipts');
  if (!d.exists) d.create({ intermediates: true });
  return d;
};

const pad = (n: number) => String(n).padStart(2, '0');

/** receipt-2026-12-11-093015-k3x9qa.jpg (local time, so it sorts and reads naturally on the laptop). */
export function receiptFileName(at: Date, suffix = ''): string {
  const d = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
  const t = `${pad(at.getHours())}${pad(at.getMinutes())}${pad(at.getSeconds())}`;
  return `receipt-${d}-${t}${suffix}.jpg`;
}

export async function load(): Promise<Receipt[]> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    const list: Receipt[] = raw ? JSON.parse(raw) : [];
    // An upload interrupted by the app closing goes back to waiting.
    return list.map((r) => (r.status === 'uploading' ? { ...r, status: 'waiting' } : r));
  } catch {
    return [];
  }
}

export async function save(list: Receipt[]): Promise<void> {
  await AsyncStorage.setItem(KEY, JSON.stringify(list));
}

/** Shrink and re-encode a photo as JPEG (also flattens EXIF rotation) and keep it in app storage. */
export async function prepare(
  sourceUri: string,
  width: number,
  height: number,
  takenAt: Date,
  existing: Receipt[],
  owner: string,
): Promise<Receipt> {
  const ctx = ImageManipulator.manipulate(sourceUri);
  if (Math.max(width, height) > LONG_EDGE) {
    ctx.resize(width >= height ? { width: LONG_EDGE } : { height: LONG_EDGE });
  }
  const img = await ctx.renderAsync();
  const out = await img.saveAsync({ compress: 0.85, format: SaveFormat.JPEG });

  // A random tag makes each receipt's name unique, so a retried upload overwrites its own
  // earlier copy instead of creating a duplicate, and two photos never share a name.
  const names = new Set(existing.map((r) => r.fileName));
  const tag = () => Math.random().toString(36).slice(2, 8).padEnd(6, '0');
  let fileName = receiptFileName(takenAt, `-${tag()}`);
  while (names.has(fileName)) fileName = receiptFileName(takenAt, `-${tag()}`);

  let localUri = out.uri;
  if (Platform.OS !== 'web') {
    const dest = new File(dir(), fileName);
    if (dest.exists) dest.delete();
    new File(out.uri).moveSync(dest);
    localUri = dest.uri;
  }
  return {
    id: `${takenAt.getTime()}-${Math.random().toString(36).slice(2, 8)}`,
    fileName,
    localUri,
    createdAt: takenAt.getTime(),
    status: 'waiting',
    owner,
  };
}

export function deleteLocal(r: Receipt): void {
  if (Platform.OS === 'web') return;
  try {
    const f = new File(r.localUri);
    if (f.exists) f.delete();
  } catch {
    // already gone
  }
}

/** Drop the photos of older uploads from the phone; they are safe in Dropbox. */
export function prune(list: Receipt[]): Receipt[] {
  const uploaded = list.filter((r) => r.status === 'uploaded').sort((a, b) => b.createdAt - a.createdAt);
  const drop = new Set(uploaded.slice(KEEP_UPLOADED).map((r) => r.id));
  list.filter((r) => drop.has(r.id)).forEach(deleteLocal);
  return list.filter((r) => !drop.has(r.id));
}
