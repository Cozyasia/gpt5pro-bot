import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiClient, clearSession, getTelegramHandoff, hasSession, Task } from '../../api/client';
import { BillingWorkspace } from '../billing/BillingWorkspace';
import { MarketplaceWorkspace } from '../marketplace/MarketplaceWorkspace';
import { MusicWorkspace } from '../music/MusicWorkspace';
import { TextWorkspace, TextMode } from '../text/TextWorkspace';
import { WorkWorkspace } from '../work/WorkWorkspace';
import './MiniApp.css';

type Feature = 'home' | 'marketplace' | 'music' | 'work' | 'study' | 'assistant' | 'billing';
const featureNames: Record<Feature, string> = {
  home: 'NEYRONIX', marketplace: 'Marketplace', music: 'Музыка', work: 'Работа / Бизнес',
  study: 'Учёба', assistant: 'AI-Ассистент', billing: 'Баланс и операции',
};
const modeCards: Array<{ id: Feature; icon: string; title: string; description: string }> = [
  { id: 'marketplace', icon: '🛍️', title: 'Маркетплейсы', description: 'Фото товара, инфографика и видеообзор' },
  { id: 'music', icon: '♫', title: 'Музыка', description: 'Песня, джингл, инструментал и фоновый трек' },
  { id: 'work', icon: '💼', title: 'Работа / Бизнес', description: 'Документы, аналитика, планы, брифы и реклама' },
  { id: 'study', icon: '🎓', title: 'Учёба', description: 'Объяснения, учебные планы и разбор задач' },
  { id: 'assistant', icon: '✦', title: 'AI-Ассистент', description: 'Свободный вопрос и помощь с текстом' },
];

function readFeature(): Feature {
  const raw = new URLSearchParams(window.location.search).get('feature');
  if (raw === 'market') return 'marketplace';
  if (raw === 'marketplace' || raw === 'music' || raw === 'work' || raw === 'study' || raw === 'assistant' || raw === 'billing') return raw;
  return 'home';
}

