import { useEffect, useState } from 'react';

type Status = {
  state: 'idle' | 'running' | 'paused' | 'complete' | 'error';
  next_id?: number;
  upper_id?: number;
  added_messages?: number;
  added_users?: number;
  retry_at?: number;
  error?: string;
};

type Props = {
  active: boolean;
  load(signal: AbortSignal): Promise<Status>;
  start(): Promise<Status>;
  pause(): Promise<Status>;
};

export function HistoryRestore({ active, load, start, pause }: Props) {
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  useEffect(() => {
    if (pending) return;
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const result = await load(controller.signal);
        if (!controller.signal.aborted) {
          setStatus(result);
          setError('');
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError((cause as Error).message);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 4000);
      }
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [load, pending]);

  async function change(action: () => Promise<Status>) {
    setPending(true);
    try { setStatus(await action()); setError(''); }
    catch (cause) { setError((cause as Error).message); }
    finally { setPending(false); }
  }

  const waiting = (status?.retry_at ?? 0) * 1000 > Date.now();
  return <section className="restore">
    <h2>Suhbat tarixini tiklash</h2>
    <p>Telegram’da saqlangan shaxsiy xabarlar va ularning kontaktlarini shu botga import qiladi.</p>
    {status && status.state !== 'idle' && <>
      <progress aria-label="Tekshirilgan xabar ID’lari" max={status.upper_id} value={status.upper_id! - status.next_id!}/>
      <p role="status">{status.state === 'paused' ? 'Tiklash pauzada.' : status.state === 'complete' ? 'Tiklash yakunlandi.' : status.state === 'error' ? 'Tiklash to‘xtadi.' :
        !active ? 'Bot ishga tushganda davom etadi.' : waiting ? 'Telegram cheklovi tugagach, tiklash davom etadi.' : 'Tiklanmoqda…'}
        {' '}{status.added_users} ta yangi kontakt, {status.added_messages} ta xabar.</p>
    </>}
    {(status?.error || error) && <p className="error" role="alert">{error || status?.error}</p>}
    {status?.state === 'running' && <button className="quiet" disabled={pending} onClick={() => change(pause)}>
      Pauzaga qo‘yish
    </button>}
    {status && ['idle', 'paused', 'error'].includes(status.state) && <button className="quiet" disabled={!active || pending} onClick={() => change(start)}>
      {status.state === 'idle' ? 'Tarixni tiklash' : 'Davom ettirish'}
    </button>}
  </section>;
}

export type { Status as RestoreStatus };
