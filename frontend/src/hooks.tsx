import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, type ProvidersResponse } from "./api";

/**
 * Poll `fn` every `ms` while `active` returns true for the latest data, and every `idleMs` otherwise
 * (so work started elsewhere still shows up). `refresh()` fetches immediately and re-arms the fast
 * loop, so an action that starts new work (a check, a retry) is followed live without a reload.
 */
export function usePolling<T>(
  fn: () => Promise<T>,
  ms: number,
  active: (d: T | null) => boolean,
  deps: unknown[] = [],
  idleMs = 10000,
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const activeRef = useRef(active);
  activeRef.current = active;
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const gen = useRef(0); // bumps on unmount / deps change so stale ticks stop rescheduling
  const fast = useRef(0); // ticks left that poll fast even if data looks idle (job just queued)

  const fetchOnce = useCallback(async () => {
    try {
      const d = await fnRef.current();
      setData(d);
      setError(null);
      return d;
    } catch (e) {
      setError((e as Error).message);
      return null;
    }
  }, []);

  const tick = useCallback(async () => {
    const g = gen.current;
    clearTimeout(timer.current);
    const d = await fetchOnce();
    if (g !== gen.current) return;
    const busy = activeRef.current(d) || fast.current > 0;
    if (fast.current > 0) fast.current--;
    clearTimeout(timer.current);
    timer.current = setTimeout(tick, document.hidden ? Math.max(idleMs, ms) : busy ? ms : idleMs);
  }, [fetchOnce, ms, idleMs]);

  const refresh = useCallback(async () => {
    fast.current = 3; // the server may not report the new work as busy on the very first fetch
    await tick();
  }, [tick]);

  useEffect(() => {
    gen.current++;
    tick();
    const onVisible = () => !document.hidden && tick();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      gen.current++;
      clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", onVisible);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, refresh, setData };
}

const KEY = "factcheck.checkModel";
const EXTRACT_KEY = "factcheck.extractModel";

function readStored(key: string) {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

function writeStored(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}

interface ProvidersCtx {
  providers: ProvidersResponse | null;
  /** Model for claim checks: the viewer's last pick, else the server's `llm.default`. */
  checkModel: string;
  setCheckModel: (m: string) => void;
  /** Model for claim extraction of new jobs: the viewer's last pick, else the server's `llm.extraction`. */
  extractModel: string;
  setExtractModel: (m: string) => void;
  reload: () => void;
}

const Ctx = createContext<ProvidersCtx>({
  providers: null,
  checkModel: "",
  setCheckModel: () => {},
  extractModel: "",
  setExtractModel: () => {},
  reload: () => {},
});

export function ProvidersProvider({ children }: { children: ReactNode }) {
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [checkModel, setCheck] = useState<string>(() => readStored(KEY));
  const [extractModel, setExtract] = useState<string>(() => readStored(EXTRACT_KEY));
  const reload = useCallback(() => {
    api.providers().then(setProviders).catch(() => setProviders(null));
  }, []);
  useEffect(reload, [reload]);
  const setCheckModel = (m: string) => {
    setCheck(m);
    writeStored(KEY, m);
  };
  const setExtractModel = (m: string) => {
    setExtract(m);
    writeStored(EXTRACT_KEY, m);
  };
  return (
    <Ctx.Provider
      value={{
        providers,
        checkModel: checkModel || providers?.default || "",
        setCheckModel,
        extractModel: extractModel || providers?.extraction || "",
        setExtractModel,
        reload,
      }}
    >
      {children}
    </Ctx.Provider>
  );
}

export const useProviders = () => useContext(Ctx);
