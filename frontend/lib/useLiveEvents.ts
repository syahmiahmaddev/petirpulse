"use client";

/**
 * Live event hook for the three core WebSockets (TR-INT-06, FR-RK-07).
 *
 * One socket per channel, each with its own status, reconnecting with capped
 * exponential backoff. Frames are `{v: 1, type, data}` envelopes; anything else
 * is dropped rather than thrown, because a malformed frame from a half-deployed
 * backend must not take the page down.
 *
 * Events are merged into a **client store** (TDD §8: "server data through a fetch
 * hook with WebSocket updates merged into a client store") rather than kept as a
 * raw log: a page asks for the latest dose of CH-1, not for the last 500 frames.
 * The store keeps the newest value per key, so a burst of readings costs one
 * render, not one per frame.
 *
 * Every socket, timer and buffer is released on unmount, so a route change does
 * not leave three reconnection loops running.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import type {
  ByteCounter,
  DoseUpdate,
  Envelope,
  IssueSummary,
  LinkStatus,
  MaintenanceRecord,
  MessageKind,
  ReadingSummary,
  SensorStatus,
  SurgeClass,
  SurgeEventRecord,
  TrialStartedEvent,
  TypedEnvelope,
  VerdictReadyEvent,
  WorkOrder,
} from "./types";

import { wsUrl } from "./endpoints";

/** The configured WebSocket URL, for display; sockets use `wsUrl()`. */
export const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000";

/** Reconnect delays, in ms. The last value is the cap: never wait longer than 10 s. */
const BACKOFF_MS = [250, 500, 1_000, 2_000, 4_000, 8_000, 10_000];

export type Channel = "stream" | "issues" | "network";
export type ConnectionStatus = "connecting" | "open" | "closed";

export const ALL_CHANNELS: readonly Channel[] = ["stream", "issues", "network"];

/** How many readings to keep per asset. The chart only needs a recent window. */
const MAX_READINGS = 720;
/** How many surge events to keep in the client store. */
const MAX_SURGES = 200;

export interface ChannelState {
  status: ConnectionStatus;
  /** Frames received on this channel since mount; capped, newest last. */
  events: TypedEnvelope[];
  lastEvent: TypedEnvelope | null;
}

/**
 * The merged client store (TDD §8).
 *
 * Keyed by asset or sensor id so a late frame for one asset never overwrites
 * another. Everything is optional: a channel that has never delivered a frame
 * leaves its slice empty, and the UI says "nothing yet" rather than showing a
 * zero that would look like a measurement.
 */
export interface LiveStore {
  /** Latest reading summary per asset id. */
  readings: Record<string, ReadingSummary>;
  /** Readings per asset, oldest first — the chart's live tail. */
  readingHistory: Record<string, ReadingSummary[]>;
  /** Latest cumulative dose per asset id (FR-SG-04). */
  dose: Record<string, DoseUpdate>;
  /** Latest trust and reasons per sensor id, e.g. `CH-1:power_kw` (FR-SD-05). */
  sensors: Record<string, SensorStatus>;
  /** Recent surge events, newest first (FR-SG-07). */
  surges: SurgeEventRecord[];
  /** Ranked-list rows, keyed by issue id (FR-RK-07). */
  issues: Record<number, IssueSummary>;
  /** Work orders, keyed by id. */
  workOrders: Record<number, WorkOrder>;
  /** Latest link health per node id (FR-NET-03). */
  links: Record<string, LinkStatus>;
  /** Latest byte counters. */
  bytes: ByteCounter | null;
  /** Technician inspections saved since the page opened, newest first. */
  maintenance: MaintenanceRecord[];
  /** Issues with a trial in progress (TrialStarted without VerdictReady yet). */
  trialsRunning: Record<number, boolean>;
  /** The most recent VerdictReady frame. */
  lastVerdict: VerdictReadyEvent | null;
}

