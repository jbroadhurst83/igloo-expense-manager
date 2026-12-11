import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Network from 'expo-network';
import { SignInRequired } from './auth';
import { UploadError, uploadReceipt } from './graph';
import { Receipt, deleteLocal, load, prepare, prune, save } from './queue';



/**
 * The upload queue for the signed-in account (`owner`). Receipts taken under another account
 * stay on the phone, hidden and never uploaded, until that person signs in again.
 */
export function useReceipts(owner: string, defaultFolder: string, onSignInRequired: () => void) {
  const [items, setItems] = useState<Receipt[]>([]);
  const [folder, setFolderState] = useState(defaultFolder);
  const [ready, setReady] = useState(false);
  const list = useRef<Receipt[]>([]);
  const running = useRef(false);
  // Bumped on sign-out and unmount: work started before then must not commit or upload.
  const epoch = useRef(0);
  const folderRef = useRef(defaultFolder);

  const folderKey = `onedrive.folder.${owner}`;
  const all = useRef<Receipt[]>([]);   // every account's receipts, as persisted
  // Resolves once the saved queue is loaded; user actions wait for it so they never save over it.
  const [gate] = useState(() => {   // created once, not on every render
    let resolve: () => void = () => {};
    const promise = new Promise<void>((res) => (resolve = res));
    return { promise, resolve };
  });
  const loaded = useRef(gate.promise);

  const commit = useCallback(
    async (next: Receipt[], at = epoch.current) => {
      if (at !== epoch.current) return;
      list.current = next;
      all.current = [...all.current.filter((r) => r.owner !== owner), ...next];
      setItems(next);
      await save(all.current);
    },
    [owner],
  );

  const patch = useCallback(
    (id: string, change: Partial<Receipt>) =>
      commit(list.current.map((r) => (r.id === id ? { ...r, ...change } : r))),
    [commit],
  );

  const processQueue = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    const at = epoch.current;
    try {
      for (;;) {
        if (at !== epoch.current) break;
        const next = list.current
          .filter((r) => r.status === 'waiting')
          .sort((a, b) => a.createdAt - b.createdAt)[0];
        if (!next) break;
        await patch(next.id, { status: 'uploading', error: undefined });
        try {
          const name = await uploadReceipt(next.localUri, folderRef.current, next.fileName, owner);
          await patch(next.id, { status: 'uploaded', uploadedAt: Date.now(), uploadedName: name });
          await commit(prune(list.current));
        } catch (e) {
          if (at !== epoch.current) break;   // signed out meanwhile: nothing to report
          if (e instanceof SignInRequired) {
            await patch(next.id, { status: 'waiting' });
            onSignInRequired();
            break;
          }
          const retryable = e instanceof UploadError ? e.retryable : true;
          const message = e instanceof Error ? e.message : 'Upload failed.';
          // Offline or a busy server: leave it waiting for the next trigger; anything else needs a tap.
          await patch(next.id, { status: retryable ? 'waiting' : 'failed', error: message });
          if (retryable) break;
        }
      }
    } finally {
      running.current = false;
    }
  }, [commit, patch, onSignInRequired, owner]);

  useEffect(() => {
    (async () => {
      try {
        const saved = await AsyncStorage.getItem(folderKey).catch(() => null);
        if (saved) {
          folderRef.current = saved;
          setFolderState(saved);
        }
        all.current = await load();
        await commit(all.current.filter((r) => r.owner === owner));
      } finally {
        gate.resolve();
        setReady(true);
      }
      processQueue();
    })();
    const appSub = AppState.addEventListener('change', (s) => s === 'active' && processQueue());
    const netSub = Network.addNetworkStateListener((s) => s.isInternetReachable !== false && s.isConnected && processQueue());
    return () => {
      epoch.current++;
      appSub.remove();
      netSub.remove();
    };
  }, [commit, processQueue, owner, folderKey]);

  const add = useCallback(
    async (photos: { uri: string; width: number; height: number }[]) => {
      await loaded.current;
      const at = epoch.current;
      try {
        for (const p of photos) {
          const r = await prepare(p.uri, p.width, p.height, new Date(), all.current, owner);
          if (at !== epoch.current) {   // signed out meanwhile: drop it
            deleteLocal(r);
            return;
          }
          // Merge into the latest list: an upload may have finished while the photo was being prepared.
          await commit([r, ...list.current], at);
        }
      } finally {
        // Upload whatever was saved, even if a later photo in the batch failed.
        if (at === epoch.current) processQueue();
      }
    },
    [commit, processQueue, owner],
  );

  const retry = useCallback(
    async (id?: string) => {
      await loaded.current;
      await commit(
        list.current.map((r) =>
          (id ? r.id === id : r.status === 'failed' || r.status === 'waiting')
            ? { ...r, status: r.status === 'uploaded' ? r.status : 'waiting', error: undefined }
            : r,
        ),
      );
      processQueue();
    },
    [commit, processQueue],
  );

  const remove = useCallback(
    async (id: string) => {
      await loaded.current;
      const r = list.current.find((x) => x.id === id);
      if (r) deleteLocal(r);
      await commit(list.current.filter((x) => x.id !== id));
    },
    [commit],
  );

  const setFolder = useCallback(async (f: string) => {
    folderRef.current = f;
    setFolderState(f);
    await AsyncStorage.setItem(folderKey, f);
  }, [folderKey]);

  /** Sign-out: nothing of this person's stays on the phone. */
  const clearAll = useCallback(async () => {
    await loaded.current;
    list.current.forEach(deleteLocal);
    await commit([]);
    epoch.current++;
    await AsyncStorage.removeItem(folderKey);
    folderRef.current = defaultFolder;
    setFolderState(defaultFolder);
  }, [commit, defaultFolder, folderKey]);

  const pending = items.filter((r) => r.status !== 'uploaded').length;
  return { items, folder, ready, pending, add, retry, remove, setFolder, clearAll };
}
