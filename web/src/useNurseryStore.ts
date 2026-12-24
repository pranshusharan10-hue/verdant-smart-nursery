import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  buildWsUrl,
  getAlerts,
  getCommand,
  getDemoStatus,
  getHealth,
  getZoneCommands,
  getZoneHistory,
  getZones,
  postZoneCommand,
  restoreDemo,
  startDemo,
} from "./api";
import { compareZones } from "./format";
import type {
  AlertEvent,
  CommandRecord,
  CommandRequestBody,
  DemoStatus,
  HealthResponse,
  TelemetryReading,
  WsConnectionState,
  WsEnvelope,
  ZoneSnapshot,
} from "./types";

const MAX_HISTORY_POINTS = 120;
const MAX_ALERTS = 200;
const MAX_COMMANDS = 100;
const DEFAULT_STALE_AFTER = 6.0;

export interface ActionFeedback {
  id: number;
  zone: string;
  action: string;
  tone: "pending" | "success" | "warning" | "error";
  message: string;
}

function mergeHistory(
  existing: TelemetryReading[],
  incoming: TelemetryReading[],
  maxPoints = MAX_HISTORY_POINTS,
): TelemetryReading[] {
  const byId = new Map<number, TelemetryReading>();
  for (const row of existing) byId.set(row.id, row);
  for (const row of incoming) byId.set(row.id, row);
  const sorted = Array.from(byId.values()).sort((a, b) => a.id - b.id);
  return sorted.length > maxPoints ? sorted.slice(sorted.length - maxPoints) : sorted;
}

function mergeAlerts(existing: AlertEvent[], incoming: AlertEvent[]): AlertEvent[] {
  const byId = new Map<number, AlertEvent>();
  for (const item of existing) byId.set(item.id, item);
  for (const item of incoming) byId.set(item.id, item);
  const sorted = Array.from(byId.values()).sort((a, b) => b.id - a.id);
  return sorted.length > MAX_ALERTS ? sorted.slice(0, MAX_ALERTS) : sorted;
}

function mergeCommands(existing: CommandRecord[], incoming: CommandRecord[]): CommandRecord[] {
  const byId = new Map<string, CommandRecord>();
  for (const cmd of existing) byId.set(cmd.command_id, cmd);
  for (const cmd of incoming) {
    const prev = byId.get(cmd.command_id);
    if (prev && prev.status !== "pending" && cmd.status === "pending") {
      // Never regress a finalized status back to pending.
      byId.set(cmd.command_id, {
        ...prev,
        duplicate_count: Math.max(prev.duplicate_count, cmd.duplicate_count),
      });
    } else {
      byId.set(cmd.command_id, cmd);
    }
  }
  const sorted = Array.from(byId.values()).sort(
    (a, b) => Date.parse(b.issued_at) - Date.parse(a.issued_at),
  );
  return sorted.length > MAX_COMMANDS ? sorted.slice(0, MAX_COMMANDS) : sorted;
}

