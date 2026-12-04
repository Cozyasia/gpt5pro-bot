import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { apiClient, apiMediaUrl, ModelDefinition, Task } from '../../api/client';

type Props = { demo?: boolean; initialTasks?: Task[] };

const fallbackModels: ModelDefinition[] = [
  { id: 'gpt-chat', name: 'GPT / NEYRONIX Chat', vendor: 'OpenAI / Comet', category: 'text', kind: 'text', description: 'Тексты, документы, анализ и рабочие материалы.', input_types: ['text', 'document', 'image'], tags: ['чат', 'документы'], credits: 1, status: 'ready', web_enabled: true, telegram_enabled: true, source: 'native', room_status: 'ready' },
  { id: 'openai-images', name: 'Images', vendor: 'OpenAI', category: 'image', kind: 'image', description: 'Генерация визуалов и рабочих материалов.', input_types: ['text', 'image'], tags: ['генерация', 'визуал'], credits: 10, status: 'ready', web_enabled: true, telegram_enabled: true, source: 'native', room_status: 'ready' },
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
  if (model.status === 'catalog') return 'В каталоге Comet';
  if (model.status === 'telegram') return 'Модель в Telegram';
  if (model.status === 'not_configured') return 'Нужно настроить провайдера';
  return 'Следующий этап';
}

function deliveryLabel(model: ModelDefinition) {
  if (model.delivery === 'web_and_telegram') return 'Web + Telegram';
  if (model.delivery === 'web') return 'WebApp';
  if (model.delivery === 'telegram' || model.status === 'telegram') return 'Через Telegram';
  if (model.delivery === 'web_pending') return 'Web после настройки';
  if (model.status === 'ready' && model.source === 'comet') return 'CometAPI · Web-комната';
  if (model.delivery === 'comet_catalog' || model.source === 'comet') return 'CometAPI · Web-комната готовится';
  return 'В реестре';
}

function resultValue(task: Task | null, mediaUrl: string | null, mediaError: string | null) {
  if (!task?.result) return null;
  if (typeof task.result === 'string') return <pre className="model-result-text">{task.result}</pre>;
  const value = task.result as Record<string, unknown>;
  const videoRawUrl = typeof value.video_url === 'string' ? value.video_url : null;
  const rawUrl = typeof value.image_url === 'string' ? value.image_url : videoRawUrl || (typeof value.url === 'string' ? value.url : null);
  const isProtectedVideo = Boolean(videoRawUrl && videoRawUrl.startsWith('/api/'));
  if (isProtectedVideo && !mediaUrl) return <p>{mediaError || 'Подготавливаем видеоплеер…'}</p>;
  const url = mediaUrl || (rawUrl ? apiMediaUrl(rawUrl) : null);
  if (url && videoRawUrl) return <div className="model-result-media"><video className="model-result-video" src={url} controls playsInline /><a className="model-result-link" href={url} target="_blank" rel="noreferrer">Открыть видео ↗</a></div>;
  if (url) return <div className="model-result-media"><img className="model-result-image" src={url} alt="Результат генерации" /><a className="model-result-link" href={url} target="_blank" rel="noreferrer">Открыть результат ↗</a></div>;
  return <pre className="model-result-text">{JSON.stringify(task.result, null, 2)}</pre>;
}

