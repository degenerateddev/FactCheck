import { useEffect, useRef, useState } from "react";
import { api, type ChatMessage } from "../api";

const STARTERS = [
  "Why did you reach this verdict?",
  "What would change your verdict?",
  "What did the speaker actually mean here?",
  "Which source is the strongest, and why?",
];

/** Follow-up conversation about one check, answered by the model that ran it. */
export default function CheckChat({ checkId, model }: { checkId: number; model: string }) {
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<string | null>(null); // user message awaiting a reply
  const [err, setErr] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.getChat(checkId).then(setMessages).catch((e) => setErr((e as Error).message));
  }, [checkId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [messages, pending]);

  const send = async (text: string) => {
    const msg = text.trim();
    if (!msg || pending) return;
    setErr(null);
    setPending(msg);
    setDraft("");
    try {
      setMessages(await api.sendChat(checkId, msg));
    } catch (e) {
      setErr((e as Error).message);
      setDraft(msg); // nothing was stored server-side, so let the user re-send
    } finally {
      setPending(null);
    }
  };

  const clear = async () => {
    await api.clearChat(checkId);
    setMessages([]);
  };

  const empty = messages !== null && messages.length === 0 && !pending;

  return (
    <div className="space-y-2 rounded-lg border border-line bg-surface p-2">
      <div className="flex items-center gap-2 text-xs text-muted">
        <span>
          Chat with <span className="font-medium text-ink">{model}</span> about this check
        </span>
        {messages && messages.length > 0 && (
          <button onClick={clear} disabled={!!pending} className="ml-auto text-faint hover:text-red-300 disabled:opacity-50">
            clear chat
          </button>
        )}
      </div>

      {messages === null && !err && <div className="text-xs text-faint">Loading…</div>}

      {empty && (
        <div className="flex flex-wrap gap-1.5">
          {STARTERS.map((q) => (
            <button
              key={q}
              onClick={() => send(q)}
              className="rounded-full border border-line px-2.5 py-1 text-xs text-muted hover:border-faint hover:text-ink"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {(messages?.length || pending) && (
        <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
          {messages?.map((m) => <Bubble key={m.id} role={m.role} content={m.content} />)}
          {pending && (
            <>
              <Bubble role="user" content={pending} />
              <div className="flex items-center gap-2 text-xs text-muted">
                <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-ink" />
                {model} is thinking…
              </div>
            </>
          )}
          <div ref={endRef} />
        </div>
      )}

      {err && <div className="rounded bg-red-400/10 p-1.5 text-xs text-red-300">{err}</div>}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(draft);
        }}
        className="flex gap-2"
      >
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(draft);
            }
          }}
          rows={1}
          aria-label="Message"
          title="Enter to send, Shift+Enter for a new line"
          placeholder="Ask about the verdict, the sources or the content"
          className="min-h-[2.25rem] field flex-1 resize-y"
        />
        <button
          type="submit"
          disabled={!draft.trim() || !!pending}
          className="btn btn-primary self-end"
        >
          Send
        </button>
      </form>
    </div>
  );
}

function Bubble({ role, content }: { role: ChatMessage["role"]; content: string }) {
  const user = role === "user";
  return (
    <div className={`flex ${user ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[85%] whitespace-pre-wrap break-words rounded-lg px-2.5 py-1.5 text-sm ${
          user ? "bg-accent/20 text-ink" : "bg-raised text-ink"
        }`}
      >
        {content}
      </div>
    </div>
  );
}
