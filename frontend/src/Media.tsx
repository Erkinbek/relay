import { useEffect, useState, type ReactNode } from 'react';
import { Ban, BookOpen, CircleAlert, Dices, Download, FileText, Gamepad2, Gift, ImageOff, Link, ListChecks,
  MapPin, Mic, Music, Navigation, Phone, Play, Receipt, Sparkles, Star, User, Video } from 'lucide-react';

/** Normalised media, as the backend's media.describe() writes it. */
export type Media = { type: string; [key: string]: any };

export function parseMedia(json: string | null | undefined): Media | null {
  if (!json) return null;
  try { return JSON.parse(json) as Media; } catch { return null; }
}

const byClass: Record<string, string> = {
  MessageMediaPhoto: 'photo', MessageMediaDocument: 'document', MessageMediaContact: 'contact', MessageMediaGeo: 'location',
  MessageMediaGeoLive: 'live_location', MessageMediaVenue: 'venue', MessageMediaPoll: 'poll', MessageMediaDice: 'dice',
  MessageMediaWebPage: 'webpage', MessageMediaGame: 'game', MessageMediaInvoice: 'invoice', MessageMediaStory: 'story',
  MessageMediaGiveaway: 'giveaway', MessageMediaPaidMedia: 'paid_media', MessageMediaUnsupported: 'unsupported', service: 'service',
};

const serviceText: Record<string, string> = {
  MessageActionScreenshotTaken: 'Skrinshot oldi', MessageActionBotAllowed: 'Botga yozishga ruxsat berdi',
  MessageActionPhoneCall: 'Qo‘ng‘iroq', MessageActionPaymentSent: 'To‘lov qildi', MessageActionPaymentSentMe: 'To‘lov qabul qilindi',
  MessageActionPaymentRefunded: 'To‘lov qaytarildi', MessageActionSetMessagesTTL: 'Avto-o‘chirish taymeri o‘zgardi',
  MessageActionPinMessage: 'Xabar qadaldi', MessageActionHistoryClear: 'Tarix tozalandi', MessageActionContactSignUp: 'Telegram’ga qo‘shildi',
  MessageActionWebViewDataSent: 'Web App ma’lumot yubordi', MessageActionWebViewDataSentMe: 'Web App ma’lumot yubordi',
  MessageActionRequestedPeer: 'Chat yoki foydalanuvchi tanladi', MessageActionRequestedPeerSentMe: 'Chat yoki foydalanuvchi tanladi',
  MessageActionGiftPremium: 'Premium sovg‘a qildi', MessageActionStarGift: 'Sovg‘a yubordi', MessageActionGiftStars: 'Yulduzlar sovg‘a qildi',
  MessageActionSetChatTheme: 'Chat mavzusi o‘zgardi', MessageActionSetChatWallPaper: 'Chat foni o‘zgardi',
  MessageActionSuggestProfilePhoto: 'Profil rasmi taklif qilindi', MessageActionGameScore: 'O‘yin natijasi',
  MessageActionCustomAction: 'Xizmat xabari',
};

export function serviceLabel(media: Media) {
  if (media.action === 'MessageActionCustomAction' && media.message) return String(media.message);
  if (media.action === 'MessageActionGameScore' && media.score != null) return 'O‘yin natijasi: ' + media.score;
  return serviceText[media.action] ?? String(media.action ?? 'Xizmat xabari').replace(/^MessageAction/, '').replace(/([a-z])([A-Z])/g, '$1 $2');
}

function name(media: Media) {
  return [media.first_name, media.last_name].filter(Boolean).join(' ');
}

