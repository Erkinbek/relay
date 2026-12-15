import { useEffect, useRef, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, ArrowRight, Eye, EyeOff, LayoutGrid, LogOut, MessagesSquare, Plus, X } from 'lucide-react';
import { request, usePolling, type BotRow } from './api';
import { Overview } from './Overview';
import { Inbox, type Thread } from './Inbox';
import { Events } from './Events';
import { BotPage } from './BotPage';
import './style.css';

type Page = { name: 'overview' | 'inbox' | 'events' } | { name: 'bot'; id: string };

function Brand() {
  return <div className="brand"><i aria-hidden="true"><b/><b/><b/></i>Relay</div>;
}

function Login({ onKey }: { onKey(key: string): void }) {
  const [value, setValue] = useState('');
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    const key = value.trim();
    if (!key) return;
    setBusy(true);
    setError('');
    try {
      await request<BotRow[]>(key, '/bots');
      sessionStorage.setItem('adminKey', key);
      onKey(key);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <main className="entrance">
    <header className="authbar"><Brand/></header>
    <section className="entry">
      <form onSubmit={submit} className="login">
        <div className="chat-art" aria-hidden="true"><i/><b><span/><span/><span/></b></div>
        <h1>Panelga kirish</h1>
        <p>Barcha Telegram botlaringiz bitta joyda. Davom etish uchun admin kalitini kiriting.</p>
        <label htmlFor="admin-key">Admin kaliti</label>
        <div className="secret">
          <input id="admin-key" type={visible ? 'text' : 'password'} autoComplete="current-password" required placeholder="Kalitingizni kiriting" value={value} onChange={e => setValue(e.target.value)}/>
          <button type="button" className="icon" aria-label={visible ? 'Kalitni yashirish' : 'Kalitni ko‘rsatish'} onClick={() => setVisible(!visible)}>{visible ? <EyeOff/> : <Eye/>}</button>
        </div>
        {error && <p role="alert" className="error">{error}</p>}
        <button className="primary enter" disabled={busy}>{busy ? 'Tekshirilmoqda…' : 'Kirish'}<ArrowRight size={18}/></button>
        <details><summary>Admin kalitini qayerdan olaman?</summary><p>Kalit serverdagi <code>backend/.env</code> faylining <code>ADMIN_API_KEY</code> qatorida saqlanadi.</p></details>
      </form>
    </section>
  </main>;
}

function App() {
  const [apiKey, setApiKey] = useState(() => sessionStorage.getItem('adminKey') ?? '');
  const [page, setPage] = useState<Page>({ name: 'overview' });
  const [thread, setThread] = useState<Thread | null>(null);
  const [name, setName] = useState('');
  const [token, setToken] = useState('');
  const [addError, setAddError] = useState('');
  const [adding, setAdding] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const bots = usePolling(apiKey ? signal => request<BotRow[]>(apiKey, '/bots', { signal }) : null, [apiKey], 5000);
  const list = bots.data ?? [];
  const keyRejected = bots.error.includes('kaliti');
  useEffect(() => {
    if (keyRejected) { sessionStorage.removeItem('adminKey'); setApiKey(''); }
  }, [keyRejected]);

  if (!apiKey) return <Login onKey={setApiKey}/>;

  function logout() {
    sessionStorage.removeItem('adminKey');
    setApiKey('');
    setPage({ name: 'overview' });
    setThread(null);
  }

  function openAdd() {
    setAddError('');
    dialog.current?.showModal();
  }

  async function addBot(event: FormEvent) {
    event.preventDefault();
    setAdding(true);
    setAddError('');
    try {
      const added = await request<BotRow>(apiKey, '/bots', { method: 'POST', body: JSON.stringify({ name: name.trim(), token: token.trim() }) });
      dialog.current?.close();
      bots.reload();
      setPage({ name: 'bot', id: added.id });
    } catch (cause) {
      setAddError((cause as Error).message);
    } finally {
      setAdding(false);
    }
  }

  const openThread = (next: Thread) => { setThread(next); setPage({ name: 'inbox' }); };
  const current = page.name === 'bot' ? list.find(bot => bot.id === page.id) : undefined;
  const nav = [
    { key: 'overview', label: 'Umumiy ko‘rinish', Icon: LayoutGrid },
    { key: 'inbox', label: 'Suhbatlar', Icon: MessagesSquare },
    { key: 'events', label: 'Hodisalar', Icon: Activity },
  ] as const;

  return <main className="shell">
    <aside className="sidebar">
      <div className="side-brand"><Brand/></div>
      <nav className="side-nav" aria-label="Asosiy">
        {nav.map(({ key, label, Icon }) => <button key={key} aria-current={page.name === key ? 'page' : undefined}
          onClick={() => setPage({ name: key })}><Icon size={18}/>{label}</button>)}
      </nav>
      <div className="side-head"><h2>Botlar</h2><button className="icon" aria-label="Bot qo‘shish" onClick={openAdd}><Plus size={16}/></button></div>
      <div className="side-bots">
        {list.map(bot => <button key={bot.id} aria-current={page.name === 'bot' && page.id === bot.id ? 'page' : undefined}
          onClick={() => setPage({ name: 'bot', id: bot.id })}><i className={'dot ' + bot.status}/><span>{bot.name}</span></button>)}
        {bots.data && !list.length && <p className="side-empty">Hali bot qo‘shilmagan.</p>}
      </div>
      <button className="exit" onClick={logout}><LogOut size={16}/> Chiqish</button>
    </aside>

    <section className={'work' + (page.name === 'inbox' ? ' flush' : '')}>
      {bots.error && !bots.error.includes('kaliti') && <p role="alert" className="error banner">{bots.error}</p>}
      {page.name === 'overview' && <Overview apiKey={apiKey} openBot={id => setPage({ name: 'bot', id })} addBot={openAdd}/>}
      {page.name === 'inbox' && <Inbox apiKey={apiKey} bots={list} thread={thread} setThread={setThread}/>}
      {page.name === 'events' && <Events apiKey={apiKey} bots={list} openThread={openThread}/>}
      {page.name === 'bot' && (current
        ? <BotPage key={current.id} apiKey={apiKey} bot={current} changed={bots.reload}/>
        : <p className="muted page">{bots.data ? 'Bot topilmadi.' : 'Yuklanmoqda…'}</p>)}
    </section>

    <dialog ref={dialog} onCancel={e => { if (adding) e.preventDefault(); }} onClose={() => { setToken(''); setName(''); setAddError(''); }}>
      <div className="dialog-head"><h2>Bot ulash</h2><button className="icon" aria-label="Yopish" disabled={adding} onClick={() => dialog.current?.close()}><X size={16}/></button></div>
      <p className="muted">Bot o‘z polling’ida ishlashda davom etadi — Relay faqat o‘qiydi.</p>
      <form onSubmit={addBot}>
        <label htmlFor="bot-name">Bot nomi</label><input id="bot-name" required autoFocus maxLength={100} value={name} onChange={e => setName(e.target.value)}/>
        <label htmlFor="bot-token">BotFather tokeni</label><input id="bot-token" required type="password" autoComplete="off" maxLength={200} value={token} onChange={e => setToken(e.target.value)}/>
        {addError && <p className="error" role="alert">{addError}</p>}
        <button className="primary" disabled={adding}>{adding ? 'Ulanmoqda…' : 'Botni ulash'} <ArrowRight size={16}/></button>
      </form>
    </dialog>
  </main>;
}

createRoot(document.getElementById('root')!).render(<App/>);
