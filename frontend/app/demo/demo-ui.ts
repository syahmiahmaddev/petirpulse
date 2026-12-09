"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { describeError } from "./demo-text";
export { API_DOWN, DEMO_OFF, RATE_LIMITED, describeError } from "./demo-text";

// Client-only hooks below; plain text helpers live in demo-text.ts so the
// server page can use them too.

export type ActionState =
  | { phase: "idle" }
  | { phase: "pending" }
  | { phase: "ok" }
  | { phase: "error"; message: string };

const IDLE: ActionState = { phase: "idle" };

export interface Action {
  state: ActionState;
  /** `true` while a request is in flight; buttons use it for `disabled`. */
  pending: boolean;
  /** Run `task`, tracking pending and error state, and resolving either way. */
  run: (task: () => Promise<unknown>) => Promise<void>;
}

/**
 * One in-flight request at a time for one button.
 *
 * The `busy` ref catches a double click that lands before React has re-rendered
 * the disabled button — the second click is dropped rather than fired twice
 * (which would, for example, fast-forward the clock twice).
 */
export function useAction(): Action {
  const [state, setState] = useState<ActionState>(IDLE);
  const busy = useRef(false);

  const run = useCallback(async (task: () => Promise<unknown>) => {
    if (busy.current) return;
    busy.current = true;
    setState({ phase: "pending" });
    try {
      await task();
      setState({ phase: "ok" });
    } catch (error) {
      setState({ phase: "error", message: describeError(error) });
    } finally {
      busy.current = false;
    }
  }, []);

  return { state, pending: state.phase === "pending", run };
}

// -- polling ----------------------------------------------------------------

export interface Polled<T> {
  data: T | null;
  error: string | null;
}

/**
 * Read-only polling for panels that mirror simulator state.
 *
 * Errors are reported but never thrown: a panel that loses the API keeps the
 * last known value and states the reason it may be stale, instead of blanking.
 */
export function usePolled<T>(
  load: (signal: AbortSignal) => Promise<T>,
  intervalMs: number,
): Polled<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The loader is a fresh closure on every render; keeping it in a ref means
  // the interval below is created once and never torn down by a re-render.
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    let disposed = false;
    let running = false;
    const controller = new AbortController();

    const run = async () => {
      if (disposed || running) return; // One request at a time.
      running = true;
      try {
        const value = await loadRef.current(controller.signal);
        if (disposed) return;
        setData(value);
        setError(null);
      } catch (caught) {
        if (disposed) return;
        setError(describeError(caught));
      } finally {
        running = false;
      }
    };

    void run();
    const handle = setInterval(() => void run(), intervalMs);

    return () => {
      disposed = true;
      clearInterval(handle);
      controller.abort();
    };
  }, [intervalMs]);

  return { data, error };
}
