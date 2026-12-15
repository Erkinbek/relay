import { useEffect, useState, type KeyboardEvent } from 'react';
import { X } from 'lucide-react';
import { request } from './api';

/** Tags belong to the Telegram user, across every bot. Saved as soon as they change. */
export function TagEditor({ apiKey, userId, tags, changed }: { apiKey: string; userId: string; tags: string[]; changed?(): void }) {
  const [list, setList] = useState(tags);
  const [draft, setDraft] = useState('');
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { setList(tags); }, [tags.join('|')]);

  async function save(next: string[]) {
    setError('');
    const before = list;
    setList(next);
    try {
      const r = await request<{ tags: string[] }>(apiKey, '/users/' + userId + '/tags', { method: 'PUT', body: JSON.stringify({ tags: next }) });
      setList(r.tags);
      changed?.();
    } catch (cause) {
      setList(before);
      setError((cause as Error).message);
    }
  }

  function key(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Enter' && draft.trim()) {
      event.preventDefault();
      void save([...list, draft.trim()]);
      setDraft('');
    } else if (event.key === 'Escape') {
      setAdding(false);
      setDraft('');
    }
  }

  return <div className="tag-editor">
    {list.map(tag => <span key={tag} className="chip tag">{tag}
      <button aria-label={tag + ' tegini olib tashlash'} onClick={() => void save(list.filter(t => t !== tag))}><X size={11}/></button></span>)}
    {adding
      ? <input className="tag-input" autoFocus maxLength={32} placeholder="Teg, Enter" value={draft}
          onChange={e => setDraft(e.target.value)} onKeyDown={key} onBlur={() => { if (!draft.trim()) setAdding(false); }}/>
      : <button className="tag-add" onClick={() => setAdding(true)}>+ Teg</button>}
    {error && <p className="media-error">{error}</p>}
  </div>;
}

/** A private note about the user, visible to admins only. Saved when the field loses focus. */
export function NoteEditor({ apiKey, userId, note }: { apiKey: string; userId: string; note: string }) {
  const [text, setText] = useState(note);
  const [state, setState] = useState<'' | 'saving' | 'saved' | 'error'>('');
  useEffect(() => { setText(note); setState(''); }, [userId, note]);
  async function save() {
    if (text === note) return;
    setState('saving');
    try {
      await request(apiKey, '/users/' + userId + '/note', { method: 'PUT', body: JSON.stringify({ text }) });
      setState('saved');
    } catch {
      setState('error');
    }
  }
  return <div className="note-editor">
    <textarea id={'note-' + userId} rows={3} maxLength={2000} placeholder="Faqat adminlar ko‘radi" value={text}
      onChange={e => { setText(e.target.value); setState(''); }} onBlur={() => void save()}/>
    <small className={state === 'error' ? 'bad-text' : 'muted'}>
      {state === 'saving' ? 'Saqlanmoqda…' : state === 'saved' ? 'Saqlandi' : state === 'error' ? 'Saqlanmadi — qayta urinib ko‘ring' : ''}
    </small>
  </div>;
}
