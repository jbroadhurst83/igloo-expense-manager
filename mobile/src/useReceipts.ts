import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import * as Network from 'expo-network';
import { SignInRequired, currentSession } from './auth';
import { UploadError, deleteReceipt, listFiles, uploadReceipt } from './dropbox';
import { Receipt, deleteLocal, load, prepare, prune, save } from './queue';

const RETRY_MS = 60_000;   // also retry waiting uploads every minute while the app is open

/**
 * The upload queue for the signed-in account (`owner`). Receipts taken under another account
 * stay on the phone, hidden and never uploaded, until that person signs in again.
 */
export function useReceipts(owner: string, onSignInRequired: () => void) {
  const [items, setItems] = useState<Receipt[]>([]);
  const [ready, setReady] = useState(false);
  const list = useRef<Receipt[]>([]);
  const running = useRef(false);
  // Bumped on sign-out and unmount: work started before then must not commit or upload.
  const epoch = useRef(0);
  // The sign-in this screen was opened under; all Dropbox calls are tied to it.
  const [session] = useState(currentSession);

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
    (id: string, change: Partial<Receipt>, at = epoch.current) =>
      commit(list.current.map((r) => (r.id === id ? { ...r, ...change } : r)), at),
    [commit],
  );

  const deleting = useRef(new Set<string>());   // receipts being deleted: never upload them
  const again = useRef(false);   // a trigger arrived while the loop was busy
  const retryTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const self = useRef<() => void>(() => {});

  const processQueue = useCallback(async () => {
    if (running.current) {
      again.current = true;
      return;
    }
    running.current = true;
    again.current = false;
    if (retryTimer.current) clearTimeout(retryTimer.current);
    retryTimer.current = null;
    const at = epoch.current;
    let backoff = false;
    try {
      for (;;) {
        if (at !== epoch.current) break;
        const next = list.current
          .filter((r) => r.status === 'waiting' && !deleting.current.has(r.id))
          .sort((a, b) => a.createdAt - b.createdAt)[0];
        if (!next) break;
        await patch(next.id, { status: 'uploading', error: undefined }, at);
        if (deleting.current.has(next.id)) continue;   // Delete was tapped just now
        try {
          const name = await uploadReceipt(next.localUri, next.fileName, session);
          // Every save below carries this loop's epoch, so nothing is written after a sign-out.
          if (at !== epoch.current) break;
          await patch(next.id, { status: 'uploaded', uploadedAt: Date.now(), uploadedName: name }, at);
          await commit(prune(list.current), at);
        } catch (e) {
          if (at !== epoch.current) break;   // signed out meanwhile: nothing to report
          if (e instanceof SignInRequired) {
            await patch(next.id, { status: 'waiting' }, at);
            onSignInRequired();
            break;
          }
          const retryable = e instanceof UploadError ? e.retryable : true;
          const message = e instanceof Error ? e.message : 'Upload failed.';
          // Offline or a busy server: leave it waiting for the next trigger; anything else needs a tap.
          await patch(next.id, { status: retryable ? 'waiting' : 'failed', error: message }, at);
          if (retryable) {
            backoff = true;
            break;
          }
        }
      }
    } finally {
      running.current = false;
    }
    if (at !== epoch.current) return;
    if (again.current) {
      self.current();   // e.g. the network came back while the last attempt was failing
    } else if (backoff) {
      retryTimer.current = setTimeout(() => self.current(), RETRY_MS);
    }
  }, [commit, patch, onSignInRequired, session]);
  self.current = processQueue;

  /** Drop uploaded receipts that were deleted from Dropbox (e.g. on the laptop). */
  const syncDeletions = useCallback(async () => {
    await loaded.current;
    // Only receipts already uploaded before asking: one finishing meanwhile may not be listed yet.
    const before = new Set(list.current.filter((r) => r.status === 'uploaded').map((r) => r.id));
    if (!before.size) return;
    const at = epoch.current;
    let files: Map<string, string> | null = null;
    try {
      files = await listFiles(session);
    } catch {
      return;   // offline or signed out: try again next time
    }
    if (!files || at !== epoch.current) return;
    const gone = list.current.filter(
      (r) => before.has(r.id) && r.status === 'uploaded' && !files!.has((r.uploadedName || r.fileName).toLowerCase()),
    );
    if (!gone.length) return;
    gone.forEach(deleteLocal);
    const ids = new Set(gone.map((r) => r.id));
    await commit(list.current.filter((r) => !ids.has(r.id)), at);
  }, [commit, session]);
  const syncRef = useRef(syncDeletions);
  syncRef.current = syncDeletions;

  useEffect(() => {
    const at = epoch.current;
    (async () => {
      try {
        all.current = await load();
        await commit(all.current.filter((r) => r.owner === owner), at);
      } finally {
        gate.resolve();
        setReady(true);
      }
      processQueue();
      syncRef.current();
    })();
    const appSub = AppState.addEventListener('change', (s) => {
      if (s !== 'active') return;
      processQueue();
      syncRef.current();
    });
    const netSub = Network.addNetworkStateListener((s) => s.isInternetReachable !== false && s.isConnected && processQueue());
    return () => {
      epoch.current++;
      if (retryTimer.current) clearTimeout(retryTimer.current);
      appSub.remove();
      netSub.remove();
    };
  }, [commit, processQueue, owner]);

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

  /**
   * Delete a receipt for good: from Dropbox (so the laptop drops it too, unless it's already
   * gone to Perk) and from this phone. Throws if an uploaded receipt couldn't be deleted in Dropbox.
   */
  const remove = useCallback(
    async (id: string) => {
      await loaded.current;
      const at = epoch.current;
      const r = list.current.find((x) => x.id === id);
      if (!r || r.status === 'uploading' || deleting.current.has(id)) return;
      deleting.current.add(id);   // before any await, so the upload loop can't start on it
      try {
        const name = r.uploadedName || r.fileName;
        if (r.status === 'uploaded') {
          await deleteReceipt(name, session);
        } else {
          // Not confirmed uploaded, but an earlier attempt may have reached Dropbox: tidy up if we can.
          await deleteReceipt(name, session).catch(() => {});
        }
        if (at !== epoch.current) return;
        deleteLocal(r);
        await commit(list.current.filter((x) => x.id !== id), at);
      } finally {
        deleting.current.delete(id);
      }
    },
    [commit, session],
  );

  /** Sign-out: nothing of this person's stays on the phone. */
  const clearAll = useCallback(async () => {
    await loaded.current;
    list.current.forEach(deleteLocal);
    await commit([]);
    epoch.current++;
  }, [commit]);

  const pending = items.filter((r) => r.status !== 'uploaded').length;
  return { items, ready, pending, add, retry, remove, clearAll, syncDeletions };
}