/** One short line for lists and previews. Falls back to the raw class name's type before details exist. */
export function mediaLabel(media: Media | null, mediaType?: string | null): string {
  const type = media?.type ?? byClass[mediaType ?? ''] ?? '';
  const m = media ?? { type };
  switch (type) {
    case 'photo': return 'Rasm';
    case 'video': return 'Video';
    case 'video_note': return 'Dumaloq video';
    case 'animation': return 'GIF';
    case 'voice': return 'Ovozli xabar' + (m.duration ? ' · ' + duration(m.duration) : '');
    case 'audio': return 'Audio' + (m.title ? ': ' + [m.performer, m.title].filter(Boolean).join(' — ') : '');
    case 'sticker': return 'Stiker' + (m.emoji ? ' ' + m.emoji : '');
    case 'document': return 'Fayl' + (m.file_name ? ': ' + m.file_name : '');
    case 'contact': return 'Kontakt' + (name(m) ? ': ' + name(m) : '');
    case 'location': return 'Joylashuv';
    case 'live_location': return 'Jonli joylashuv';
    case 'venue': return 'Manzil' + (m.title ? ': ' + m.title : '');
    case 'poll': return (m.quiz ? 'Viktorina' : 'So‘rovnoma') + (m.question ? ': ' + m.question : '');
    case 'dice': return (m.emoticon ?? '🎲') + (m.value != null ? ' ' + m.value : '');
    case 'webpage': return 'Havola' + (m.title ? ': ' + m.title : m.url ? ': ' + m.url : '');
    case 'game': return 'O‘yin' + (m.title ? ': ' + m.title : '');
    case 'invoice': return 'To‘lov' + (m.title ? ': ' + m.title : '');
    case 'story': return 'Hikoya';
    case 'giveaway': return 'Konkurs';
    case 'paid_media': return 'Pullik media';
    case 'service': return media ? serviceLabel(media) : 'Xizmat xabari';
    case 'unavailable': return 'Media o‘chirilgan';
    case 'unsupported': return 'Qo‘llab-quvvatlanmaydigan xabar';
    default: return type ? type.replace(/_/g, ' ') : (mediaType ?? 'Xabar');
  }
}

export function duration(seconds: number) {
  const s = Math.round(seconds);
  return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
}

function bytes(size?: number) {
  if (!size) return '';
  if (size < 1024 * 1024) return Math.max(1, Math.round(size / 1024)) + ' KB';
  return (size / 1024 / 1024).toFixed(1).replace('.', ',') + ' MB';
}

/** Fetches a message's file through the API with the admin key and exposes it as an object URL. */
function useFile(apiKey: string, bot: string, messageId: string, thumb: boolean, enabled: boolean) {
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [wait, setWait] = useState(0);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setUrl('');
    setError('');
    setWait(0);
    setLoading(enabled);
    if (!enabled) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number | undefined;
    let made = '';
    async function load(retries: number) {
      try {
        const response = await fetch('/api/bots/' + bot + '/media/' + messageId + (thumb ? '?thumb=true' : ''),
          { headers: { Authorization: 'Bearer ' + apiKey }, signal });
        if (signal.aborted) return;
        const seconds = Number(response.headers.get('Retry-After'));
        if (response.status === 429 && seconds > 0 && seconds <= 120 && retries < 3) {
          const deadline = Date.now() + seconds * 1000;
          function tick() {
            if (signal.aborted) return;
            const left = deadline - Date.now();
            setWait(Math.max(0, Math.ceil(left / 1000)));
            if (left > 0) timer = window.setTimeout(tick, Math.min(1000, left));
            else void load(retries + 1);
          }
          tick();
          return;
        }
        if (!response.ok) {
          const body = await response.json().catch(() => null);
          throw Error(typeof body?.detail === 'string' ? body.detail : 'Fayl ochilmadi (' + response.status + ')');
        }
        const blob = await response.blob();
        if (signal.aborted) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      } catch (cause) {
        if (signal.aborted) return;
        setError((cause as Error).message);
      }
      setLoading(false);
    }
    void load(0);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      if (made) URL.revokeObjectURL(made);
    };
  }, [apiKey, bot, messageId, thumb, enabled, attempt]);
  return { url, error, loading, waiting: wait > 0 ? wait + ' s dan keyin qayta uriniladi' : '',
    retry: () => setAttempt(value => value + 1) };
}

type Props = { apiKey: string; bot: string; messageId: string; media: Media };

function FileError({ text }: { text: string }) {
  return <p className="media-error"><CircleAlert size={14}/>{text}</p>;
}

