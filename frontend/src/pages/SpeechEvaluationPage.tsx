import { FormEvent, useEffect, useRef, useState } from "react";

import { api } from "../api";
import { SpeechObdCorrections } from "../components/SpeechObdCorrections";
import { useI18n } from "../i18n";
import type { SpeechEvaluation, SpeechEvaluationInput, WorkOrder } from "../types";
import { formatDate, orderCode } from "../utils";

const initialForm: SpeechEvaluationInput = {
  sample_label: "", environment: "quiet", reference: "", transcript: "", provider: "", work_order_id: null,
};

export function SpeechEvaluationPage({ orders }: { orders: WorkOrder[] }) {
  const { language, t } = useI18n();
  const [form, setForm] = useState(initialForm);
  const [audio, setAudio] = useState<Blob | null>(null);
  const audioInput = useRef<HTMLInputElement>(null);
  const [recording, setRecording] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const [entries, setEntries] = useState<SpeechEvaluation[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    void api.listSpeechEvaluations().then((data) => {
      if (active) setEntries(data);
    }).catch(() => {
      if (active) setError(t("speech.loadError"));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [t]);
  useEffect(() => () => {
    if (recorder.current) recorder.current.onstop = null;
    stream.current?.getTracks().forEach((track) => track.stop());
  }, []);

  const selected = entries.find((item) => item.id === selectedId) ?? entries[0];
  const matching = selected ? entries.filter((item) =>
    item.sample_label === selected.sample_label && item.reference.trim() === selected.reference.trim() && item.provider === selected.provider
  ) : [];
  const rate = (errors: number, count: number) => new Intl.NumberFormat(language, {
    style: "percent", maximumFractionDigits: 1,
  }).format(errors / count);

  function selectAudio(value: Blob | null) {
    setAudio(value);
    setForm((current) => ({ ...current, provider: "", transcript: "", work_order_id: null }));
  }

  async function record() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setError(t("assistant.browserUnsupported"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.current = microphone;
      const capture = new MediaRecorder(microphone);
      recorder.current = capture;
      const chunks: Blob[] = [];
      capture.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      capture.onstop = () => {
        microphone.getTracks().forEach((track) => track.stop());
        selectAudio(new Blob(chunks, { type: capture.mimeType || "audio/webm" }));
        setRecording(false);
      };
      capture.start();
      selectAudio(null);
      setRecording(true);
    } catch {
      stream.current?.getTracks().forEach((track) => track.stop());
      setError(t("assistant.microphoneError"));
    } finally {
      setBusy(false);
    }
  }

  async function transcribe() {
    if (!audio) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.transcribeAudio(audio);
      setForm((current) => ({ ...current, provider: result.provider, transcript: result.transcript, work_order_id: null }));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("assistant.transcribeError"));
    } finally {
      setBusy(false);
    }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const saved = await api.saveSpeechEvaluation({ ...form, sample_label: form.sample_label.trim() });
      setEntries((current) => [saved, ...current]);
      setSelectedId(saved.id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("speech.saveError"));
    } finally {
      setBusy(false);
    }
  }

  function repeatInOtherEnvironment(entry: SpeechEvaluation) {
    setAudio(null);
    if (audioInput.current) audioInput.current.value = "";
    setError("");
    setForm({
      ...initialForm,
      sample_label: entry.sample_label,
      reference: entry.reference,
      environment: entry.environment === "quiet" ? "noisy" : "quiet",
    });
    audioInput.current?.focus();
    audioInput.current?.scrollIntoView({ block: "center" });
  }

  function mileageText(value: number | null) {
    return value == null ? "—" : `${value.toLocaleString(language)} km`;
  }

  return <div className="page-stack">
    <section className="page-title-row"><div><h2>{t("speech.title")}</h2><p>{t("speech.help")}</p></div></section>
    <SpeechObdCorrections />
    <section className="panel form-panel">
      <form className="form-grid" onSubmit={save}>
        <fieldset className="speech-fields span-2" disabled={busy}>
          <label>{t("speech.sample")}<input required maxLength={100} value={form.sample_label} onChange={(event) => setForm({ ...form, sample_label: event.target.value })} /></label>
          <label>{t("speech.environment")}<select value={form.environment} onChange={(event) => setForm({ ...form, environment: event.target.value as SpeechEvaluationInput["environment"] })}><option value="quiet">{t("speech.quiet")}</option><option value="noisy">{t("speech.noisy")}</option></select></label>
          <label>{t("assistant.chooseFile")}<input ref={audioInput} type="file" accept="audio/*" disabled={recording} onChange={(event) => selectAudio(event.target.files?.[0] ?? null)} /></label>
          <div className="recorder-actions">
            <button type="button" className="ghost-button" onClick={() => {
              if (recording && recorder.current?.state === "recording") recorder.current.stop();
              else if (!recording) void record();
            }}>{t(recording ? "assistant.stop" : "assistant.start")}</button>
            <button type="button" className="secondary-button" disabled={!audio || recording} onClick={() => void transcribe()}>{t("assistant.transcribe")}</button>
          </div>
          <label>{t("speech.reference")}<textarea required maxLength={3000} rows={5} value={form.reference} onChange={(event) => setForm({ ...form, reference: event.target.value })} /></label>
          <label>{t("speech.transcript")}<textarea readOnly rows={5} value={form.transcript} /></label>
          <label>{t("speech.workOrder")}<select disabled={recording} value={form.work_order_id ?? ""} onChange={(event) => {
            const order = orders.find((item) => item.id === event.target.value);
            setForm({
              ...form, work_order_id: order?.id ?? null,
              transcript: order?.voice_transcript ?? "", provider: order ? "saved-transcript" : "",
            });
          }}>
            <option value="">{t("common.select")}</option>
            {orders.filter((order) => order.approved_by_mechanic && order.voice_transcript).map((order) => <option key={order.id} value={order.id}>{orderCode(order.id)}</option>)}
          </select></label>
        </fieldset>
        {error && <p role="alert" className="inline-warning span-2">{error}</p>}
        <button className="primary-button" disabled={busy || recording || !form.transcript || !form.reference.trim()}>{t(busy ? "common.saving" : "speech.save")}</button>
      </form>
    </section>
    {loading && <p>{t("common.loading")}</p>}
    {entries.length > 0 && <section className="panel form-panel">
      <h3>{t("speech.results")}</h3>
      <label>{t("speech.selectResult")}<select value={selected?.id ?? ""} onChange={(event) => {
        setSelectedId(event.target.value);
      }}>{entries.map((entry) => <option key={entry.id} value={entry.id}>{entry.sample_label} · {t(`speech.${entry.environment}`)} · {formatDate(entry.created_at, language)}</option>)}</select></label>
      {selected && <div className="speech-results">
        <div className="procurement-heading"><small>{t("speech.pairedHelp")}</small><button className="ghost-button" type="button" disabled={busy || recording} onClick={() => repeatInOtherEnvironment(selected)}>{t("speech.repeatOtherEnvironment")}</button></div>
        <div className="speech-fields">
          <label>{t("speech.reference")}<textarea readOnly rows={4} value={selected.reference} /></label>
          <label>{t("speech.transcript")}<textarea readOnly rows={4} value={selected.transcript} /></label>
        </div>
        <p>{t("speech.wordError")} <strong>{rate(selected.metrics.word_errors, selected.metrics.reference_words)}</strong> · {t("speech.characterError")} <strong>{rate(selected.metrics.character_errors, selected.metrics.reference_characters)}</strong></p>
        <p>{t("speech.matched")} <strong>{selected.metrics.matched_codes.join(", ") || "—"}</strong> · {t("speech.missing")} <strong>{selected.metrics.missing_codes.join(", ") || "—"}</strong> · {t("speech.extra")} <strong>{selected.metrics.extra_codes.join(", ") || "—"}</strong></p>
        <p>{t("speech.referenceMileage")} <strong>{mileageText(selected.metrics.reference_mileage)}</strong> · {t("speech.extractedMileage")} <strong>{mileageText(selected.metrics.extracted_mileage)}</strong></p>
        {selected.corrected_fields && <p>{t("speech.corrected")} <strong>{selected.corrected_fields.map((field) => t(field === "dtc_codes" ? "orders.dtc" : `orders.${field}`)).join(", ") || "—"}</strong></p>}
        <h4>{t("speech.compare")}</h4>
        {!matching.some((item) => item.environment === (selected.environment === "quiet" ? "noisy" : "quiet")) && <p className="panel-copy">{t("speech.pairMissing")}</p>}
        <div className="work-order-comparison speech-comparison" tabIndex={0} role="region" aria-label={t("speech.compare")}><table><thead><tr><th>{t("speech.environment")}</th><th>{t("speech.samples")}</th><th>WER</th><th>CER</th><th>{t("speech.matched")}</th><th>{t("speech.extra")}</th><th>{t("speech.correctMileage")}</th><th>{t("speech.matchedSymptoms")}</th><th>{t("speech.extraSymptoms")}</th></tr></thead><tbody>
          {(["quiet", "noisy"] as const).map((environment) => {
            const items = matching.filter((entry) => entry.environment === environment);
            const total = items.reduce((acc, { metrics }) => ({
              we: acc.we + metrics.word_errors, rw: acc.rw + metrics.reference_words,
              ce: acc.ce + metrics.character_errors, rc: acc.rc + metrics.reference_characters,
              matched: acc.matched + metrics.matched_codes.length,
              expected: acc.expected + metrics.matched_codes.length + metrics.missing_codes.length,
              extra: acc.extra + metrics.extra_codes.length,
              mileageCount: acc.mileageCount + Number(metrics.reference_mileage != null),
              mileageCorrect: acc.mileageCorrect + Number(metrics.reference_mileage != null && metrics.reference_mileage === metrics.extracted_mileage),
              matchedSymptoms: acc.matchedSymptoms + metrics.matched_symptoms.length,
              expectedSymptoms: acc.expectedSymptoms + metrics.matched_symptoms.length + metrics.missing_symptoms.length,
              extraSymptoms: acc.extraSymptoms + metrics.extra_symptoms.length,
            }), {
              we: 0, rw: 0, ce: 0, rc: 0, matched: 0, expected: 0, extra: 0,
              mileageCount: 0, mileageCorrect: 0, matchedSymptoms: 0, expectedSymptoms: 0, extraSymptoms: 0,
            });
            return <tr key={environment}>
              <th scope="row">{t(`speech.${environment}`)}</th>
              <td>{items.length}</td>
              <td>{total.rw ? rate(total.we, total.rw) : "—"}</td>
              <td>{total.rc ? rate(total.ce, total.rc) : "—"}</td>
              <td>{total.expected ? `${total.matched}/${total.expected}` : "—"}</td>
              <td>{items.length ? total.extra : "—"}</td>
              <td>{total.mileageCount ? `${total.mileageCorrect}/${total.mileageCount}` : "—"}</td>
              <td>{total.expectedSymptoms ? `${total.matchedSymptoms}/${total.expectedSymptoms}` : "—"}</td>
              <td>{items.length ? total.extraSymptoms : "—"}</td>
            </tr>;
          })}
        </tbody></table></div>
      </div>}
    </section>}
  </div>;
}
