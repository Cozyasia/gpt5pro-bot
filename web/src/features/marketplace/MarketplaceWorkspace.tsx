import { ChangeEvent, FormEvent, MouseEvent, useEffect, useRef, useState } from 'react';
import { ApiError, apiClient, Task } from '../../api/client';
import './MarketplaceWorkspace.css';

type Props = { isAuthenticated?: boolean; onRequireAuth?: () => void; initialTasks?: Task[]; billingHref?: string; initialOutput?: OutputMode; initialMarketplace?: string; advertisingMode?: boolean };
type Quote = {
  payload: Record<string, unknown>;
  provider: string;
  credits: number;
  balance: number | null;
  estimate_token: string;
  idempotencyKey: string;
};
type OutputImage = { index: number; label: string; name: string; url: string };
type PublicImage = { index: number; label?: string; name?: string };
type OutputMode = 'photos' | 'infographics' | 'video' | 'complete';
type MarketplaceTaskResult = { images?: PublicImage[]; marketplace?: string; model?: string; media_type?: string; video_url?: string; seconds?: number };

const marketplaces = [
  { id: 'wildberries', label: 'Wildberries' },
  { id: 'ozon', label: 'Ozon' },
  { id: 'yandex', label: 'Яндекс Маркет' },
  { id: 'amazon', label: 'Amazon' },
  { id: 'avito', label: 'Avito' },
  { id: 'generic', label: 'Универсальная площадка' },
];

function marketplaceName(value: string) {
  return marketplaces.find((item) => item.id === value)?.label || value;
}

const TELEGRAM_BOT_URL = 'https://t.me/neyronixbot';

function userFacingError(reason: unknown, fallback: string) {
  if (reason instanceof ApiError) {
    if (reason.status === 401) return 'Сессия входа завершилась. Войдите через Telegram и повторите действие.';
    if (reason.status === 409) return 'Расчёт устарел или изменились параметры. Пересчитайте стоимость перед запуском.';
    if (reason.status === 429) return 'Слишком много запросов подряд. Подождите немного и повторите.';
    if (reason.status >= 500) return 'Сервис временно не смог обработать запрос. Попробуйте позже; если ошибка повторится, отправьте обращение в поддержку.';
    if (/[а-яё]/i.test(reason.message)) return reason.message;
  }
  if (reason instanceof Error && /[а-яё]/i.test(reason.message)) return reason.message;
  return fallback;
}

const outputOptions: Array<{ id: OutputMode; title: string; description: string }> = [
  { id: 'photos', title: 'Студийные фото', description: '3 кадра: главное фото и два выбранных ракурса' },
  { id: 'infographics', title: 'Главное фото + инфографика', description: '2 файла: чистая обложка и отдельная инфографика' },
  { id: 'video', title: 'Видеообзор товара', description: 'Вертикальный ролик 9:16 · 15 секунд · AI-озвучка' },
  { id: 'complete', title: 'Полный комплект', description: '4 студийных фото и отдельная инфографика · 5 файлов' },
];

const shotRoleOptions = [
  { id: 'angle', label: 'Дополнительный ракурс' },
  { id: 'detail', label: 'Крупная деталь' },
  { id: 'lifestyle', label: 'Сцена использования' },
  { id: 'packaging', label: 'Товар и упаковка' },
  { id: 'contents', label: 'Комплектация' },
];

const defaultShotRoles: Record<'photos' | 'complete', string[]> = {
  photos: ['angle', 'detail'],
  complete: ['angle', 'detail', 'lifestyle'],
};

function outputSummary(output: OutputMode) {
  return outputOptions.find((item) => item.id === output)?.description || 'Комплект товара';
}

function resultImages(task: Task): PublicImage[] {
  const value = task.result && typeof task.result === 'object' && !Array.isArray(task.result)
    ? task.result as MarketplaceTaskResult
    : {};
  return Array.isArray(value.images)
    ? value.images.filter((image): image is PublicImage => Boolean(image && Number.isInteger(image.index)))
    : [];
}

function statusLabel(task: Task) {
  if (task.state === 'completed') return 'Готово';
  if (task.state === 'failed' || task.state === 'retryable') return 'Ошибка';
  if (task.state === 'cancelled') return 'Отменено';
  return 'В обработке';
}

