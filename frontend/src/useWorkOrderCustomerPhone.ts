import type * as React from "react";

import { normalizeCustomerPhone } from "./customerPhone";
import type { WorkOrderCustomerPhone, WorkOrderCustomerPhoneUpdate } from "./types";

export function createWorkOrderCustomerPhoneHook({ useCallback, useEffect, useRef, useState }: Pick<
  typeof React, "useCallback" | "useRef" | "useState"
> & { useEffect: (effect: () => void | (() => void), dependencies: readonly unknown[]) => void }) {
  return function useWorkOrderCustomerPhone(
    read: () => Promise<WorkOrderCustomerPhone>,
    write: (payload: WorkOrderCustomerPhoneUpdate) => Promise<WorkOrderCustomerPhone>,
  ) {
    const [saved, setSaved] = useState<string | null>();
    const [input, setInput] = useState("");
    const [feedback, setFeedback] = useState<"loadError" | "saveError" | "conflict" | "saved">();
    const [saving, setSaving] = useState(false);
    const [attempt, setAttempt] = useState(0);
    const inFlight = useRef(false);

    useEffect(() => {
      let active = true;
      void read().then(({ customer_phone }) => {
        if (!active) return;
        setSaved(customer_phone);
        setInput(customer_phone ?? "");
      }).catch(() => { if (active) setFeedback("loadError"); });
      return () => { active = false; };
    }, [read, attempt]);

    const reload = useCallback(() => {
      setSaved(undefined);
      setFeedback(undefined);
      setAttempt((value) => value + 1);
    }, []);
    const normalized = normalizeCustomerPhone(input);
    const invalid = Boolean(input.trim()) && normalized === null;
    const needsReload = feedback === "loadError" || feedback === "conflict";
    const canSave = saved !== undefined && normalized !== saved && !invalid && !saving && !needsReload;

    function edit(next: string) {
      setInput(next);
      if (!needsReload) setFeedback(undefined);
    }

    async function save() {
      if (!canSave || saved === undefined || inFlight.current) return;
      inFlight.current = true;
      setSaving(true);
      setFeedback(undefined);
      try {
        const result = await write({ customer_phone: normalized, previous_phone: saved });
        setSaved(result.customer_phone);
        setInput(result.customer_phone ?? "");
        setFeedback("saved");
      } catch (error) {
        setFeedback(error instanceof Error && "status" in error && error.status === 409 ? "conflict" : "saveError");
      } finally {
        inFlight.current = false;
        setSaving(false);
      }
    }

    return { input, edit, invalid, canSave, saved, saving, feedback, needsReload, reload, save };
  };
}
