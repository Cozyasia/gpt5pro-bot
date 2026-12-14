import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient, apiMediaUrl, ModelDefinition, Task } from '../../api/client';
import { MusicVideoSongComposer } from './MusicVideoSongComposer';

type Props = { isAuthenticated?: boolean; onRequireAuth?: () => void; initialTasks?: Task[]; initialCategory?: 'image' | 'video'; workspaceScope?: string; requireImageReference?: boolean };

const MODEL_WORKSPACE_SESSION_KEY = 'neyronix:model-workspace:v1';
const MODEL_ACTIVE_TASK_KEY = 'neyronix:model-active-task:v1';
const MODEL_REFERENCE_DB = 'neyronix-model-workspace';
const MODEL_REFERENCE_STORE = 'files';
const MODEL_REFERENCE_KEY = 'latest';
const MODEL_COLLATOR = new Intl.Collator('ru', { sensitivity: 'base', numeric: true });
const MUSIC_VIDEO_MODEL_ID = 'music-video-vocal-clip';

type MusicVideoQuote = { credits: number; estimateToken: string; payload: Record<string, unknown> };

function formatTimecode(value: number) {
  const safe = Math.max(0, Math.floor(value));
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const seconds = safe % 60;
  return hours
    ? `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
    : `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

function parseTimecode(value: string) {
  const match = value.trim().match(/^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$/);
  if (!match) return null;
  const hours = Number(match[1] || 0);
  const minutes = Number(match[2]);
  const seconds = Number(match[3]);
  if (minutes > 59 || seconds > 59) return null;
  return hours * 3600 + minutes * 60 + seconds;
}

type ModelWorkspaceState = { category?: string; selectedId?: string; prompt?: string };
type PendingModelQuote = { modelId: string; kind: string; prompt: string; reference: File | null; payload: Record<string, unknown>; estimate: Awaited<ReturnType<typeof apiClient.estimate>>; idempotencyKey: string };
const scopedKey = (key: string, scope: string) => scope ? `${key}:${scope}` : key;

function readWorkspaceState(scope = ''): ModelWorkspaceState {
  try {
    return JSON.parse(window.sessionStorage.getItem(scopedKey(MODEL_WORKSPACE_SESSION_KEY, scope)) || '{}') as ModelWorkspaceState;
  } catch {
    return {};
  }
}

function writeWorkspaceState(value: ModelWorkspaceState, scope = '') {
  try {
    window.sessionStorage.setItem(scopedKey(MODEL_WORKSPACE_SESSION_KEY, scope), JSON.stringify(value));
  } catch {
    // The form still works when browser storage is unavailable.
  }
}

function readActiveTaskId(scope = '') {
  try {
    return window.localStorage.getItem(scopedKey(MODEL_ACTIVE_TASK_KEY, scope));
  } catch {
    return null;
  }
}

function saveActiveTaskId(id: string, scope = '') {
  try {
    window.localStorage.setItem(scopedKey(MODEL_ACTIVE_TASK_KEY, scope), id);
  } catch {
    // Server task history remains the fallback.
  }
}

function openModelReferenceDb(): Promise<IDBDatabase> {
  if (typeof indexedDB === 'undefined') return Promise.reject(new Error('Хранилище браузера недоступно.'));
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(MODEL_REFERENCE_DB, 1);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(MODEL_REFERENCE_STORE)) {
        request.result.createObjectStore(MODEL_REFERENCE_STORE);
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('Не удалось открыть хранилище изображения.'));
  });
}

function readSavedReferenceFile(scope = ''): Promise<File | null> {
  return openModelReferenceDb().then((db) => new Promise((resolve, reject) => {
    const request = db.transaction(MODEL_REFERENCE_STORE, 'readonly').objectStore(MODEL_REFERENCE_STORE).get(scopedKey(MODEL_REFERENCE_KEY, scope));
    request.onsuccess = () => {
      const value = request.result;
      db.close();
      resolve(typeof File !== 'undefined' && value instanceof File ? value : null);
    };
    request.onerror = () => {
      db.close();
      reject(request.error || new Error('Не удалось восстановить изображение.'));
    };
  }));
}

function saveReferenceFile(file: File, scope = ''): Promise<void> {
  return openModelReferenceDb().then((db) => new Promise((resolve, reject) => {
    const transaction = db.transaction(MODEL_REFERENCE_STORE, 'readwrite');
    transaction.objectStore(MODEL_REFERENCE_STORE).put(file, scopedKey(MODEL_REFERENCE_KEY, scope));
    transaction.oncomplete = () => { db.close(); resolve(); };
    transaction.onerror = () => { db.close(); reject(transaction.error || new Error('Не удалось сохранить изображение.')); };
    transaction.onabort = () => { db.close(); reject(transaction.error || new Error('Не удалось сохранить изображение.')); };
  }));
}

function clearSavedReferenceFile(scope = ''): Promise<void> {
  return openModelReferenceDb().then((db) => new Promise((resolve, reject) => {
    const transaction = db.transaction(MODEL_REFERENCE_STORE, 'readwrite');
    transaction.objectStore(MODEL_REFERENCE_STORE).delete(scopedKey(MODEL_REFERENCE_KEY, scope));
    transaction.oncomplete = () => { db.close(); resolve(); };
    transaction.onerror = () => { db.close(); reject(transaction.error || new Error('Не удалось удалить сохранённое изображение.')); };
    transaction.onabort = () => { db.close(); reject(transaction.error || new Error('Не удалось удалить сохранённое изображение.')); };
  }));
}