export function MarketplaceWorkspace({ isAuthenticated = false, onRequireAuth, initialTasks = [], billingHref = '/app?section=billing', initialOutput, initialMarketplace = 'wildberries', advertisingMode = false }: Props) {
  const [marketplace, setMarketplace] = useState(initialMarketplace);
  const [output, setOutput] = useState<OutputMode>(initialOutput || 'infographics');
  const [shotRoles, setShotRoles] = useState<string[]>([]);
  const [product, setProduct] = useState('');
  const [characteristics, setCharacteristics] = useState('');
  const [infographicFacts, setInfographicFacts] = useState('');
  const [style, setStyle] = useState('');
  const [videoScript, setVideoScript] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<string[]>([]);
  const [prepared, setPrepared] = useState<{ projectId: string; assetIds: string[] } | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [acceptedTaskId, setAcceptedTaskId] = useState<string | null>(null);
  const [topupsEnabled, setTopupsEnabled] = useState(false);
  const [history, setHistory] = useState<Task[]>([]);
  const [result, setResult] = useState<OutputImage[]>([]);
  const [videoResult, setVideoResult] = useState<{ url: string; name: string } | null>(null);
  const [videoDownloadBusy, setVideoDownloadBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [apiRequestId, setApiRequestId] = useState<string | null>(null);
  const [supportCopied, setSupportCopied] = useState(false);
  const resultUrls = useRef<string[]>([]);

  const clearResult = () => {
    resultUrls.current.forEach((url) => URL.revokeObjectURL(url));
    resultUrls.current = [];
    setResult([]);
    setVideoResult(null);
    setTask(null);
  };

  useEffect(() => {
    const urls = files.map((file) => URL.createObjectURL(file));
    setPreviews(urls);
    return () => urls.forEach((url) => URL.revokeObjectURL(url));
  }, [files]);

  useEffect(() => () => {
    resultUrls.current.forEach((url) => URL.revokeObjectURL(url));
  }, []);

  useEffect(() => {
    void apiClient.getBillingPricing()
      .then((pricing) => setTopupsEnabled(pricing.marketplace_topups_enabled))
      .catch(() => setTopupsEnabled(false));
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      setHistory([]);
      return;
    }
    const items = initialTasks.filter((item) => item.kind === 'marketplace');
    if (items.length) {
      setHistory(items);
      return;
    }
    void apiClient.getTasks()
      .then((tasks) => setHistory(tasks.filter((item) => item.kind === 'marketplace')))
      .catch(() => undefined);
  }, [isAuthenticated, initialTasks]);

  const changeForm = (action: () => void) => {
    if (busy || acceptedTaskId) return;
    action();
    setQuote(null);
    setError(null);
    setApiRequestId(null);
    setSupportCopied(false);
    clearResult();
  };

  const suggestVideoScript = () => {
    const facts = [characteristics.trim(), infographicFacts.trim()].filter(Boolean).join('. ');
    const draft = ['Знакомьтесь: ' + product.trim() + '.', facts, 'Показываем товар крупно и со всех важных сторон.'].filter(Boolean).join(' ');
    changeForm(() => setVideoScript(draft.slice(0, 1200)));
  };

  const handleFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const incoming = Array.from(event.currentTarget.files || []);
    event.currentTarget.value = '';
    if (!incoming.length) return;
    const valid = incoming.filter((file) =>
      ['image/jpeg', 'image/png', 'image/webp'].includes(file.type) && file.size > 0 && file.size <= 20_000_000,
    );
    const rejected = incoming.length - valid.length;
    const next = [...files, ...valid].slice(0, 30);
    setFiles(next);
    setPrepared(null);
    setQuote(null);
    setApiRequestId(null);
    setSupportCopied(false);
    setError(rejected ? 'Принимаются JPG, PNG или WebP до 20 МБ каждый.' : null);
    setNotice(next.length ? 'Добавлено фотографий: ' + next.length + '. Можно прикрепить до 30.' : null);
    clearResult();
  };

  const removeFile = (index: number) => {
    setFiles((items) => items.filter((_, itemIndex) => itemIndex !== index));
    setPrepared(null);
    setQuote(null);
    setError(null);
    clearResult();
  };

  const buildBrief = () => [
    'Товар: ' + product.trim(),
    characteristics.trim() ? 'Точные характеристики: ' + characteristics.trim() : '',
    infographicFacts.trim() ? 'Факты для инфографики: ' + infographicFacts.trim() : '',
    style.trim() ? 'Визуальный стиль и ограничения: ' + style.trim() : '',
  ].filter(Boolean).join('\n');

  const uploadReferences = async () => {
    const projects = await apiClient.getProjects();
    const project = projects.find((item) => item.name === 'AI-Маркетплейс')
      || await apiClient.createProject('AI-Маркетплейс');
    const assetIds: string[] = [];
    for (const file of files) {
      const asset = await apiClient.createAsset(project.id, file);
      await apiClient.uploadAsset(asset.id, file);
      assetIds.push(asset.id);
    }
    const value = { projectId: project.id, assetIds };
    setPrepared(value);
    return value;
  };

  const supportMessage = [
    'Здравствуйте. Не запускается Marketplace в NEYRONIX WebApp.',
    `Формат: ${outputOptions.find((item) => item.id === output)?.title || output}.`,
    `Площадка: ${marketplaceName(marketplace)}.`,
    quote ? `Расчёт: ${quote.credits} кредитов; доступно: ${quote.balance === null ? 'не удалось загрузить' : quote.balance}.` : '',
    task ? `Задача: ${task.id} (${task.state}).` : '',
    error ? `Ошибка: ${error}` : '',
    apiRequestId ? `Код запроса: ${apiRequestId}.` : '',
    `Время: ${new Date().toLocaleString('ru-RU')}.`,
  ].filter(Boolean).join('\n');

  const copySupportMessage = async () => {
    try {
      await navigator.clipboard.writeText(supportMessage);
      setSupportCopied(true);
    } catch {
      setSupportCopied(false);
    }
  };

  const estimate = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (!files.length || !product.trim() || !characteristics.trim()) {
      setError('Добавьте фотографии товара, его название и подтверждённые характеристики.');
      return;
    }
    if ((output === 'photos' || output === 'complete') && shotRoles.length !== (output === 'photos' ? 2 : 3)) {
      setError('Выберите нужное количество дополнительных кадров.');
      return;
    }
    if (output === 'video' && (!videoScript.trim() || videoScript.trim().split(/\s+/).length > 40 || videoScript.length > 1200)) {
      setError('Для ролика добавьте текст озвучки до 40 слов. Проверьте его перед расчётом.');
      return;
    }
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы сохранить фотографии и рассчитать стоимость.');
      onRequireAuth?.();
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    setApiRequestId(null);
    setAcceptedTaskId(null);
    clearResult();
    try {
      const uploaded = prepared && prepared.assetIds.length === files.length
        ? prepared
        : await uploadReferences();
      const payload = {
        project_id: uploaded.projectId,
        asset_ids: uploaded.assetIds,
        marketplace,
        output,
        brief: buildBrief(),
        shot_roles: output === 'photos' || output === 'complete' ? shotRoles : [],
        video_script: output === 'video' ? videoScript.trim() : '',
        video_duration_seconds: output === 'video' ? 15 : undefined,
        aspect_ratio: output === 'video' ? '9:16' : undefined,
      };
      const estimate = await apiClient.estimate('marketplace', payload);
      const availableBalance = await apiClient.getBalance()
        .then(({ credits }) => credits)
        .catch(() => null);
      setAcceptedTaskId(null);
      setQuote({
        payload,
        provider: estimate.provider,
        credits: estimate.credits,
        balance: availableBalance,
        estimate_token: estimate.estimate_token,
        idempotencyKey: 'web-marketplace-' + crypto.randomUUID(),
      });
      setNotice('Стоимость рассчитана. Подтвердите её перед запуском генерации.');
    } catch (reason) {
      setApiRequestId(reason instanceof ApiError ? reason.requestId : null);
      setError(userFacingError(reason, 'Не удалось рассчитать стоимость. Проверьте соединение и попробуйте ещё раз.'));
    } finally {
      setBusy(false);
    }
  };

  const pollTask = async (taskId: string): Promise<Task> => {
    const startedAt = Date.now();
    let consecutiveErrors = 0;
    while (true) {
      let latest: Task;
      try {
        latest = await apiClient.getTask(taskId);
        consecutiveErrors = 0;
      } catch (reason) {
        if (reason instanceof ApiError && reason.status !== 429 && reason.status < 500) throw reason;
        consecutiveErrors += 1;
        const elapsed = Date.now() - startedAt;
        if (consecutiveErrors >= 3) {
          setNotice(`Не удалось обновить статус задачи ${taskId}; я продолжаю проверку. Не запускайте её повторно.`);
        }
        const retryDelay = elapsed < 60_000 ? 2_500 : elapsed < 5 * 60_000 ? 5_000 : 15_000;
        await new Promise((resolve) => window.setTimeout(resolve, retryDelay));
        continue;
      }

      setTask(latest);
      if (['completed', 'retryable', 'failed', 'cancelled'].includes(latest.state)) return latest;

      const elapsed = Date.now() - startedAt;
      if (elapsed >= 15 * 60_000) {
        setNotice(`Задача ${taskId} выполняется дольше 15 минут. Я продолжаю проверять статус; не запускайте её повторно. Если статус не изменится, отправьте номер задачи в поддержку.`);
      } else if (elapsed >= 5 * 60_000) {
        setNotice(`Задача ${taskId} выполняется дольше обычного. Я продолжаю проверять статус; не запускайте её повторно.`);
      }
      const delay = elapsed < 60_000 ? 2_500 : elapsed < 5 * 60_000 ? 5_000 : 15_000;
      await new Promise((resolve) => window.setTimeout(resolve, delay));
    }
  };

  const loadResult = async (item: Task) => {
    const value = item.result && typeof item.result === 'object' && !Array.isArray(item.result)
      ? item.result as MarketplaceTaskResult
      : {};
    if (value.media_type === 'video' || value.video_url) {
      const url = await apiClient.downloadMarketplaceVideo(item.id);
      resultUrls.current.forEach((previous) => URL.revokeObjectURL(previous));
      resultUrls.current = [url];
      setResult([]);
      setVideoResult({ url, name: 'marketplace-product-review.mp4' });
      setTask(item);
      return;
    }
    const images = resultImages(item);
    if (!images.length) throw new Error('Готовые файлы не найдены в результате.');
    const loaded: OutputImage[] = [];
    for (const image of images) {
      const url = await apiClient.downloadMarketplaceImage(item.id, image.index);
      loaded.push({
        index: image.index,
        label: image.label || 'Изображение ' + (image.index + 1),
        name: image.name || 'marketplace-' + (image.index + 1) + '.png',
        url,
      });
    }
    resultUrls.current.forEach((url) => URL.revokeObjectURL(url));
    resultUrls.current = loaded.map((image) => image.url);
    setVideoResult(null);
    setResult(loaded);
    setTask(item);
  };

  const handleMarketplaceVideoDownload = async (event: MouseEvent<HTMLAnchorElement>) => {
    const webApp = window.Telegram?.WebApp;
    if (!webApp) return;
    event.preventDefault();
    if (!task || videoDownloadBusy) return;

    setVideoDownloadBusy(true);
    setError(null);
    setNotice(null);
    try {
      const file = await apiClient.createMarketplaceVideoDownload(task.id);
      if (webApp.downloadFile) {
        webApp.downloadFile({ url: file.url, file_name: file.file_name }, (accepted) => {
          setVideoDownloadBusy(false);
          setNotice(accepted ? 'Telegram начал скачивание MP4.' : 'Скачивание MP4 отменено.');
        });
        return;
      }

      if (webApp.openLink) {
        webApp.openLink(file.url);
        setVideoDownloadBusy(false);
        setNotice('Открываю MP4 для скачивания.');
        return;
      }

      const link = document.createElement('a');
      link.href = file.url;
      link.target = '_blank';
      link.rel = 'noopener';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setVideoDownloadBusy(false);
      setNotice('Открываю MP4 для скачивания.');
    } catch (downloadError) {
      setVideoDownloadBusy(false);
      setError(downloadError instanceof Error ? downloadError.message : 'Не удалось подготовить MP4 к скачиванию.');
    }
  };

  const confirm = async () => {
    if (!quote || busy || acceptedTaskId) return;
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы создать карточку.');
      onRequireAuth?.();
      return;
    }
    const estimateToConfirm = quote;
    let serverAcceptedTaskId: string | null = null;
    setBusy(true);
    setError(null);
    setApiRequestId(null);
    setNotice('Передаём запрос на запуск.');
    clearResult();
    try {
      const created = await apiClient.confirm({
        kind: 'marketplace',
        payload: estimateToConfirm.payload,
        idempotency_key: estimateToConfirm.idempotencyKey,
        estimated_credits: estimateToConfirm.credits,
        estimate_token: estimateToConfirm.estimate_token,
      });
      serverAcceptedTaskId = created.id;
      const started: Task = { ...created, result: null };
      setTask(started);
      setAcceptedTaskId(created.id);
      setHistory((items) => [started, ...items.filter((item) => item.id !== started.id)]);
      setNotice(`Запрос принят. Задача ${created.id} запущена; видео может обрабатываться несколько минут.`);

      const completed = await pollTask(created.id);
      setTask(completed);
      setHistory((items) => [completed, ...items.filter((item) => item.id !== completed.id)]);

      if (!['completed', 'retryable', 'failed', 'cancelled'].includes(completed.state)) {
        setNotice(`Задача ${completed.id} ещё обрабатывается. Она сохранена в истории Marketplace — не запускайте её повторно.`);
        return;
      }
      if (completed.state === 'failed' || completed.state === 'retryable' || completed.state === 'cancelled') {
        setQuote(null);
        setAcceptedTaskId(null);
        setError(null);
        setNotice(completed.state === 'cancelled'
          ? 'Задача отменена. Ниже указан её номер и действия для проверки резерва.'
          : 'Генерация не завершилась. Ниже указан номер задачи и способ передать обращение администратору.');
        return;
      }
      try {
        await loadResult(completed);
      } catch {
        setQuote(null);
        setAcceptedTaskId(null);
        setNotice(null);
        setApiRequestId(null);
        setError(`Генерация завершилась, но файл не удалось открыть. Задача ${completed.id} сохранена в истории Marketplace; проверьте её там или отправьте номер задачи в поддержку.`);
        return;
      }
      setQuote(null);
      setAcceptedTaskId(null);
      setError(null);
      setNotice('Готово: ' + outputSummary(output) + '. Результат сохранён в истории Marketplace.');
    } catch (reason) {
      const apiError = reason instanceof ApiError ? reason : null;
      const message = reason instanceof Error ? reason.message : '';
      setApiRequestId(apiError?.requestId || null);
      if (apiError?.status === 402 || message === 'Not enough credits') {
        const availableBalance = await apiClient.getBalance()
          .then(({ credits }) => credits)
          .catch(() => null);
        setQuote((current) => current ? { ...current, balance: availableBalance } : current);
        const balanceText = availableBalance === null
          ? ` Требуется: ${estimateToConfirm.credits} кредитов; текущий баланс не удалось загрузить.`
          : ` Доступно: ${availableBalance}; требуется: ${estimateToConfirm.credits} кредитов.`;
        const topupAdvice = topupsEnabled
          ? ' Откройте личный кабинет, выберите пакет пополнения и после оплаты вернитесь к генерации.'
          : ' Пополнение пока не настроено; откройте личный кабинет или отправьте обращение в поддержку.';
        setError(`Недостаточно кредитов в балансе WebApp.${balanceText} Запрос отклонён до создания задачи: генерация не запускалась, кредиты не списаны и не зарезервированы.${topupAdvice}`);
      } else if (serverAcceptedTaskId) {
        setAcceptedTaskId(serverAcceptedTaskId);
        setNotice(null);
        setError(`Сервер принял задачу ${acceptedTaskId}, но сейчас не удалось получить её статус или открыть файл. Не отправляйте запуск повторно: проверьте историю Marketplace и баланс, затем передайте номер задачи в поддержку.`);
      } else if (/Credit estimate is stale|Estimate expired|Estimate does not match request|Invalid or expired estimate token/i.test(message) || apiError?.status === 409) {
        setQuote(null);
        setAcceptedTaskId(null);
        setError('Расчёт устарел или изменились его параметры. Пересчитайте стоимость перед запуском. Генерация не запускалась.');
      } else {
        setError(userFacingError(reason, 'Не удалось подтвердить запуск. Проверьте историю Marketplace и баланс; если запрос не появился, пересчитайте стоимость и попробуйте ещё раз.'));
      }
    } finally {
      setBusy(false);
    }
  };

  const openHistory = async (item: Task) => {
    if (busy) return;
    if (item.state !== 'completed') {
      setTask(item);
      setError(null);
      if (['failed', 'retryable', 'cancelled'].includes(item.state)) {
        setNotice(item.state === 'cancelled'
          ? 'Задача отменена. Ниже можно проверить её номер и резерв.'
          : 'Задача завершилась с ошибкой. Ниже указан её номер и способ передать обращение администратору.');
        return;
      }

      setAcceptedTaskId(item.id);
      setBusy(true);
      setNotice(`Возобновляю проверку задачи ${item.id}. Не запускайте её повторно.`);
      try {
        const latest = await pollTask(item.id);
        setTask(latest);
        setHistory((items) => [latest, ...items.filter((entry) => entry.id !== latest.id)]);
        setAcceptedTaskId(null);
        setQuote(null);
        if (latest.state === 'completed') {
          await loadResult(latest);
          setNotice('Готово: результат открыт из истории Marketplace.');
        } else {
          setNotice(latest.state === 'cancelled'
            ? 'Задача отменена. Проверьте резерв и историю операций в личном кабинете.'
            : 'Генерация не завершилась. Ниже указан номер задачи и способ передать обращение администратору.');
        }
      } catch (reason) {
        setApiRequestId(reason instanceof ApiError ? reason.requestId : null);
        setError(userFacingError(reason, `Не удалось обновить статус задачи ${item.id}. Не запускайте её повторно; откройте историю и попробуйте проверить статус ещё раз.`));
      } finally {
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await loadResult(item);
      setNotice('Открыт сохранённый результат.');
    } catch (reason) {
      setApiRequestId(reason instanceof ApiError ? reason.requestId : null);
      setError(userFacingError(reason, 'Не удалось открыть результат из истории. Обновите страницу или передайте номер задачи в поддержку.'));
    } finally {
      setBusy(false);
    }
  };
  const insufficientCredits = Boolean(quote && (
    (quote.balance !== null && quote.balance < quote.credits)
    || (error && /недостаточно кредитов/i.test(error))
  ));

  return (
    <section className="marketplace-workspace" aria-label="Карточки товаров для маркетплейсов">
      <div className="marketplace-heading">
        <div>
          <div className="eyebrow">🛍️ AI-студия товаров</div>
          <h1>{advertisingMode ? 'Реклама товара' : 'Marketplace'}</h1>
          <p>{advertisingMode ? 'Загрузите фото товара, укажите проверенные характеристики и подготовьте вертикальный рекламный ролик. Стоимость и запуск подтверждаются отдельно.' : 'Создавайте студийные фото, инфографику, вертикальные видеообзоры или полный комплект для выбранной площадки.'}</p>
        </div>
        <div className="marketplace-badge">{advertisingMode ? 'Видео по фото товара' : '4 формата результата'}</div>
      </div>

      <div className="marketplace-guideline">
        Инфографика строится на исходном полноформатном фото. Текст наносится прямо на изображение: без уменьшения, подложек, полос, рамок и выдуманных характеристик.
      </div>
      {error && !quote && <div className="alert" role="alert">
        <p>{error}</p>
        {apiRequestId && <p>Код запроса: <code>{apiRequestId}</code></p>}
        <div className="marketplace-credit-actions">
          <button className="button secondary" type="button" onClick={() => void copySupportMessage()}>{supportCopied ? 'Обращение скопировано' : 'Скопировать обращение'}</button>
          <a className="button secondary" href={TELEGRAM_BOT_URL} target="_blank" rel="noreferrer">Открыть чат NEYRONIX</a>
        </div>
      </div>}
      {notice && <div className="medical-notice" role="status">{notice}</div>}

      <form className="marketplace-form" onSubmit={(event) => void estimate(event)}>
        <div className="marketplace-section">
          <div className="marketplace-kicker">01 · Формат результата</div>
          <div className="marketplace-output-grid" role="radiogroup" aria-label="Формат Marketplace">
            {outputOptions.map((item) => <button
              className={'marketplace-output-option' + (output === item.id ? ' selected' : '')}
              key={item.id}
              type="button"
              role="radio"
              aria-checked={output === item.id}
              onClick={() => changeForm(() => {
                setOutput(item.id);
                setShotRoles(item.id === 'photos' || item.id === 'complete' ? [...defaultShotRoles[item.id]] : []);
              })}
            ><strong>{item.title}</strong><span>{item.description}</span></button>)}
          </div>
          {(output === 'photos' || output === 'complete') && <div className="marketplace-shot-choices">
            <strong>Дополнительные кадры</strong>
            <span>Выберите ровно {output === 'photos' ? '2' : '3'} кадра. Главное фото уже включено.</span>
            <div className="marketplace-shot-grid">{shotRoleOptions.map((item) => {
              const checked = shotRoles.includes(item.id);
              const limit = output === 'photos' ? 2 : 3;
              return <label className={'marketplace-shot-option' + (checked ? ' selected' : '')} key={item.id}>
                <input type="checkbox" checked={checked} disabled={!checked && shotRoles.length >= limit} onChange={() => changeForm(() => setShotRoles((roles) => checked ? roles.filter((role) => role !== item.id) : [...roles, item.id]))} />
                <span>{item.label}</span>
              </label>;
            })}</div>
            <small>Выбрано: {shotRoles.length} из {output === 'photos' ? '2' : '3'}.</small>
          </div>}
          {output === 'video' && <p className="marketplace-video-note">Для ролика используется первое загруженное фото. Формат — вертикальный 9:16, 15 секунд; текст озвучки будет показан и проверен до расчёта.</p>}
        </div>

        <div className="marketplace-section">
          <div className="marketplace-kicker">02 · Площадка</div>
          <label className="marketplace-field">
            <span>Где разместите товар?</span>
            <select value={marketplace} onChange={(event) => changeForm(() => setMarketplace(event.target.value))}>
              {marketplaces.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
          </label>
        </div>

        <div className="marketplace-section">
          <div className="marketplace-kicker">03 · Фотографии товара</div>
          <div className="marketplace-upload-row">
            <div>
              <h2>Загрузите исходные фото</h2>
              <p>Добавьте от 1 до 30 ракурсов товара. Они помогут сохранить форму, маркировку и детали.</p>
            </div>
            <label className="marketplace-upload">
              {files.length ? '＋ Добавить фото' : '📸 Выбрать фото'}
              <input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={handleFiles} />
            </label>
          </div>
          {files.length > 0 && <div className="marketplace-photo-grid">{files.map((file, index) => (
            <figure className="marketplace-photo" key={file.name + '-' + index + '-' + file.size}>
              <img src={previews[index]} alt={'Фото товара ' + (index + 1)} />
              <button type="button" onClick={() => removeFile(index)} aria-label={'Удалить фото ' + (index + 1)}>×</button>
              <figcaption>{index + 1}. {file.name}</figcaption>
            </figure>
          ))}</div>}
          <div className="marketplace-hint">{files.length}/30 фото · JPG, PNG или WebP · до 20 МБ каждое</div>
        </div>

        <div className="marketplace-section">
          <div className="marketplace-kicker">04 · Подтверждённое описание</div>
          <label className="marketplace-field">
            <span>Название товара</span>
            <input value={product} onChange={(event) => changeForm(() => setProduct(event.target.value))} maxLength={180} placeholder="Например: малахитовый флакон для духов Bohemia" />
          </label>
          <label className="marketplace-field">
            <span>Точные характеристики</span>
            <textarea value={characteristics} onChange={(event) => changeForm(() => setCharacteristics(event.target.value))} rows={3} maxLength={1600} placeholder="Материал, цвет, объём, размер, комплектация — только известные факты" />
          </label>
          <label className="marketplace-field">
            <span>До трёх фактов для инфографики <small>необязательно</small></span>
            <textarea value={infographicFacts} onChange={(event) => changeForm(() => setInfographicFacts(event.target.value))} rows={2} maxLength={600} placeholder="Например: богемское стекло; объём 30 мл; герметичная упаковка" />
          </label>
          <label className="marketplace-field">
            <span>Стиль и ограничения <small>необязательно</small></span>
            <input value={style} onChange={(event) => changeForm(() => setStyle(event.target.value))} maxLength={500} placeholder="Например: сохранить цвет флакона и золотую крышку" />
          </label>
          {output === 'video' && <label className="marketplace-field">
            <span>Текст озвучки <small>до 40 слов</small></span>
            <textarea value={videoScript} onChange={(event) => changeForm(() => setVideoScript(event.target.value))} rows={4} maxLength={1200} placeholder="Только проверенные сведения о товаре. Этот текст будет произнесён в ролике." />
            <button className="button secondary marketplace-script-draft" type="button" onClick={suggestVideoScript} disabled={!product.trim() || !characteristics.trim()}>Собрать черновик из заполненных фактов</button>
          </label>}
        </div>

        <div className="marketplace-submit-row">
          <span>Сначала покажем цену. Запуск подтвердите отдельно.</span>
          <button className="button primary" type="submit" disabled={busy || files.length === 0 || !product.trim() || !characteristics.trim()}>
            {busy ? 'Рассчитываем…' : 'Рассчитать стоимость'}
          </button>
        </div>
      </form>

      {quote && <section className="marketplace-quote" aria-live="polite">
        <div>
          <div className="marketplace-kicker">Расчёт готов · {marketplaceName(marketplace)}</div>
          <h2>{quote.credits} кредитов</h2>
          <p>Провайдер: {quote.provider}. Результат: {outputSummary(output)}. Запуск после отдельного подтверждения.</p>
          {quote.balance !== null
            ? <p className="marketplace-balance">Баланс веб-приложения: <strong>{quote.balance}</strong> кредитов.</p>
            : <p className="marketplace-balance" role="status">Баланс пока не удалось загрузить. При подтверждении сервер проверит его ещё раз; при нехватке кредитов запуск не начнётся.</p>}
          {error
            ? <p className="marketplace-quote-error" role="alert">{error}</p>
            : quote.balance !== null && quote.balance < quote.credits && <p className="marketplace-quote-error" role="status">Не хватает {quote.credits - quote.balance} кредитов. Запуск недоступен, пока на балансе WebApp не появится нужная сумма.</p>}
          {insufficientCredits && <div className="marketplace-credit-actions">
            <a className="button secondary" href={billingHref}>{topupsEnabled ? 'Пополнить WebApp-баланс' : 'Открыть баланс и операции'}</a>
            <button className="button secondary" type="button" onClick={() => void copySupportMessage()}>{supportCopied ? 'Обращение скопировано' : 'Скопировать обращение'}</button>
            <a className="button secondary" href={TELEGRAM_BOT_URL} target="_blank" rel="noreferrer">Открыть чат NEYRONIX</a>
          </div>}
        </div>
        <button className="button primary" type="button" onClick={() => void confirm()} disabled={busy || Boolean(acceptedTaskId) || (quote.balance !== null && quote.balance < quote.credits)}>
          {acceptedTaskId ? 'Генерация выполняется' : busy ? 'Запускаем…' : quote.balance !== null && quote.balance < quote.credits ? 'Недостаточно кредитов' : 'Подтвердить за ' + quote.credits + ' кредитов'}
        </button>
      </section>}

      {task && <section className="marketplace-result" aria-live="polite">
        <div className="marketplace-result-title"><div><div className="marketplace-kicker">Результат</div><h2>{output === 'video' ? 'Видеообзор товара' : 'Материалы товара'}</h2></div><span className="marketplace-state">{statusLabel(task)}</span></div>
        {['failed', 'retryable', 'cancelled'].includes(task.state) && <div className="marketplace-failure" role="alert">
          <p>{task.state === 'cancelled' ? 'Задача отменена.' : 'Генерация не завершилась.'} Номер задачи: <code>{task.id}</code>.</p>
          <p>Проверьте резерв и историю операций в личном кабинете. При повторной ошибке отправьте номер задачи в поддержку.</p>
          <div className="marketplace-credit-actions">
            <a className="button secondary" href={billingHref}>Баланс и операции</a>
            <button className="button secondary" type="button" onClick={() => void copySupportMessage()}>{supportCopied ? 'Обращение скопировано' : 'Скопировать обращение'}</button>
            <a className="button secondary" href={TELEGRAM_BOT_URL} target="_blank" rel="noreferrer">Открыть чат NEYRONIX</a>
          </div>
        </div>}
        {videoResult && <article className="marketplace-video-result">
          <video src={videoResult.url} controls playsInline preload="metadata" />
          <div><strong>Вертикальный видеообзор · MP4</strong><a href={videoResult.url} download={videoResult.name} onClick={(event) => void handleMarketplaceVideoDownload(event)}>{videoDownloadBusy ? "Готовлю MP4…" : "Скачать MP4"}</a></div>
        </article>}
        {result.length > 0 && <div className="marketplace-result-grid">{result.map((image) => (
          <article className="marketplace-result-card" key={task.id + '-' + image.index}>
            <img src={image.url} alt={image.label} />
            <div><strong>{image.label}</strong><a href={image.url} download={image.name}>Скачать PNG</a></div>
          </article>
        ))}</div>}
      </section>}

      <section className="marketplace-history">
        <div className="marketplace-result-title"><div><div className="marketplace-kicker">Ваши работы</div><h2>История Marketplace</h2></div><span className="marketplace-count">{history.length}</span></div>
        {history.length === 0
          ? <div className="marketplace-empty">{isAuthenticated ? 'Здесь появятся созданные карточки товаров.' : <>Войдите через Telegram, чтобы сохранять и открывать свои карточки. <button className="button secondary" type="button" onClick={onRequireAuth}>Войти</button></>}</div>
          : <div className="marketplace-history-list">{history.map((item) => (
            <button type="button" className="marketplace-history-item" key={item.id} onClick={() => void openHistory(item)} disabled={busy}>
              <span className="marketplace-history-icon">🛍️</span>
              <span><strong>{item.prompt || 'Комплект карточки товара'}</strong><small>{statusLabel(item)} · {item.created_at ? new Date(item.created_at).toLocaleString('ru-RU', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'сохранено'}</small></span>
              <b>→</b>
            </button>
          ))}</div>}
      </section>
    </section>
  );
}
