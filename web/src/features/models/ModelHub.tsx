import { FormEvent, useEffect, useMemo, useState } from 'react';
import { apiClient, ModelDefinition, Task } from '../../api/client';

type Props = { demo?: boolean; initialTasks?: Task[] };

const fallbackModels: ModelDefinition[] = [
  { id: 'gpt-chat', name: 'GPT / NEYRONIX Chat', vendor: 'OpenAI / Comet', category: 'text', kind: 'text', description: 'Тексты, документы, анализ и рабочие материалы.', input_types: ['text', 'document', 'image'], tags: ['чат', 'документы'], credits: 1, status: 'ready', web_enabled: true, telegram_enabled: true },
  { id: 'openai-images', name: 'Images', vendor: 'OpenAI', category: 'image', kind: 'image', description: 'Генерация визуалов и рабочих материалов.', input_types: ['text', 'image'], tags: ['генерация', 'визуал'], credits: 10, status: 'ready', web_enabled: true, telegram_enabled: true },
  { id: 'ai-selfie', name: 'Селфи со звездой', vendor: 'NEYRONIX Studio', category: 'image', kind: 'selfie', description: 'Постановочное AI-селфи с выбранной звездой или героем.', input_types: ['image', 'text'], tags: ['фото', 'премьера'], credits: 15, status: 'ready', web_enabled: true, telegram_enabled: true },
  { id: 'ai-medicine', name: 'AI-Медицина', vendor: 'NEYRONIX Studio', category: 'specialized', kind: 'medical_image', description: 'Медкарта, анализы, выписки, МРТ и КТ.', input_types: ['text', 'image', 'document'], tags: ['медкарта', 'архив'], credits: 2, status: 'ready', web_enabled: true, telegram_enabled: true, warning: 'AI не заменяет врача.' },
  { id: 'runway-image-video', name: 'Runway', vendor: 'Runway / Comet', category: 'video', kind: 'video', description: 'Оживление фото и image-to-video.', input_types: ['image', 'text'], tags: ['image→video', 'оживление'], credits: 30, status: 'telegram', web_enabled: false, telegram_enabled: true },
  { id: 'kling-video', name: 'Kling', vendor: 'Kling / Comet', category: 'video', kind: 'video', description: 'Динамичные Reels и Shorts из текста или изображения.', input_types: ['text', 'image'], tags: ['text→video', 'Reels'], credits: 40, status: 'telegram', web_enabled: false, telegram_enabled: true },
  { id: 'sora-2-video', name: 'Sora 2', vendor: 'OpenAI / Comet', category: 'video', kind: 'video', description: 'Короткие кинематографичные сцены по описанию.', input_types: ['text'], tags: ['text→video', 'сцены'], credits: 50, status: 'telegram', web_enabled: false, telegram_enabled: true },
  { id: 'midjourney-workflow', name: 'Midjourney', vendor: 'NEYRONIX workflow', category: 'image', kind: 'image', description: 'Стилевые направления, референсы и промпты.', input_types: ['text', 'image'], tags: ['стили', 'референсы'], credits: null, status: 'telegram', web_enabled: false, telegram_enabled: true },
  { id: 'speech-studio', name: 'STT / TTS', vendor: 'OpenAI / Deepgram', category: 'audio', kind: 'audio', description: 'Распознавание, диктовка и озвучка.', input_types: ['text', 'audio', 'video'], tags: ['голос', 'озвучка'], credits: 3, status: 'telegram', web_enabled: false, telegram_enabled: true },
];

const categoryLabels: Record<string, string> = { all: 'Все', text: 'Текст', image: 'Изображения', video: 'Видео', audio: 'Голос', specialized: 'Специализированные' };
const iconByCategory: Record<string, string> = { text: '✦', image: '◈', video: '▶', audio: '◉', specialized: '✚' };

function statusLabel(model: ModelDefinition) {
  if (model.status === 'ready') return 'Доступно в Web';
  if (model.status === 'telegram') return 'Модель в Telegram';
  if (model.status === 'not_configured') return 'Нужно настроить провайдера';
  return 'Следующий этап';
}

function deliveryLabel(model: ModelDefinition) {
  if (model.delivery === 'web_and_telegram') return 'Web + Telegram';
  if (model.delivery === 'web') return 'WebApp';
  if (model.delivery === 'telegram' || model.status === 'telegram') return 'Через Telegram';
  if (model.delivery === 'web_pending') return 'Web после настройки';
  return 'В реестре';
}

function resultValue(task: Task | null) {
  if (!task?.result) return null;
  if (typeof task.result === 'string') return <pre className="model-result-text">{task.result}</pre>;
  const value = task.result as Record<string, unknown>;
  const url = typeof value.image_url === 'string' ? value.image_url : typeof value.url === 'string' ? value.url : null;
  if (url) return <a className="model-result-link" href={url} target="_blank" rel="noreferrer">Открыть результат ↗</a>;
  return <pre className="model-result-text">{JSON.stringify(task.result, null, 2)}</pre>;
}

