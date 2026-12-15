import type { Status } from './api';

export const statusLabel: Record<Status, string> = {
  starting: 'Ulanmoqda', running: 'Ishlayapti', stopped: 'To‘xtatilgan', error: 'Xato',
};

export function dateOf(value: string) {
  return new Date(value.includes('T') ? value : value.replace(' ', 'T') + 'Z');
}

export function timeOf(date: Date) {
  return date.toLocaleTimeString('uz-UZ', { hour: '2-digit', minute: '2-digit' });
}

// Browsers often lack Uzbek month names ("M05"), so they are spelled out here.
const months = ['yanvar', 'fevral', 'mart', 'aprel', 'may', 'iyun', 'iyul', 'avgust', 'sentabr', 'oktabr', 'noyabr', 'dekabr'];

export function fullDate(date: Date) {
  const year = date.getFullYear() === new Date().getFullYear() ? '' : ' ' + date.getFullYear();
  return date.getDate() + '-' + months[date.getMonth()] + year;
}

export function dayLabel(date: Date) {
  const today = new Date();
  if (date.toDateString() === today.toDateString()) return 'Bugun';
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === yesterday.toDateString()) return 'Kecha';
  return fullDate(date);
}

export function shortWhen(value: string | null) {
  if (!value) return '';
  const date = dateOf(value);
  const label = dayLabel(date);
  if (label === 'Bugun') return timeOf(date);
  if (label === 'Kecha') return 'Kecha';
  return String(date.getDate()).padStart(2, '0') + '.' + String(date.getMonth() + 1).padStart(2, '0') +
    (date.getFullYear() === new Date().getFullYear() ? '' : '.' + String(date.getFullYear()).slice(2));
}

export function ago(value: string | null) {
  if (!value) return '—';
  const seconds = Math.max(0, Math.round((Date.now() - dateOf(value).getTime()) / 1000));
  if (seconds < 60) return seconds + ' s oldin';
  if (seconds < 3600) return Math.round(seconds / 60) + ' daq oldin';
  if (seconds < 86400) return Math.round(seconds / 3600) + ' soat oldin';
  return Math.round(seconds / 86400) + ' kun oldin';
}

export function staleMinutes(value: string | null) {
  return value ? (Date.now() - dateOf(value).getTime()) / 60000 : Infinity;
}

export function personName(p: { first_name: string | null; last_name?: string | null; username: string | null; user_id: string }) {
  return [p.first_name, p.last_name].filter(Boolean).join(' ') || (p.username ? '@' + p.username : p.user_id);
}

export function Avatar({ id, name, size }: { id: string; name: string; size?: 'lg' }) {
  const letters = name.replace('@', '').split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase();
  return <span aria-hidden="true" className={'avatar tint-' + (Number(id.slice(-1)) % 4) + (size ? ' ' + size : '')}>{letters || '?'}</span>;
}

export function StatusBadge({ status }: { status: Status }) {
  return <span className={'state ' + status}>{statusLabel[status]}</span>;
}

export const n = (value: number | null | undefined) => (value ?? 0).toLocaleString('uz-UZ').replace(/,/g, ' ');