function AutoImage({ apiKey, bot, messageId, media, thumb = false }: Props & { thumb?: boolean }) {
  const file = useFile(apiKey, bot, messageId, thumb, true);
  const ratio = media.w && media.h ? media.w + ' / ' + media.h : undefined;
  if (file.waiting) return <div className="media-missing" style={{ aspectRatio: ratio }}><small>{file.waiting}</small></div>;
  if (file.error) return <div className="media-missing" style={{ aspectRatio: ratio }}>
    <ImageOff size={20}/><FileError text={file.error}/>
    <button className="quiet small" onClick={file.retry}>Qayta urinish</button>
  </div>;
  if (!file.url) return <div className="media-loading" style={{ aspectRatio: ratio ?? '4 / 3' }}/>;
  return <a href={file.url} target="_blank" rel="noreferrer"><img className="media-img" src={file.url} alt="Rasm" style={{ aspectRatio: ratio }}/></a>;
}

function OnDemand({ apiKey, bot, messageId, media, kind }: Props & { kind: 'video' | 'audio' | 'round' }) {
  const [open, setOpen] = useState(false);
  const file = useFile(apiKey, bot, messageId, false, open);
  const label = kind === 'audio' ? (media.type === 'voice' ? 'Tinglash' : 'Eshitish') : 'Videoni ochish';
  const Icon = kind === 'audio' ? (media.type === 'voice' ? Mic : Music) : Video;
  if (file.url) {
    return kind === 'audio'
      ? <audio className="media-audio" src={file.url} controls autoPlay/>
      : <video className={'media-video' + (kind === 'round' ? ' round' : '')} src={file.url} controls autoPlay playsInline/>;
  }
  return <div className="media-card">
    <span className="media-icon"><Icon size={18}/></span>
    <span className="media-text">
      <strong>{media.type === 'audio' && media.title ? [media.performer, media.title].filter(Boolean).join(' — ') : mediaLabel(media)}</strong>
      <small>{[media.duration ? duration(media.duration) : '', bytes(media.size)].filter(Boolean).join(' · ')}</small>
      {file.waiting && <small>{file.waiting}</small>}
      {file.error && <FileError text={file.error}/>}
    </span>
    <button className="quiet small" disabled={file.loading} onClick={open ? file.retry : () => setOpen(true)}>
      <Play size={13}/>{file.loading ? 'Yuklanmoqda…' : file.error ? 'Qayta urinish' : label}
    </button>
  </div>;
}

function DocumentCard({ apiKey, bot, messageId, media }: Props) {
  const [want, setWant] = useState(false);
  const file = useFile(apiKey, bot, messageId, false, want);
  useEffect(() => {
    if (!want || !file.url) return;
    const link = document.createElement('a');
    link.href = file.url;
    link.download = media.file_name || 'fayl';
    link.click();
    setWant(false);
  }, [want, file.url, media.file_name]);
  return <div className="media-card">
    <span className="media-icon"><FileText size={18}/></span>
    <span className="media-text"><strong>{media.file_name || 'Fayl'}</strong>
      <small>{[bytes(media.size), media.mime].filter(Boolean).join(' · ')}</small>
      {file.waiting && <small>{file.waiting}</small>}
      {file.error && <FileError text={file.error}/>}</span>
    <button className="quiet small" disabled={file.loading} onClick={want ? file.retry : () => setWant(true)}>
      <Download size={13}/>{file.loading ? '…' : file.error ? 'Qayta urinish' : 'Yuklab olish'}
    </button>
  </div>;
}

function mapLink(lat: number, long: number) {
  return 'https://www.openstreetmap.org/?mlat=' + lat + '&mlon=' + long + '#map=16/' + lat + '/' + long;
}

function Simple({ icon, title, lines }: { icon: ReactNode; title: string; lines: (string | null | undefined)[] }) {
  return <div className="media-card"><span className="media-icon">{icon}</span>
    <span className="media-text"><strong>{title}</strong>{lines.filter(Boolean).map((line, i) => <small key={i}>{line}</small>)}</span></div>;
}

