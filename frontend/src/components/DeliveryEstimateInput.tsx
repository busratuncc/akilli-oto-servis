import { MAX_DELIVERY_MINUTES, parseDeliveryMinutes, useDeliverySuggestion } from "../deliverySuggestion";
import { api } from "../api";
import { useI18n } from "../i18n";
import { formatNumber } from "../utils";

export function DeliveryEstimateInput({ vehicleId, complaint, symptoms, obd, online, value, onChange }: {
  vehicleId: string;
  complaint: string;
  symptoms: string;
  obd: string;
  online: boolean;
  value: string;
  onChange: (value: string) => void;
}) {
  const { language, t } = useI18n();
  const suggestion = useDeliverySuggestion(api.deliverySuggestion, online, vehicleId, complaint, symptoms, obd);
  const minutes = suggestion?.median_minutes;
  const invalid = Boolean(value) && parseDeliveryMinutes(value) === null;
  const message = !online ? t("orders.deliverySuggestionOffline")
    : suggestion === undefined ? ""
      : suggestion && minutes != null ? t("orders.deliverySuggestion", {
        count: formatNumber(suggestion.sample_count, language), minutes: formatNumber(minutes, language),
      }) : t(suggestion ? "orders.noDeliverySuggestion" : "orders.deliverySuggestionError");

  return <fieldset className="delivery-estimate-input span-2">
    <legend>{t("orders.deliveryEstimate")}</legend>
    <label>{t("orders.deliveryMinutes")}
      <input type="number" inputMode="numeric" min="1" max={MAX_DELIVERY_MINUTES} step="1" value={value}
        aria-invalid={invalid} onChange={(event) => onChange(event.target.value)} />
      <small className={invalid ? "field-error" : "field-help"}>
        {t(invalid ? "orders.invalidDeliveryMinutes" : "orders.deliveryEstimateHelp")}
      </small>
    </label>
    {message && <div className="delivery-estimate-suggestion">
      <p className="panel-copy" role="status">{message}</p>
      {minutes != null && <button type="button" className="ghost-button" disabled={parseDeliveryMinutes(value) === minutes}
        onClick={() => onChange(String(minutes))}>{t("orders.useDeliverySuggestion")}</button>}
    </div>}
  </fieldset>;
}
