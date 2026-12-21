import type * as React from "react";

import type { CustomerNotification } from "./types";

export function createCustomerNotificationsHook({ useEffect, useRef, useState }: Pick<
  typeof React, "useRef" | "useState"
> & { useEffect: (effect: () => void | (() => void), dependencies: readonly unknown[]) => void }) {
  return function useCustomerNotifications(
    read: () => Promise<CustomerNotification[]>,
    write: (requestId: string) => Promise<CustomerNotification>,
    newRequestId: () => string,
  ) {
    const [history, setHistory] = useState<CustomerNotification[]>();
    const [failed, setFailed] = useState(false);
    const [confirming, setConfirming] = useState(false);
    const [saveError, setSaveError] = useState<"saveError" | "planChanged">();
    const [saving, setSaving] = useState(false);
    const [reloadCount, setReloadCount] = useState(0);
    const pendingId = useRef<string | null>(null);
    const inFlight = useRef(false);

    useEffect(() => {
      let active = true;
      void read().then(records => { if (active) setHistory(records); })
        .catch(() => { if (active) setFailed(true); });
      return () => { active = false; };
    }, [read, reloadCount]);

    function reload() {
      setFailed(false);
      setReloadCount(count => count + 1);
    }

    function cancel() {
      setConfirming(false);
      setSaveError(undefined);
    }

    async function confirm() {
      if (inFlight.current) return;
      inFlight.current = true;
      setSaving(true);
      setSaveError(undefined);
      try {
        pendingId.current ??= newRequestId();
        const record = await write(pendingId.current);
        setHistory(current => [record, ...(current ?? []).filter(item => item.id !== record.id)]);
        setConfirming(false);
        pendingId.current = null;
      } catch (error) {
        setSaveError(error instanceof Error && "status" in error && error.status === 409 ? "planChanged" : "saveError");
      } finally {
        setSaving(false);
        inFlight.current = false;
      }
    }

    return { history, failed, confirming, saving, saveError, reload, setConfirming, cancel, confirm };
  };
}
