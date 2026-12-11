import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError, isUnreachable } from "../lib/api";
import type { AgentMessage, EventRecord, Overview } from "../lib/types";
import { notify } from "./ui";

interface WorkspaceValue {
  projectId: string;
  overview: Overview | null;
  loading: boolean;
  error: string | null;
  offline: boolean;
  connected: boolean;
  lastEvent: EventRecord | null;
  pulse: number;
  liveMessages: AgentMessage[];
  stages: Record<string, "pending" | "running" | "done">;
  refresh: (quiet?: boolean) => Promise<void>;
  mutate: <T>(action: () => Promise<T>, success?: string) => Promise<T | null>;
}

const WorkspaceContext = createContext<WorkspaceValue | null>(null);

export function WorkspaceProvider({ projectId, children }: { projectId: string; children: ReactNode }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [connected, setConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<EventRecord | null>(null);
  const [pulse, setPulse] = useState(0);
  const [liveMessages, setLiveMessages] = useState<AgentMessage[]>([]);
  const [stages, setStages] = useState<Record<string, "pending" | "running" | "done">>({});
  const socketRef = useRef<WebSocket | null>(null);
  const retryRef = useRef(0);
  const debounceRef = useRef<number | null>(null);

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      try {
        const data = await api.overview(projectId);
        setOverview(data);
        setError(null);
        setOffline(false);
      } catch (caught) {
        const message = caught instanceof ApiError ? caught.detail : "Unable to load this project.";
        setError(message);
        setOffline(isUnreachable(caught));
      } finally {
        setLoading(false);
      }
    },
    [projectId],
  );

  const scheduleRefresh = useCallback(() => {
    if (debounceRef.current) window.clearTimeout(debounceRef.current);
    debounceRef.current = window.setTimeout(() => {
      void load(true);
    }, 320);
  }, [load]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    let disposed = false;
    let heartbeat: number | null = null;

    const connect = () => {
      if (disposed) return;
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      const socket = new WebSocket(`${protocol}://${window.location.host}/ws/projects/${projectId}`);
      socketRef.current = socket;

      socket.onopen = () => {
        retryRef.current = 0;
        setConnected(true);
        heartbeat = window.setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) socket.send("ping");
        }, 20_000);
      };

      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as {
            type: string;
            event?: EventRecord;
            message?: AgentMessage;
            agent?: string;
            status?: "pending" | "running" | "done";
          };
          if (message.type === "event" && message.event) {
            setLastEvent(message.event);
            setPulse((value) => value + 1);
            scheduleRefresh();
          }
          if (message.type === "agent_message" && message.message) {
            const incoming = message.message;
            setLiveMessages((current) =>
              current.some((item) => item.id === incoming.id) ? current : [...current.slice(-120), incoming],
            );
            setPulse((value) => value + 1);
          }
          if (message.type === "agent_stage" && message.agent && message.status) {
            setStages((current) => ({ ...current, [message.agent as string]: message.status as "running" }));
          }
          if (message.type === "run_started") {
            setLiveMessages([]);
            setStages({});
            setPulse((value) => value + 1);
            scheduleRefresh();
          }
          if (message.type === "run_completed") {
            setPulse((value) => value + 1);
            scheduleRefresh();
          }
        } catch {
          /* malformed frames are ignored */
        }
      };

      socket.onclose = () => {
        setConnected(false);
        if (heartbeat) window.clearInterval(heartbeat);
        if (disposed) return;
        retryRef.current = Math.min(retryRef.current + 1, 6);
        window.setTimeout(connect, Math.min(1000 * 2 ** (retryRef.current - 1), 12_000));
      };

      socket.onerror = () => socket.close();
    };

    connect();
    return () => {
      disposed = true;
      if (heartbeat) window.clearInterval(heartbeat);
      socketRef.current?.close();
    };
  }, [projectId, scheduleRefresh]);

  const mutate = useCallback(
    async <T,>(action: () => Promise<T>, success?: string): Promise<T | null> => {
      try {
        const result = await action();
        if (success) notify.success(success);
        await load(true);
        return result;
      } catch (caught) {
        const message = caught instanceof ApiError ? caught.detail : "The operation failed.";
        notify.error("Operation rejected", message);
        return null;
      }
    },
    [load],
  );

  const value = useMemo<WorkspaceValue>(
    () => ({
      projectId,
      overview,
      loading,
      error,
      offline,
      connected,
      lastEvent,
      pulse,
      liveMessages,
      stages,
      refresh: load,
      mutate,
    }),
    [projectId, overview, loading, error, offline, connected, lastEvent, pulse, liveMessages, stages, load, mutate],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return value;
}
