import { ArrowRight } from "lucide-react";

import { useI18n } from "../i18n";
import type { AppointmentSlot } from "../types";
import { formatAppointmentSlot } from "../utils";

type Props = {
  slots: AppointmentSlot[];
  onSelect: (slot: AppointmentSlot) => void;
  disabled?: boolean;
};

export function AppointmentSlotSuggestions({ slots, onSelect, disabled }: Props) {
  const { language, t } = useI18n();

  return <div className="appointment-suggestions">
    <p role="alert">{t("schedule.technicianConflict")}</p>
    {slots.length > 0 ? <>
      <h4>{t("schedule.suggestedSlots")}</h4>
      <div className="appointment-slot-list">
        {slots.map((slot) => <button key={slot.scheduled_start} type="button" disabled={disabled} onClick={() => onSelect(slot)}>
          <span>{formatAppointmentSlot(slot, language)}</span><ArrowRight size={16} aria-hidden="true" />
        </button>)}
      </div>
    </> : <small>{t("schedule.noSuggestedSlots")}</small>}
  </div>;
}
