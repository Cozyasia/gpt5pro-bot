import { FormEvent, useEffect, useMemo, useState } from 'react';
import { apiClient, Task } from '../../api/client';
import './TextWorkspace.css';

export type TextMode = 'study' | 'work' | 'assistant';

type Props = {
  mode: TextMode;
  isAuthenticated?: boolean;
  onRequireAuth?: () => void;
  initialTasks?: Task[];
  balanceCredits?: number | null;
  unlimited?: boolean | null;
  onRefresh?: () => Promise<void>;
  billingHref?: string;
  workWorkflow?: {
    id: string;
    title: string;
    description: string;
    placeholder: string;
    suggestions: string[];
    instructions: string;
  };
  onBackToWorkTools?: () => void;
  exportDeck?: boolean;
};

type Quote = {
  provider: string;
  credits: number;
  estimate_token: string;
  payload: Record<string, unknown>;
  idempotencyKey: string;
};

const MODES: Record<TextMode, {
  title: string;
  subtitle: string;
  description: string;
  placeholder: string;
  suggestions: string[];
}> = {
  study: {
    title: 'Учёба',
    subtitle: 'Преподаватель NEYRONIX',
    description: 'Разберите тему по шагам, попросите объяснить задачу и закрепите материал на примерах.',
    placeholder: 'Например: объясни производную простыми словами и покажи два примера',
    suggestions: ['Объясни тему простыми словами', 'Разбери задачу по шагам', 'Составь план подготовки к экзамену'],
  },
  work: {
    title: 'Работа',
    subtitle: 'Консультант NEYRONIX',
    description: 'Подготовьте письмо, структуру документа, план проекта или разбор рабочей задачи.',
    placeholder: 'Опишите задачу, адресата, цель и важные условия',
    suggestions: ['Составь деловое письмо', 'Сделай план проекта', 'Структурируй мои заметки'],
  },
  assistant: {
    title: 'AI-Ассистент',
    subtitle: 'Универсальный помощник NEYRONIX',
    description: 'Задайте вопрос, попросите разобраться в информации или подготовить текст и план действий.',
    placeholder: 'Напишите вопрос или опишите, с чем помочь',
    suggestions: ['Объясни сложную тему', 'Сравни варианты и выдели критерии', 'Составь пошаговый план'],
  },
};

// Safe React rendering: no raw HTML or untrusted script execution.
function formattedAnswer(value: string) {
  return value.split(/(\*\*[^*\n]+\*\*|https:\/\/[^\s<>]+)/g).map((part,i) =>
    part.startsWith('**') && part.endsWith('**') ? <strong key={i}>{part.slice(2,-2)}</strong>
      : /^https:\/\/[^\s<>]+$/.test(part) ? <a key={i} href={part} target="_blank" rel="noopener noreferrer">{part}</a> : part
  );
}
const terminal = (task: Task) => ['completed', 'failed', 'retryable'].includes(task.state);

function taskStateLabel(state: string) {
  if (state === 'completed') return 'Готово';
  if (state === 'failed') return 'Ошибка';
  if (state === 'retryable') return 'Можно повторить';
  if (state === 'queued') return 'В очереди';
  return 'В обработке';
}

function resultText(task: Task) {
  if (typeof task.result === 'string') return task.result;
  if (task.result && typeof task.result === 'object') {
    const result = task.result as Record<string, unknown>;
    for (const key of ['text', 'answer', 'output', 'content']) {
      if (typeof result[key] === 'string') return String(result[key]);
    }
    return JSON.stringify(result, null, 2);
  }
  return '';
}

