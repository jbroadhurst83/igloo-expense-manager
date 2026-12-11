import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Network from 'expo-network';
import { SignInRequired } from './auth';
import { UploadError, uploadReceipt } from './graph';
import { Receipt, deleteLocal, load, prepare, prune, save } from './queue';

const FOLDER_KEY = 'onedrive.folder';

export function useReceipts(defaultFolder: string, onSignInRequired: () => void) {
  const [items, setItems] = useState<Receipt[]>([]);
  const [folder, setFolderState] = useState(defaultFolder);
  const [ready, setReady] = useState(false);
  const list = useRef<Receipt[]>([]);
  const running = useRef(false);
  const folderRef = useRef(defaultFolder);

  const commit = useCallback(async (next: Receipt[]) => {
    list.current = next;
    setItems(next);
    await save(next);
  }, []);

  const patch = useCallback(
    (id: string, change: Partial<Receipt>) =>
      commit(list.current.map((r) => (r.id === id ? { ...r, ...change } : r))),
    [commit],
  );

  const processQueue = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    try {
      for (;;) {
        const next = list.current
          .filter((r) => r.status === 'waiting')
          .sort((a, b) => a.createdAt - b.createdAt)[0];
        if (!next) break;
        await patch(next.id, { status: 'uploading', error: undefined });
        try {
          const name = await uploadReceipt(next.localUri, folderRef.current, next.fileName);
          await patch(next.id, { status: 'uploaded', uploadedAt: Date.now(), uploadedName: name });
          await commit(prune(list.current));
        } catch (e) {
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
  }, [commit, patch, onSignInRequired]);

  useEffect(() => {
    (async () => {
      const saved = await AsyncStorage.getItem(FOLDER_KEY);
      if (saved) {
        folderRef.current = saved;
        setFolderState(saved);
      }
      await commit(await load());
      setReady(true);
      processQueue();
    })();
    const appSub = AppState.addEventListener('change', (s) => s === 'active' && processQueue());
    const netSub = Network.addNetworkStateListener((s) => s.isInternetReachable !== false && s.isConnected && processQueue());
    return () => {
      appSub.remove();
      netSub.remove();
    };
  }, [commit, processQueue]);

  const add = useCallback(
    async (photos: { uri: string; width: number; height: number }[]) => {
      let current = list.current;
      for (const p of photos) {
        const r = await prepare(p.uri, p.width, p.height, new Date(), current);
        current = [r, ...current];
        await commit(current);
      }
      processQueue();
    },
    [commit, processQueue],
  );

  const retry = useCallback(
    async (id?: string) => {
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
      const r = list.current.find((x) => x.id === id);
      if (r) deleteLocal(r);
      await commit(list.current.filter((x) => x.id !== id));
    },
    [commit],
  );

  const setFolder = useCallback(async (f: string) => {
    folderRef.current = f;
    setFolderState(f);
    await AsyncStorage.setItem(FOLDER_KEY, f);
  }, []);

  /** Sign-out: nothing of this person's stays on the phone. */
  const clearAll = useCallback(async () => {
    list.current.forEach(deleteLocal);
    await commit([]);
    await AsyncStorage.removeItem(FOLDER_KEY);
    folderRef.current = defaultFolder;
    setFolderState(defaultFolder);
  }, [commit, defaultFolder]);

  const pending = items.filter((r) => r.status !== 'uploaded').length;
  return { items, folder, ready, pending, add, retry, remove, setFolder, clearAll };
}
