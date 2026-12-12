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
};

type Quote = {
  provider: string;
  credits: number;
  estimate_token: string;
  payload: Record<string, unknown>;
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
  onRefresh,
  billingHref = '/app?section=billing',
  workWorkflow,
  onBackToWorkTools,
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
  const [quote, setQuote] = useState<Quote | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [currentTask, setCurrentTask] = useState<Task | null>(null);
  const [history, setHistory] = useState<Task[]>(() => initialTasks.filter((task) => task.kind === 'text'));

  const hasInsufficientBalance = quote !== null && balanceCredits !== null && balanceCredits < quote.credits;
  const orderedHistory = useMemo(() => [...history].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || '')), [history]);

  useEffect(() => {
    setHistory((previous) => {
      const byId = new Map(previous.map((task) => [task.id, task]));
      initialTasks.filter((task) => task.kind === 'text').forEach((task) => byId.set(task.id, task));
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
      const requestPrompt = workWorkflow
        ? `${workWorkflow.instructions}\n\nИсходные данные пользователя:\n${prompt.trim()}`
        : prompt.trim();
      const payload = { prompt: requestPrompt, model_id: 'gpt-chat', assistant_mode: mode };
      const estimate = await apiClient.estimate('text', payload);
      setQuote({ ...estimate, payload });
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
        idempotency_key: `web-${mode}-${crypto.randomUUID()}`,
        estimated_credits: quote.credits,
        estimate_token: quote.estimate_token,
      });
      const task: Task = { ...accepted, prompt: String(quote.payload.prompt || ''), model_id: 'gpt-chat' };
      setCurrentTask(task);
      setHistory((items) => [task, ...items.filter((item) => item.id !== task.id)]);
      setQuote(null);
      setNotice('Запрос принят. Показываем результат здесь, как только обработка завершится.');
      try { await onRefresh?.(); } catch { /* polling below still tracks this task */ }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось запустить задачу.');
    } finally { setBusy(false); }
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
        <span className="text-workspace-badge">GPT / NEYRONIX Chat · 1 кредит за ответ</span>
      </header>

      <section className="text-workspace-form" id="text-form">
        {onBackToWorkTools && <button className="work-back-button" type="button" onClick={onBackToWorkTools}>← Все инструменты «Работа»</button>}
        <div className="section-kicker">Опишите задачу</div>
        <h2>{workWorkflow ? 'Подготовьте исходные данные' : mode === 'study' ? 'Что хотите понять?' : mode === 'work' ? 'С чем помочь по работе?' : 'Какой у вас вопрос?'}</h2>
        <div className="text-suggestions">{config.suggestions.map((suggestion) => <button key={suggestion} type="button" onClick={() => chooseSuggestion(suggestion)}>{suggestion}</button>)}</div>
        <form onSubmit={(event: FormEvent) => { event.preventDefault(); void calculate(); }}>
          <label className="text-prompt"><span>Ваш запрос</span><textarea rows={7} maxLength={50000} value={prompt} onChange={(event) => { setPrompt(event.target.value); setQuote(null); setError(null); }} placeholder={config.placeholder} disabled={busy} /></label>
          <div className="text-workspace-form-footer"><small>Запрос сначала оценивается. Кредиты списываются только после отдельного подтверждения запуска.</small>{balanceCredits !== null && <small>Баланс: <strong>{balanceCredits} кредитов</strong></small>}</div>
          <button className="button primary text-calculate" type="submit" disabled={busy || !prompt.trim()}>{busy ? (quote ? 'Запускаем…' : 'Считаем…') : 'Рассчитать стоимость'}</button>
        </form>
        {error && <div className="alert" role="alert">{error}<div className="text-error-actions"><a href={billingHref}>Баланс и операции</a><a href="https://t.me/neyronixbot" target="_blank" rel="noreferrer">Поддержка NEYRONIX ↗</a></div></div>}
        {notice && <div className="medical-notice" role="status">{notice}</div>}
        {quote && <div className="text-quote" aria-live="polite"><div><div className="section-kicker">Расчёт готов</div><strong>{quote.credits} {quote.credits === 1 ? 'кредит' : 'кредитов'}</strong><p>Провайдер: {quote.provider}. Это отдельный текстовый ответ; генерация начнётся только после подтверждения.</p>{hasInsufficientBalance && <p className="text-insufficient">На балансе не хватает кредитов. Пополните баланс, затем вернитесь к задаче.</p>}</div><div className="text-quote-actions"><a className="button ghost" href={billingHref}>Баланс и операции</a><button className="button primary" type="button" onClick={() => void run()} disabled={busy}>{busy ? 'Запускаем…' : 'Запустить за ' + quote.credits + ' кр.'}</button></div></div>}
      </section>

      {currentTask && <section className="text-task-result" aria-live="polite"><div className="section-title"><div><div className="section-kicker">Результат</div><h2>{config.title}</h2></div><span className={`text-task-status state-${currentTask.state}`}>{taskStateLabel(currentTask.state)}</span></div>{currentTask.state === 'completed' ? <div className="text-task-answer">{resultText(currentTask) || 'Задача завершилась без текстового ответа.'}</div> : currentTask.state === 'failed' || currentTask.state === 'retryable' ? <div className="alert">{currentTask.error || 'Генерация не завершилась.'}<div className="text-error-actions"><a href={billingHref}>Проверить баланс и операции</a><a href="https://t.me/neyronixbot" target="_blank" rel="noreferrer">Написать в поддержку ↗</a></div><small>Номер задачи: {currentTask.id}</small></div> : <p className="text-task-progress">Запрос принят, обрабатываем ответ…</p>}{currentTask.prompt && <details className="text-task-prompt"><summary>Исходный запрос</summary><p>{currentTask.prompt}</p></details>}</section>}

      <section className="text-workspace-history"><div className="section-title"><div><div className="section-kicker">Ваши работы</div><h2>История · {config.title}</h2></div><span className="text-history-count">{orderedHistory.length}</span></div>{orderedHistory.length === 0 ? <div className="empty-card">Здесь появятся ваши вопросы и ответы.</div> : <div className="text-history-list">{orderedHistory.slice(0, 10).map((task) => <button className={`text-history-item ${currentTask?.id === task.id ? 'active' : ''}`} key={task.id} type="button" onClick={() => { setCurrentTask(task); setError(null); setNotice(null); }}><span><strong>{task.prompt || 'Текстовый запрос'}</strong><small>{taskStateLabel(task.state)}{task.created_at ? ' · ' + new Date(task.created_at).toLocaleString('ru-RU') : ''}</small></span><b>→</b></button>)}</div>}</section>
    </section>
  );
}