export function TextWorkspace({
  mode,
  isAuthenticated = false,
  onRequireAuth,
  initialTasks = [],
  balanceCredits = null,
  unlimited = null,
  onRefresh,
  billingHref = '/app?section=billing',
  workWorkflow,
  onBackToWorkTools,
  exportDeck = false,
}: Props) {
  const baseConfig = MODES[mode];
  const config = workWorkflow ? {
    ...baseConfig,
    title: workWorkflow.title,
    subtitle: 'Рабочий сценарий NEYRONIX',
    description: workWorkflow.description,
    placeholder: workWorkflow.placeholder,
    suggestions: workWorkflow.suggestions,
  } : baseConfig;
  const [prompt, setPrompt] = useState('');
  const [photos, setPhotos] = useState<File[]>([]);
  const [exportReady, setExportReady] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState<'pdf' | 'pptx' | null>(null);
  useEffect(() => {
    if (!exportDeck) return;
    let active = true;
    void apiClient.getWorkExportStatus().then((status) => { if (active) setExportReady(status.pdf && status.pptx); }).catch(() => undefined);
    return () => { active = false; };
  }, [exportDeck]);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [currentTask, setCurrentTask] = useState<Task | null>(null);
  const [parentTask, setParentTask] = useState<Task | null>(null);
  const dialogueEnabled = !workWorkflow && (mode === 'assistant' || mode === 'study');
  const matchesWorkflow = (task: Task) => task.kind === 'text' && (workWorkflow ? task.work_workflow === workWorkflow.id || (!task.work_workflow && workWorkflow.id==='document') : !task.work_workflow && (!task.assistant_mode || task.assistant_mode === mode));
  const [history, setHistory] = useState<Task[]>(() => initialTasks.filter(matchesWorkflow));

  const hasInsufficientBalance = quote !== null && balanceCredits !== null && balanceCredits < quote.credits;
  const orderedHistory = useMemo(() => [...history].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || '')), [history]);

  useEffect(() => {
    setHistory((previous) => {
      const byId = new Map(previous.map((task) => [task.id, task]));
      initialTasks.filter(matchesWorkflow).forEach((task) => byId.set(task.id, task));
      return [...byId.values()];
    });
  }, [initialTasks]);

  useEffect(() => {
    if (!currentTask || terminal(currentTask) || !isAuthenticated) return undefined;
    let cancelled = false;
    let timer = 0;
    const refresh = async () => {
      try {
        const latest = await apiClient.getTask(currentTask.id);
        if (cancelled) return;
        setCurrentTask(latest);
        setHistory((items) => [latest, ...items.filter((item) => item.id !== latest.id)]);
        if (terminal(latest)) {
          if (latest.state === 'completed') setNotice('Ответ готов и сохранён в истории.');
          try { await onRefresh?.(); } catch { /* the generated answer is already available */ }
          return;
        }
      } catch {
        if (!cancelled) setError('Не удалось обновить статус. Работа сохранена в истории, попробуйте открыть её позже.');
      }
      if (!cancelled) timer = window.setTimeout(refresh, 2500);
    };
    timer = window.setTimeout(refresh, 1000);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [currentTask?.id, currentTask?.state, isAuthenticated, onRefresh]);

  const calculate = async () => {
    if (!prompt.trim() || busy) return;
    if (!isAuthenticated) {
      setError(null);
      setNotice('Войдите через Telegram, чтобы рассчитать стоимость и сохранить ответ.');
      onRequireAuth?.();
      return;
    }
    setBusy(true); setError(null); setNotice(null); setQuote(null);
    try {
      let requestPrompt = workWorkflow
        ? `${workWorkflow.instructions}\n\nИсходные данные пользователя:\n${prompt.trim()}`
        : prompt.trim();
      const payload: Record<string, unknown> = { model_id: 'gpt-chat', assistant_mode: mode, user_prompt: prompt.trim() };
      if (workWorkflow) payload.work_workflow = workWorkflow.id;
      if (dialogueEnabled && parentTask) payload.parent_task_id = parentTask.id;
      if (exportDeck) {
        if (!exportReady) throw new Error('Экспорт PDF/PPTX временно недоступен. Генерация не запущена.');
        const ids: string[] = [];
        if (photos.length) {
          const projects = await apiClient.getProjects();
          const project = projects.find((item) => item.name === 'Рабочие материалы') || await apiClient.createProject('Рабочие материалы');
          for (const photo of photos) {
            const asset = await apiClient.createAsset(project.id, photo);
            await apiClient.uploadAsset(asset.id, photo);
            ids.push(asset.id);
          }
        }
        payload.asset_ids = ids;
        payload.work_workflow = workWorkflow?.id;
        requestPrompt += '\n\nФормат готового файла важнее предыдущих указаний о текстовом ответе. Верни только один корректный JSON-объект без Markdown: {"slides":[{"title":"Заголовок","bullets":["Тезис"],"photo":null,"notes":"Заметки"}]}. От 1 до 24 слайдов, заголовок до 90 символов, 1–5 коротких тезисов до 110 символов. Не добавляй неподтверждённых фактов. Заметки до 1000 символов. Фотографии предоставлены в указанном пользователем порядке, количество: ' + ids.length + '. Поле photo — номер загруженной фотографии от 1 до этого количества или null; не придумывай визуальное содержание фотографий, ты их не видишь. Используй фотографии только согласно описанию пользователя. При отсутствии фотографий ставь null. Для каталога по возможности одна позиция на слайд.';
      }
      payload.prompt = requestPrompt;
      const estimate = await apiClient.estimate('text', payload);
      setQuote({ ...estimate, payload, idempotencyKey: `web-${mode}-${crypto.randomUUID()}` });
      setNotice('Стоимость рассчитана. Запуск подтвердите отдельной кнопкой.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось рассчитать стоимость.');
    } finally { setBusy(false); }
  };

  const run = async () => {
    if (!quote || busy) return;
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы запустить задачу.');
      onRequireAuth?.();
      return;
    }
    setBusy(true); setError(null); setNotice(null);
    try {
      const accepted = await apiClient.confirm({
        kind: 'text',
        payload: quote.payload,
        idempotency_key: quote.idempotencyKey,
        estimated_credits: quote.credits,
        estimate_token: quote.estimate_token,
      });
      const task: Task = { ...accepted, prompt: String(quote.payload.user_prompt || quote.payload.prompt || ''), model_id: 'gpt-chat', assistant_mode: mode, parent_task_id: typeof quote.payload.parent_task_id === 'string' ? quote.payload.parent_task_id : null, work_workflow: typeof quote.payload.work_workflow === 'string' ? quote.payload.work_workflow : null };
      setCurrentTask(task);
      setParentTask(null);
      setPrompt('');
      setHistory((items) => [task, ...items.filter((item) => item.id !== task.id)]);
      setQuote(null);
      setNotice('Запрос принят. Показываем результат здесь, как только обработка завершится.');
      try { await onRefresh?.(); } catch { /* polling below still tracks this task */ }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось запустить задачу.');
    } finally { setBusy(false); }
  };

  const downloadDeck = async (format: 'pdf' | 'pptx') => {
    if (!currentTask || downloadBusy) return;
    setDownloadBusy(format); setError(null);
    try {
      const file = await apiClient.createWorkDeckDownload(currentTask.id, format);
      const webApp = window.Telegram?.WebApp;
      if (webApp?.downloadFile) {
        webApp.downloadFile({ url: file.url, file_name: file.file_name }, (accepted) => {
          if (!accepted) setNotice('Скачивание не подтверждено. Можно нажать кнопку повторно.');
        });
      } else if (webApp?.openLink) webApp.openLink(file.url);
      else {
        const link = document.createElement('a');
        link.href = file.url; link.download = file.file_name; link.rel = 'noreferrer';
        document.body.appendChild(link); link.click(); link.remove();
      }
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось подготовить файл.'); }
    finally { setDownloadBusy(null); }
  };

  const deckPreview = (task: Task) => {
    const raw = resultText(task).trim().replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
    try {
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed.slides)) return null;
      return parsed.slides.map((slide: { title?: string; bullets?: string[]; photo?: number | null }, i: number) => (
        <article key={i} style={{ padding: 14, marginBottom: 10, border: '1px solid #c9ddeb', borderRadius: 12, background: '#f5f9fd' }}>
          <small>Слайд {i + 1}{slide.photo ? ' · Фото № ' + slide.photo : ''}</small>
          <h3>{typeof slide.title === 'string' ? slide.title : 'Без названия'}</h3>
          <ul>{Array.isArray(slide.bullets) && slide.bullets.filter((b) => typeof b === 'string').map((b, n) => <li key={n}>{b}</li>)}</ul>
        </article>
      ));
    } catch { return null; }
  };

  const chooseSuggestion = (value: string) => {
    setPrompt(value);
    setQuote(null);
    setError(null);
    setNotice(null);
  };

  return (
    <section className="text-workspace" aria-label={config.title}>
      <header className="text-workspace-heading">
        <div><div className="eyebrow">{config.subtitle}</div><h1>{config.title}</h1><p>{config.description}</p></div>
        <span className="text-workspace-badge">GPT / NEYRONIX Chat · {unlimited===true?'Безлимит':'Цена перед запуском'}</span>
      </header>

      <section className="text-workspace-form" id="text-form">
        {onBackToWorkTools && <button className="work-back-button" type="button" onClick={onBackToWorkTools}>← Все инструменты «Работа»</button>}
        <div className="section-kicker">Опишите задачу</div>
        <h2>{workWorkflow ? 'Подготовьте исходные данные' : mode === 'study' ? 'Что хотите понять?' : mode === 'work' ? 'С чем помочь по работе?' : 'Какой у вас вопрос?'}</h2>
        <div className="text-suggestions">{config.suggestions.map((suggestion) => <button key={suggestion} type="button" onClick={() => chooseSuggestion(suggestion)}>{suggestion}</button>)}</div>
        <form onSubmit={(event: FormEvent) => { event.preventDefault(); void calculate(); }}>
          {dialogueEnabled && <div className="text-quote-actions"><button type="button" className="button ghost" disabled={busy} onClick={()=>{setParentTask(null);setPrompt('');setCurrentTask(null);setQuote(null);setError(null);setNotice(null);}}>Новый диалог</button>{parentTask && <span>Продолжение выбранного ответа: {parentTask.prompt?.slice(0,100) || 'предыдущий вопрос'}</span>}</div>}
          <label className="text-prompt"><span>Ваш запрос</span><textarea rows={7} maxLength={50000} value={prompt} onChange={(event) => { setPrompt(event.target.value); setQuote(null); setError(null); }} placeholder={config.placeholder} disabled={busy} /></label>
          {exportDeck && <div style={{ margin: '14px 0' }}>
            <label className="text-prompt"><span>Фотографии (необязательно, до 24)</span>
              <input type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={busy} onChange={(event) => {
                const incoming = Array.from(event.target.files || []);
                event.target.value = '';
                if (incoming.some((file) => !['image/jpeg','image/png','image/webp'].includes(file.type) || file.size > 10_000_000 || file.size === 0) || photos.length + incoming.length > 24) { setError('До 24 фотографий JPEG, PNG или WebP, каждая до 10 МБ.'); return; }
                setPhotos((previous) => [...previous, ...incoming]); setQuote(null); setError(null);
              }} />
            </label>
            <small>Опишите, к какой позиции или слайду относится фото №1, №2 и т.д. Модель не анализирует фото — они вставляются в файл по указанным номерам.</small>
            {photos.map((file, i) => <div key={i} style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginTop: 6 }}><span style={{ overflowWrap: 'anywhere' }}>№{i + 1} · {file.name}</span><button type="button" disabled={busy} onClick={() => { setPhotos((previous) => previous.filter((_, n) => n !== i)); setQuote(null); }}>Удалить</button></div>)}
            {!exportReady && <p role="status">Проверяем доступность экспорта PDF/PPTX. Если проверка не проходит, запуск заблокирован.</p>}
          </div>}
          <div className="text-workspace-form-footer"><small>Запрос сначала оценивается. Кредиты списываются только после отдельного подтверждения запуска.</small>{unlimited===true ? <small>Тариф: <strong>Безлимит</strong></small> : balanceCredits !== null && <small>Баланс: <strong>{balanceCredits} кредитов</strong></small>}</div>
          <button className="button primary text-calculate" type="submit" disabled={busy || !prompt.trim() || (exportDeck && !exportReady)}>{busy ? (quote ? 'Запускаем…' : 'Считаем…') : 'Рассчитать стоимость'}</button>
        </form>
        {error && <div className="alert" role="alert">{error}<div className="text-error-actions"><a href={billingHref}>Баланс и операции</a><a href="https://t.me/neyronixbot" target="_blank" rel="noreferrer">Поддержка NEYRONIX ↗</a></div></div>}
        {notice && <div className="medical-notice" role="status">{notice}</div>}
        {quote && <div className="text-quote" aria-live="polite"><div><div className="section-kicker">Расчёт готов</div><strong>{quote.credits} {quote.credits === 1 ? 'кредит' : 'кредитов'}</strong><p>Провайдер: {quote.provider}. {exportDeck ? 'Будет подготовлена структура слайдов; экспорт PDF/PPTX не требует повторной оплаты.' : 'Это отдельный текстовый ответ; генерация начнётся только после подтверждения.'}</p>{hasInsufficientBalance && <p className="text-insufficient">На балансе не хватает кредитов. Пополните баланс, затем вернитесь к задаче.</p>}</div><div className="text-quote-actions"><a className="button ghost" href={billingHref}>Баланс и операции</a><button className="button primary" type="button" onClick={() => void run()} disabled={busy}>{busy ? 'Запускаем…' : 'Запустить за ' + quote.credits + ' кр.'}</button></div></div>}
      </section>

      {currentTask && <section className="text-task-result" aria-live="polite"><div className="section-title"><div><div className="section-kicker">Результат</div><h2>{config.title}</h2></div><span className={`text-task-status state-${currentTask.state}`}>{taskStateLabel(currentTask.state)}</span></div>{currentTask.state === 'completed' ? <div className="text-task-answer">{exportDeck ? <>{deckPreview(currentTask) || resultText(currentTask)}<div className="text-quote-actions"><button type="button" className="button primary" disabled={downloadBusy !== null} onClick={() => void downloadDeck('pdf')}>{downloadBusy === 'pdf' ? 'Готовим PDF…' : 'Скачать PDF ↓'}</button><button type="button" className="button ghost" disabled={downloadBusy !== null} onClick={() => void downloadDeck('pptx')}>{downloadBusy === 'pptx' ? 'Готовим PPTX…' : 'Скачать PPTX ↓'}</button></div><small>PDF для просмотра, PPTX для редактирования. Скачивание без повторного списания.</small></> : formattedAnswer(resultText(currentTask) || 'Задача завершилась без текстового ответа.')}</div> : currentTask.state === 'failed' || currentTask.state === 'retryable' ? <div className="alert">{currentTask.error || 'Генерация не завершилась.'}<div className="text-error-actions"><a href={billingHref}>Проверить баланс и операции</a><a href="https://t.me/neyronixbot" target="_blank" rel="noreferrer">Написать в поддержку ↗</a></div><small>Номер задачи: {currentTask.id}</small></div> : <p className="text-task-progress">Запрос принят, обрабатываем ответ…</p>}{dialogueEnabled && currentTask.state==='completed' && currentTask.assistant_mode===mode && currentTask.model_id==='gpt-chat' && <button type="button" className="button ghost" disabled={busy} onClick={()=>{setParentTask(currentTask);setPrompt('');setQuote(null);setNotice('Введите уточнение: будут учтены последние ответы этого диалога.');}}>Продолжить диалог</button>}{currentTask.prompt && <details className="text-task-prompt"><summary>Исходный запрос</summary><p>{currentTask.prompt}</p></details>}</section>}

      <section className="text-workspace-history"><div className="section-title"><div><div className="section-kicker">Ваши работы</div><h2>История · {config.title}</h2></div><span className="text-history-count">{orderedHistory.length}</span></div>{orderedHistory.length === 0 ? <div className="empty-card">Здесь появятся ваши вопросы и ответы.</div> : <div className="text-history-list">{orderedHistory.slice(0, 10).map((task) => <button className={`text-history-item ${currentTask?.id === task.id ? 'active' : ''}`} key={task.id} type="button" onClick={() => { setCurrentTask(task); setParentTask(null); setQuote(null); setError(null); setNotice(null); }}><span><strong>{task.prompt || 'Текстовый запрос'}</strong><small>{taskStateLabel(task.state)}{task.created_at ? ' · ' + new Date(task.created_at).toLocaleString('ru-RU') : ''}</small></span><b>→</b></button>)}</div>}</section>
    </section>
  );
}