export function MiniApp() {
  const [feature, setFeature] = useState<Feature>(readFeature);
  const [authenticated, setAuthenticated] = useState(hasSession());
  const [authReady, setAuthReady] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [credits, setCredits] = useState<number | null>(null);

  const loadAccount = useCallback(async () => {
    const [balance, recentTasks] = await Promise.all([apiClient.getBalance(), apiClient.getTasks()]);
    setCredits(balance.credits);
    setTasks(recentTasks);
  }, []);

  const navigate = useCallback((next: Feature, replace = false) => {
    const url = new URL(window.location.href);
    if (next === 'home') url.searchParams.delete('feature');
    else url.searchParams.set('feature', next);
    if (replace) window.history.replaceState({ miniappFeature: next }, '', `${url.pathname}${url.search}${url.hash}`);
    else window.history.pushState({ miniappFeature: next }, '', `${url.pathname}${url.search}${url.hash}`);
    setFeature(next);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }, []);

  useEffect(() => {
    const telegram = window.Telegram?.WebApp;
    try { telegram?.ready?.(); telegram?.expand?.(); } catch { /* Telegram API is optional in local previews */ }
    const initData = telegram?.initData || getTelegramHandoff();
    if (!initData && !hasSession()) {
      setAuthReady(true);
      setAuthError('Откройте WebApp через меню NEYRONIX в Telegram, чтобы войти и пользоваться общим балансом.');
      return;
    }
    const login = initData ? apiClient.loginWithTelegram(initData) : Promise.resolve(null);
    void login.then(loadAccount)
      .then(() => { setAuthenticated(true); setAuthError(null); })
      .catch((reason) => {
        clearSession();
        setAuthenticated(false);
        setAuthError(reason instanceof Error ? reason.message : 'Не удалось войти через Telegram. Откройте WebApp повторно из меню бота.');
      })
      .finally(() => setAuthReady(true));
  }, [loadAccount]);

  useEffect(() => {
    const onPopState = () => setFeature(readFeature());
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    const telegramBack = window.Telegram?.WebApp?.BackButton;
    if (!telegramBack) return undefined;
    const goBack = () => {
      if (window.history.state?.miniappFeature) window.history.back();
      else navigate('home', true);
    };
    if (feature === 'home') telegramBack.hide();
    else { telegramBack.show(); telegramBack.onClick(goBack); }
    return () => { telegramBack.offClick(goBack); };
  }, [feature, navigate]);

  const requestAuth = () => setAuthError('Не вижу активную Telegram-сессию. Перезапустите WebApp через кнопку NEYRONIX в чате с ботом.');
  const billingHref = '?feature=billing';
  const textTasks = useMemo(() => tasks.filter((task) => task.kind === 'text'), [tasks]);
  const websiteUrl = `https://neyronix-web.onrender.com/app?feature=${feature === 'home' ? 'marketplace' : feature}`;

  const openWebsite = () => {
    const telegram = window.Telegram?.WebApp;
    if (telegram?.openLink) telegram.openLink(websiteUrl);
    else window.open(websiteUrl, '_blank', 'noopener,noreferrer');
  };

  return (
    <main className="miniapp-root">
      <header className="miniapp-topbar">
        <button type="button" className="miniapp-brand" onClick={() => navigate('home')} aria-label="NEYRONIX — главная"><span>N</span><strong>NEYRONIX</strong></button>
        <div className="miniapp-topbar-actions">
          {authenticated && <button className="miniapp-balance" type="button" onClick={() => navigate('billing')}>{credits === null ? 'Баланс' : `${credits} кр.`}</button>}
          <button type="button" className="miniapp-site-link" onClick={openWebsite}>Сайт ↗</button>
        </div>
      </header>

      <section className="miniapp-content">
        {!authReady && <div className="miniapp-loading">Подключаем Telegram-аккаунт…</div>}
        {authError && <div className="miniapp-auth-notice" role="status">{authError}</div>}

        {feature === 'home' && <>
          <section className="miniapp-welcome"><span className="miniapp-eyebrow">AI-СТУДИЯ NEYRONIX</span><h1>Что делаем сегодня?</h1><p>Формы и история работают прямо в WebApp. Сайт открывается отдельно, а аккаунт, кредиты и задания остаются общими.</p></section>
          <div className="miniapp-mode-grid">{modeCards.map((card) => <button key={card.id} type="button" className="miniapp-mode-card" onClick={() => navigate(card.id)}><span>{card.icon}</span><strong>{card.title}</strong><small>{card.description}</small><b>Открыть →</b></button>)}</div>
          <section className="miniapp-account-card"><div><span className="miniapp-eyebrow">МОЁ ПРОСТРАНСТВО</span><h2>{authenticated ? `${credits ?? '—'} кредитов` : 'Баланс и история'}</h2><p>{authenticated ? `${tasks.length} последних задач · общий аккаунт WebApp и сайта` : 'Войдите через Telegram WebApp, чтобы увидеть баланс и результаты.'}</p></div><button type="button" onClick={() => navigate('billing')}>Личный кабинет →</button></section>
        </>}

        {feature === 'marketplace' && <MarketplaceWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} />}
        {feature === 'music' && <MusicWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} />}
        {feature === 'work' && <WorkWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} onRefresh={loadAccount} billingHref={billingHref} onOpenMarketplace={() => navigate('marketplace')} />}
        {feature === 'study' && <TextWorkspace mode="study" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} onRefresh={loadAccount} billingHref={billingHref} />}
        {feature === 'assistant' && <TextWorkspace mode="assistant" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} onRefresh={loadAccount} billingHref={billingHref} />}
        {feature === 'billing' && <BillingWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} />}
      </section>

      <nav className="miniapp-bottom-nav" aria-label="Разделы WebApp">
        {([
          ['home', '⌂', 'Главная'], ['music', '♫', 'Музыка'], ['marketplace', '🛍', 'Маркет'], ['work', '▣', 'Работа'], ['billing', '◉', 'Баланс'],
        ] as Array<[Feature, string, string]>).map(([id, icon, label]) => <button key={id} type="button" className={feature === id ? 'active' : ''} onClick={() => navigate(id)}><span>{icon}</span><small>{label}</small></button>)}
      </nav>
    </main>
  );
}
