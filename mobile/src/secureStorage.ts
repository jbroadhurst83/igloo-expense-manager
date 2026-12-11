import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';

// Keychain / Keystore values should stay small, and Microsoft refresh tokens can be long,
// so long values are split across numbered keys. The browser preview (web) has no
// secure store and falls back to localStorage: it is for layout checks only.
const CHUNK = 1800;
const web = Platform.OS === 'web';

async function rawGet(key: string): Promise<string | null> {
  if (web) return globalThis.localStorage?.getItem(key) ?? null;
  return SecureStore.getItemAsync(key);
}
async function rawSet(key: string, value: string): Promise<void> {
  if (web) return globalThis.localStorage?.setItem(key, value);
  return SecureStore.setItemAsync(key, value, { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY });
}
async function rawDelete(key: string): Promise<void> {
  if (web) return globalThis.localStorage?.removeItem(key);
  return SecureStore.deleteItemAsync(key);
}

export async function setSecret(key: string, value: string): Promise<void> {
  await deleteSecret(key);
  const parts = Math.max(1, Math.ceil(value.length / CHUNK));
  for (let i = 0; i < parts; i++) await rawSet(`${key}.${i}`, value.slice(i * CHUNK, (i + 1) * CHUNK));
  await rawSet(`${key}.n`, String(parts));
}

export async function getSecret(key: string): Promise<string | null> {
  const n = Number(await rawGet(`${key}.n`));
  if (!n) return null;
  let out = '';
  for (let i = 0; i < n; i++) {
    const part = await rawGet(`${key}.${i}`);
    if (part == null) return null;
    out += part;
  }
  return out;
}

export async function deleteSecret(key: string): Promise<void> {
  const n = Number(await rawGet(`${key}.n`)) || 0;
  for (let i = 0; i < n; i++) await rawDelete(`${key}.${i}`);
  await rawDelete(`${key}.n`);
}
