"use client";

/**
 * Live event hook for the three core websockets (TR-INT-06).
 *
 * One socket per channel, each with its own status, reconnecting with capped
 * exponential backoff. Frames are `{v: 1, type, data}` envelopes; anything else
 * is dropped rather than thrown, because a malformed frame from a half-deployed
 * backend must not take the page down.
 *
 * Every socket, timer and buffer is released on unmount, so a route change does
 * not leave three reconnection loops running.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import type { Envelope, MessageKind, MessagePayloads, TypedEnvelope } from "./types";

export const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000";

/** Reconnect delays, in ms. The last value is the cap: never wait longer than 10 s. */
const BACKOFF_MS = [250, 500, 1_000, 2_000, 4_000, 8_000, 10_000];

export type Channel = "stream" | "issues" | "network";
export type ConnectionStatus = "connecting" | "open" | "closed";

export const ALL_CHANNELS: readonly Channel[] = ["stream", "issues", "network"];

export interface ChannelState<K extends MessageKind = MessageKind> {
  status: ConnectionStatus;
  lastEvent: TypedEnvelope<K> | null;
  events: TypedEnvelope<K>[];
}

export interface LiveEvents {
  stream: ChannelState;
  issues: ChannelState;
  network: ChannelState;
}

/** How many events to keep per channel. The UI only needs the recent tail. */
const MAX_EVENTS = 500;

function emptyState(): ChannelState {
  return { status: "connecting", lastEvent: null, events: [] };
}

function isEnvelope(value: unknown): value is Envelope<unknown> {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Partial<Envelope<unknown>>;
  return candidate.v === 1 && typeof candidate.type === "string" && "data" in candidate;
}

/** Derive a stable dependency key, so a fresh array literal does not resubscribe. */
function channelKey(channels: Channel[]): string {
  return [...channels].sort().join(",");
}

function withoutKindMarker(name: string): Channel | null {
  if (name === "stream" || name === "issues" || name === "network") return name;
  return null;
}

export function useLiveEvents(channels: Channel[] = [...ALL_CHANNELS]): LiveEvents {
  const [state, setState] = useState<LiveEvents>({
    stream: emptyState(),
    issues: emptyState(),
    network: emptyState(),
  });

  // Sockets and timers live in refs so the effect body never re-subscribes.
  const sockets = useRef<Partial<Record<Channel, WebSocket>>>({});
  const timers = useRef<Partial<Record<Channel, ReturnType<typeof setTimeout>>>>({});
  const attempts = useRef<Partial<Record<Channel, number>>>({});
  const closed = useRef(false);

  // Keyed on the sorted names, not the array identity: `useLiveEvents(["stream"])`
  // inline in a component would otherwise open a new socket on every render.
  const key = channelKey(channels);

  const push = useCallback((channel: Channel, envelope: Envelope<unknown>) => {
    setState((previous) => {
      const current = previous[channel];
      const next = [...current.events, envelope as TypedEnvelope];
      return {
        ...previous,
        [channel]: {
          status: "open",
          lastEvent: envelope as TypedEnvelope,
          events: next.length > MAX_EVENTS ? next.slice(next.length - MAX_EVENTS) : next,
        },
      };
    });
  }, []);

  const setStatus = useCallback((channel: Channel, status: ConnectionStatus) => {
    setState((previous) => ({ ...previous, [channel]: { ...previous[channel], status } }));
  }, []);

  useEffect(() => {
    closed.current = false;
    const active = key
      .split(",")
      .map(withoutKindMarker)
      .filter((name): name is Channel => name !== null);

    const connect = (channel: Channel): void => {
      if (closed.current) return;
      setStatus(channel, "connecting");

      const socket = new WebSocket(`${WS_URL}/ws/${channel}`);
      sockets.current[channel] = socket;

      socket.onopen = () => {
        attempts.current[channel] = 0;
        setStatus(channel, "open");
      };

      socket.onmessage = (event: MessageEvent<string>) => {
        let parsed: unknown;
        try {
          parsed = JSON.parse(event.data);
        } catch {
          return; // A non-JSON frame is not ours; ignore it.
        }
        if (isEnvelope(parsed)) push(channel, parsed);
      };

      socket.onclose = () => {
        if (closed.current) return;
        setStatus(channel, "closed");
        const attempt = attempts.current[channel] ?? 0;
        const delay = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
        attempts.current[channel] = attempt + 1;
        timers.current[channel] = setTimeout(() => connect(channel), delay);
      };

      socket.onerror = () => {
        // `onclose` always follows, and the backoff is scheduled there. Closing
        // here as well would schedule two reconnects for one failure.
      };
    };

    for (const channel of active) connect(channel);

    return () => {
      closed.current = true;
      for (const channel of active) {
        const timer = timers.current[channel];
        if (timer !== undefined) clearTimeout(timer);
        const socket = sockets.current[channel];
        if (socket !== undefined) {
          // Drop the handlers first: closing must not schedule a reconnect.
          socket.onclose = null;
          socket.onerror = null;
          socket.onmessage = null;
          socket.close();
        }
      }
      sockets.current = {};
      timers.current = {};
    };
  }, [key, push, setStatus]);

  return state;
}

/**
 * Narrow one channel's last event to a specific kind.
 *
 * Returns `null` unless the most recent frame really is that kind — callers use
 * it instead of casting, which is where wrong-payload bugs hide.
 */
export function useLastEventOf<K extends MessageKind>(
  state: ChannelState,
  kind: K,
): MessagePayloads[K] | null {
  const envelope = state.lastEvent;
  if (envelope === null || envelope.type !== kind) return null;
  return envelope.data as MessagePayloads[K];
}