export function MediaView(props: Props) {
  const { media } = props;
  switch (media.type) {
    case 'photo':
      return media.available === false ? <Simple icon={<ImageOff size={18}/>} title="Rasm" lines={['Telegram’da endi mavjud emas']}/> : <AutoImage {...props}/>;
    case 'sticker':
      if (media.format === 'webp') return <div className="media-sticker"><AutoImage {...props}/></div>;
      return <div className="media-sticker"><AutoImage {...props} thumb/></div>;
    case 'animation': return <OnDemand {...props} kind="video"/>;
    case 'video': return <OnDemand {...props} kind="video"/>;
    case 'video_note': return <OnDemand {...props} kind="round"/>;
    case 'voice': case 'audio': return <OnDemand {...props} kind="audio"/>;
    case 'document': return media.available === false
      ? <Simple icon={<FileText size={18}/>} title="Fayl" lines={['Telegram’da endi mavjud emas']}/> : <DocumentCard {...props}/>;
    case 'contact': {
      const phone = media.phone ? '+' + String(media.phone).replace(/^\+/, '') : '';
      return <div className="media-card contact"><span className="media-icon"><User size={18}/></span>
        <span className="media-text"><strong>{name(media) || 'Kontakt'}</strong>
          {phone && <a href={'tel:' + phone}><Phone size={12}/> {phone}</a>}
          {media.user_id && <small>Telegram ID {media.user_id}</small>}</span></div>;
    }
    case 'location': case 'live_location': case 'venue': {
      const has = media.lat != null && media.long != null;
      return <div className="media-card"><span className="media-icon">{media.type === 'live_location' ? <Navigation size={18}/> : <MapPin size={18}/>}</span>
        <span className="media-text"><strong>{media.title || (media.type === 'live_location' ? 'Jonli joylashuv' : 'Joylashuv')}</strong>
          {media.address && <small>{media.address}</small>}
          {has && <small className="num">{Number(media.lat).toFixed(5)}, {Number(media.long).toFixed(5)}</small>}
          {has && <a href={mapLink(media.lat, media.long)} target="_blank" rel="noreferrer">Xaritada ochish</a>}</span></div>;
    }
    case 'poll': {
      const total = media.total_voters || 0;
      return <div className="media-poll"><span className="poll-kind"><ListChecks size={14}/>{media.quiz ? 'Viktorina' : 'So‘rovnoma'}{media.closed ? ' · yopilgan' : ''}</span>
        <strong>{media.question}</strong>
        {(media.answers ?? []).map((answer: { text: string; voters: number | null }, i: number) => {
          const share = total && answer.voters != null ? Math.round(answer.voters / total * 100) : null;
          return <div key={i} className="poll-row"><span>{answer.text}</span>{share != null && <span className="num">{share}%</span>}
            <i style={{ width: (share ?? 0) + '%' }}/></div>;
        })}
        {media.total_voters != null && <small>{media.total_voters} ta ovoz</small>}</div>;
    }
    case 'dice': return <div className="media-dice"><span>{media.emoticon}</span><small><Dices size={13}/> natija: {media.value}</small></div>;
    case 'webpage':
      return <a className="media-link" href={media.url} target="_blank" rel="noreferrer"><Link size={14}/>
        <span>{media.site_name && <small>{media.site_name}</small>}<strong>{media.title || media.url}</strong>
          {media.description && <span className="desc">{media.description}</span>}</span></a>;
    case 'game': return <Simple icon={<Gamepad2 size={18}/>} title={media.title || 'O‘yin'} lines={[media.description]}/>;
    case 'invoice': return <Simple icon={<Receipt size={18}/>} title={media.title || 'To‘lov'}
      lines={[media.description, media.amount != null ? (media.amount / 100).toLocaleString('uz-UZ') + ' ' + media.currency : '']}/>;
    case 'story': return <Simple icon={<BookOpen size={18}/>} title="Hikoya" lines={['Telegram’da ochib ko‘ring']}/>;
    case 'giveaway': return <Simple icon={<Gift size={18}/>} title="Konkurs" lines={[media.quantity ? media.quantity + ' ta g‘olib' : '', media.months ? media.months + ' oylik Premium' : '']}/>;
    case 'paid_media': return <Simple icon={<Star size={18}/>} title="Pullik media" lines={[media.stars ? media.stars + ' yulduz' : '']}/>;
    case 'unavailable': return <Simple icon={<Ban size={18}/>} title="Media o‘chirilgan" lines={['Telegram bu xabarni endi bermaydi']}/>;
    default: return <Simple icon={<Sparkles size={18}/>} title={mediaLabel(media)} lines={['Bu turdagi xabarni Telegram’da ko‘ring']}/>;
  }
}