export function ModelHub({ demo = false, initialTasks = [] }: Props) {
  const [models, setModels] = useState<ModelDefinition[]>(fallbackModels);
  const [categories, setCategories] = useState<Array<{ id: string; label: string }>>([]);
  const [catalogMeta, setCatalogMeta] = useState<Record<string, unknown> | null>(null);
  const [category, setCategory] = useState('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState('gpt-chat');
  const [prompt, setPrompt] = useState('');
  const [referenceFile, setReferenceFile] = useState<File | null>(null);
  const [referencePreview, setReferencePreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [task, setTask] = useState<Task | null>(null);
  const [videoMediaUrl, setVideoMediaUrl] = useState<string | null>(null);
  const [videoMediaError, setVideoMediaError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const composerRef = useRef<HTMLElement | null>(null);

  const protectedVideoUrl = task?.state === 'completed'
    && task.kind === 'video'
    && task.result
    && typeof task.result === 'object'
    && typeof (task.result as Record<string, unknown>).video_url === 'string'
    && String((task.result as Record<string, unknown>).video_url).startsWith('/api/')
    ? String((task.result as Record<string, unknown>).video_url)
    : null;

  useEffect(() => {
    if (!protectedVideoUrl || !task) {
      setVideoMediaUrl(null);
      setVideoMediaError(null);
      return undefined;
    }
    let disposed = false;
    let objectUrl: string | null = null;
    setVideoMediaUrl(null);
    setVideoMediaError(null);
    void apiClient.downloadVideo(task.id)
      .then((url) => {
        objectUrl = url;
        if (disposed) URL.revokeObjectURL(url);
        else setVideoMediaUrl(url);
      })
      .catch((reason) => {
        if (!disposed) setVideoMediaError(reason instanceof Error ? reason.message : 'Не удалось подготовить видеоплеер.');
      });
    return () => {
      disposed = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [protectedVideoUrl, task?.id]);

  useEffect(() => {
    if (demo) return;
    void apiClient.getModels().then((response) => { setModels(response.items); setCategories(response.categories); setCatalogMeta(response.meta?.comet || null); }).catch(() => undefined);
  }, [demo]);

  useEffect(() => {
    if (demo || !initialTasks.length) return;
    const latestVideo = initialTasks.find((item) => item.kind === 'video' && item.state === 'completed');
    if (!latestVideo) return;
    setTask(latestVideo);
    const result = latestVideo.result && typeof latestVideo.result === 'object'
      ? latestVideo.result as Record<string, unknown>
      : {};
    const providerModel = typeof result.model === 'string' ? result.model : '';
    if (providerModel) {
      const matchedModel = models.find((item) => item.provider_model === providerModel || item.id === `comet:${providerModel}`);
      if (matchedModel) setSelectedId(matchedModel.id);
    }
  }, [demo, initialTasks, models]);

  const selected = models.find((model) => model.id === selectedId) || models[0];
  const filtered = useMemo(() => models.filter((model) => {
    const matchesCategory = category === 'all' || model.category === category;
    const haystack = `${model.name} ${model.vendor} ${model.description} ${model.tags.join(' ')}`.toLowerCase();
    return matchesCategory && (!query.trim() || haystack.includes(query.trim().toLowerCase()));
  }), [models, category, query]);

  const openModel = (model: ModelDefinition) => {
    setSelectedId(model.id); setTask(null); setVideoMediaUrl(null); setVideoMediaError(null); setError(null); setNotice(null); setReferenceFile(null); setReferencePreview(null);
    window.requestAnimationFrame(() => {
      composerRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  };

  const supportsReference = Boolean(
    selected?.web_enabled && (
      (selected.category === 'image' && selected.image_edit_enabled)
      || (selected.category === 'video' && selected.video_image_to_video_enabled)
    ),
  );

  const poll = async (taskId: string) => {
    for (let attempt = 0; attempt < 180; attempt += 1) {
      const current = await apiClient.getTask(taskId);
      setTask(current);
      if (['completed', 'failed', 'retryable'].includes(current.state)) return current;
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }
    throw new Error('Задача занимает больше обычного времени. Результат можно открыть из истории.');
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected || !prompt.trim() || busy) return;
    setBusy(true); setError(null); setNotice(null); setTask(null);
    try {
      if (demo) {
        setTask({ id: 'demo-model', kind: selected.kind, state: 'completed', result: `Демо-результат для ${selected.name}` });
        return;
      }
      if (!selected.web_enabled || selected.status !== 'ready') throw new Error(selected.warning || 'Web-комната для этой модели ещё не подключена.');
      const payload: Record<string, unknown> = { prompt: prompt.trim(), model_id: selected.id };
      if (referenceFile) {
        const projects = await apiClient.getProjects();
        const project = projects.find((item) => item.name === 'Web-модели') || await apiClient.createProject('Web-модели');
        const asset = await apiClient.createAsset(project.id, referenceFile);
        await apiClient.uploadAsset(asset.id, referenceFile);
        payload.asset_ids = [asset.id];
      }
      const estimate = await apiClient.estimate(selected.kind, payload);
      const confirmed = await apiClient.confirm({ kind: selected.kind, payload, idempotency_key: `web-model-${crypto.randomUUID()}`, estimated_credits: estimate.credits, estimate_token: estimate.estimate_token });
      const completed = await poll(confirmed.id);
      if (completed.state !== 'completed') throw new Error(completed.error || 'Провайдер не завершил задачу.');
      setNotice(`${selected.name} завершил задачу; результат сохранён в истории.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось запустить модель'); }
    finally { setBusy(false); }
  };

  const categoryItems = categories.length ? categories : Object.entries(categoryLabels).map(([id, label]) => ({ id, label }));

  return (
    <section id="model-hub" className="model-hub" aria-label="Каталог моделей">
      <div className="model-hero">
        <div>
          <div className="eyebrow">Каталог моделей NEYRONIX</div>
          <h1>Выберите AI-модель</h1>
          <p>Здесь собраны именно нейросети и провайдеры: текст, изображения, видео и звук. Готовые пользовательские маршруты — медицина, селфи, реклама и другие — находятся отдельно в каталоге сценариев.</p>
          <div className="model-hero-actions">
            <a className="button ghost" href="/app?section=scenarios">Готовые сценарии ↗</a>
            <a className="model-inline-link" href="https://neyro-studio-ui.onrender.com/">← Все направления</a>
          </div>
          {catalogMeta && typeof catalogMeta.items === 'number' && <small className="catalog-sync-note">Синхронизировано из CometAPI: {catalogMeta.items} моделей</small>}
        </div>
        <div className="model-hero-orb"><span>AI</span><small>единое ядро</small></div>
      </div>
      <div className="model-flow"><span>01 Выберите модель</span><b>→</b><span>02 Опишите задачу</span><b>→</b><span>03 Получите результат в проекте</span></div>
      <div className="model-toolbar">
        <div className="model-categories">{categoryItems.map((item) => <button key={item.id} className={category === item.id ? 'active' : ''} type="button" onClick={() => setCategory(item.id)}>{item.label}</button>)}</div>
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Найти модель или задачу…" aria-label="Поиск моделей" />
      </div>
      <div className="model-grid">
        {filtered.map((model) => <button key={model.id} type="button" className={`model-card ${selected?.id === model.id ? 'selected' : ''} status-${model.status}`} onClick={() => openModel(model)}>
          <div className={`model-art art-${model.category}`}><span>{iconByCategory[model.category] || '✦'}</span><small>{model.vendor}</small></div>
          <div className="model-card-body">
            <div className="model-card-title"><strong>{model.name}</strong><span className={`model-status status-${model.status}`}>{statusLabel(model)}</span></div>
            <div className="model-delivery">{deliveryLabel(model)}</div>
            <p>{model.description}</p>
            <div className="model-tags">{(model.capabilities || model.tags).slice(0, 3).map((capability) => <span key={capability}>{capability}</span>)}</div>
            {model.credits !== null && <small className="model-price">от {model.credits} кредитов</small>}
          </div>
        </button>)}
      </div>
      {selected && <section ref={composerRef} className="model-composer">
        <div className="model-composer-heading">
          <div><div className="section-kicker">Выбранная нейросеть</div><h2>{selected.name}</h2><p>{selected.description}</p>{selected.source === 'comet' && selected.provider_model && <small className="model-provider-id">Comet model ID: {selected.provider_model}</small>}</div>
          <span className={`model-status status-${selected.status}`}>{statusLabel(selected)}</span>
        </div>
        {(selected.capabilities || []).length > 0 && <div className="model-capability-list">{(selected.capabilities || []).map((capability) => <span key={capability}>✦ {capability}</span>)}</div>}
        {selected.warning && <div className="model-warning">⚠️ {selected.warning}</div>}
        {error && <div className="alert" role="alert">{error}</div>}
        {notice && <div className="medical-notice" role="status">{notice}</div>}
        {!selected.web_enabled ? <div className="model-room-pending"><strong>Каталог подключен, Web-комната ещё не опубликована</strong><p>Модель уже найдена у CometAPI и добавлена в единый список. Перед открытием генерации мы отдельно проверяем входные форматы, стоимость, асинхронный результат и безопасное сохранение файлов.</p></div> : <form onSubmit={submit}>
          <label className="model-prompt"><span>{referenceFile ? (selected.category === 'video' ? 'Как оживить изображение' : 'Что изменить в изображении') : 'Опишите, что нужно создать'}</span><textarea rows={5} value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder={`Например: ${selected.category === 'text' ? 'составь коммерческое предложение для виллы на Самуи' : selected.category === 'video' ? 'медленный наезд камеры, робот приветливо поднимает руку, естественное движение' : 'создай визуал в стиле NEYRONIX с бирюзовым светом'}`} /></label>
          {supportsReference && <label className="model-reference-upload"><span>{selected.category === 'video' ? 'Исходное изображение для image-to-video' : 'Референс для редактирования'}</span><input type="file" accept="image/png,image/jpeg,image/webp" onChange={(event) => { const file = event.target.files?.[0] || null; setReferenceFile(file); setReferencePreview(file ? URL.createObjectURL(file) : null); }} /><small>{selected.category === 'video' ? 'Seedance сохранит исходный кадр как основу и добавит описанное движение.' : 'GPT Image и Qwen-Image смогут изменить загруженное изображение по твоему описанию.'}</small></label>}
          {referencePreview && <img className="model-reference-preview" src={referencePreview} alt="Выбранный референс" />}
          <div className="model-submit-row"><span>{selected.credits ? `Ориентировочно ${selected.credits} кредитов` : 'Стоимость уточняется'}</span><button className="button primary" type="submit" disabled={busy || selected.status !== 'ready' || !prompt.trim()}>{busy ? 'Запускаем…' : referenceFile ? (selected.category === 'video' ? 'Создать видео ✨' : 'Изменить изображение ✨') : 'Запустить модель ✨'}</button></div>
        </form>}
        {task && <div className="model-result"><div className="section-title"><h3>Результат</h3><span>{task.state}</span></div>{task.state === 'completed' ? resultValue(task, videoMediaUrl, videoMediaError) : <p>{task.error || 'Обрабатываем задачу…'}</p>}</div>}
      </section>}
      <p className="model-hub-note">Нейросети и провайдеры находятся здесь. Медицина, селфи, реклама, документы и другие пользовательские цепочки находятся отдельно в разделе «Готовые сценарии».</p>
    </section>
  );
}
