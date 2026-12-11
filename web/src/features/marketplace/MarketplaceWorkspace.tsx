import { ChangeEvent, FormEvent, useEffect, useRef, useState } from 'react';
import { apiClient, Task } from '../../api/client';
import './MarketplaceWorkspace.css';

type Props = { isAuthenticated?: boolean; onRequireAuth?: () => void; initialTasks?: Task[] };
type Quote = {
  payload: Record<string, unknown>;
  provider: string;
  credits: number;
  estimate_token: string;
  idempotencyKey: string;
};
type OutputImage = { index: number; label: string; name: string; url: string };
type PublicImage = { index: number; label?: string; name?: string };
type MarketplaceTaskResult = { images?: PublicImage[]; marketplace?: string; model?: string };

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

export function MarketplaceWorkspace({ isAuthenticated = false, onRequireAuth, initialTasks = [] }: Props) {
  const [marketplace, setMarketplace] = useState('wildberries');
  const [product, setProduct] = useState('');
  const [characteristics, setCharacteristics] = useState('');
  const [infographicFacts, setInfographicFacts] = useState('');
  const [style, setStyle] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<string[]>([]);
  const [prepared, setPrepared] = useState<{ projectId: string; assetIds: string[] } | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [history, setHistory] = useState<Task[]>([]);
  const [result, setResult] = useState<OutputImage[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const resultUrls = useRef<string[]>([]);

  const clearResult = () => {
    resultUrls.current.forEach((url) => URL.revokeObjectURL(url));
    resultUrls.current = [];
    setResult([]);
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
    action();
    setQuote(null);
    setError(null);
    clearResult();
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

  const estimate = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (!files.length || !product.trim() || !characteristics.trim()) {
      setError('Добавьте фотографии товара, его название и подтверждённые характеристики.');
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
    clearResult();
    try {
      const uploaded = prepared && prepared.assetIds.length === files.length
        ? prepared
        : await uploadReferences();
      const payload = {
        project_id: uploaded.projectId,
        asset_ids: uploaded.assetIds,
        marketplace,
        output: 'infographics',
        brief: buildBrief(),
      };
      const estimate = await apiClient.estimate('marketplace', payload);
      setQuote({
        payload,
        provider: estimate.provider,
        credits: estimate.credits,
        estimate_token: estimate.estimate_token,
        idempotencyKey: 'web-marketplace-' + crypto.randomUUID(),
      });
      setNotice('Стоимость рассчитана. Подтвердите её перед запуском генерации.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось рассчитать стоимость карточки.');
    } finally {
      setBusy(false);
    }
  };

  const pollTask = async (taskId: string) => {
    for (let attempt = 0; attempt < 180; attempt += 1) {
      const current = await apiClient.getTask(taskId);
      setTask(current);
      if (['completed', 'retryable', 'failed', 'cancelled'].includes(current.state)) return current;
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }
    throw new Error('Создание занимает дольше обычного. Проверьте результат во вкладке Marketplace через минуту.');
  };

  const loadImages = async (item: Task) => {
    const images = resultImages(item);
    if (!images.length) throw new Error('Готовые изображения не найдены в результате.');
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
    setResult(loaded);
    setTask(item);
  };

  const confirm = async () => {
    if (!quote || busy) return;
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы создать карточку.');
      onRequireAuth?.();
      return;
    }
    setBusy(true);
    setError(null);
    setNotice('Кредиты будут списаны только после подтверждения цены.');
    clearResult();
    try {
      const created = await apiClient.confirm({
        kind: 'marketplace',
        payload: quote.payload,
        idempotency_key: quote.idempotencyKey,
        estimated_credits: quote.credits,
        estimate_token: quote.estimate_token,
      });
      setTask({ ...created, result: null });
      const completed = await pollTask(created.id);
      if (completed.state !== 'completed') {
        throw new Error(completed.error || 'Не удалось создать карточку товара. Если кредиты резервировались, они будут возвращены.');
      }
      await loadImages(completed);
      setQuote(null);
      setHistory((items) => [completed, ...items.filter((item) => item.id !== completed.id)]);
      setNotice('Готово: главное фото и отдельная инфографика сохранены в истории задач.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось создать карточку товара.');
    } finally {
      setBusy(false);
    }
  };

  const openHistory = async (item: Task) => {
    if (busy) return;
    if (item.state !== 'completed') {
      setTask(item);
      setNotice(item.error || 'Задание ещё обрабатывается.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await loadImages(item);
      setNotice('Открыт сохранённый результат.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось открыть карточку из истории.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="marketplace-workspace" aria-label="Карточки товаров для маркетплейсов">
      <div className="marketplace-heading">
        <div>
          <div className="eyebrow">🛍️ AI-студия товаров</div>
          <h1>Marketplace</h1>
          <p>Создайте комплект товара прямо в WebApp: чистое главное фото и отдельную инфографику на основе ваших подтверждённых фактов.</p>
        </div>
        <div className="marketplace-badge">Главное фото + инфографика</div>
      </div>

      <div className="marketplace-guideline">
        Фото товара остаётся полноформатной основой инфографики. Без уменьшения в отдельную рамку, пустой белой колонки и выдуманных характеристик.
      </div>
      {error && <div className="alert" role="alert">{error}</div>}
      {notice && <div className="medical-notice" role="status">{notice}</div>}

      <form className="marketplace-form" onSubmit={(event) => void estimate(event)}>
        <div className="marketplace-section">
          <div className="marketplace-kicker">01 · Площадка</div>
          <label className="marketplace-field">
            <span>Где разместите товар?</span>
            <select value={marketplace} onChange={(event) => changeForm(() => setMarketplace(event.target.value))}>
              {marketplaces.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
          </label>
        </div>

        <div className="marketplace-section">
          <div className="marketplace-kicker">02 · Фотографии товара</div>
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
          <div className="marketplace-kicker">03 · Подтверждённое описание</div>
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
        </div>

        <div className="marketplace-submit-row">
          <span>Сначала покажем цену. Запуск подтвердите отдельно.</span>
          <button className="button primary" type="submit" disabled={busy || files.length === 0 || !product.trim() || !characteristics.trim()}>
            {busy ? 'Рассчитываем…' : 'Рассчитать стоимость'}
          </button>
        </div>
      </form>

      {quote && <section className="marketplace-quote" aria-live="polite">
        <div><div className="marketplace-kicker">Расчёт готов · {marketplaceName(marketplace)}</div><h2>{quote.credits} кредитов</h2><p>Провайдер: {quote.provider}. Создадим два файла: главное фото и отдельную инфографику.</p></div>
        <button className="button primary" type="button" onClick={() => void confirm()} disabled={busy}>
          {busy ? 'Создаём карточку…' : 'Подтвердить за ' + quote.credits + ' кредитов'}
        </button>
      </section>}

      {task && <section className="marketplace-result" aria-live="polite">
        <div className="marketplace-result-title"><div><div className="marketplace-kicker">Результат</div><h2>Карточка товара</h2></div><span className="marketplace-state">{statusLabel(task)}</span></div>
        {task.error && <p className="marketplace-error">{task.error}</p>}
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