export function ModelHub({ demo = false, initialTasks = [] }: Props) {
  const [models, setModels] = useState<ModelDefinition[]>(fallbackModels);
  const [categories, setCategories] = useState<Array<{ id: string; label: string }>>([]);
  const [category, setCategory] = useState('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState('gpt-chat');
  const [prompt, setPrompt] = useState('');
  const [busy, setBusy] = useState(false);
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (demo) return;
    void apiClient.getModels().then((response) => { setModels(response.items); setCategories(response.categories); }).catch(() => undefined);
  }, [demo]);

  const selected = models.find((model) => model.id === selectedId) || models[0];
  const filtered = useMemo(() => models.filter((model) => {
    const matchesCategory = category === 'all' || model.category === category;
    const haystack = `${model.name} ${model.vendor} ${model.description} ${model.tags.join(' ')}`.toLowerCase();
    return matchesCategory && (!query.trim() || haystack.includes(query.trim().toLowerCase()));
  }), [models, category, query]);

  const openModel = (model: ModelDefinition) => {
    setSelectedId(model.id); setTask(null); setError(null); setNotice(null);
    if (model.id === 'ai-selfie') window.location.href = '/app?feature=selfie';
    if (model.id === 'ai-medicine') window.location.href = '/app?feature=medicine';
  };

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
      if (!selected.web_enabled || selected.status !== 'ready') throw new Error(selected.warning || 'Этот движок пока доступен через Telegram.');
      const payload = { prompt: prompt.trim(), model_id: selected.id };
      const estimate = await apiClient.estimate(selected.kind, payload);
      const confirmed = await apiClient.confirm({ kind: selected.kind, payload, idempotency_key: `web-model-${crypto.randomUUID()}`, estimated_credits: estimate.credits, estimate_token: estimate.estimate_token });
      const completed = await poll(confirmed.id);
      if (completed.state !== 'completed') throw new Error(completed.error || 'Провайдер не завершил задачу.');
      setNotice(`${selected.name} завершил задачу; результат сохранён в истории.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось запустить модель'); }
    finally { setBusy(false); }
  };

  const categoryItems = categories.length ? categories : Object.entries(categoryLabels).map(([id, label]) => ({ id, label }));

  return <section id="model-hub" className="model-hub" aria-label="Каталог AI-моделей">
    <div className="model-hero"><div><div className="eyebrow">Модельный слой NEYRONIX</div><h1>Выберите свою нейросеть</h1><p>Каждая карточка — отдельная модель с понятными входами, возможностями, каналом запуска и стоимостью. Web-адаптеры запускаются здесь, Telegram-модели открывают отдельный сценарий.</p><div className="model-hero-actions"><a className="button ghost" href="/app?section=scenarios">Telegram-сценарии ↗</a><a className="model-inline-link" href="https://neyro-studio-ui.onrender.com/">← Все направления</a></div></div><div className="model-hero-orb"><span>AI</span><small>единое ядро</small></div></div>
    <div className="model-flow"><span>01 Выберите модель</span><b>→</b><span>02 Опишите задачу</span><b>→</b><span>03 Получите результат в проекте</span></div>
    <div className="model-toolbar"><div className="model-categories">{categoryItems.map((item) => <button key={item.id} className={category === item.id ? 'active' : ''} type="button" onClick={() => setCategory(item.id)}>{item.label}</button>)}</div><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Найти модель или задачу…" aria-label="Поиск моделей" /></div>
    <div className="model-grid">{filtered.map((model) => <button key={model.id} type="button" className={`model-card ${selected?.id === model.id ? 'selected' : ''} status-${model.status}`} onClick={() => openModel(model)}><div className={`model-art art-${model.category}`}><span>{iconByCategory[model.category] || '✦'}</span><small>{model.vendor}</small></div><div className="model-card-body"><div className="model-card-title"><strong>{model.name}</strong><span className={`model-status status-${model.status}`}>{statusLabel(model)}</span></div><div className="model-delivery">{deliveryLabel(model)}</div><p>{model.description}</p><div className="model-tags">{(model.capabilities || model.tags).slice(0, 3).map((capability) => <span key={capability}>{capability}</span>)}</div>{model.credits !== null && <small className="model-price">от {model.credits} кредитов</small>}</div></button>)}</div>
    {selected && <section className="model-composer"><div className="model-composer-heading"><div><div className="section-kicker">Выбранная нейросеть</div><h2>{selected.name}</h2><p>{selected.description}</p></div><span className={`model-status status-${selected.status}`}>{statusLabel(selected)}</span></div>{(selected.capabilities || []).length > 0 && <div className="model-capability-list">{(selected.capabilities || []).map((capability) => <span key={capability}>✦ {capability}</span>)}</div>}{selected.warning && <div className="model-warning">⚠️ {selected.warning}</div>}{error && <div className="alert" role="alert">{error}</div>}{notice && <div className="medical-notice" role="status">{notice}</div>}{selected.id === 'ai-selfie' || selected.id === 'ai-medicine' ? <a className="button primary" href={selected.id === 'ai-selfie' ? '/app?feature=selfie' : '/app?feature=medicine'}>Открыть рабочее пространство ↗</a> : !selected.web_enabled ? <a className="button ghost" href="/app?section=scenarios">Открыть Telegram-сценарии ↗</a> : <form onSubmit={submit}><label className="model-prompt"><span>Опишите, что нужно создать</span><textarea rows={5} value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder={`Например: ${selected.category === 'text' ? 'составь коммерческое предложение для виллы на Самуи' : 'создай визуал в стиле NEYRONIX с бирюзовым светом'}`} /></label><div className="model-submit-row"><span>{selected.credits ? `Ориентировочно ${selected.credits} кредитов` : 'Стоимость уточняется'}</span><button className="button primary" type="submit" disabled={busy || selected.status !== 'ready' || !prompt.trim()}>{busy ? 'Запускаем…' : 'Запустить модель ✨'}</button></div></form>}{task && <div className="model-result"><div className="section-title"><h3>Результат</h3><span>{task.state}</span></div>{task.state === 'completed' ? resultValue(task) : <p>{task.error || 'Обрабатываем задачу…'}</p>}</div>}</section>}
    <p className="model-hub-note">Нейросети остаются отдельными моделями, даже если сейчас запускаются через Telegram. Рецепты работы — видео, реклама, документы, медицина и другие цепочки — собраны в разделе «Telegram-сценарии».</p>
  </section>;
}
