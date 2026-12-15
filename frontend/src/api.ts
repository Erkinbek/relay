import { useEffect, useRef, useState } from 'react';

export type Status = 'starting' | 'running' | 'stopped' | 'error';
export type BotRow = { id: string; name: string; status: Status; last_error: string | null; telegram_id?: string | null };
export type OverviewBot = BotRow & { users: number; messages: number; pts: number | null; cursor_updated_at: string | null; gaps: number };
export type Overview = {
  totals: { messages: number; active_users: number; gaps: number; bots: number; running: number };
  bots: OverviewBot[];
  activity: { hour: string; inn: number; out: number }[];
};
export type Conversation = {
  bot_id: string; bot_name: string; user_id: string; username: string | null; first_name: string | null; last_name: string | null;
  preview: string | null; last_message_at: string; last_direction: 'in' | 'out' | null; last_sender: string | null;
  last_media_json: string | null;
};
export type Message = {
  id: number; user_id: string; message_id: string; text: string | null; received_at: string;
  direction: 'in' | 'out' | null; media_type: string | null; sender: string | null; media_json: string | null;
};
export type Profile = {
  user_id: string; username: string | null; first_name: string | null; last_name: string | null;
  messages: number; first_seen: string | null; last_seen: string | null;
  bots: { bot_id: string; bot_name: string; messages: number }[];
};
export type RelayEvent = {
  source: 'message' | 'update' | 'gap'; id: number; bot_id: string; bot_name: string; kind: string; at: string;
  user_id: string | null; user_name: string | null; username: string | null; text: string | null;
  payload_json: string | null; message_id: string | null; media_type: string | null; media_json: string | null;
};
export type Health = { status: Status; last_error: string | null; pts: number | null; cursor_updated_at: string | null; gaps: number };
export type Gap = { id: number; scope: string; from_pts: number | null; to_pts: number | null; started_at: string; reason: string; recovered: number };

export async function request<T>(key: string, path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch('/api' + path, {
    ...options,
    headers: { Authorization: 'Bearer ' + key, ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw Error(typeof payload?.detail === 'string' ? payload.detail : 'API xatosi (' + response.status + ')');
  }
  return payload as T;
}

/** Loads now, then again every `ms` until the inputs change or the view goes away. */
export function usePolling<T>(load: ((signal: AbortSignal) => Promise<T>) | null, deps: unknown[], ms = 4000) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  const loader = useRef(load);
  loader.current = load;
  useEffect(() => {
    if (!loader.current) { setData(undefined); return; }
    const controller = new AbortController();
    let timer: number | undefined;
    async function run() {
      try {
        const next = await loader.current!(controller.signal);
        if (!controller.signal.aborted) { setData(next); setError(''); }
      } catch (cause) {
        if (!controller.signal.aborted) setError((cause as Error).message);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(run, ms);
      }
    }
    void run();
    return () => { controller.abort(); window.clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick, Boolean(load)]);
  return { data, error, reload: () => setTick(value => value + 1) };
}
