import { useEffect, useMemo, useState } from "react";

import type { DeliverySuggestion, DeliverySuggestionInput } from "./types";

export const MAX_DELIVERY_MINUTES = 525_600;

export function parseDeliveryMinutes(value: string) {
  const minutes = Number(value);
  return /^\d+$/.test(value) && minutes >= 1 && minutes <= MAX_DELIVERY_MINUTES ? minutes : null;
}

export function useDeliverySuggestion(
  getSuggestion: (input: DeliverySuggestionInput, signal: AbortSignal) => Promise<DeliverySuggestion>,
  enabled: boolean, vehicleId: string, complaint: string, symptoms: string, obd: string,
) {
  const input = useMemo(() => {
    const customerComplaint = complaint.trim().slice(0, 4000);
    const symptomText = symptoms.trim().slice(0, 4000);
    const codes = [...new Set(obd.toUpperCase().split(/[\s,;]+/))]
      .filter((code) => /^[PBCU][0-3][0-9A-F]{3}$/.test(code)).slice(0, 50);
    if (!enabled || !vehicleId || (customerComplaint.length < 3 && symptomText.length < 3 && codes.length === 0)) return null;
    return { vehicle_id: vehicleId, customer_complaint: customerComplaint, symptoms: symptomText, dtc_codes: codes.map((code) => ({ code })) };
  }, [enabled, vehicleId, complaint, symptoms, obd]);
  const [result, setResult] = useState<{ input: DeliverySuggestionInput; suggestion: DeliverySuggestion | null }>();

  useEffect(() => {
    if (!input) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void getSuggestion(input, controller.signal)
        .then((suggestion) => { if (!controller.signal.aborted) setResult({ input, suggestion }); })
        .catch(() => { if (!controller.signal.aborted) setResult({ input, suggestion: null }); });
    }, 350);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [getSuggestion, input]);

  return input && result?.input === input ? result.suggestion : undefined;
}
