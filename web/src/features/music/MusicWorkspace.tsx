import { FormEvent, useEffect, useMemo, useState } from 'react';
import { ApiError, apiClient, Task } from '../../api/client';
import './MusicWorkspace.css';

type Props = { isAuthenticated?: boolean; onRequireAuth?: () => void; initialTasks?: Task[]; billingHref?: string };
type Quote = {
  payload: Record<string, unknown>;
  credits: number;
  provider: string;
  estimate_token: string;
  idempotencyKey: string;
  balance: number | null;
};
type PublicTrack = { index: number; name?: string; title?: string; url: string };
type LoadedTrack = PublicTrack & { source: string };
type AudioResult = { tracks?: PublicTrack[]; model?: string };

const PRESETS = [
  { id: 'vocal_song', title: 'Песня с вокалом', description: 'Полноценная песня по теме, жанру и настроению' },
  { id: 'jingle', title: 'Рекламный джингл', description: 'Короткая запоминающаяся музыка для бренда' },
  { id: 'reels_intro', title: 'Интро для Reels', description: 'Короткая заставка или музыкальная перебивка' },
  { id: 'background', title: 'Фоновая музыка', description: 'Музыка для видео, презентации или контента' },
  { id: 'instrumental', title: 'Инструментал', description: 'Композиция без вокала' },
  { id: 'tropical_luxury', title: 'Luxury tropical', description: 'Премиальный тропический звук для путешествий и недвижимости' },
  { id: 'custom', title: 'Своя идея', description: 'Опишите музыку в свободной форме' },
] as const;
const ACTIVE = new Set(['draft', 'ready_for_confirmation', 'queued', 'running', 'partial_success', 'assembling']);

function audioResult(task: Task | null): AudioResult {
  return task?.result && typeof task.result === 'object' && !Array.isArray(task.result)
    ? task.result as AudioResult
    : {};
}

function stateLabel(state: string) {
  if (state === 'completed') return 'Готово';
  if (state === 'retryable' || state === 'failed') return 'Ошибка';
  if (state === 'cancelled') return 'Отменено';
  return 'В обработке';
}

