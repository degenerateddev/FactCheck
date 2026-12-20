import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, fmtTime } from "../api";
import { useProviders } from "../hooks";

type Recording = { blob: Blob; title: string };

/** Records the microphone and/or the computer's audio. Lives in the header, so it keeps going on every page. */
export default function Recorder({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { extractModel } = useProviders();
  const nav = useNavigate();
  const [mic, setMic] = useState(true);
  const [system, setSystem] = useState(true);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const [uploading, setUploading] = useState(0);
  /** Recordings the server did not accept; kept until they are sent or discarded. */
  const [unsent, setUnsent] = useState<Recording[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const cleanup = useRef(() => {});

  useEffect(() => {
    if (startedAt == null) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [startedAt]);

  const atRisk = startedAt != null || uploading > 0 || unsent.length > 0;
  useEffect(() => {
    if (!atRisk) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [atRisk]);

  const send = async (rec: Recording, openJob: boolean) => {
    setUploading((n) => n + 1);
    setUnsent((l) => l.filter((r) => r !== rec));
    try {
      const job = await api.uploadRecording(rec.blob, rec.title, extractModel || undefined);
      setErr(null);
      if (openJob) {
        onClose();
        nav(`/jobs/${job.id}`);
      }
    } catch (e) {
      setErr(`The recording could not be sent: ${(e as Error).message}`);
      setUnsent((l) => [...l, rec]);
    } finally {
      setUploading((n) => n - 1);
    }
  };

  const record = (stream: MediaStream) => {
    const r = new MediaRecorder(stream, { audioBitsPerSecond: 64000 });
    const chunks: Blob[] = [];
    r.ondataavailable = (e) => chunks.push(e.data);
    r.onstop = () => {
      const blob = new Blob(chunks, { type: r.mimeType });
      const last = recorder.current === r; // "Check so far" has already put the next recorder in place
      if (last) {
        cleanup.current();
        recorder.current = null;
        setStartedAt(null);
      }
      if (blob.size) sendRef.current({ blob, title }, last);
    };
    const title = `Recording ${new Date().toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}`;
    r.start(1000);
    recorder.current = r;
    setStartedAt(Date.now());
    setNow(Date.now());
  };
  const sendRef = useRef(send);
  sendRef.current = send;

  const start = async () => {
    setErr(null);
    const streams: MediaStream[] = [];
    const ctx = new AudioContext();
    cleanup.current = () => {
      streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
      ctx.close();
    };
    try {
      if (!navigator.mediaDevices) throw new Error("Recording only works at http://localhost or over HTTPS.");
      if (system) {
        // Browsers only share computer audio together with a screen or tab; the picture is never recorded.
        const s = await navigator.mediaDevices.getDisplayMedia({
          video: { frameRate: 1 },
          audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
          systemAudio: "include",
        } as DisplayMediaStreamOptions);
        streams.push(s);
        if (!s.getAudioTracks().length)
          throw new Error("No computer audio was shared. Choose your entire screen and turn on “Also share system audio” (Chrome or Edge).");
      }
      if (mic) streams.push(await navigator.mediaDevices.getUserMedia({ audio: true }));
      await ctx.resume();
      const mix = ctx.createMediaStreamDestination();
      streams.forEach((s) => {
        ctx.createMediaStreamSource(new MediaStream(s.getAudioTracks())).connect(mix);
        // Sharing stopped or microphone unplugged: finish with what was recorded
        s.getTracks().forEach((t) => (t.onended = () => recorder.current?.stop()));
      });
      record(mix.stream);
    } catch (e) {
      cleanup.current();
      const { name, message } = e as Error;
      setErr(
        name === "NotAllowedError" ? "Access was not allowed, so nothing is being recorded."
        : name === "NotFoundError" ? "No microphone was found."
        : message,
      );
    }
  };

  const checkSoFar = () => {
    const current = recorder.current;
    if (!current) return;
    record(current.stream); // the next part starts before this one ends, so no words are lost
    current.stop();
  };

  const recording = startedAt != null;
  if (!open && !atRisk && !err) return null;
  return (
    <section aria-label="Recorder" className="border-t border-line">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
        {recording ? (
          <>
            <span className="flex items-center gap-2 font-medium">
              <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-red-400" />
              Recording <span className="font-mono tabular-nums">{fmtTime(Math.max(0, now - startedAt) / 1000)}</span>
            </span>
            <button onClick={() => recorder.current?.stop()} className="btn btn-primary">Stop and check</button>
            <button
              onClick={checkSoFar}
              title="Finds claims in what was said until now, while the recording continues as a new part"
              className="btn btn-ghost"
            >
              Check so far
            </button>
          </>
        ) : (
          <>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={mic} onChange={(e) => setMic(e.target.checked)} /> Microphone
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={system} onChange={(e) => setSystem(e.target.checked)} /> Computer audio
            </label>
            <button onClick={start} disabled={!mic && !system} className="btn btn-primary">Start recording</button>
            <span className="text-muted">
              {system && "For computer audio, share your entire screen with system audio on. "}
              Ask everyone in the call before you record.
            </span>
          </>
        )}
        {uploading > 0 && <span role="status" className="text-muted">Sending recording…</span>}
        {err && <p role="alert" className="basis-full text-red-300">{err}</p>}
        {unsent.map((r, i) => (
          <div key={i} className="flex basis-full flex-wrap items-center gap-2">
            <span>{r.title} was not sent.</span>
            <button onClick={() => send(r, false)} className="btn btn-ghost">Send again</button>
            <button
              onClick={() => {
                const a = document.createElement("a");
                a.href = URL.createObjectURL(r.blob);
                a.download = `${r.title.replace(/[^\w .-]/g, "-")}.webm`;
                a.click();
                setTimeout(() => URL.revokeObjectURL(a.href), 60000);
              }}
              className="btn btn-ghost"
            >
              Save file
            </button>
            <button onClick={() => confirm("Discard this recording?") && setUnsent((l) => l.filter((x) => x !== r))} className="btn btn-quiet">
              Discard
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
