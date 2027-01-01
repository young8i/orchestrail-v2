import { useCallback, useRef, useState } from 'react';
import type { DirtyDraftGuard, PendingNavIntent } from './workspaceTypes';

export function useDirtyNavigationGuard() {
  const dirtyGuardRef = useRef<DirtyDraftGuard | null>(null);
  const [pendingNavIntent, setPendingNavIntent] = useState<PendingNavIntent | null>(null);

  const guardNavigation = useCallback((execute: () => void) => {
    const guard = dirtyGuardRef.current;
    if (guard && guard.isDirty) {
      setPendingNavIntent({ label: guard.label, hideSaveAction: guard.hideSaveAction, execute });
      return;
    }
    execute();
  }, []);

  const registerDirtyGuard = useCallback((guard: DirtyDraftGuard | null) => {
    dirtyGuardRef.current = guard;
  }, []);

  const clearDirtyGuard = useCallback(() => {
    dirtyGuardRef.current = null;
    setPendingNavIntent(null);
  }, []);

  const confirmLeaveWithSave = useCallback(async () => {
    const intent = pendingNavIntent;
    const guard = dirtyGuardRef.current;
    if (!intent) return;
    if (guard && !(await guard.onSaveAndLeave())) return;
    dirtyGuardRef.current = null;
    setPendingNavIntent(null);
    intent.execute();
  }, [pendingNavIntent]);

  const confirmLeaveDiscard = useCallback(() => {
    const intent = pendingNavIntent;
    const guard = dirtyGuardRef.current;
    guard?.onDiscard?.();
    dirtyGuardRef.current = null;
    setPendingNavIntent(null);
    intent?.execute();
  }, [pendingNavIntent]);

  const cancelLeaveDialog = useCallback(() => setPendingNavIntent(null), []);

  return {
    pendingNavIntent,
    guardNavigation,
    registerDirtyGuard,
    clearDirtyGuard,
    confirmLeaveWithSave,
    confirmLeaveDiscard,
    cancelLeaveDialog,
  };
}
