import { FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  AudioLines,
  Bot,
  BrainCircuit,
  Mic,
  Play,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  UploadCloud,
  Wrench,
  FileCheck2,
  Quote,
} from "lucide-react";

import { api } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import type { AIRuntimeStatus, CaseSearchResult, EvidenceResponse, ExtractionPreview, TranscriptionObdCandidate, TranscriptionResult } from "../types";
import { formatNumber, orderCode } from "../utils";
import type { IntakeDraft } from "./WorkOrdersPage";

type Props = {
  onUseDraft: (draft: IntakeDraft) => void;
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

const obdCodePattern = /^[PBCU][0-3][0-9A-F]{3}$/;

export function AssistantPage({ onUseDraft, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<ExtractionPreview | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [recording, setRecording] = useState(false);
  const [audioBlob, setAudioBlob] = useState<Blob | null>(null);
  const [audioUrl, setAudioUrl] = useState("");
  const [transcribing, setTranscribing] = useState(false);
  const [transcription, setTranscription] = useState<TranscriptionResult | null>(null);
  const [obdCandidates, setObdCandidates] = useState<TranscriptionObdCandidate[]>([]);
  const [obdCorrection, setObdCorrection] = useState("");
  const [savingObd, setSavingObd] = useState(false);
  const [hasSavedObd, setHasSavedObd] = useState(false);
  const [clipPlayback, setClipPlayback] = useState<"loading" | "playing" | null>(null);
  const obdOffset = useRef(0);
  const audioPlayer = useRef<HTMLAudioElement>(null);
  const clipAudio = useRef<{ context: AudioContext; buffer: Promise<AudioBuffer> } | null>(null);
  const clipSource = useRef<AudioBufferSourceNode | null>(null);
  const clipRequest = useRef(0);
  const [runtime, setRuntime] = useState<AIRuntimeStatus | null>(null);
  const [query, setQuery] = useState("");
  const [dtcCode, setDtcCode] = useState("");
  const [searchMode, setSearchMode] = useState<"hybrid" | "keyword" | "semantic">("hybrid");
  const [results, setResults] = useState<CaseSearchResult[]>([]);
  const [evidence, setEvidence] = useState<EvidenceResponse | null>(null);
  const [searching, setSearching] = useState(false);
  const [buildingEvidence, setBuildingEvidence] = useState(false);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const obdCandidate = obdCandidates[0];
  const obdCandidateCount = transcription?.obd_candidates?.length ?? 0;

  useEffect(() => {
    void api.aiStatus().then(setRuntime).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!audioBlob) {
      setAudioUrl("");
      return;
    }
    const nextUrl = URL.createObjectURL(audioBlob);
    setAudioUrl(nextUrl);
    return () => {
      URL.revokeObjectURL(nextUrl);
      clipRequest.current += 1;
      const current = clipAudio.current;
      clipAudio.current = null;
      if (clipSource.current) {
        clipSource.current.onended = null;
        clipSource.current = null;
      }
      if (current) void current.context.close().catch(() => undefined);
    };
  }, [audioBlob]);

  useEffect(() => () => mediaStreamRef.current?.getTracks().forEach((track) => track.stop()), []);

  function stopClip() {
    clipRequest.current += 1;
    const source = clipSource.current;
    clipSource.current = null;
    if (source) {
      source.onended = null;
      source.stop();
      source.disconnect();
    }
    setClipPlayback(null);
  }

  function changeRecording(blob: Blob | null) {
    stopClip();
    audioPlayer.current?.pause();
    if (obdCandidates.length) setText("");
    setAudioBlob(blob);
    setTranscription(null);
    setObdCandidates([]);
    setObdCorrection("");
    setHasSavedObd(false);
    setPreview(null);
  }

  async function playObdClip() {
    const range = obdCandidate?.audio_range;
    if (!audioBlob || !range) return;
    if (clipPlayback) {
      stopClip();
      return;
    }
    audioPlayer.current?.pause();
    const request = ++clipRequest.current;
    setClipPlayback("loading");
    try {
      if (!clipAudio.current) {
        const context = new AudioContext();
        clipAudio.current = { context, buffer: audioBlob.arrayBuffer().then((data) => context.decodeAudioData(data)) };
      }
      const { context, buffer } = clipAudio.current;
      const [decoded] = await Promise.all([buffer, context.resume()]);
      if (request !== clipRequest.current) return;
      const start = Math.max(0, range.start_seconds);
      const end = Math.min(decoded.duration, range.end_seconds);
      if (!(end > start)) throw new Error("Invalid audio range");
      const source = context.createBufferSource();
      source.buffer = decoded;
      source.connect(context.destination);
      source.onended = () => {
        source.disconnect();
        if (clipSource.current === source) {
          clipSource.current = null;
          setClipPlayback(null);
        }
      };
      source.start(0, start, end - start);
      clipSource.current = source;
      setClipPlayback("playing");
    } catch {
      if (request === clipRequest.current) {
        setClipPlayback(null);
        reportError(t("assistant.obdReplayError"));
      }
    }
  }

  async function startRecording() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      reportError(t("assistant.browserUnsupported"));
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus"]
        .find((candidate) => MediaRecorder.isTypeSupported(candidate));
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      mediaRecorderRef.current = recorder;
      chunksRef.current = [];
      changeRecording(null);
      recorder.ondataavailable = (event) => {
        if (event.data.size) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        setAudioBlob(blob);
        stream.getTracks().forEach((track) => track.stop());
        mediaStreamRef.current = null;
      };
      recorder.start();
      setRecording(true);
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("assistant.microphoneError"));
    }
  }

  function stopRecording() {
    if (mediaRecorderRef.current?.state === "recording") mediaRecorderRef.current.stop();
    setRecording(false);
  }

  async function transcribeRecording() {
    if (!audioBlob || savingObd) return;
    stopClip();
    setTranscribing(true);
    try {
      const result = await api.transcribeAudio(audioBlob);
      const candidates = result.obd_candidates ?? [];
      setTranscription(result);
      setText(result.transcript);
      setPreview(null);
      setObdCandidates(candidates);
      setObdCorrection(candidates[0]?.suffix ?? "");
      setHasSavedObd(false);
      obdOffset.current = 0;
      notify(t("assistant.transcribed"));
      setRuntime(await api.aiStatus());
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("assistant.transcribeError"));
    } finally {
      setTranscribing(false);
    }
  }

  async function resolveObdCandidate(code?: string) {
    if (!obdCandidate || !transcription || savingObd || (code && !obdCodePattern.test(code))) return;
    stopClip();
    if (code) {
      setSavingObd(true);
      try {
        await api.saveSpeechObdCorrection({
          recording_id: transcription.recording_id,
          candidate_start: obdCandidate.start,
          original_fragment: obdCandidate.fragment,
          original_suffix: obdCandidate.suffix,
          confirmed_code: code,
          confirmation_token: obdCandidate.confirmation_token,
        });
        const start = Array.from(transcription.transcript).slice(0, obdCandidate.start).join("").length + obdOffset.current;
        const end = start + obdCandidate.fragment.length;
        setText(text.slice(0, start) + code + text.slice(end));
        obdOffset.current += code.length - obdCandidate.fragment.length;
        setPreview(null);
        setHasSavedObd(true);
        notify(t("assistant.obdConfirmed", { code }));
      } catch (error) {
        reportError(error instanceof Error ? error.message : t("assistant.obdSaveError"));
        return;
      } finally {
        setSavingObd(false);
      }
    }
    setObdCandidates(obdCandidates.slice(1));
    setObdCorrection(obdCandidates[1]?.suffix ?? "");
  }

  async function extract(event: FormEvent) {
    event.preventDefault();
    if (obdCandidate) return;
    setExtracting(true);
    try {
      const result = await api.extractionPreview(text);
      setPreview(result);
      notify(t("assistant.structured"));
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("assistant.analyzeError"));
    } finally {
      setExtracting(false);
    }
  }

  async function search(event: FormEvent) {
    event.preventDefault();
    setSearching(true);
    try {
      setResults(await api.searchCases(query, dtcCode, searchMode));
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("assistant.searchError"));
    } finally {
      setSearching(false);
    }
  }

  async function buildEvidence() {
    if (query.trim().length < 3) {
      reportError(t("assistant.evidenceQueryRequired"));
      return;
    }
    setBuildingEvidence(true);
    try {
      const result = await api.evidenceAssistance(query, dtcCode, searchMode);
      setEvidence(result);
      setResults(result.evidence);
      notify(t("assistant.evidenceReady"));
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("assistant.evidenceError"));
    } finally {
      setBuildingEvidence(false);
    }
  }

  function usePreview() {
    if (!preview) return;
    const symptoms = Array.isArray(preview.probable_fields.symptoms)
      ? preview.probable_fields.symptoms.join(", ")
      : "";
    const actions = Array.isArray(preview.probable_fields.actions)
      ? preview.probable_fields.actions.join(". ")
      : "";
    onUseDraft({
      customer_complaint: preview.raw_text,
      symptoms,
      actions,
      dtc_code: preview.dtc_codes.join(", "),
      voice_transcript: preview.raw_text,
      mileage: preview.mileage == null ? "" : String(preview.mileage),
      comparison: {
        mileage: preview.mileage,
        dtc_codes: [...preview.dtc_codes].sort(),
        symptoms: symptoms || null,
        diagnosis: null,
        actions: actions || null,
        result: null,
      },
    });
  }

  return (
    <div className="page-stack">
      <section className="page-title-row">
        <div><span className="section-kicker">{t("assistant.kicker")}</span><h2>{t("assistant.title")}</h2><p>{t("assistant.subtitle")}</p></div>
        <span className="research-chip"><BrainCircuit size={17} /> {runtime?.whisper_loaded ? t("assistant.ready") : `Whisper ${runtime?.whisper_model ?? "small"}`}</span>
      </section>

      <section className="assistant-grid">
        <article className="panel assistant-input-panel">
          <div className="assistant-icon"><Bot size={25} /></div>
          <span className="section-kicker">{t("assistant.intake")}</span>
          <h3>{t("assistant.structure")}</h3>
          <p className="panel-copy">{t("assistant.structureHelp")}</p>
          <div className={`recorder-box ${recording ? "recording" : ""}`}>
            <div className="recorder-status">
              <span className="record-dot" />
              <div><strong>{recording ? t("assistant.recording") : audioBlob ? t("assistant.audioReady") : t("assistant.voiceIntake")}</strong><small>{t("assistant.audioPrivacy")}</small></div>
            </div>
            <div className="recorder-actions">
              {!recording ? <button type="button" className="record-button" disabled={transcribing || extracting || savingObd} onClick={() => void startRecording()}><Mic size={17} /> {t("assistant.start")}</button> : <button type="button" className="stop-button" onClick={stopRecording}><Square size={15} /> {t("assistant.stop")}</button>}
              {!recording && <label className="ghost-button upload-button"><UploadCloud size={16} /> {t("assistant.chooseFile")}<input hidden type="file" disabled={transcribing || extracting || savingObd} accept="audio/webm,audio/wav,audio/mpeg,audio/mp4,audio/ogg,audio/flac" onChange={(event) => { const file = event.target.files?.[0]; if (file) changeRecording(file); }} /></label>}
            </div>
            {audioUrl && <audio ref={audioPlayer} className="audio-player" controls src={audioUrl} onPlay={stopClip} />}
            {audioBlob && <button type="button" className="secondary-button full-button" disabled={transcribing || extracting || savingObd} onClick={() => void transcribeRecording()}><AudioLines size={17} /> {transcribing ? t("assistant.transcribing") : t("assistant.transcribe")}</button>}
            {transcription && <div className="transcription-meta">
              <span>{transcription.provider}</span>
              <span>{transcription.duration_seconds.toFixed(1)} s</span>
              <span>{t("assistant.transcriptionLanguage")}</span>
            </div>}
          </div>
          {obdCandidate && <section className="voice-obd-review" aria-labelledby="voice-obd-review-title">
            <h4 id="voice-obd-review-title">{t("assistant.obdReview")}</h4>
            {obdCandidateCount > 1 && <p className="panel-copy" role="status">{t("assistant.obdReviewProgress", {
              current: obdCandidateCount - obdCandidates.length + 1,
              total: obdCandidateCount,
            })}</p>}
            <p className="panel-copy">{t("assistant.obdReviewHelp")}</p>
            <p className="voice-obd-candidate"><strong>{t("assistant.obdCandidate", { code: "?" + obdCandidate.suffix })}</strong> <span>{obdCandidate.fragment}</span></p>
            {obdCandidate.audio_range && audioBlob ? <div className="voice-obd-actions">
              <button className="ghost-button" type="button" disabled={transcribing || savingObd} onClick={() => void playObdClip()}>
                {clipPlayback ? <Square size={15} aria-hidden="true" /> : <Play size={15} aria-hidden="true" />}
                {t(clipPlayback ? "assistant.obdStopReplay" : "assistant.obdReplay")}
              </button>
            </div> : <p className="panel-copy">{t("assistant.obdReplayUnavailable")}</p>}
            <div className="voice-obd-fields">
              <label><span id="voice-obd-prefix">{t("assistant.obdPrefix")}</span>
                <select aria-labelledby="voice-obd-prefix" value={/^[PBCU]/.test(obdCorrection) ? obdCorrection[0] : ""} disabled={transcribing || savingObd} onChange={(event) => setObdCorrection(event.target.value + obdCorrection.replace(/^[PBCU]/, ""))}>
                  <option value="">{t("common.select")}</option>
                  {["P", "B", "C", "U"].map((prefix) => <option key={prefix} value={prefix}>{prefix}</option>)}
                </select>
              </label>
              <label>{t("assistant.obdCorrection")}<input autoComplete="off" spellCheck={false} maxLength={5} value={obdCorrection} disabled={transcribing || savingObd} onChange={(event) => setObdCorrection(event.target.value.toUpperCase())} /></label>
            </div>
            <div className="voice-obd-actions">
              <button className="secondary-button" type="button" disabled={transcribing || savingObd || !obdCodePattern.test(obdCorrection)} onClick={() => void resolveObdCandidate(obdCorrection)}>{t(savingObd ? "common.saving" : "assistant.obdConfirm")}</button>
              <button className="ghost-button" type="button" disabled={transcribing || savingObd} onClick={() => void resolveObdCandidate()}>{t("assistant.obdSkip")}</button>
            </div>
          </section>}
          {hasSavedObd && transcription && <Link className="vehicle-history-link obd-history-link" to={"/speech-evaluation?recording=" + transcription.recording_id}>
            {t("assistant.obdViewCorrections")} <ArrowRight size={16} />
          </Link>}
          <form onSubmit={extract}>
            <label>{t("assistant.text")}<textarea rows={9} required minLength={5} readOnly={Boolean(obdCandidate)} value={text} onChange={(event) => setText(event.target.value)} placeholder={t("assistant.textPlaceholder")} /></label>
            {obdCandidate && <p className="panel-copy">{t("assistant.obdReviewPending")}</p>}
            <button className="primary-button full-button" disabled={extracting || transcribing || Boolean(obdCandidate)}><Sparkles size={17} /> {extracting ? t("assistant.analyzing") : t("assistant.analyze")}</button>
          </form>
        </article>

        <article className="panel extraction-panel">
          <div className="panel-heading"><div><span className="section-kicker">{t("assistant.preview")}</span><h3>{t("assistant.review")}</h3></div>{preview && <span className="provider-chip">{preview.provider}</span>}</div>
          {preview ? (
            <>
              <div className="extraction-metrics">
                <div><span>{t("assistant.mileage")}</span><strong>{formatNumber(preview.mileage, language)} km</strong></div>
                <div><span>{t("assistant.dtcCount")}</span><strong>{preview.dtc_codes.length}</strong></div>
              </div>
              <div className="extraction-section"><span>{t("assistant.detectedSymptoms")}</span><div className="tag-row">{Array.isArray(preview.probable_fields.symptoms) && preview.probable_fields.symptoms.length ? preview.probable_fields.symptoms.map((item) => <span className="soft-tag" key={String(item)}>{String(item)}</span>) : <span className="muted-text">{t("assistant.noSymptoms")}</span>}</div></div>
              <div className="extraction-section"><span>{t("assistant.knowledgeBase")}</span><div className="dtc-detail-list">{preview.dtc_details.map((item) => <div key={item.code}><strong>{item.code}</strong><p>{item.description || t("assistant.noDescription")}</p></div>)}{preview.dtc_details.length === 0 && <span className="muted-text">{t("assistant.noDetectedDtc")}</span>}</div></div>
              <div className="warning-box"><ShieldAlert size={19} /><span>{preview.warnings.join(" ")}</span></div>
              <button className="secondary-button full-button" onClick={usePreview}>{t("assistant.useDraft")} <ArrowRight size={17} /></button>
            </>
          ) : (
            <div className="empty-state tall-empty"><Sparkles size={32} /><p>{t("assistant.noPreview")}</p><small>{t("assistant.disclaimer")}</small></div>
          )}
        </article>
      </section>

      <section className="panel">
        <div className="panel-heading"><div><span className="section-kicker">{t("assistant.serviceMemory")}</span><h3>{t("assistant.searchVerified")}</h3></div></div>
        <form className="case-search-form" onSubmit={search}>
          <label className="search-input"><Search size={17} /><input required minLength={2} value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t("assistant.searchPlaceholder")} /></label>
          <input value={dtcCode} onChange={(event) => setDtcCode(event.target.value.toUpperCase())} maxLength={5} placeholder="P0299" />
          <select value={searchMode} onChange={(event) => setSearchMode(event.target.value as "hybrid" | "keyword" | "semantic")}><option value="hybrid">{t("assistant.modeHybrid")}</option><option value="semantic">{t("assistant.modeSemantic")}</option><option value="keyword">{t("assistant.modeKeyword")}</option></select>
          <div className="case-search-actions"><button className="primary-button" disabled={searching}>{searching ? t("assistant.searching") : t("assistant.search")}</button><button type="button" className="secondary-button" disabled={buildingEvidence} onClick={() => void buildEvidence()}><FileCheck2 size={16} /> {buildingEvidence ? t("assistant.buildingEvidence") : t("assistant.buildEvidence")}</button></div>
        </form>
        {evidence && <article className={`evidence-answer confidence-${evidence.confidence}`}><div className="evidence-head"><span className="evidence-icon"><FileCheck2 size={21} /></span><div><span className="section-kicker">{t("assistant.evidenceAnswer")}</span><h3>{t(`assistant.confidence.${evidence.confidence}`)} · %{Math.round(evidence.confidence_score * 100)}</h3></div><span className="confidence-pill">{t("assistant.approvedEvidence", { count: evidence.evidence.length })}</span></div><p className="evidence-summary"><Quote size={18} /> {evidence.summary}</p>{evidence.suggested_checks.length > 0 && <div className="evidence-checks"><strong>{t("assistant.suggestedChecks")}</strong><ol>{evidence.suggested_checks.map((item) => <li key={item}>{item}</li>)}</ol></div>}<div className="evidence-limitations"><ShieldAlert size={18} /><span>{evidence.limitations.join(" ")}</span></div></article>}
        <div className="case-result-grid">
          {results.map((result) => (
            <article className="case-card" key={result.work_order.id}>
              <div className="case-head"><span className="case-icon"><Wrench size={18} /></span><StatusBadge status={result.work_order.status} /></div>
              <span className="section-kicker">{orderCode(result.work_order.id)}</span>
              <h4>{result.vehicle.brand} {result.vehicle.model}</h4>
              <p>{result.work_order.customer_complaint}</p>
              <div className="tag-row">{result.work_order.dtc_codes.map((item) => <span className="dtc-chip" key={item.code}>{item.code}</span>)}</div>
              <div className="match-footer"><small>{result.match_reason}</small>{result.similarity_score != null && <strong>%{Math.round(result.similarity_score * 100)}</strong>}</div>
            </article>
          ))}
          {results.length === 0 && <div className="empty-state wide-empty"><Search size={28} /><p>{t("assistant.resultsPlaceholder")}</p></div>}
        </div>
      </section>
    </div>
  );
}