function displayText(value: string) {
  return value
    .replace(/\bCOMET[_\s-]*API[_\s-]*KEY\b/gi, 'ключ API')
    .replace(/\s+через\s+Comet(?:\s*API)?\b/gi, '')
    .replace(/\bComet\s*API\b/gi, '')
    .replace(/\bComet(?:'s)?\b/gi, '')
    .replace(/\s*[·/|]\s*(?=$|[,.;:])/g, '')
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\s+([,.;:])/g, '$1')
    .trim();
}

function publicResult(value: unknown): unknown {
  if (typeof value === 'string') return displayText(value);
  if (Array.isArray(value)) return value.map(publicResult);
  if (value && typeof value === 'object') {
    const clean: Record<string, unknown> = {};
    for (const [key, nested] of Object.entries(value as Record<string, unknown>)) {
      if (!/provider|comet/i.test(key)) clean[key] = publicResult(nested);
    }
    return clean;
  }
  return value;
}

function taskStateLabel(state: string) {
  if (state === 'completed') return 'Готово';
  if (state === 'failed') return 'Ошибка';
  if (state === 'retryable') return 'Можно повторить';
  return 'В обработке';
}


const fallbackModels: ModelDefinition[] = [
  { id: 'gpt-chat', name: 'GPT / NEYRONIX Chat', vendor: 'OpenAI / Comet', category: 'text', kind: 'text', description: 'Тексты, документы, анализ и рабочие материалы.', input_types: ['text', 'document', 'image'], tags: ['чат', 'документы'], credits: 1, status: 'ready', web_enabled: true, telegram_enabled: true, source: 'native', room_status: 'ready' },
  { id: 'openai-images', name: 'Images', vendor: 'OpenAI', category: 'image', kind: 'image', description: 'Генерация визуалов и рабочих материалов.', input_types: ['text', 'image'], tags: ['генерация', 'визуал'], credits: 10, status: 'ready', web_enabled: true, telegram_enabled: true, source: 'native', room_status: 'ready' },
  { id: MUSIC_VIDEO_MODEL_ID, name: 'Вокальный клип', vendor: 'NEYRONIX · Seedance + Kling', category: 'video', kind: 'video', description: 'Загрузите портрет и свою песню или создайте её через Suno, выберите точный отрывок и получите вертикальный клип с синхронизацией губ.', input_types: ['text', 'image', 'audio'], capabilities: ['Свой MP3/WAV/M4A', 'Создание песни через Suno', 'Выбор таймкода', 'Прослушивание фрагмента', 'Audio-driven lip-sync'], tags: ['вокальный клип', 'припев', 'таймкод', 'lip-sync'], credits: null, status: 'not_configured', web_enabled: false, telegram_enabled: true, source: 'native', room_status: 'planned' },
  { id: 'runway-image-video', name: 'Runway', vendor: 'Runway / Comet', category: 'video', kind: 'video', description: 'Оживление фото и image-to-video.', input_types: ['image', 'text'], tags: ['image-to-video', 'оживление'], credits: 30, status: 'telegram', web_enabled: false, telegram_enabled: true, source: 'telegram', room_status: 'planned' },
  { id: 'kling-video', name: 'Kling', vendor: 'Kling / Comet', category: 'video', kind: 'video', description: 'Динамичные Reels и Shorts из текста или изображения.', input_types: ['text', 'image'], tags: ['text-to-video', 'Reels'], credits: 40, status: 'telegram', web_enabled: false, telegram_enabled: true, source: 'telegram', room_status: 'planned' },
  { id: 'sora-2-video', name: 'Sora 2', vendor: 'OpenAI / Comet', category: 'video', kind: 'video', description: 'Короткие кинематографичные сцены по описанию.', input_types: ['text'], tags: ['text-to-video', 'сцены'], credits: 50, status: 'telegram', web_enabled: false, telegram_enabled: true, source: 'telegram', room_status: 'planned' },
  { id: 'speech-studio', name: 'STT / TTS', vendor: 'OpenAI / Deepgram', category: 'audio', kind: 'audio', description: 'Распознавание, диктовка и озвучка.', input_types: ['text', 'audio', 'video'], tags: ['голос', 'озвучка'], credits: 3, status: 'telegram', web_enabled: false, telegram_enabled: true, source: 'telegram', room_status: 'planned' },
  { id: 'comet:seedance-2-5', name: 'Seedance 2.5', vendor: 'Bytedance', category: 'video', kind: 'video', description: 'Видео по тексту или изображению через CometAPI.', input_types: ['text', 'image'], tags: ['Bytedance', 'text-to-video', 'image-to-video'], credits: null, status: 'catalog', web_enabled: false, telegram_enabled: false, source: 'comet', room_status: 'catalog', provider_model: 'seedance-2-5' },
  { id: 'comet:kling-4.0', name: 'Kling Video 4.0', vendor: 'Kling', category: 'video', kind: 'video', description: 'Видео и редактирование сцен через CometAPI.', input_types: ['text', 'image', 'video'], tags: ['Kling', 'video'], credits: null, status: 'catalog', web_enabled: false, telegram_enabled: false, source: 'comet', room_status: 'catalog', provider_model: 'kling-4.0' },
  { id: 'comet:gemini-nano-banana-2.1', name: 'Nano Banana 2.1', vendor: 'Google', category: 'image', kind: 'image', description: 'Генерация и редактирование изображений через CometAPI.', input_types: ['text', 'image'], tags: ['Google', 'image-editing'], credits: null, status: 'catalog', web_enabled: false, telegram_enabled: false, source: 'comet', room_status: 'catalog', provider_model: 'gemini-nano-banana-2.1' },
  { id: 'comet:claude-sonnet-5-5', name: 'Claude Sonnet 5.5', vendor: 'Anthropic', category: 'text', kind: 'text', description: 'Текстовая модель Anthropic через CometAPI.', input_types: ['text', 'image', 'document'], tags: ['Anthropic', 'text'], credits: null, status: 'catalog', web_enabled: false, telegram_enabled: false, source: 'comet', room_status: 'catalog', provider_model: 'claude-sonnet-5-5' },
];

const categoryLabels: Record<string, string> = { all: 'Все', text: 'Текст', image: 'Изображения', video: 'Видео', audio: 'Голос', specialized: 'Специализированные' };
const iconByCategory: Record<string, string> = { text: '✦', image: '◈', video: '▶', audio: '◉', specialized: '✚' };

function statusLabel(model: ModelDefinition) {
  if (model.status === 'ready') return 'Доступно в Web';
  if (model.status === 'catalog') return 'В каталоге';
  if (model.status === 'telegram') return 'Недоступна в Web';
  if (model.status === 'not_configured') return 'Генерация не настроена';
  if (model.status === 'planned') return 'Готовится для Web';
  return 'Следующий этап';
}

function deliveryLabel(model: ModelDefinition) {
  if (model.delivery === 'web_and_telegram' || model.delivery === 'web') return 'Доступно в Web';
  if (model.delivery === 'telegram' || model.status === 'telegram') return 'Web-генерация не подключена';
  if (model.delivery === 'web_pending' || model.status === 'not_configured') return 'Подключение Web-генерации';
  if (model.delivery === 'comet_catalog' || model.status === 'catalog' || model.source === 'comet') return 'Пока нет генерации в Web';
  return 'В каталоге';
}

function resultValue(task: Task | null, mediaUrl: string | null, mediaError: string | null, onDownload?: () => void) {
  if (!task?.result) return null;
  if (typeof task.result === 'string') return <pre className="model-result-text">{displayText(task.result)}</pre>;
  const value = task.result as Record<string, unknown>;
  const videoRawUrl = typeof value.video_url === 'string' ? value.video_url : null;
  const audioStart = typeof value.audio_start_seconds === 'number' ? value.audio_start_seconds : null;
  const audioDuration = typeof value.seconds === 'number' ? value.seconds : null;
  const rawUrl = typeof value.image_url === 'string' ? value.image_url : videoRawUrl || (typeof value.url === 'string' ? value.url : null);
  const isProtectedVideo = Boolean(videoRawUrl && videoRawUrl.startsWith('/api/'));
  const protectedPhoto = Boolean(!videoRawUrl && rawUrl?.startsWith('/api/'));
  if ((isProtectedVideo || protectedPhoto) && !mediaUrl) return <p>{mediaError || 'Подготавливаем результат…'}</p>;
  const url = mediaUrl || (rawUrl ? apiMediaUrl(rawUrl) : null);
  if (url && videoRawUrl) return <div className="model-result-media"><video className="model-result-video" src={url} controls playsInline />{audioStart !== null && audioDuration !== null && <small>Фрагмент исходной песни: {formatTimecode(audioStart)}–{formatTimecode(audioStart + audioDuration)}.</small>}<div className="model-result-actions">{onDownload && isProtectedVideo ? <button className="button primary" type="button" onClick={onDownload}>Скачать видео ↓</button> : <a className="button primary" href={url} download={"neyronix-video-" + task.id + ".mp4"}>Скачать видео ↓</a>}<small>Файл сохранится в загрузки устройства.</small></div></div>;
  if (url) return <div className="model-result-media"><img className="model-result-image" src={url} alt="Результат генерации" />{protectedPhoto && onDownload ? <button className="button primary" type="button" onClick={onDownload}>Скачать изображение ↓</button> : <a className="model-result-link" href={url} download={url.startsWith("data:image/")?"neyronix-image-"+task.id:undefined} target="_blank" rel="noreferrer">Открыть результат ↗</a>}</div>;
  return <pre className="model-result-text">{JSON.stringify(publicResult(task.result), null, 2)}</pre>;
}

export function ModelHub({ isAuthenticated = false, onRequireAuth, initialTasks = [], initialCategory, workspaceScope = '', requireImageReference = false }: Props) {
  const [savedWorkspace] = useState(() => readWorkspaceState(workspaceScope));
  const [models, setModels] = useState<ModelDefinition[]>(() => fallbackModels.map(model => ({ ...model, credits: null, web_enabled: false, status: model.web_enabled ? 'not_configured' : model.status })));
  const [categories, setCategories] = useState<Array<{ id: string; label: string }>>([]);
  const [catalogMeta, setCatalogMeta] = useState<Record<string, unknown> | null>(null);
  const requestedCategory = new URLSearchParams(window.location.search).get('category');
  const [category, setCategory] = useState(initialCategory || requestedCategory || savedWorkspace.category || 'all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState(savedWorkspace.selectedId || 'gpt-chat');
  const [prompt, setPrompt] = useState(savedWorkspace.prompt || '');
  const [referenceFile, setReferenceFile] = useState<File | null>(null);
  const [referencePreview, setReferencePreview] = useState<string | null>(null);
  const [referenceRestored, setReferenceRestored] = useState(false);
  const [referenceSaving, setReferenceSaving] = useState(false);
  const [musicAudioFile, setMusicAudioFile] = useState<File | null>(null);
  const [musicAudioUrl, setMusicAudioUrl] = useState<string | null>(null);
  const [musicAudioDuration, setMusicAudioDuration] = useState(0);
  const [musicAudioSourceMode, setMusicAudioSourceMode] = useState<'upload' | 'create'>('upload');
  const [musicClipDuration, setMusicClipDuration] = useState(15);
  const [musicClipStart, setMusicClipStart] = useState(0);
  const [musicTimecode, setMusicTimecode] = useState('00:00');
  const [musicSegmentPlaying, setMusicSegmentPlaying] = useState(false);
  const [musicVideoAssets, setMusicVideoAssets] = useState<{ imageId: string; audioId: string } | null>(null);
  const [musicVideoQuote, setMusicVideoQuote] = useState<MusicVideoQuote | null>(null);
  const musicAudioRef = useRef<HTMLAudioElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [pendingQuote, setPendingQuote] = useState<PendingModelQuote | null>(null);
  const availableModels = useMemo(() => models.filter((model) => (!workspaceScope || !initialCategory || model.category === initialCategory) && (!requireImageReference || (model.category === 'image' && model.web_enabled && model.status === 'ready' && model.image_edit_enabled === true))), [models, workspaceScope, initialCategory, requireImageReference]);
  const [task, setTask] = useState<Task | null>(null);
  const [recentTasks,setRecentTasks]=useState<Task[]>([]);
  const [videoMediaUrl, setVideoMediaUrl] = useState<string | null>(null);
  const [videoMediaError, setVideoMediaError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const composerRef = useRef<HTMLElement | null>(null);
  const activeTaskIdRef = useRef<string | null>(null);
  const restoredTaskRef = useRef(false);
  const pollingTasksRef = useRef(new Map<string, Promise<Task>>());

  const updateTask = (next: Task) => {
    activeTaskIdRef.current = next.id;
    saveActiveTaskId(next.id, workspaceScope);
    setTask(next);
    setRecentTasks(prev=>[next,...prev.filter(t=>t.id!==next.id)].slice(0,20));
  };

  useEffect(() => {
    writeWorkspaceState({ category, selectedId, prompt }, workspaceScope);
  }, [category, selectedId, prompt, workspaceScope]);

  useEffect(() => {
    let cancelled = false;
    void readSavedReferenceFile(workspaceScope)
      .then((file) => {
        if (cancelled || !file) return;
        setReferenceFile(file);
        setReferencePreview(URL.createObjectURL(file));
      })
      .catch(() => undefined)
      .finally(() => { if (!cancelled) setReferenceRestored(true); });
    return () => { cancelled = true; };
  }, [workspaceScope]);

  useEffect(() => {
    if (!referencePreview?.startsWith('blob:')) return undefined;
    return () => URL.revokeObjectURL(referencePreview);
  }, [referencePreview]);

  const mediaResult=task?.state==='completed' && task.result && typeof task.result==='object'?task.result as Record<string,unknown>:null;
  const rawProtectedUrl=task?.kind==='image'?mediaResult?.image_url:task?.kind==='video'?mediaResult?.video_url:null;
  const protectedMediaUrl=typeof rawProtectedUrl==='string' && rawProtectedUrl.startsWith('/api/')?rawProtectedUrl:null;
  useEffect(() => {
    if (!musicAudioUrl) return undefined;
    return () => URL.revokeObjectURL(musicAudioUrl);
  }, [musicAudioUrl]);

  useEffect(()=>{
    setVideoMediaUrl(null);setVideoMediaError(null);
    if(!protectedMediaUrl || !task || !isAuthenticated) return;
    let disposed=false;let objectUrl:string|null=null;
    void (task.kind==='image'?apiClient.downloadPhoto(task.id):apiClient.downloadVideo(task.id)).then(url=>{
      objectUrl=url;if(disposed)URL.revokeObjectURL(url);else setVideoMediaUrl(url);
    }).catch(reason=>{if(!disposed)setVideoMediaError(reason instanceof Error?reason.message:'Не удалось загрузить результат.');});
    return ()=>{disposed=true;if(objectUrl)URL.revokeObjectURL(objectUrl);};
  },[protectedMediaUrl,task?.id,isAuthenticated]);

  useEffect(() => {
    void apiClient.getModels().then((response) => { setModels(response.items); setCategories(response.categories); setCatalogMeta(response.meta?.comet || null); }).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (category === 'all') return;
    const current = availableModels.find((model) => model.id === selectedId);
    const firstEnabled = availableModels.find((model) => model.category === category && model.web_enabled);
    if (current?.category === category && (current.web_enabled || !firstEnabled)) return;
    const firstMatching = firstEnabled || availableModels.find((model) => model.category === category);
    if (firstMatching) setSelectedId(firstMatching.id);
  }, [category, availableModels, selectedId]);

  useEffect(() => {
    if (!initialTasks.length || restoredTaskRef.current) return;
    const savedId = readActiveTaskId(workspaceScope);
    const taskKind = category === 'image' ? 'image' : 'video';
    const matchingTasks = initialTasks.filter((item) => item.kind === taskKind);
    const restored = matchingTasks.find((item) => item.id === savedId)
      || (workspaceScope ? undefined : matchingTasks.find((item) => item.state === 'completed') || matchingTasks[0]);
    restoredTaskRef.current = true;
    if (restored) updateTask(restored);
  }, [initialTasks, category, workspaceScope]);

  const selected = availableModels.find((model) => model.id === selectedId) || availableModels[0];
  const isMusicVideo = selected?.id === MUSIC_VIDEO_MODEL_ID;
  const filtered = useMemo(() => availableModels.filter((model) => {
    const matchesCategory = category === 'all' || model.category === category;
    const haystack = (model.name + ' ' + displayText(model.vendor) + ' ' + displayText(model.description) + ' ' + displayText(model.tags.join(' '))).toLowerCase();
    return matchesCategory && (!query.trim() || haystack.includes(query.trim().toLowerCase()));
  }).sort((left, right) => MODEL_COLLATOR.compare(left.name, right.name)), [availableModels, category, query]);

  const modelHistory = useMemo(() => Array.from(new Map([...initialTasks,...recentTasks].map(item=>[item.id,item])).values()).filter((item) => item.kind === (category === 'image' ? 'image' : 'video') && item.id !== task?.id).slice(0, 20), [initialTasks,recentTasks,task?.id,category]);

  const selectTask = (selectedTask: Task) => {
    updateTask(selectedTask);
    const result = selectedTask.result && typeof selectedTask.result === 'object' ? selectedTask.result as Record<string, unknown> : {};
    const providerModel = typeof result.model === 'string' ? result.model : '';
    const matchedModel = models.find((item) => item.provider_model === providerModel || item.id === 'comet:' + providerModel);
    if (matchedModel) setSelectedId(matchedModel.id);
  };

  useEffect(() => {
    if (!task || !task.result || typeof task.result !== 'object') return;
    const result = task.result as Record<string, unknown>;
    const providerModel = typeof result.model === 'string' ? result.model : '';
    const matchedModel = models.find((item) => item.provider_model === providerModel || item.id === 'comet:' + providerModel);
    if (matchedModel) setSelectedId(matchedModel.id);
  }, [task?.id, models]);

  const openModel = (model: ModelDefinition) => {
    if (model.id === 'suno-music') {
      window.location.assign('/app?feature=music');
      return;
    }
    setSelectedId(model.id); setError(null); setNotice(null); setPendingQuote(null);
    window.requestAnimationFrame(() => {
      composerRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  };

  const supportsReference = Boolean(
    isMusicVideo || (selected?.web_enabled && (
      (selected.category === 'image' && selected.image_edit_enabled)
      || (selected.category === 'video' && selected.video_image_to_video_enabled)
    )),
  );

  const invalidateMusicQuote = () => setMusicVideoQuote(null);

  const chooseReference = (file: File | null) => {
    setPendingQuote(null);
    if(file && (!['image/png','image/jpeg','image/webp'].includes(file.type)||!file.size||file.size>12*1024*1024)){setError('Выберите PNG, JPEG или WebP до 12 МБ.');return;}
    setMusicVideoAssets(null);
    invalidateMusicQuote();
    setReferenceFile(file);
    setReferencePreview(file ? URL.createObjectURL(file) : null);
    setReferenceSaving(Boolean(file));
    const saved = file ? saveReferenceFile(file, workspaceScope) : clearSavedReferenceFile(workspaceScope);
    void saved.catch((reason) => setError(reason instanceof Error ? reason.message : 'Не удалось сохранить изображение в браузере.'))
      .finally(() => setReferenceSaving(false));
  };

  const chooseMusicAudio = (file: File | null) => {
    if (file && file.size > 50_000_000) {
      setError('Аудиофайл должен быть меньше 50 МБ.');
      return;
    }
    if (file && !(/\.(?:mp3|wav|m4a|aac)$/i.test(file.name) || /^audio\/(?:mpeg|mp3|wav|x-wav|mp4|x-m4a|aac|x-aac)$/i.test(file.type))) {
      setError('Поддерживаются MP3, WAV, M4A и AAC.');
      return;
    }
    setError(null);
    musicAudioRef.current?.pause();
    setMusicSegmentPlaying(false);
    setMusicAudioFile(file);
    setMusicAudioUrl(file ? URL.createObjectURL(file) : null);
    setMusicAudioDuration(0);
    setMusicClipStart(0);
    setMusicTimecode('00:00');
    setMusicVideoAssets(null);
    invalidateMusicQuote();
  };

  const setMusicStart = (value: number) => {
    const maxStart = Math.floor(Math.max(0, musicAudioDuration - musicClipDuration));
    const safe = Math.min(maxStart, Math.max(0, Number.isFinite(value) ? value : 0));
    musicAudioRef.current?.pause();
    setMusicSegmentPlaying(false);
    setMusicClipStart(safe);
    setMusicTimecode(formatTimecode(safe));
    invalidateMusicQuote();
  };

  const playMusicSegment = () => {
    const player = musicAudioRef.current;
    if (!player || !musicAudioUrl) return;
    const typedStart = parseTimecode(musicTimecode);
    const maxStart = Math.floor(Math.max(0, musicAudioDuration - musicClipDuration));
    if (typedStart === null || typedStart > maxStart) {
      setError(typedStart === null ? 'Введите таймкод в формате ММ:СС, например 01:14.' : 'В песне не хватает времени для такого отрывка.');
      return;
    }
    if (Math.abs(typedStart - musicClipStart) > 0.01) setMusicStart(typedStart);
    player.currentTime = typedStart;
    setError(null);
    setMusicSegmentPlaying(true);
    void player.play().catch(() => setMusicSegmentPlaying(false));
  };

  const chooseMusicDuration = (duration: number) => {
    setMusicClipDuration(duration);
    const maxStart = Math.floor(Math.max(0, musicAudioDuration - duration));
    musicAudioRef.current?.pause();
    setMusicSegmentPlaying(false);
    if (musicClipStart > maxStart) {
      setMusicClipStart(maxStart);
      setMusicTimecode(formatTimecode(maxStart));
    }
    invalidateMusicQuote();
  };

  const poll = async (taskId: string): Promise<Task> => {
    const existing = pollingTasksRef.current.get(taskId);
    if (existing) return existing;
    const pending = (async () => {
      for (let attempt = 0; attempt < 600; attempt += 1) {
        let current: Task;
        try { current = await apiClient.getTask(taskId); }
        catch (reason) {
          if (reason && typeof reason === 'object' && 'status' in reason && [401,403,404].includes(Number(reason.status))) throw reason;
          await new Promise(resolve => window.setTimeout(resolve, 3000));
          continue;
        }
        if (activeTaskIdRef.current === taskId) updateTask(current);
        if (['completed', 'failed', 'retryable'].includes(current.state)) return current;
        await new Promise((resolve) => window.setTimeout(resolve, 2000));
      }
      throw new Error('Задача занимает больше обычного времени. Результат можно открыть из истории.');
    })();
    pollingTasksRef.current.set(taskId, pending);
    try { return await pending; }
    finally { pollingTasksRef.current.delete(taskId); }
  };

  useEffect(() => {
    if (!task || ['completed', 'failed', 'retryable'].includes(task.state)) return;
    void poll(task.id).catch((reason) => {
      if (activeTaskIdRef.current === task.id) setError(displayText(reason instanceof Error ? reason.message : 'Не удалось восстановить задачу.'));
    });
  }, [task?.id]);

  const downloadResult = async () => {
    if (!task || !['image','video'].includes(task.kind)) return;
    try {
      const file = await (task.kind==='image'?apiClient.createPhotoDownload(task.id):apiClient.createVideoDownload(task.id));
      const tg = window.Telegram?.WebApp;
      if (tg?.downloadFile) tg.downloadFile({url:file.url,file_name:file.file_name}, accepted => {if(!accepted)setNotice('Скачивание не подтверждено.');});
      else if (tg?.openLink) tg.openLink(file.url);
      else {const link=document.createElement('a');link.href=file.url;link.download=file.file_name;link.rel='noreferrer';document.body.appendChild(link);link.click();link.remove();}
    } catch (reason) {setError(reason instanceof Error ? reason.message : 'Не удалось скачать видео.');}
  };

  const requireConfirmation = Boolean(workspaceScope || selected?.category === 'video' || selected?.category === 'image');
  const activeQuote = pendingQuote && pendingQuote.modelId === selected?.id && pendingQuote.prompt === prompt.trim() && pendingQuote.reference === referenceFile ? pendingQuote : null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected || !prompt.trim() || busy || referenceSaving || (requireImageReference && (!referenceFile || !supportsReference))) return;
    if(referenceFile && !supportsReference){setError('Выберите модель с поддержкой редактирования или уберите референс.');return;}
    if (!isAuthenticated) {
      setError(null);
      setNotice('Войдите через Telegram, чтобы запустить генерацию. Ваш запрос останется в форме.');
      onRequireAuth?.();
      return;
    }
    setBusy(true); setError(null); setNotice(null);
    try {
      if (!isMusicVideo && (!selected.web_enabled || selected.status !== 'ready')) throw new Error(selected.warning || 'Web-генерация для этой модели ещё не подключена.');
      if (isMusicVideo) {
        const typedStart = parseTimecode(musicTimecode);
        const maxStart = Math.floor(Math.max(0, musicAudioDuration - musicClipDuration));
        if (typedStart === null) throw new Error('Введите таймкод начала в формате ММ:СС, например 01:14.');
        if (typedStart > maxStart) throw new Error('Выбранный таймкод не оставляет места для всего отрывка. Выберите более раннее начало.');
        if (Math.abs(typedStart - musicClipStart) > 0.01) {
          setMusicStart(typedStart);
          setNotice(`Таймкод установлен на ${formatTimecode(typedStart)}. Прослушайте обновлённый отрывок и нажмите ещё раз.`);
          return;
        }
        if (!referenceFile) throw new Error('Загрузите портрет исполнителя.');
        if (!musicAudioFile || !musicAudioDuration) throw new Error('Загрузите и прослушайте исходную песню.');
        if (musicAudioDuration < musicClipDuration || musicClipStart + musicClipDuration > musicAudioDuration + 0.05) {
          throw new Error('Выбранный отрывок выходит за длительность песни. Уменьшите длительность или выберите другое начало.');
        }
        if (!musicVideoQuote) {
          const projects = await apiClient.getProjects();
          const project = projects.find((item) => item.name === 'Вокальные клипы') || await apiClient.createProject('Вокальные клипы');
          let assets = musicVideoAssets;
          if (!assets) {
            const imageAsset = await apiClient.createAsset(project.id, referenceFile);
            await apiClient.uploadAsset(imageAsset.id, referenceFile);
            const extensionMime = /\.wav$/i.test(musicAudioFile.name) ? 'audio/wav'
              : /\.(?:m4a|mp4)$/i.test(musicAudioFile.name) ? 'audio/mp4'
                : /\.aac$/i.test(musicAudioFile.name) ? 'audio/aac' : 'audio/mpeg';
            const acceptedAudioTypes = ['audio/mpeg', 'audio/mp3', 'audio/wav', 'audio/x-wav', 'audio/mp4', 'audio/x-m4a', 'audio/aac', 'audio/x-aac'];
            const audioType = acceptedAudioTypes.includes(musicAudioFile.type) ? musicAudioFile.type : extensionMime;
            const normalizedAudio = new File([musicAudioFile], musicAudioFile.name, { type: audioType });
            const audioAsset = await apiClient.createAsset(project.id, normalizedAudio);
            await apiClient.uploadAsset(audioAsset.id, normalizedAudio);
            assets = { imageId: imageAsset.id, audioId: audioAsset.id };
            setMusicVideoAssets(assets);
          }
          const payload: Record<string, unknown> = {
            prompt: prompt.trim(), model_id: MUSIC_VIDEO_MODEL_ID,
            asset_ids: [assets.imageId, assets.audioId],
            reference_asset_id: assets.imageId, audio_asset_id: assets.audioId,
            start_seconds: Number(musicClipStart.toFixed(2)), seconds: musicClipDuration,
          };
          const estimate = await apiClient.estimate('video', payload);
          setMusicVideoQuote({ credits: estimate.credits, estimateToken: estimate.estimate_token, payload });
          setNotice(`Отрывок ${formatTimecode(musicClipStart)}–${formatTimecode(musicClipStart + musicClipDuration)} · ${musicClipDuration} сек. Стоимость: ${estimate.credits} кредитов. Нажмите ещё раз, чтобы подтвердить запуск.`);
          return;
        }
        const confirmed = await apiClient.confirm({
          kind: 'video', payload: musicVideoQuote.payload,
          idempotency_key: 'web-vocal-video-' + crypto.randomUUID(),
          estimated_credits: musicVideoQuote.credits,
          estimate_token: musicVideoQuote.estimateToken,
        });
        updateTask(confirmed);
        const completed = await poll(confirmed.id);
        if (completed.state !== 'completed') throw new Error(completed.error || 'Вокальный клип не завершён.');
        setMusicVideoQuote(null);
        setNotice(`Клип готов. Использован отрывок ${formatTimecode(musicClipStart)}–${formatTimecode(musicClipStart + musicClipDuration)} исходной песни.`);
        return;
      }
      let quote = requireConfirmation ? activeQuote : null;
      if (!quote) {
      const payload: Record<string, unknown> = { prompt: prompt.trim(), model_id: selected.id };
      if (referenceFile && supportsReference) {
        const projects = await apiClient.getProjects();
        const project = projects.find((item) => item.name === 'Web-модели') || await apiClient.createProject('Web-модели');
        const asset = await apiClient.createAsset(project.id, referenceFile);
        await apiClient.uploadAsset(asset.id, referenceFile);
        payload.asset_ids = [asset.id];
      }
      const estimate = await apiClient.estimate(selected.kind, payload);
      quote = { modelId: selected.id, kind: selected.kind, prompt: prompt.trim(), reference: referenceFile, payload, estimate, idempotencyKey: 'web-model-' + crypto.randomUUID() };
      if (requireConfirmation) { setPendingQuote(quote); return; }
      }
      const confirmed = await apiClient.confirm({ kind: quote.kind, payload: quote.payload, idempotency_key: quote.idempotencyKey, estimated_credits: quote.estimate.credits, estimate_token: quote.estimate.estimate_token });
      setPendingQuote(null);
      updateTask(confirmed);
      const completed = await poll(confirmed.id);
      if (completed.state !== 'completed') throw new Error(completed.error || 'Модель не завершила задачу.');
      setNotice(selected.name + ' завершила задачу; результат сохранён в истории.');
    } catch (reason) { setError(displayText(reason instanceof Error ? reason.message : 'Не удалось запустить модель')); }
    finally { setBusy(false); }
  };

    const allCategoryItems = categories.length ? categories : Object.entries(categoryLabels).map(([id, label]) => ({ id, label }));
  const categoryItems = workspaceScope && initialCategory ? allCategoryItems.filter((item) => item.id === initialCategory) : allCategoryItems;

  return (
    <section id="model-hub" className="model-hub" aria-label="Каталог моделей">
      <div className="model-hero">
        <div>
          <div className="eyebrow">Рабочее пространство NEYRONIX</div>
          <h1>{category === 'video' ? 'Создать видео' : category === 'image' ? 'Создать изображение' : 'Выберите AI-модель'}</h1>
          <p>{category === 'video' ? 'Выберите модель, опишите сцену или загрузите исходный кадр. Подтвердите запуск и получите MP4 в этом окне.' : category === 'image' ? 'Выберите модель, опишите нужный визуал или добавьте референс. Результат появится здесь и сохранится в истории.' : 'Опишите задачу, выберите модель и получите результат в истории.'}</p>
          <div className="model-hero-actions">
            {category === 'all' && <a className="button ghost" href="/app?section=scenarios">Готовые сценарии ↗</a>}
            
          </div>
          {catalogMeta && typeof catalogMeta.items === 'number' && <small className="catalog-sync-note">Моделей в каталоге: {catalogMeta.items}</small>}
        </div>
        <div className="model-hero-orb"><span>AI</span><small>единое ядро</small></div>
      </div>
      <div className="model-flow"><span>01 Выберите модель</span><b>→</b><span>02 Опишите задачу</span><b>→</b><span>03 Смотрите результат в истории</span></div>
      {task && <section className="model-result model-result--pinned" aria-live="polite"><div className="section-title"><h3>{task.kind === 'video' ? 'Результат видео' : 'Результат изображения'}</h3><span>{taskStateLabel(task.state)}</span></div>{task.state === 'completed' ? resultValue(task, videoMediaUrl, videoMediaError, () => void downloadResult()) : <p>{displayText(task.error || 'Обрабатываем задачу…')}</p>}{modelHistory.length > 0 && <details className="model-result-history"><summary>Недавние результаты ({modelHistory.length})</summary><div className="model-result-history-list">{modelHistory.map((item) => { const result = item.result && typeof item.result === 'object' ? item.result as Record<string, unknown> : {}; const modelName = typeof result.model === 'string' ? models.find((model) => model.provider_model === result.model || model.id === 'comet:' + result.model)?.name : undefined; return <button key={item.id} type="button" onClick={() => selectTask(item)}><span>{modelName || (item.kind === 'video' ? 'Видео' : 'Изображение')}</span><small>{taskStateLabel(item.state)}</small></button>; })}</div></details>}</section>}
      <div className="model-toolbar">
        <div className="model-categories">{categoryItems.map((item) => <button key={item.id} className={category === item.id ? 'active' : ''} type="button" onClick={() => setCategory(item.id)}>{item.label}</button>)}</div>
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Найти модель или задачу…" aria-label="Поиск моделей" />
      </div>
      <div className="model-grid">
        {filtered.map((model) => <button key={model.id} type="button" className={`model-card ${selected?.id === model.id ? 'selected' : ''} status-${model.status}`} onClick={() => openModel(model)}>
          <div className={`model-art art-${model.category}`}><span>{iconByCategory[model.category] || '✦'}</span><small>{displayText(model.vendor) || 'NEYRONIX'}</small></div>
          <div className="model-card-body">
            <div className="model-card-title"><strong>{model.name}</strong><span className={`model-status status-${model.status}`}>{statusLabel(model)}</span></div>
            <div className="model-delivery">{deliveryLabel(model)}</div>
            <p>{displayText(model.description)}</p>
            <div className="model-tags">{(model.capabilities || model.tags).map(displayText).filter(Boolean).slice(0, 3).map((capability) => <span key={capability}>{capability}</span>)}</div>
            {model.credits !== null && <small className="model-price">от {model.credits} кредитов</small>}
          </div>
        </button>)}
      </div>
      {requireImageReference && !selected && <p role="status">Ищем подключённые модели редактирования изображений. Если список пуст, генерация недоступна.</p>}
      {selected && <section ref={composerRef} className="model-composer">
        <div className="model-composer-heading">
          <div><div className="section-kicker">Выбранная нейросеть</div><h2>{selected.name}</h2><p>{displayText(selected.description)}</p></div>
          <span className={`model-status status-${selected.status}`}>{statusLabel(selected)}</span>
        </div>
        {(selected.capabilities || []).length > 0 && <div className="model-capability-list">{(selected.capabilities || []).map(displayText).filter(Boolean).map((capability) => <span key={capability}>✦ {capability}</span>)}</div>}
        {selected.warning && <div className="model-warning">⚠️ {displayText(selected.warning)}</div>}
        {error && <div className="alert" role="alert">{displayText(error)}</div>}
        {notice && <div className="medical-notice" role="status">{displayText(notice)}</div>}
        {!selected.web_enabled && !isMusicVideo ? <div className="model-room-pending"><strong>Web-генерация пока не подключена</strong><p>Модель отображается в каталоге, но запуск генерации для неё ещё недоступен.</p></div> : <form onSubmit={submit}>
          {isMusicVideo && !selected.web_enabled && <div className="model-room-pending"><strong>Генерация клипа пока не подключена</strong><p>Загрузку песни, выбор таймкода и прослушивание можно подготовить здесь. Кнопка запуска станет доступна после подключения Seedance и Kling.</p></div>}
          <label className="model-prompt"><span>{isMusicVideo ? 'Что происходит в клипе' : referenceFile ? (selected.category === 'video' ? 'Как оживить изображение' : 'Что изменить в изображении') : 'Опишите, что нужно создать'}</span><textarea rows={5} value={prompt} onChange={(event) => { setPrompt(event.target.value); if (isMusicVideo) invalidateMusicQuote(); }} placeholder={`Например: ${isMusicVideo ? 'один исполнитель поёт припев, мягкий сценический свет, плавный наезд камеры, вертикально 9:16' : selected.category === 'text' ? 'составь коммерческое предложение для виллы на Самуи' : selected.category === 'video' ? 'медленный наезд камеры, робот приветливо поднимает руку, естественное движение' : 'создай визуал в стиле NEYRONIX с бирюзовым светом'}`} /></label>
          {supportsReference && <label className="model-reference-upload"><span>{isMusicVideo ? 'Портрет исполнителя' : selected.category === 'video' ? 'Исходное изображение для image-to-video' : 'Референс для редактирования'}</span><input type="file" accept="image/png,image/jpeg,image/webp" disabled={!referenceRestored || referenceSaving} onChange={(event) => chooseReference(event.target.files?.[0] || null)} /><small>{isMusicVideo ? 'Один человек, лицо хорошо видно и направлено к камере.' : selected.category === 'video' ? 'Seedance сохранит исходный кадр как основу и добавит описанное движение.' : 'GPT Image и Qwen-Image смогут изменить загруженное изображение по твоему описанию.'}</small></label>}
          {referencePreview && <div className="model-reference-preview-wrap"><img className="model-reference-preview" src={referencePreview} alt="Выбранный референс" /><div className="model-reference-preview-actions"><small>{referenceSaving ? 'Сохраняем изображение…' : 'Изображение сохранено в браузере'}</small><button className="model-reference-remove" type="button" onClick={() => chooseReference(null)}>Убрать изображение</button></div></div>}{!supportsReference && referenceFile && <small>Для выбранной модели загрузка изображения недоступна; файл сохранён и не будет отправлен.</small>}
          {isMusicVideo && <div className="music-video-audio-panel">
            <div className="music-video-source-modes" role="group" aria-label="Источник песни">
              <button type="button" className={musicAudioSourceMode === 'upload' ? 'active' : ''} aria-pressed={musicAudioSourceMode === 'upload'} onClick={() => { if (musicAudioSourceMode !== 'upload') chooseMusicAudio(null); setMusicAudioSourceMode('upload'); }}>Загрузить готовую песню</button>
              <button type="button" className={musicAudioSourceMode === 'create' ? 'active' : ''} aria-pressed={musicAudioSourceMode === 'create'} onClick={() => { if (musicAudioSourceMode !== 'create') chooseMusicAudio(null); setMusicAudioSourceMode('create'); }}>Создать песню через Suno</button>
            </div>
            {musicAudioSourceMode === 'upload' && <label className="model-reference-upload"><span>Своя песня или вокальный MP3</span><input type="file" accept="audio/mpeg,audio/mp3,audio/wav,audio/x-wav,audio/mp4,audio/x-m4a,audio/aac,audio/x-aac,.mp3,.wav,.m4a,.aac" onChange={(event) => { chooseMusicAudio(event.target.files?.[0] || null); event.target.value = ''; }} /><small>Загрузите песню целиком, затем выберите начало и длительность фрагмента для клипа.</small></label>}
            <MusicVideoSongComposer hidden={musicAudioSourceMode !== 'create'} isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} onUseTrack={chooseMusicAudio} />
            {musicAudioFile && <div className="music-video-audio-controls">
              <strong>{musicAudioFile.name}</strong>
              {musicAudioUrl && <audio ref={musicAudioRef} className="music-video-audio-player" src={musicAudioUrl} controls preload="metadata"
                onLoadedMetadata={(event) => {
                  const duration = Number.isFinite(event.currentTarget.duration) ? event.currentTarget.duration : 0;
                  setMusicAudioDuration(duration);
                  const maxStart = Math.floor(Math.max(0, duration - musicClipDuration));
                  if (musicClipStart > maxStart) setMusicStart(maxStart);
                }}
                onTimeUpdate={(event) => {
                  const player = event.currentTarget;
                  if (musicSegmentPlaying && player.currentTime >= musicClipStart + musicClipDuration) {
                    player.pause();
                    player.currentTime = musicClipStart + musicClipDuration;
                    setMusicSegmentPlaying(false);
                  }
                }}
                onPlay={() => setMusicSegmentPlaying(true)}
                onPause={() => setMusicSegmentPlaying(false)} />}
              <div className="music-video-duration-options" aria-label="Длительность фрагмента">
                {[10, 15, 30, 60].map((duration) => <button key={duration} type="button" className={musicClipDuration === duration ? 'active' : ''} disabled={musicAudioDuration > 0 && duration > musicAudioDuration} onClick={() => chooseMusicDuration(duration)}>{duration} сек</button>)}
              </div>
              <label className="music-video-timecode"><span>Начало выбранного отрывка</span><input value={musicTimecode} inputMode="numeric" placeholder="01:14" onChange={(event) => { setMusicTimecode(event.target.value); invalidateMusicQuote(); }} onBlur={() => {
                const parsed = parseTimecode(musicTimecode);
                if (parsed === null) setError('Введите таймкод в формате ММ:СС, например 01:14.');
                else if (parsed > Math.floor(Math.max(0, musicAudioDuration - musicClipDuration))) setError('В песне не хватает времени для такого отрывка.');
                else { setError(null); setMusicStart(parsed); }
              }} onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); const parsed = parseTimecode(musicTimecode); if (parsed !== null) setMusicStart(parsed); } }} /><small>Формат ММ:СС, например 01:14. Длительность трека: {musicAudioDuration ? formatTimecode(musicAudioDuration) : 'считываем…'}.</small></label>
              <input className="music-video-timeline" type="range" min={0} max={Math.floor(Math.max(0, musicAudioDuration - musicClipDuration))} step={1} value={Math.min(musicClipStart, Math.floor(Math.max(0, musicAudioDuration - musicClipDuration)))} disabled={!musicAudioDuration || musicAudioDuration < musicClipDuration} onChange={(event) => setMusicStart(Number(event.target.value))} aria-label="Начало музыкального фрагмента" />
              <div className="music-video-segment-summary"><span>{formatTimecode(musicClipStart)}–{formatTimecode(musicClipStart + musicClipDuration)} · {musicClipDuration} сек</span><button type="button" className="button ghost" disabled={!musicAudioDuration || musicAudioDuration < musicClipDuration} onClick={playMusicSegment}>{musicSegmentPlaying ? 'Отрывок играет…' : '▶ Прослушать отрывок'}</button></div>
              <button type="button" className="model-reference-remove" onClick={() => chooseMusicAudio(null)}>Убрать песню</button>
            </div>}
          </div>}
          {requireImageReference && !referenceFile && <p>Загрузите изображение, которое вы вправе редактировать.</p>}
          {activeQuote && <div className="medical-notice" role="status">Стоимость: {activeQuote.estimate.credits} кредитов. Генерация ещё не запущена.<button type="button" className="button ghost" disabled={busy} onClick={() => setPendingQuote(null)}>Отменить расчёт</button></div>}
          <div className="model-submit-row"><span>{isMusicVideo && musicVideoQuote ? `Цена подтверждена: ${musicVideoQuote.credits} кредитов` : activeQuote ? `${activeQuote.estimate.credits} кредитов` : selected.credits ? `Ориентировочно ${selected.credits} кредитов` : isMusicVideo ? 'Сначала увидите стоимость; запуск — только после второго нажатия.' : 'Стоимость уточняется'}</span><button className="button primary" type="submit" disabled={busy || referenceSaving || selected.status !== 'ready' || !prompt.trim() || (requireImageReference && (!referenceFile || !supportsReference)) || (isMusicVideo && (!referenceFile || !musicAudioFile || !musicAudioDuration || musicAudioDuration < musicClipDuration))}>{busy ? 'Обрабатываем…' : !isAuthenticated ? 'Войти и запустить' : isMusicVideo ? (musicVideoQuote ? `Подтвердить запуск · ${musicVideoQuote.credits} кр.` : 'Проверить цену и отрывок') : requireConfirmation ? (activeQuote ? 'Подтвердить и запустить ✨' : 'Рассчитать стоимость') : referenceFile ? (selected.category === 'video' ? 'Создать видео ✨' : 'Изменить изображение ✨') : 'Запустить модель ✨'}</button></div>
        </form>}

      </section>}
      {category === 'all' && <p className="model-hub-note">Нейросети и провайдеры находятся здесь. Медицина, селфи, реклама, документы и другие пользовательские цепочки находятся отдельно в разделе «Готовые сценарии».</p>}
    </section>
  );
}