export function MusicWorkspace({ isAuthenticated = false, onRequireAuth, initialTasks = [], billingHref = '/app?section=billing' }: Props) {
  const [preset, setPreset] = useState<string>('vocal_song');
  const [prompt, setPrompt] = useState('');
  const [lyrics, setLyrics] = useState('');
  const [quote, setQuote] = useState<Quote | null>(null);
  const [busy, setBusy] = useState(false);
  const [balance, setBalance] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<Task[]>([]);
  const [task, setTask] = useState<Task | null>(null);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  const [tracks, setTracks] = useState<LoadedTrack[]>([]);
  const [downloadBusy, setDownloadBusy] = useState<number | null>(null);
  const [unlimited,setUnlimited]=useState(false);
  const [playbackRevision,setPlaybackRevision]=useState(0);

  useEffect(() => {
    const items = initialTasks.filter((item) => item.kind === 'audio');
    setHistory(items);
    setTask((current) => current || items[0] || null);
    setActiveTaskId((current) => current || items.find((item) => ACTIVE.has(item.state))?.id || null);
  }, [initialTasks]);

  useEffect(() => {
    if (isAuthenticated) void apiClient.getBalance().then(({ credits,unlimited }) => {setBalance(credits);setUnlimited(Boolean(unlimited));}).catch(() => undefined);
  }, [isAuthenticated]);

  useEffect(() => {
    if (!activeTaskId) return undefined;
    let cancelled = false;
    let timer = 0;
    let errors = 0;
    const refresh = async () => {
      try {
        const latest = await apiClient.getTask(activeTaskId);
        errors = 0;
        if (cancelled) return;
        setTask(latest);
        setHistory((items) => [latest, ...items.filter((item) => item.id !== latest.id)]);
        if (!ACTIVE.has(latest.state)) {
          setActiveTaskId(null);
          void apiClient.getBalance().then(({ credits,unlimited }) => {setBalance(credits);setUnlimited(Boolean(unlimited));}).catch(() => undefined);
          if (latest.state === 'completed') setNotice('Музыка готова и сохранена в истории.');
          else setError(`Задача ${latest.id} не завершилась. Кредиты за неуспешную генерацию возвращаются автоматически.`);
          return;
        }
      } catch (reason) {
        errors += 1;
        if (!cancelled && errors >= 3) setNotice(`Проверяю состояние задачи ${activeTaskId}. Не запускайте её повторно.`);
        if (reason instanceof ApiError && reason.status < 500 && reason.status !== 429) {
          if (!cancelled) {
            setActiveTaskId(null);
            setError(reason.message);
          }
          return;
        }
      }
      if (!cancelled) timer = window.setTimeout(refresh, errors ? 5000 : 3000);
    };
    void refresh();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [activeTaskId]);

  const completedTracks = useMemo(() => audioResult(task).tracks || [], [task]);

  useEffect(() => {
    setTracks([]);
    if (!isAuthenticated || !task || task.state !== 'completed' || !completedTracks.length) return undefined;
    let cancelled = false;
    const urls: string[] = [];
    setTracks([]);
    void Promise.allSettled(completedTracks.map(async track=>{
      const source=await apiClient.downloadMusicTrack(task.id,track.index);
      if(cancelled)URL.revokeObjectURL(source);else urls.push(source);
      return {...track,source};
    })).then(results=>{
      if(cancelled)return;
      const loaded=results.flatMap(r=>r.status==='fulfilled'?[r.value]:[]);
      setTracks(loaded);
      if(loaded.length!==completedTracks.length)setError('Не все треки загрузились. Повторно откройте результат из истории.');
    });
    return () => {
      cancelled = true;
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [task?.id, task?.state, completedTracks,isAuthenticated,playbackRevision]);

  const edit = (setter: (value: string) => void, value: string) => {
    setter(value);
    setQuote(null);
    setError(null);
    setNotice(null);
  };

  const calculate = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (!prompt.trim() && (preset==='instrumental' || !lyrics.trim())) {
      setError('Опишите идею композиции или добавьте текст песни.');
      return;
    }
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы рассчитать цену и сохранить музыку в истории.');
      onRequireAuth?.();
      return;
    }
    const payload = { model_id: 'suno-music', preset, prompt: prompt.trim(), lyrics: preset==='instrumental'?'':lyrics.trim(), instrumental: preset === 'instrumental' };
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const estimate = await apiClient.estimate('audio', payload);
      const available = await apiClient.getBalance().then((value) => value.credits).catch(() => null);
      setBalance(available);
      setQuote({
        payload,
        credits: estimate.credits,
        provider: estimate.provider,
        estimate_token: estimate.estimate_token,
        idempotencyKey: `web-music-${crypto.randomUUID()}`,
        balance: available,
      });
      setNotice('Стоимость рассчитана. Запуск подтвердите отдельной кнопкой.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось рассчитать стоимость. Попробуйте ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  const launch = async () => {
    if (!quote || busy || activeTaskId) return;
    if (!isAuthenticated) {
      onRequireAuth?.();
      return;
    }
    setBusy(true);
    setError(null);
    setNotice('Передаю подтверждённый запрос в Suno…');
    try {
      const created = await apiClient.confirm({
        kind: 'audio',
        payload: quote.payload,
        idempotency_key: quote.idempotencyKey,
        estimated_credits: quote.credits,
        estimate_token: quote.estimate_token,
      });
      const accepted: Task = { ...created, result: null };
      setTask(accepted);
      setHistory((items) => [accepted, ...items.filter((item) => item.id !== accepted.id)]);
      setActiveTaskId(created.id);
      setQuote(null);
      setNotice(`Запрос принят. Задача ${created.id} обрабатывается; музыка появится здесь и в истории.`);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 402) {
        const available = await apiClient.getBalance().then((value) => value.credits).catch(() => null);
        setBalance(available);
        setQuote((current) => current ? { ...current, balance: available } : current);
        setError(`Недостаточно кредитов: нужно ${quote.credits}, доступно ${available === null ? 'не удалось проверить' : available}. Задача не запускалась. Откройте личный кабинет, пополните баланс и подтвердите запуск снова.`);
      } else if (reason instanceof ApiError && reason.status === 409) {
        setQuote(null);
        setError('Расчёт устарел. Пересчитайте стоимость перед новым запуском.');
      } else {
        setError(reason instanceof Error ? reason.message : 'Не удалось запустить генерацию. Проверьте историю перед повтором.');
      }
    } finally {
      setBusy(false);
    }
  };

  const downloadTrack = async (track: PublicTrack) => {
    if (!task || downloadBusy !== null) return;
    setDownloadBusy(track.index);
    setError(null);
    try {
      const file = await apiClient.createMusicTrackDownload(task.id, track.index);
      const webApp = window.Telegram?.WebApp;
      if (webApp?.downloadFile) {
        webApp.downloadFile({ url: file.url, file_name: file.file_name }, (accepted) => {
          setDownloadBusy(null);
          setNotice(accepted ? 'Telegram начал скачивание MP3.' : 'Скачивание отменено.');
        });
      } else if (webApp?.openLink) {
        webApp.openLink(file.url);
        setDownloadBusy(null);
        setNotice('Открываю MP3 для скачивания.');
      } else {
        const link = document.createElement('a');
        link.href = file.url;
        link.download = file.file_name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setDownloadBusy(null);
        setNotice('Скачивание MP3 началось.');
      }
    } catch (reason) {
      setDownloadBusy(null);
      setError(reason instanceof Error ? reason.message : 'Не удалось подготовить MP3 к скачиванию.');
    }
  };

  return (
    <div className="music-workspace">
      <header className="music-heading">
        <div><div className="music-kicker">♫ МУЗЫКАЛЬНАЯ СТУДИЯ</div><h1>Музыка</h1><p>Создавайте песни с вокалом, джинглы и инструментальные композиции. Результат можно слушать и скачать MP3 прямо здесь.</p></div>
        <span className="music-badge">Suno · до 4 треков</span>
      </header>

      {!isAuthenticated && <div className="music-login-note">Войдите через Telegram, чтобы увидеть баланс, рассчитать стоимость и сохранить историю. <button className="button secondary" type="button" onClick={onRequireAuth}>Войти</button></div>}
      {error && <div className="music-alert music-alert--error" role="alert">{error}{/недостаточно кредитов/i.test(error) && <> <a href={billingHref}>Открыть личный кабинет →</a></>}</div>}
      {notice && <div className="music-alert" aria-live="polite">{notice}</div>}

      <form className="music-form" onSubmit={calculate}>
        <section className="music-section">
          <div className="music-kicker">01 · ФОРМАТ</div><h2>Что создаём?</h2>
          <div className="music-preset-grid">
            {PRESETS.map((item) => <button key={item.id} type="button" className={`music-preset ${preset === item.id ? 'selected' : ''}`} onClick={() => { setPreset(item.id); if(item.id==='instrumental')setLyrics(''); setQuote(null); setNotice(null); }}><strong>{item.title}</strong><span>{item.description}</span></button>)}
          </div>
        </section>
        <section className="music-section">
          <div className="music-kicker">02 · ИДЕЯ</div><h2>Опишите звучание и тему</h2>
          <label className="music-field">Описание композиции<textarea value={prompt} onChange={(event) => edit(setPrompt, event.target.value)} maxLength={4000} placeholder="Например: энергичный поп-рок, русский мужской вокал, песня о дороге и новой жизни, мощный припев…" /></label>
          <label className="music-field">Текст песни <small>необязательно · если хотите задать свои слова</small><textarea disabled={preset==='instrumental'} value={lyrics} onChange={(event) => edit(setLyrics, event.target.value)} maxLength={4000} placeholder="Вставьте куплет и припев. Если оставить поле пустым, Suno создаст текст по описанию." /></label>
          <p className="music-hint">Не указывайте данные банковских карт и другую личную информацию. Площадка и сценарий запускаются через общий аккаунт NEYRONIX.</p>
        </section>
        <div className="music-action-row"><span>{isAuthenticated ? `Баланс: ${unlimited?'∞':balance === null ? '—' : `${balance} кредитов`}` : 'Стоимость будет показана до запуска.'}</span><button className="button primary" type="submit" disabled={busy || Boolean(activeTaskId)}>{busy && !quote ? 'Считаем…' : 'Рассчитать стоимость'}</button></div>
      </form>

      {quote && <section className="music-quote"><div><div className="music-kicker">РАСЧЁТ ГОТОВ</div><h2>{quote.credits} кредитов</h2><p>Провайдер: {quote.provider}. Баланс: {unlimited?'∞':quote.balance === null ? 'не удалось проверить' : `${quote.balance} кредитов`}.</p><p>После подтверждения резервируется стоимость; списание — после получения готового результата.</p></div><button className="button primary" type="button" onClick={() => void launch()} disabled={busy || Boolean(activeTaskId)}>{busy ? 'Запускаем…' : `Подтвердить и создать за ${quote.credits} кр.`}</button></section>}

      {task && <section className="music-result"><div className="music-result-title"><div><div className="music-kicker">РЕЗУЛЬТАТ</div><h2>Музыкальная генерация</h2></div><span className="music-state">{stateLabel(task.state)}</span></div>
        {ACTIVE.has(task.state) && <div className="music-progress"><strong>Генерация выполняется</strong><p>Обычно требуется несколько минут. Задача сохранена, не отправляйте её повторно. Статус обновляется автоматически.</p><small>Номер задачи: {task.id}</small></div>}
        {task.state === 'completed' && tracks.length > 0 && <div className="music-track-list">{tracks.map((track) => <article className="music-track" key={`${task.id}-${track.index}`}><div><strong>{track.title || `Трек ${track.index + 1}`}</strong><small>{track.name || 'MP3'}</small></div><audio controls preload="none" src={track.source}>Ваш браузер не поддерживает аудиоплеер.</audio><button className="button secondary" type="button" onClick={() => void downloadTrack(track)} disabled={downloadBusy !== null}>{downloadBusy === track.index ? 'Готовим файл…' : 'Скачать MP3'}</button></article>)}</div>}
        {task.state === 'completed' && !tracks.length && <p className="music-error">Загружаем сохранённые треки. Если они не открываются, выберите результат в истории. Номер для поддержки: {task.id}</p>}
        {(task.state === 'retryable' || task.state === 'failed') && <div className="music-error">Генерация не завершилась. Неуспешная задача не списывает кредиты. Номер для поддержки: <code>{task.id}</code>.</div>}
      </section>}

      <section className="music-history"><div className="music-result-title"><div><div className="music-kicker">ВАШИ РАБОТЫ</div><h2>История музыки</h2></div><span className="music-state">{history.length}</span></div>
        {history.length === 0 ? <div className="music-empty">Здесь появятся созданные песни и инструментальные композиции.</div> : <div className="music-history-list">{history.map((item) => <button className="music-history-item" type="button" key={item.id} onClick={() => { setTask({...item}); setPlaybackRevision(v=>v+1); setError(null); setNotice(null); if (ACTIVE.has(item.state)) setActiveTaskId(item.id); }}><span>♫</span><span><strong>{item.prompt || 'Музыкальная композиция'}</strong><small>{stateLabel(item.state)} · {item.created_at ? new Date(item.created_at).toLocaleString('ru-RU', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''}</small></span><b>→</b></button>)}</div>}
      </section>
      <a className="music-billing-link" href={billingHref}>Баланс, операции и пополнение →</a>
    </div>
  );
}