export interface LiveEvents {
  stream: ChannelState;
  issues: ChannelState;
  network: ChannelState;
  store: LiveStore;
  /** True when every subscribed channel is open. */
  allOpen: boolean;
  /** True when any subscribed channel is closed and retrying. */
  anyClosed: boolean;
}

function emptyChannel(): ChannelState {
  return { status: "connecting", events: [], lastEvent: null };
}

function emptyStore(): LiveStore {
  return {
    readings: {},
    readingHistory: {},
    dose: {},
    sensors: {},
    surges: [],
    issues: {},
    workOrders: {},
    links: {},
    bytes: null,
    maintenance: [],
    trialsRunning: {},
    lastVerdict: null,
  };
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

function parseChannel(name: string): Channel | null {
  if (name === "stream" || name === "issues" || name === "network") return name;
  return null;
}

const KNOWN_KINDS = new Set<string>([
  "reading_summary",
  "surge_event",
  "dose_update",
  "sensor_status",
  "issue_created",
  "issue_updated",
  "work_order_created",
  "work_order_updated",
  "link_status",
  "byte_counter",
  "work_order_delivered",
  "maintenance_recorded",
  "TrialStarted",
  "VerdictReady",
]);

/**
 * Normalise one frame's payload.
 *
 * `surge_event` is published with `by_alias=True`, so its class arrives as
 * `class` — a reserved word in TypeScript. It is renamed to `surge_class` here so
 * no consumer ever has to index a reserved name.
 */
function normalise(type: string, data: unknown): unknown {
  if (type !== "surge_event") return data;
  const raw = data as Record<string, unknown>;
  if (!("class" in raw)) return data;
  const { class: surgeClass, ...rest } = raw;
  return { ...rest, surge_class: surgeClass as SurgeClass };
}

/** Apply one frame to the store. Pure, so it is easy to reason about and test. */
function reduceStore(store: LiveStore, type: string, data: unknown): LiveStore {
  switch (type) {
    case "reading_summary": {
      const reading = data as ReadingSummary;
      const history = store.readingHistory[reading.asset_id] ?? [];
      // A resend of the same stamp replaces rather than appends, so the chart's
      // x-axis never gets a duplicate point.
      const deduped =
        history.length > 0 && history[history.length - 1].ts === reading.ts
          ? [...history.slice(0, -1), reading]
          : [...history, reading];
      return {
        ...store,
        readings: { ...store.readings, [reading.asset_id]: reading },
        readingHistory: {
          ...store.readingHistory,
          [reading.asset_id]:
            deduped.length > MAX_READINGS ? deduped.slice(deduped.length - MAX_READINGS) : deduped,
        },
      };
    }
    case "dose_update": {
      const dose = data as DoseUpdate;
      return { ...store, dose: { ...store.dose, [dose.asset_id]: dose } };
    }
    case "sensor_status": {
      const sensor = data as SensorStatus;
      return { ...store, sensors: { ...store.sensors, [sensor.sensor_id]: sensor } };
    }
    case "surge_event": {
      const surge = data as SurgeEventRecord;
      // Newest first, matching `GET /api/storm/surges`. The event id makes a
      // resend a no-op instead of a duplicate row.
      const without = store.surges.filter((event) => event.event_id !== surge.event_id);
      return { ...store, surges: [surge, ...without].slice(0, MAX_SURGES) };
    }
    case "issue_created":
    case "issue_updated": {
      const issue = data as IssueSummary;
      return { ...store, issues: { ...store.issues, [issue.id]: issue } };
    }
    case "maintenance_recorded": {
      const record = data as MaintenanceRecord;
      const without = store.maintenance.filter((row) => row.id !== record.id);
      return { ...store, maintenance: [record, ...without].slice(0, MAX_SURGES) };
    }
    case "TrialStarted": {
      const started = data as TrialStartedEvent;
      return { ...store, trialsRunning: { ...store.trialsRunning, [started.issue_id]: true } };
    }
    case "VerdictReady": {
      const ready = data as VerdictReadyEvent;
      const running = { ...store.trialsRunning };
      delete running[ready.issue_id];
      return { ...store, trialsRunning: running, lastVerdict: ready };
    }
    case "work_order_created":
    case "work_order_updated":
    case "work_order_delivered": {
      const order = data as WorkOrder;
      return { ...store, workOrders: { ...store.workOrders, [order.id]: order } };
    }
    case "link_status": {
      const link = data as LinkStatus;
      return { ...store, links: { ...store.links, [link.node_id]: link } };
    }
    case "byte_counter":
      return { ...store, bytes: data as ByteCounter };
    default:
      return store;
  }
}

export function useLiveEvents(channels: Channel[] = [...ALL_CHANNELS]): LiveEvents {
  const [channelsState, setChannelsState] = useState<Record<Channel, ChannelState>>({
    stream: emptyChannel(),
    issues: emptyChannel(),
    network: emptyChannel(),
  });
  const [store, setStore] = useState<LiveStore>(emptyStore);

  // Sockets and timers live in refs so the effect body never re-subscribes.
  const sockets = useRef<Partial<Record<Channel, WebSocket>>>({});
  const timers = useRef<Partial<Record<Channel, ReturnType<typeof setTimeout>>>>({});
  const attempts = useRef<Partial<Record<Channel, number>>>({});
  const closed = useRef(false);

  // Keyed on the sorted names, not the array identity: `useLiveEvents(["stream"])`
  // inline in a component would otherwise open a new socket on every render.
  const key = channelKey(channels);

  const push = useCallback((channel: Channel, envelope: Envelope<unknown>) => {
    const type = envelope.type;
    if (!KNOWN_KINDS.has(type)) return; // A frame from a newer backend: ignore it.
    const typed = { v: 1, type, data: normalise(type, envelope.data) } as TypedEnvelope;

    setChannelsState((previous) => {
      const current = previous[channel];
      const next = [...current.events, typed];
      return {
        ...previous,
        [channel]: {
          status: "open",
          lastEvent: typed,
          events: next.length > MAX_SURGES ? next.slice(next.length - MAX_SURGES) : next,
        },
      };
    });
    setStore((previous) => reduceStore(previous, type, typed.data));
  }, []);

  const setStatus = useCallback((channel: Channel, status: ConnectionStatus) => {
    setChannelsState((previous) => ({
      ...previous,
      [channel]: { ...previous[channel], status },
    }));
  }, []);

  useEffect(() => {
    closed.current = false;
    const active = key
      .split(",")
      .map(parseChannel)
      .filter((name): name is Channel => name !== null);

    const connect = (channel: Channel): void => {
      if (closed.current) return;
      setStatus(channel, "connecting");

      const socket = new WebSocket(`${wsUrl()}/ws/${channel}`);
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

  const states = activeChannels(channels).map((channel) => channelsState[channel]);
  return {
    stream: channelsState.stream,
    issues: channelsState.issues,
    network: channelsState.network,
    store,
    allOpen: states.length > 0 && states.every((state) => state.status === "open"),
    anyClosed: states.some((state) => state.status === "closed"),
  };
}

function activeChannels(channels: Channel[]): Channel[] {
  return channels.length > 0 ? channels : [...ALL_CHANNELS];
}

/**
 * Narrow one channel's last event to a specific kind.
 *
 * Returns `null` unless the most recent frame really is that kind — callers use
 * it instead of casting, which is where wrong-payload bugs hide.
 */
export function lastEventOf<K extends MessageKind>(
  state: ChannelState,
  kind: K,
): TypedEnvelope<K>["data"] | null {
  const envelope = state.lastEvent;
  if (envelope === null || envelope.type !== kind) return null;
  return envelope.data as TypedEnvelope<K>["data"];
}
