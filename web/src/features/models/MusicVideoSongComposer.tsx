import { useEffect, useMemo, useState } from 'react';
import { ApiError, apiClient, Task } from '../../api/client';
import './MusicVideoSongComposer.css';

type Props = {
  isAuthenticated: boolean;
  onRequireAuth?: () => void;
  onUseTrack: (file: File) => void;
  hidden?: boolean;
};

type SongQuote = {
  payload: Record<string, unknown>;
  credits: number;
  estimateToken: string;
  idempotencyKey: string;
  prompt: string;
  lyrics: string;
};

type PublicTrack = { index: number; name?: string; title?: string };
type LoadedTrack = PublicTrack & { source: string };
type AudioResult = { tracks?: PublicTrack[] };

const ACTIVE = new Set(['draft', 'ready_for_confirmation', 'queued', 'running', 'partial_success', 'assembling']);

function audioResult(task: Task | null): AudioResult {
  return task?.result && typeof task.result === 'object' && !Array.isArray(task.result)
    ? task.result as AudioResult
    : {};
}

export function MusicVideoSongComposer({ isAuthenticated, onRequireAuth, onUseTrack, hidden = false }: Props) {
  const [prompt, setPrompt] = useState('');
  const [lyrics, setLyrics] = useState('');
  const [quote, setQuote] = useState<SongQuote | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  const [tracks, setTracks] = useState<LoadedTrack[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const completedTracks = useMemo(() => audioResult(task).tracks || [], [task]);

  useEffect(() => {
    if (!activeTaskId) return undefined;
    let cancelled = false;
    let timer = 0;
    const refresh = async () => {
      try {
        const latest = await apiClient.getTask(activeTaskId);
        if (cancelled) return;
        setTask(latest);
        if (['completed', 'failed', 'retryable', 'cancelled'].includes(latest.state)) {
          setActiveTaskId(null);
          if (latest.state === 'completed') setNotice('Песня готова. Прослушай варианты и выбери один для клипа.');
          else setError(latest.error || 'Песня не создалась. Проверь историю задач перед повторным запуском.');
          return;
        }
      } catch (reason) {
        if (cancelled) return;
        if (reason instanceof ApiError && [401, 403, 404].includes(reason.status)) {
          setActiveTaskId(null);
          setError(reason.message);
          return;
        }
        setNotice(`Проверяю состояние задачи ${activeTaskId}. Не запускай её повторно.`);
      }
      if (!cancelled) timer = window.setTimeout(refresh, 3000);
    };
    void refresh();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [activeTaskId]);

  useEffect(() => {
    setTracks([]);
    if (!isAuthenticated || task?.kind !== 'audio' || task.state !== 'completed' || !completedTracks.length) return undefined;
    let cancelled = false;
    const urls: string[] = [];
    void Promise.allSettled(completedTracks.map(async (track) => {
      const source = await apiClient.downloadMusicTrack(task.id, track.index);
      if (cancelled) URL.revokeObjectURL(source);
      else urls.push(source);
      return { ...track, source };
    })).then((results) => {
      if (cancelled) return;
      const loaded = results.flatMap((result) => result.status === 'fulfilled' ? [result.value] : []);
      setTracks(loaded);
      if (!loaded.length) setError('Не удалось открыть сгенерированные MP3. Песня сохранена в истории музыки.');
    });
    return () => {
      cancelled = true;
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [task?.id, task?.kind, task?.state, completedTracks, isAuthenticated]);

  const calculateOrGenerate = async () => {
    if (busy || activeTaskId) return;
    if (!prompt.trim()) {
      setError('Опиши тему, стиль и звучание песни.');
      return;
    }
    if (!isAuthenticated) {
      setNotice('Войди через Telegram, чтобы рассчитать стоимость и создать песню.');
      onRequireAuth?.();
      return;
    }
    if (quote && quote.prompt === prompt.trim() && quote.lyrics === lyrics.trim()) {
      setBusy(true);
      setError(null);
      setNotice('Передаю подтверждённый запрос в Suno…');
      try {
        const created = await apiClient.confirm({
          kind: 'audio',
          payload: quote.payload,
          idempotency_key: quote.idempotencyKey,
          estimated_credits: quote.credits,
          estimate_token: quote.estimateToken,
        });
        setTask({ ...created, result: null } as Task);
        setActiveTaskId(created.id);
        setQuote(null);
        setTracks([]);
        setNotice(`Песня создаётся. Задача ${created.id}; повторно не запускай её.`);
      } catch (reason) {
        if (reason instanceof ApiError && reason.status === 409) {
          setQuote(null);
          setError('Расчёт цены устарел. Нажми кнопку ещё раз, чтобы пересчитать стоимость.');
        } else if (reason instanceof ApiError && reason.status === 402) {
          setError(`Не хватает кредитов для создания песни: требуется ${quote.credits}. Видео пока не запускается.`);
        } else {
          setError(reason instanceof Error ? reason.message : 'Не удалось создать песню. Проверь историю перед повтором.');
        }
      } finally {
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const payload = {
        model_id: 'suno-music',
        preset: 'vocal_song',
        prompt: prompt.trim(),
        lyrics: lyrics.trim(),
        instrumental: false,
      };
      const estimate = await apiClient.estimate('audio', payload);
      setQuote({
        payload,
        credits: estimate.credits,
        estimateToken: estimate.estimate_token,
        idempotencyKey: `web-vocal-video-song-${crypto.randomUUID()}`,
        prompt: prompt.trim(),
        lyrics: lyrics.trim(),
      });
      setNotice(`Создание песни через Suno стоит ${estimate.credits} кредитов. Песня ещё не запущена; подтверди её отдельным нажатием.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось рассчитать стоимость песни.');
    } finally {
      setBusy(false);
    }
  };

  const chooseTrack = async (track: LoadedTrack) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(track.source);
      if (!response.ok) throw new Error('Не удалось загрузить MP3. Выбери этот трек повторно.');
      const blob = await response.blob();
      const title = (track.title || track.name || `suno-song-${track.index + 1}`)
        .replace(/\.mp3$/i, '')
        .replace(/[^\p{L}\p{N}._-]+/gu, '-')
        .slice(0, 80) || `suno-song-${track.index + 1}`;
      onUseTrack(new File([blob], `${title}.mp3`, { type: blob.type || 'audio/mpeg' }));
      setNotice('Трек выбран для клипа. Ниже можно задать таймкод и прослушать нужный фрагмент.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось выбрать MP3 для клипа.');
    } finally {
      setBusy(false);
    }
  };

  return <section className="music-video-song-composer" aria-label="Создание песни для вокального клипа" hidden={hidden}>
    <label className="model-reference-upload">
      <span>Идея песни для Suno</span>
      <textarea value={prompt} maxLength={4000} placeholder="Например: русская поп-рок песня о дороге и новой жизни, мужской вокал, энергичный припев, мягкие куплеты…" onChange={(event) => { setPrompt(event.target.value); setQuote(null); setError(null); setNotice(null); }} />
      <small>Сначала Suno создаст полную песню. После этого выберешь один из готовых треков и укажешь таймкод фрагмента для клипа.</small>
    </label>
    <label className="model-reference-upload">
      <span>Текст песни <small>необязательно</small></span>
      <textarea value={lyrics} maxLength={4000} placeholder="Вставь свои слова или оставь пустым — Suno сочинит текст сам." onChange={(event) => { setLyrics(event.target.value); setQuote(null); setError(null); setNotice(null); }} />
    </label>
    <div className="music-video-song-actions">
      <button className="button secondary" type="button" disabled={busy || Boolean(activeTaskId)} onClick={() => void calculateOrGenerate()}>
        {busy ? 'Обрабатываем…' : activeTaskId ? 'Песня создаётся…' : quote ? `Подтвердить создание · ${quote.credits} кр.` : 'Рассчитать цену песни'}
      </button>
      {quote && <button className="button ghost" type="button" disabled={busy} onClick={() => { setQuote(null); setNotice(null); }}>Отменить расчёт</button>}
    </div>
    {notice && <p className="music-video-song-notice" role="status">{notice}</p>}
    {error && <p className="music-video-song-error" role="alert">{error}</p>}
    {activeTaskId && <p className="music-video-song-notice">Ожидай завершения Suno и не нажимай создание повторно. Номер задачи: {activeTaskId}</p>}
    {tracks.length > 0 && <div className="music-video-song-tracks">
      <strong>Выбери сгенерированную песню для клипа</strong>
      {tracks.map((track) => <article className="music-video-song-track" key={`${task?.id}-${track.index}`}>
        <div><b>{track.title || `Вариант ${track.index + 1}`}</b><small>{track.name || 'MP3'}</small></div>
        <audio controls preload="none" src={track.source}>Ваш браузер не поддерживает аудиоплеер.</audio>
        <button className="button secondary" type="button" disabled={busy} onClick={() => void chooseTrack(track)}>{busy ? 'Выбираем…' : 'Использовать в клипе'}</button>
      </article>)}
    </div>}
  </section>;
}
