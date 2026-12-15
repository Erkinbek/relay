import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { request, usePolling, type BotRow, type RelayEvent } from './api';
import { dateOf, timeOf, dayLabel } from './ui';
import { previewOf, type Thread } from './Inbox';

const kinds: Record<string, { label: string; tone: string }> = {
  message: { label: 'Xabar', tone: 'blue' },
  bot_reply: { label: 'Bot javobi', tone: 'plain' },
  admin_reply: { label: 'Admin javobi', tone: 'violet' },
  gap: { label: 'Bo‘shliq', tone: 'red' },
};

function kindOf(event: RelayEvent) {
  return kinds[event.kind] ?? { label: event.kind.replace(/^Update/, ''), tone: 'amber' };
}

function detail(event: RelayEvent) {
  if (event.payload_json) {
    try { return JSON.stringify(JSON.parse(event.payload_json), null, 2); } catch { return event.payload_json; }
  }
  const { source, bot_name, kind, at, user_id, username, message_id, text, media_type, media_json } = event;
  let media: unknown = null;
  try { media = media_json ? JSON.parse(media_json) : null; } catch { media = media_json; }
  return JSON.stringify({ source, bot: bot_name, kind, at, user_id, username, message_id, text, media_type, media }, null, 2);
}

type Props = { apiKey: string; bots: BotRow[]; openThread(thread: Thread): void };

export function Events({ apiKey, bots, openThread }: Props) {
  const [bot, setBot] = useState('');
  const [kind, setKind] = useState('');
  const [older, setOlder] = useState<RelayEvent[]>([]);
  const [selected, setSelected] = useState<RelayEvent | null>(null);
  const [copied, setCopied] = useState(false);
  const params = new URLSearchParams({ ...(bot ? { bot } : {}), ...(kind ? { kind } : {}) }).toString();
  const feed = usePolling(signal => request<RelayEvent[]>(apiKey, '/events?limit=100&' + params, { signal }), [apiKey, params], 4000);
  useEffect(() => { setOlder([]); setSelected(null); }, [params]);

  const rows = [...(feed.data ?? []), ...older.filter(o => !feed.data?.some(e => e.source === o.source && e.id === o.id))];

  async function loadOlder() {
    const last = rows[rows.length - 1];
    if (!last) return;
    const more = await request<RelayEvent[]>(apiKey, '/events?limit=100&before=' + encodeURIComponent(last.at) + '&' + params);
    setOlder(prev => [...prev, ...more]);
  }

  async function copy() {
    if (!selected) return;
    await navigator.clipboard.writeText(detail(selected));
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  }

  return <div className={'events' + (selected ? ' with-drawer' : '')}>
    <div className="page">
      <div className="page-head"><div><h1>Hodisalar</h1><p>Barcha botlardan yig‘ilgan xabarlar, update’lar va bo‘shliqlar</p></div></div>
      <div className="filters">
        <label className="select-wrap"><span className="sr-only">Bot</span>
          <select value={bot} onChange={e => setBot(e.target.value)}>
            <option value="">Bot: hammasi</option>
            {bots.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>
        <label className="select-wrap"><span className="sr-only">Tur</span>
          <select value={kind} onChange={e => setKind(e.target.value)}>
            <option value="">Tur: hammasi</option>
            {Object.entries(kinds).map(([value, item]) => <option key={value} value={value}>{item.label}</option>)}
          </select></label>
        <span className="live"><i/>Jonli</span>
      </div>
      {feed.error && <p role="alert" className="error">{feed.error}</p>}
      <div className="card scroll-x">
        <table className="grid-table events-table">
          <thead><tr><th scope="col" style={{ width: '17%' }}>Vaqt</th><th scope="col" style={{ width: '13%' }}>Bot</th><th scope="col" style={{ width: '13%' }}>Tur</th><th scope="col" style={{ width: '19%' }}>Foydalanuvchi</th><th scope="col">Mazmun</th></tr></thead>
          <tbody>{rows.map(event => {
            const date = dateOf(event.at);
            const k = kindOf(event);
            const active = selected?.source === event.source && selected.id === event.id;
            return <tr key={event.source + event.id} className={'clickable' + (active ? ' selected' : '')} onClick={() => setSelected(event)}>
              <td className="num muted">{dayLabel(date) === 'Bugun' ? '' : dayLabel(date) + ' '}{timeOf(date)}</td>
              <td>{event.bot_name}</td>
              <td><span className={'kind ' + k.tone}>{k.label}</span></td>
              <td className={event.user_id ? '' : 'muted'}>{event.user_name || (event.username ? '@' + event.username : event.user_id) || '—'}</td>
              <td className="content">{event.text ? (event.source === 'message' ? previewOf(event.text, event.media_json) : event.text)
                : <span className="muted">{event.source === 'update' ? 'Tafsilot uchun bosing' : '—'}</span>}</td>
            </tr>;
          })}</tbody>
        </table>
        {feed.data && !rows.length && <p className="muted pad">Hali hodisa yo‘q.</p>}
      </div>
      {rows.length >= 100 && <button className="quiet" onClick={() => void loadOlder()}>Eskiroqlarini yuklash</button>}
    </div>

    {selected && <aside className="drawer" aria-label="Hodisa tafsilotlari">
      <div className="drawer-head"><h2>{kindOf(selected).label}</h2>
        <button className="icon" aria-label="Yopish" onClick={() => setSelected(null)}><X size={16}/></button></div>
      <dl className="facts">
        <dt>Bot</dt><dd>{selected.bot_name}</dd>
        <dt>Vaqt</dt><dd className="num">{dayLabel(dateOf(selected.at))}, {timeOf(dateOf(selected.at))}</dd>
        <dt>Manba</dt><dd>{selected.source === 'message' ? 'getDifference · xabar' : selected.source === 'gap' ? 'Bo‘shliq yozuvi' : 'getDifference · update'}</dd>
        {selected.message_id && <><dt>Xabar ID</dt><dd className="num">{selected.message_id}</dd></>}
      </dl>
      <pre className="json">{detail(selected)}</pre>
      <div className="drawer-actions">
        {selected.source === 'message' && selected.user_id &&
          <button className="primary" onClick={() => openThread({ bot: selected.bot_id, user: selected.user_id! })}>Suhbatda ochish</button>}
        <button className="quiet" onClick={() => void copy()}>{copied ? 'Nusxalandi' : 'JSON nusxalash'}</button>
      </div>
    </aside>}
  </div>;
}