export function useNurseryStore() {
  const [zones, setZones] = useState<Record<string, ZoneSnapshot>>({});
  const [history, setHistory] = useState<Record<string, TelemetryReading[]>>({});
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [commands, setCommands] = useState<CommandRecord[]>([]);
  const [demoStatus, setDemoStatus] = useState<DemoStatus | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [staleAfterSeconds, setStaleAfterSeconds] = useState<number>(DEFAULT_STALE_AFTER);
  const [wsState, setWsState] = useState<WsConnectionState>("connecting");
  const [connectionKey, setConnectionKey] = useState(0);
  const [reconnectAttempt, setReconnectAttempt] = useState(0);
  const [mqttConnected, setMqttConnected] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastSyncedAt, setLastSyncedAt] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [inFlightActions, setInFlightActions] = useState<Record<string, boolean>>({});
  const [feedback, setFeedback] = useState<ActionFeedback | null>(null);

  const latestTelemetryIdRef = useRef(0);
  const latestAlertIdRef = useRef(0);
  const feedbackSeqRef = useRef(0);
  const pollTimersRef = useRef(new Map<string, number>());
  const completedRef = useRef(new Set<string>());
  const mountedRef = useRef(true);

  const setBanner = useCallback(
    (zone: string, action: string, tone: ActionFeedback["tone"], message: string) => {
      if (!mountedRef.current) return;
      feedbackSeqRef.current += 1;
      setFeedback({ id: feedbackSeqRef.current, zone, action, tone, message });
    },
    [],
  );

  // Acknowledgements and fallback GETs can race each other and the original
  // HTTP 202. Keep completion separate from visible (dismissible) feedback.
  const reportCompletion = useCallback((cmd: CommandRecord) => {
    if (cmd.status === "pending") return;
    const id = cmd.command_id;
    const completed = completedRef.current;
    if (completed.has(id)) return;
    completed.add(id);
    if (completed.size > MAX_COMMANDS) {
      const oldest = completed.values().next();
      if (!oldest.done) completed.delete(oldest.value);
    }
    const timer = pollTimersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      pollTimersRef.current.delete(id);
    }

    if (cmd.status === "applied") {
      setBanner(cmd.zone, cmd.action, "success", `Applied on ${cmd.zone}: ${cmd.reason ?? cmd.action}`);
    } else if (cmd.status === "rejected") {
      setBanner(cmd.zone, cmd.action, "warning", `Rejected on ${cmd.zone}: ${cmd.reason ?? "rejected"}`);
    } else if (cmd.status === "expired" || cmd.status === "failed") {
      setBanner(cmd.zone, cmd.action, "error", `${cmd.status.toUpperCase()} on ${cmd.zone}: ${cmd.reason ?? cmd.action}`);
    }
  }, [setBanner]);

  const applyZoneSnapshotList = useCallback((list: ZoneSnapshot[]) => {
    setZones((prev) => {
      const next = { ...prev };
      for (const item of list) {
        const existing = next[item.zone];
        if (!existing || item.latest.id >= existing.latest.id) {
          next[item.zone] = item;
        }
        if (item.latest.id > latestTelemetryIdRef.current) {
          latestTelemetryIdRef.current = item.latest.id;
        }
      }
      return next;
    });
  }, []);

  const hydrateAll = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const [healthRes, zonesRes, alertsRes, demoRes] = await Promise.all([
          getHealth(signal).catch(() => null),
          getZones(signal),
          getAlerts({ limit: 150 }, signal),
          getDemoStatus(signal).catch(() => null),
        ]);
        if (!mountedRef.current || signal?.aborted) return;

        if (demoRes) setDemoStatus(demoRes);
        if (healthRes) {
          setHealth(healthRes);
          setMqttConnected(healthRes.mqtt_connected);
          if (healthRes.stale_after_seconds > 0) {
            setStaleAfterSeconds(healthRes.stale_after_seconds);
          }
        }
        if (zonesRes.stale_after_seconds > 0) {
          setStaleAfterSeconds(zonesRes.stale_after_seconds);
        }
        applyZoneSnapshotList(zonesRes.zones);
        setAlerts((prev) => mergeAlerts(prev, alertsRes.items));
        for (const a of alertsRes.items) {
          if (a.id > latestAlertIdRef.current) latestAlertIdRef.current = a.id;
        }

        const zoneNames = zonesRes.zones.map((z) => z.zone);
        const [histResults, cmdResults] = await Promise.all([
          Promise.all(
            zoneNames.map((z) =>
              getZoneHistory(z, MAX_HISTORY_POINTS, signal).catch(() => null),
            ),
          ),
          Promise.all(
            zoneNames.map((z) => getZoneCommands(z, 30, signal).catch(() => null)),
          ),
        ]);
        if (!mountedRef.current || signal?.aborted) return;

        setHistory((prev) => {
          const next = { ...prev };
          for (const res of histResults) {
            if (!res) continue;
            next[res.zone] = mergeHistory(next[res.zone] ?? [], res.items);
            for (const row of res.items) {
              if (row.id > latestTelemetryIdRef.current) {
                latestTelemetryIdRef.current = row.id;
              }
            }
          }
          return next;
        });

        const allCmds: CommandRecord[] = [];
        for (const res of cmdResults) {
          if (res) allCmds.push(...res.items);
        }
        if (allCmds.length > 0) {
          setCommands((prev) => mergeCommands(prev, allCmds));
        }

        setLastSyncedAt(new Date().toISOString());
        setError(null);
      } catch (err) {
        if (!mountedRef.current || signal?.aborted) return;
        const msg = err instanceof Error ? err.message : "Unable to load nursery telemetry";
        setError(msg);
      } finally {
        if (mountedRef.current && !signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [applyZoneSnapshotList],
  );

  const loadZoneHistory = useCallback(
    async (zone: string, limit: number, signal?: AbortSignal) => {
      const res = await getZoneHistory(zone, limit, signal);
      if (!mountedRef.current || signal?.aborted) return res;
      if (limit <= MAX_HISTORY_POINTS) {
        setHistory((prev) => ({
          ...prev,
          [zone]: mergeHistory(prev[zone] ?? [], res.items),
        }));
      }
      return res;
    },
    [],
  );

  const refreshHealth = useCallback(async () => {
    try {
      const h = await getHealth();
      if (!mountedRef.current) return;
      setHealth(h);
      setMqttConnected(h.mqtt_connected);
    } catch {
      if (!mountedRef.current) return;
      setHealth(null);
    }
  }, []);

  // Periodic clock tick so stale indicators flip accurately without waiting for new telemetry.
  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  // Periodic lightweight health refresh (every 10s).
  useEffect(() => {
    const id = window.setInterval(() => {
      void refreshHealth();
    }, 10000);
    return () => window.clearInterval(id);
  }, [refreshHealth]);

  // Initial REST hydration + reconnectable WebSocket subscription with strict cleanup.
  useEffect(() => {
    mountedRef.current = true;
    const ac = new AbortController();
    void hydrateAll(ac.signal);

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempt = 0;
    let closedByEffect = false;
    let snapshotAlertId = 0;

    const handleEnvelope = (env: WsEnvelope) => {
      if (!mountedRef.current) return;
      const nowIso = new Date().toISOString();

      if (env.type === "snapshot") {
        const d = env.data;
        if (typeof d.mqtt_connected === "boolean") setMqttConnected(d.mqtt_connected);
        if (typeof d.stale_after_seconds === "number" && d.stale_after_seconds > 0) {
          setStaleAfterSeconds(d.stale_after_seconds);
        }
        if (typeof d.latest_telemetry_id === "number" && d.latest_telemetry_id > latestTelemetryIdRef.current) {
          latestTelemetryIdRef.current = d.latest_telemetry_id;
        }
        if (typeof d.latest_alert_id === "number") snapshotAlertId = d.latest_alert_id;
        if (typeof d.latest_alert_id === "number" && d.latest_alert_id > latestAlertIdRef.current) {
          latestAlertIdRef.current = d.latest_alert_id;
        }
        if (Array.isArray(d.zones)) {
          applyZoneSnapshotList(d.zones as ZoneSnapshot[]);
        }
        setLastSyncedAt(nowIso);
        setError(null);
        setLoading(false);
        return;
      }

      if (env.type === "telemetry") {
        const row = env.data as unknown as TelemetryReading;
        if (!row || typeof row.id !== "number" || typeof row.zone !== "string") return;
        if (row.id > latestTelemetryIdRef.current) latestTelemetryIdRef.current = row.id;

        setHistory((prev) => ({
          ...prev,
          [row.zone]: mergeHistory(prev[row.zone] ?? [], [row]),
        }));
        setZones((prev) => {
          const existing = prev[row.zone];
          if (existing && row.id < existing.latest.id) return prev;
          const nextZone: ZoneSnapshot = {
            device_id: row.device_id,
            zone: row.zone,
            last_seen_at: row.received_at || nowIso,
            age_seconds: 0,
            stale: false,
            active_alerts: existing?.active_alerts ?? [],
            latest: row,
          };
          return { ...prev, [row.zone]: nextZone };
        });
        setLastSyncedAt(nowIso);
        return;
      }

      if (env.type === "alert") {
        const alert = env.data as unknown as AlertEvent;
        if (!alert || typeof alert.id !== "number") return;
        if (alert.id > latestAlertIdRef.current) latestAlertIdRef.current = alert.id;
        setAlerts((prev) => mergeAlerts(prev, [alert]));
        // Replayed transitions belong in history, but the snapshot already includes their result.
        if (alert.id <= snapshotAlertId) return;
        if (alert.state === "active" || alert.state === "cleared") {
          setZones((prev) => {
            const z = prev[alert.zone];
            if (!z) return prev;
            const filtered = z.active_alerts.filter((a) => a.alert_type !== alert.alert_type);
            const active_alerts =
              alert.state === "active"
                ? [
                    ...filtered,
                    {
                      id: alert.id,
                      alert_type: alert.alert_type,
                      severity: alert.severity,
                      message: alert.message,
                      details: alert.details,
                      recorded_at: alert.recorded_at,
                    },
                  ]
                : filtered;
            return { ...prev, [alert.zone]: { ...z, active_alerts } };
          });
        }
        setLastSyncedAt(nowIso);
        return;
      }

      if (env.type === "command") {
        const cmd = env.data as unknown as CommandRecord;
        if (!cmd || typeof cmd.command_id !== "string") return;
        setCommands((prev) => mergeCommands(prev, [cmd]));
        reportCompletion(cmd);
        setLastSyncedAt(nowIso);
        return;
      }

      if (env.type === "demo") {
        const d = env.data as unknown as DemoStatus;
        if (d && typeof d.status === "string" && Array.isArray(d.steps)) {
          setDemoStatus(d);
        }
        setLastSyncedAt(nowIso);
        return;
      }

      if (env.type === "status") {
        if (typeof env.data.mqtt_connected === "boolean") {
          setMqttConnected(env.data.mqtt_connected);
        }
        setLastSyncedAt(nowIso);
        return;
      }

      if (env.type === "heartbeat") {
        if (typeof env.data.mqtt_connected === "boolean") {
          setMqttConnected(env.data.mqtt_connected);
        }
        setLastSyncedAt(nowIso);
      }
    };

    const connect = () => {
      if (closedByEffect) return;
      setWsState(attempt === 0 ? "connecting" : "reconnecting");
      setReconnectAttempt(attempt);
      const url = buildWsUrl({
        sinceTelemetryId: latestTelemetryIdRef.current,
        sinceAlertId: latestAlertIdRef.current,
      });
      try {
        ws = new WebSocket(url);
      } catch {
        scheduleReconnect();
        return;
      }

      ws.onopen = () => {
        if (closedByEffect) {
          ws?.close();
          return;
        }
        if (attempt > 0) void hydrateAll(ac.signal);
        attempt = 0;
        setReconnectAttempt(0);
        setWsState("live");
      };

      ws.onmessage = (event) => {
        if (closedByEffect) return;
        try {
          const parsed = JSON.parse(String(event.data)) as WsEnvelope;
          handleEnvelope(parsed);
        } catch {
          // Ignore malformed frame safely.
        }
      };

      ws.onerror = () => {
        // onclose handles reconnect.
      };

      ws.onclose = () => {
        if (closedByEffect) return;
        scheduleReconnect();
      };
    };

    const scheduleReconnect = () => {
      if (closedByEffect || reconnectTimer !== null) return;
      attempt += 1;
      setReconnectAttempt(attempt);
      setWsState(attempt >= 4 ? "offline" : "reconnecting");
      const delayMs = Math.min(15000, 1000 * 2 ** Math.min(attempt - 1, 4));
      reconnectTimer = window.setTimeout(() => {
        reconnectTimer = null;
        connect();
      }, delayMs);
    };

    connect();

    const timers = pollTimersRef.current;
    return () => {
      closedByEffect = true;
      mountedRef.current = false;
      ac.abort();
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      timers.forEach((t) => window.clearTimeout(t));
      timers.clear();
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onerror = null;
        ws.onclose = null;
        ws.close();
      }
    };
  }, [applyZoneSnapshotList, hydrateAll, reportCompletion, connectionKey]);

  const pollCommandFallback = useCallback(
    (zone: string, commandId: string, triesLeft: number) => {
      if (!mountedRef.current || triesLeft <= 0 || completedRef.current.has(commandId)) return;
      const timer = window.setTimeout(async () => {
        pollTimersRef.current.delete(commandId);
        if (!mountedRef.current) return;
        try {
          const rec = await getCommand(zone, commandId);
          if (!mountedRef.current) return;
          setCommands((prev) => mergeCommands(prev, [rec]));
          if (rec.status === "pending") {
            pollCommandFallback(zone, commandId, triesLeft - 1);
          } else {
            reportCompletion(rec);
          }
        } catch {
          pollCommandFallback(zone, commandId, triesLeft - 1);
        }
      }, 1200);
      pollTimersRef.current.set(commandId, timer);
    },
    [reportCompletion],
  );

  const sendCommand = useCallback(
    async (zone: string, body: CommandRequestBody, keySuffix: string = body.action): Promise<CommandRecord | null> => {
      const flightKey = `${zone}:${keySuffix}`;
      setInFlightActions((prev) => ({ ...prev, [flightKey]: true }));
      setBanner(zone, body.action, "pending", `Sending ${body.action} to ${zone}…`);
      try {
        const rec = await postZoneCommand(zone, body);
        if (!mountedRef.current) return null;
        setCommands((prev) => mergeCommands(prev, [rec]));
        if (rec.duplicate) {
          setBanner(zone, body.action, "warning", `Duplicate command ignored (${rec.status})`);
        } else if (rec.status === "pending" && !completedRef.current.has(rec.command_id)) {
          setBanner(zone, body.action, "pending", `Pending device ack for ${body.action} on ${zone}…`);
          pollCommandFallback(zone, rec.command_id, Math.ceil((body.ttl_seconds ?? 60) / 1.2) + 3);
        }
        return rec;
      } catch (err) {
        if (!mountedRef.current) return null;
        const msg =
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : "Command request failed";
        setBanner(zone, body.action, "error", `Failed on ${zone}: ${msg}`);
        return null;
      } finally {
        if (mountedRef.current) {
          setInFlightActions((prev) => {
            const next = { ...prev };
            delete next[flightKey];
            return next;
          });
        }
      }
    },
    [pollCommandFallback, setBanner],
  );

  // Derive sorted zone list with live client-side stale evaluation.
  const zoneList: ZoneSnapshot[] = Object.values(zones)
    .sort((a, b) => compareZones(a.zone, b.zone))
    .map((z) => {
      const parsedMs = Date.parse(z.last_seen_at);
      const ageSeconds = Number.isNaN(parsedMs) ? z.age_seconds : Math.max(0, (nowMs - parsedMs) / 1000);
      const stale = ageSeconds > staleAfterSeconds;
      return { ...z, age_seconds: ageSeconds, stale };
    });

  const activeAlertCount = zoneList.reduce((acc, z) => {
    const types = new Set(z.active_alerts.map((a) => a.alert_type));
    if (z.stale) types.add("stale");
    return acc + types.size;
  }, 0);

  const handleStartDemo = useCallback(async () => {
    setBanner("tomato", "demo_start", "pending", "Starting guided failure demo on Tomato…");
    try {
      const res = await startDemo();
      if (!mountedRef.current) return null;
      setDemoStatus(res);
      return res;
    } catch (err) {
      if (!mountedRef.current) return null;
      const msg = err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Failed to start demo";
      setBanner("tomato", "demo_start", "error", `Demo start failed: ${msg}`);
      return null;
    }
  }, [setBanner]);

  const handleRestoreDemo = useCallback(async () => {
    setBanner("tomato", "demo_restore", "pending", "Restoring Tomato to original settings…");
    try {
      const res = await restoreDemo();
      if (!mountedRef.current) return null;
      setDemoStatus(res);
      return res;
    } catch (err) {
      if (!mountedRef.current) return null;
      const msg = err instanceof ApiError ? err.message : err instanceof Error ? err.message : "Failed to restore demo";
      setBanner("tomato", "demo_restore", "error", `Restore failed: ${msg}`);
      return null;
    }
  }, [setBanner]);

  return {
    zones: zoneList,
    zonesByName: Object.fromEntries(zoneList.map((z) => [z.zone, z])),
    history,
    alerts,
    commands,
    demoStatus,
    health,
    staleAfterSeconds,
    wsState,
    reconnectAttempt,
    mqttConnected,
    loading,
    error,
    lastSyncedAt,
    inFlightActions,
    feedback,
    clearFeedback: () => setFeedback(null),
    activeAlertCount,
    reconnect: () => setConnectionKey(key => key + 1),
    retry: () => {
      setLoading(true);
      void hydrateAll();
    },
    loadZoneHistory,
    sendCommand,
    startDemo: handleStartDemo,
    restoreDemo: handleRestoreDemo,
    maxHistoryPoints: MAX_HISTORY_POINTS,
  };
}
