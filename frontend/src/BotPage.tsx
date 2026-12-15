import { useCallback, useState, type FormEvent } from 'react';
import { Bot, Play, ShieldCheck, Square } from 'lucide-react';
import { request, usePolling, type BotRow, type Gap, type Health } from './api';
import { HistoryRestore, type RestoreStatus } from './HistoryRestore';
import { ago, dateOf, dayLabel, n, staleMinutes, StatusBadge, timeOf } from './ui';

type Props = { apiKey: string; bot: BotRow; changed(): void };

export function BotPage({ apiKey, bot, changed }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [token, setToken] = useState('');
  const health = usePolling(signal => request<Health>(apiKey, '/bots/' + bot.id + '/health', { signal }), [apiKey, bot.id], 4000);
  const gaps = usePolling(signal => request<Gap[]>(apiKey, '/bots/' + bot.id + '/gaps', { signal }), [apiKey, bot.id], 15000);
  const historyPath = '/bots/' + bot.id + '/history';
  const loadRestore = useCallback((signal: AbortSignal) => request<RestoreStatus>(apiKey, historyPath, { signal }), [apiKey, historyPath]);

  const live = ['starting', 'running'].includes(bot.status);
  const h = health.data;
  const stale = bot.status === 'running' && staleMinutes(h?.cursor_updated_at ?? null) > 5;

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError('');
    try { await action(); changed(); health.reload(); }
    catch (cause) { setError((cause as Error).message); }
    finally { setBusy(false); }
  }

  function replaceToken(event: FormEvent) {
    event.preventDefault();
    void act(async () => {
      await request(apiKey, '/bots/' + bot.id + '/token', { method: 'POST', body: JSON.stringify({ token: token.trim() }) });
      setToken('');
    });
  }

  return <div className="page">
    <div className="bot-head">
      <span className="bot-mark"><Bot size={24}/></span>
      <div><h1>{bot.name}</h1><p>{bot.telegram_id ? 'ID ' + bot.telegram_id + ' · ' : ''}<StatusBadge status={bot.status}/></p></div>
      <div className="head-actions">
        <button className="quiet" disabled={busy} onClick={() => void act(() => request(apiKey, '/bots/' + bot.id + '/' + (live ? 'stop' : 'start'), { method: 'POST' }))}>
          {live ? <><Square size={13}/> To‘xtatish</> : <><Play size={13}/> Ishga tushirish</>}</button>
      </div>
    </div>

    <div className="guarantee"><ShieldCheck size={18}/>
      <span>Ishlab turgan botingizga tegilmaydi. Relay update’larni faqat tortib oladi va push qabul qilmaydi — botning polling’i hech narsa yo‘qotmaydi.</span></div>

    {(error || bot.last_error) && <p role="alert" className="error">{error || bot.last_error}</p>}

    <div className="tiles">
      <div className="tile"><span>Kursor (pts)</span><strong className="num">{h?.pts != null ? n(h.pts) : '—'}</strong><small>Telegram ketma-ketligidagi o‘rni</small></div>
      <div className={'tile' + (stale ? ' warn' : '')}><span>Oxirgi yig‘ish</span><strong className="num">{ago(h?.cursor_updated_at ?? null)}</strong>
        <small>{stale ? 'Bot ishlayapti, lekin kursor yangilanmayapti' : 'Moslashuvchan interval · 0,25–30 s'}</small></div>
      <div className={'tile' + (h?.gaps ? ' bad' : '')}><span>Ma’lumot bo‘shliqlari</span><strong className="num">{h?.gaps ?? '—'}</strong><small>Barcha vaqt uchun</small></div>
    </div>

    <div className="split">
      <section className="card grow">
        <div className="card-head"><h2>Ma’lumot bo‘shliqlari</h2><small className="muted">Telegram qaytarib bera olmagan oraliqlar</small></div>
        {gaps.data?.length ? <div className="scroll-x"><table className="grid-table">
          <thead><tr><th scope="col" style={{ width: '28%' }}>Qayd etilgan</th><th scope="col">pts oralig‘i</th><th scope="col">Sabab</th><th scope="col">Holat</th></tr></thead>
          <tbody>{gaps.data.map(gap => <tr key={gap.id}>
            <td className="num">{dayLabel(dateOf(gap.started_at))}, {timeOf(dateOf(gap.started_at))}</td>
            <td className="num">{gap.from_pts ?? '?'} – {gap.to_pts ?? '?'}</td>
            <td>{gap.reason}</td>
            <td className={gap.recovered ? 'good-text' : 'bad-text'}>{gap.recovered ? 'Tiklandi' : 'Tiklanmadi'}</td>
          </tr>)}</tbody>
        </table></div> : <p className="muted pad">{gaps.data ? 'Bo‘shliq yo‘q — hamma update yig‘ilgan.' : 'Yuklanmoqda…'}</p>}
      </section>

      <section className="card side pad-card">
        <HistoryRestore key={bot.id} active={bot.status === 'running'} load={loadRestore}
          pause={() => request<RestoreStatus>(apiKey, historyPath + '/pause', { method: 'POST' })}
          start={() => request<RestoreStatus>(apiKey, historyPath, { method: 'POST' })}/>
      </section>
    </div>

    {['error', 'stopped'].includes(bot.status) && <section className="card pad-card">
      <form className="token-form" onSubmit={replaceToken}>
        <label htmlFor="replace">Yangi bot tokeni</label>
        <div className="row"><input id="replace" type="password" autoComplete="off" required maxLength={200} value={token} onChange={e => setToken(e.target.value)}/>
          <button className="primary" disabled={busy || !token.trim()}>Tokenni yangilash</button></div>
        <small className="muted">Faqat shu botning yangi tokeni qabul qilinadi.</small>
      </form>
    </section>}
  </div>;
}
