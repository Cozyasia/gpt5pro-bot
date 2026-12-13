import { useCallback, useEffect, useState } from 'react';
import { ApiError, apiClient, BillingPricing, CreditLedgerEntry, CreditReservation } from '../../api/client';
import './BillingWorkspace.css';

type Props = { isAuthenticated: boolean; onRequireAuth?: () => void };
const TELEGRAM_BOT_URL = 'https://t.me/neyronixbot';

function formatCredits(value: number) {
  return `${value.toLocaleString('ru-RU')} кредитов`;
}

function formatDate(value: string | null) {
  if (!value) return 'Дата не указана';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'Дата не указана'
    : date.toLocaleString('ru-RU', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function ledgerLabel(kind: string) {
  const labels: Record<string, string> = {
    welcome: 'Стартовые кредиты',
    topup: 'Пополнение',
    generation: 'Успешная генерация',
    generation_unlimited: 'Генерация по безлимиту (без списания)',
    refund: 'Возврат кредитов',
    subscription: 'Начисление по тарифу',
  };
  return labels[kind] || 'Операция по балансу';
}

export function BillingWorkspace({ isAuthenticated, onRequireAuth }: Props) {
  const [balance, setBalance] = useState<number | null>(null);
  const [unlimited,setUnlimited] = useState<boolean|null>(null);
  const [owner,setOwner] = useState<boolean|null>(null);
  const [pilot,setPilot] = useState<boolean|null>(null);
  const [telegramAccount,setTelegramAccount] = useState('');
  const [ledger, setLedger] = useState<CreditLedgerEntry[]>([]);
  const [reservations, setReservations] = useState<CreditReservation[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [pricing, setPricing] = useState<BillingPricing | null>(null);
  const [pricingLoaded, setPricingLoaded] = useState(false);
  const [topupMessage, setTopupMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!isAuthenticated) return;
    setLoading(true);
    setError(null);
    setRequestId(null);
    try {
      const [current, entries, activeReservations] = await Promise.all([
        apiClient.getBalance(),
        apiClient.getCreditLedger(),
        apiClient.getCreditReservations(),
      ]);
      setBalance(current.credits);
      setUnlimited(current.unlimited ?? null);
      setOwner(current.owner ?? null);
      setPilot(current.pilot ?? null);
      setTelegramAccount([current.telegram_username ? '@'+current.telegram_username : '', current.telegram_user_id ? 'ID '+current.telegram_user_id : ''].filter(Boolean).join(' · '));
      setLedger(entries);
      setReservations(activeReservations);
    } catch (reason) {
      const apiError = reason instanceof ApiError ? reason : null;
      setRequestId(apiError?.requestId || null);
      setError(apiError?.status === 401
        ? 'Сессия завершилась. Войдите через Telegram ещё раз, чтобы увидеть баланс.'
        : 'Не удалось загрузить баланс и историю операций. Обновите страницу или передайте код запроса в поддержку.');
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    let active = true;
    void apiClient.getBillingPricing()
      .then((value) => { if (active) setPricing(value); })
      .catch(() => { if (active) setPricing(null); })
      .finally(() => { if (active) setPricingLoaded(true); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!isAuthenticated) return;
    const refreshWhenReturning = () => {
      if (document.visibilityState === 'visible') void refresh();
    };
    window.addEventListener('focus', refreshWhenReturning);
    document.addEventListener('visibilitychange', refreshWhenReturning);
    return () => {
      window.removeEventListener('focus', refreshWhenReturning);
      document.removeEventListener('visibilitychange', refreshWhenReturning);
    };
  }, [isAuthenticated, refresh]);

  const reserved = reservations
    .filter((item) => item.state === 'reserved')
    .reduce((sum, item) => sum + item.credits, 0);
  const total = balance === null ? null : balance + reserved;
  const supportMessage = [
    'Здравствуйте. Нужна помощь с балансом NEYRONIX WebApp.',
    `Доступно: ${unlimited===true?'безлимитный тариф':balance === null ? 'не удалось загрузить' : formatCredits(balance)}.`,
    `Зарезервировано: ${formatCredits(reserved)}.`,
    requestId ? `Код запроса: ${requestId}.` : '',
    `Время: ${new Date().toLocaleString('ru-RU')}.`,
    'Прошу проверить WebApp-баланс и подсказать способ пополнения.',
  ].filter(Boolean).join('\n');

  const copySupportMessage = async () => {
    try {
      await navigator.clipboard.writeText(supportMessage);
      setCopyState('copied');
    } catch {
      setCopyState('failed');
    }
  };

  const openMarketplaceTopup = (startParameter: string) => {
    const username = (pricing?.bot_username || 'neyronixbot').replace(/^@/, '');
    const url = `https://t.me/${username}?start=${encodeURIComponent(startParameter)}`;
    setTopupMessage('Оплатите пакет в чате Telegram, затем вернитесь сюда. Баланс обновится автоматически; можно также нажать кнопку обновления.');
    const webApp = window.Telegram?.WebApp;
    if (webApp?.openTelegramLink) webApp.openTelegramLink(url);
    else window.open(url, '_blank', 'noopener,noreferrer');
  };

  if (!isAuthenticated) {
    return (
      <section className="credit-workspace" aria-label="Личный кабинет и баланс">
        <header className="credit-heading">
          <div><div className="eyebrow">ЛИЧНЫЙ КАБИНЕТ</div><h1>Баланс и кредиты</h1></div>
        </header>
        <div className="credit-empty">
          <h2>Войдите через Telegram</h2>
          <p>После входа здесь появятся доступный баланс, резервы и история операций.</p>
          <button className="button primary" type="button" onClick={onRequireAuth}>Войти в кабинет</button>
        </div>
      </section>
    );
  }

  return (
    <section className="credit-workspace" aria-label="Личный кабинет и баланс">
      <header className="credit-heading">
        <div>
          <div className="eyebrow">ЛИЧНЫЙ КАБИНЕТ</div>
          <h1>Баланс и кредиты</h1>
          <p>Здесь видны кредиты WebApp, активные резервы и операции по вашему аккаунту.</p>{telegramAccount && <p>Telegram: <strong>{telegramAccount}</strong> · {owner===true ? 'Владелец' : pilot===true ? 'Тестовый аккаунт' : owner===false ? 'Обычный аккаунт' : 'Статус владельца не подтверждён'} · {unlimited===true?'Безлимит подтверждён':unlimited===false?'Кредитный тариф':'Тариф не подтверждён'}</p>}
        </div>
        <button className="button secondary" type="button" onClick={() => void refresh()} disabled={loading}>
          {loading ? 'Обновляем…' : 'Обновить баланс'}
        </button>
      </header>

      {error && <div className="alert" role="alert">{error}{requestId && <span> Код запроса: <code>{requestId}</code></span>}</div>}

      <div className="credit-summary" aria-live="polite">
        <article className="credit-card credit-card-main">
          <span>Доступно для запуска</span>
          <strong>{unlimited===true?'Безлимит':balance === null ? '—' : formatCredits(balance)}</strong>
          <small>Эти кредиты можно использовать сейчас</small>
        </article>
        <article className="credit-card">
          <span>Зарезервировано</span>
          <strong>{formatCredits(reserved)}</strong>
          <small>Удерживается только на время активных задач</small>
        </article>
        <article className="credit-card">
          <span>Всего на балансе</span>
          <strong>{total === null ? '—' : formatCredits(total)}</strong>
          <small>Доступно плюс активные резервы</small>
        </article>
      </div>

      <section className="credit-panel">
        <div className="credit-panel-heading"><div><div className="eyebrow">КАК РАБОТАЕТ СПИСАНИЕ</div><h2>Сначала цена, потом запуск</h2></div></div>
        <ol className="credit-rules">
          <li>Перед запуском Marketplace показывает стоимость и текущий веб-баланс.</li>
          <li>При подтверждении стоимость резервируется на время обработки.</li>
          <li>При успешном результате кредиты списываются; при ошибке резерв автоматически возвращается.</li>
        </ol>
      </section>

      <section className="credit-panel">
        <div className="credit-panel-heading"><div><div className="eyebrow">ИСТОРИЯ</div><h2>Операции по балансу</h2></div><span className="credit-count">{ledger.length}</span></div>
        {ledger.length === 0
          ? <div className="credit-empty compact">Операций пока нет.</div>
          : <div className="credit-ledger">{[...ledger].reverse().slice(0, 30).map((entry) => (
            <article className="credit-ledger-row" key={entry.id}>
              <div><strong>{ledgerLabel(entry.kind)}</strong><small>{formatDate(entry.created_at)}{entry.task_id ? ` · Задача ${entry.task_id.slice(0, 8)}` : ''}</small></div>
              <b className={entry.amount >= 0 ? 'credit-positive' : 'credit-negative'}>{entry.amount > 0 ? '+' : ''}{entry.amount.toLocaleString('ru-RU')} кр.</b>
            </article>
          ))}</div>}
      </section>

      <section className="credit-panel">
        <div className="credit-panel-heading"><div><div className="eyebrow">АКТИВНЫЕ ЗАДАЧИ</div><h2>Резервы</h2></div><span className="credit-count">{reservations.filter((item) => item.state === 'reserved').length}</span></div>
        {reservations.filter((item) => item.state === 'reserved').length === 0
          ? <div className="credit-empty compact">Активных резервов нет.</div>
          : <div className="credit-ledger">{reservations.filter((item) => item.state === 'reserved').map((item) => (
            <article className="credit-ledger-row" key={item.id}>
              <div><strong>Обработка задания</strong><small>Номер задания: {item.task_id}</small></div>
              <b className="credit-reserved">{formatCredits(item.credits)}</b>
            </article>
          ))}</div>}
      </section>

      <section className="credit-support">
        <div>
          <div className="eyebrow">ПОПОЛНЕНИЕ И ПОМОЩЬ</div>
          <h2>Пополнить баланс WebApp</h2>
          <p>Выберите пакет и оплатите его в чате NEYRONIX в Telegram. После подтверждения кредиты поступят именно сюда, в баланс WebApp.</p>
          {pricingLoaded && pricing?.marketplace_topups_enabled && <div className="credit-topup-grid">
            {pricing.topup_packages.map((item) => (
              <button className="credit-topup-option" type="button" key={item.credits} onClick={() => openMarketplaceTopup(item.start_parameter)}>
                <strong>{formatCredits(item.credits)}</strong>
                <span>{item.amount_rub.toLocaleString('ru-RU')} ₽</span>
              </button>
            ))}
          </div>}
          {pricingLoaded && !pricing?.marketplace_topups_enabled && <p className="credit-topup-unavailable">Автоматическое пополнение временно не настроено. Напишите в поддержку — оплату не начинайте по старым ссылкам.</p>}
          {!pricingLoaded && <p role="status">Проверяем доступные пакеты пополнения…</p>}
          {topupMessage && <div className="credit-topup-return" role="status">
            <span>{topupMessage}</span>
            <button className="button secondary" type="button" onClick={() => void refresh()} disabled={loading}>
              {loading ? 'Обновляем…' : 'Я оплатил — обновить баланс'}
            </button>
          </div>}
        </div>
        <div className="credit-support-actions">
          <button className="button secondary" type="button" onClick={() => void copySupportMessage()}>
            {copyState === 'copied' ? 'Сообщение скопировано' : copyState === 'failed' ? 'Не удалось скопировать' : 'Скопировать обращение'}
          </button>
          <a className="button primary" href={TELEGRAM_BOT_URL} target="_blank" rel="noreferrer">Открыть чат NEYRONIX</a>
        </div>
      </section>
    </section>
  );
}
