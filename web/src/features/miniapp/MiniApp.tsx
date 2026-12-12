import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiClient, clearSession, getTelegramHandoff, hasSession, Task } from '../../api/client';
import { BillingWorkspace } from '../billing/BillingWorkspace';
import { MarketplaceWorkspace } from '../marketplace/MarketplaceWorkspace';
import { MusicWorkspace } from '../music/MusicWorkspace';
import { TextWorkspace, TextMode } from '../text/TextWorkspace';
import { WorkWorkspace } from '../work/WorkWorkspace';
import { MedicalWorkspace } from '../medical/MedicalWorkspace';
import { SelfieWorkspace } from '../selfie/SelfieWorkspace';
import './MiniApp.css';

type Mode = 'marketplace' | 'music' | 'work' | 'study' | 'assistant' | 'medicine' | 'video' | 'celebrity' | 'realty' | 'photo' | 'advert';
type Feature = 'home' | Mode | 'billing';
const featureNames: Record<Feature, string> = {
  home: 'NEYRONIX', marketplace: 'Маркетплейсы', music: 'Музыка', work: 'Работа / Бизнес',
  study: 'Учёба', assistant: 'AI-Ассистент', medicine: 'AI-Медицина', video: 'AI-Видео',
  celebrity: 'Селфи со звездой', realty: 'Недвижимость', photo: 'AI-Фотостудия', advert: 'Реклама товара',
  billing: 'Баланс и операции',
};
const modeCards: Array<{ id: Mode; icon: string; title: string; description: string }> = [
  { id: 'medicine', icon: '🩺', title: 'AI-Медицина', description: 'Анализы, документы и вопросы врачу' },
  { id: 'video', icon: '🎬', title: 'AI-Видео', description: 'Клипы, ролики, анимация и Lip Sync' },
  { id: 'marketplace', icon: '🛍️', title: 'Маркетплейсы', description: 'Фото товара, инфографика и видеообзор' },
  { id: 'celebrity', icon: '⭐', title: 'Селфи со звездой', description: 'Постановочные AI-селфи и сцены' },
  { id: 'realty', icon: '🏡', title: 'Недвижимость', description: 'Видеообзоры и реклама объектов' },
  { id: 'photo', icon: '🎨', title: 'AI-Фотостудия', description: 'Изображения, эффекты и ретушь' },
  { id: 'music', icon: '♫', title: 'Музыка', description: 'Песня, джингл, инструментал и фоновый трек' },
  { id: 'work', icon: '💼', title: 'Работа / Бизнес', description: 'Документы, аналитика, планы, брифы и реклама' },
  { id: 'study', icon: '🎓', title: 'Учёба', description: 'Объяснения, учебные планы и разбор задач' },
  { id: 'assistant', icon: '✦', title: 'AI-Ассистент', description: 'Свободный вопрос и помощь с текстом' },
  { id: 'advert', icon: '📣', title: 'Реклама товара', description: 'UGC-сценарии и проморолики' },
];
const telegramModeSlug: Record<Mode, string> = {
  marketplace: 'market', music: 'music', work: 'work', study: 'study', assistant: 'assistant',
  medicine: 'medicine', video: 'video', celebrity: 'celebrity', realty: 'realty', photo: 'photo', advert: 'advert',
};
const websiteModePath: Record<Mode, string> = {
  marketplace: '/app?feature=marketplace', music: '/app?feature=music', work: '/app?feature=work',
  study: '/app?feature=study', assistant: '/app?feature=assistant', medicine: '/app?feature=medicine',
  celebrity: '/app?feature=selfie', video: '/app?section=scenarios&mode=video',
  realty: '/app?section=scenarios&mode=realty', photo: '/app?section=scenarios&mode=photo',
  advert: '/app?section=scenarios&mode=advert',
};
const modeGuides: Partial<Record<Mode, { title: string; description: string; tasks: string[] }>> = {
  video: { title: 'Видео и звук', description: 'Выберите готовый маршрут, затем опишите задачу или добавьте исходные материалы.', tasks: ['Видео по тексту, фото или голосовому описанию', 'Перевод ролика, озвучка и синхронизация речи', 'Музыкальный клип и короткие вертикальные ролики'] },
  realty: { title: 'Видео и реклама недвижимости', description: 'Соберите обзор объекта из фотографий и подтверждённых характеристик.', tasks: ['Маршрут показа и последовательность кадров', 'Текст диктора и титры', 'Короткое рекламное описание объекта'] },
  photo: { title: 'Изображения и обработка', description: 'Опишите результат или выберите готовый сценарий для изображения.', tasks: ['Создание визуала по описанию или референсу', 'Замена фона и художественные эффекты', 'Ретушь и подготовка изображения'] },
  advert: { title: 'Реклама товара', description: 'Опишите товар и аудиторию, чтобы собрать сценарий и материалы для короткой рекламы.', tasks: ['Хук, реплики и действия AI-ведущего', 'План кадров, титры и призыв к действию', 'Проморолик по фотографии и описанию товара'] },
};
const workflowBotSlug: Record<string, string> = {
  document: 'work_doc', analytics: 'work_report', plan: 'work_plan', checklist: 'work_checklist', brief: 'work_idea',
  presentation: 'work_presentation', catalog: 'work_catalog', ugc: 'advert', service: 'advert', property: 'realty', logo: 'work_logo',
};
function readWorkWorkflow() {
  const workflow = new URLSearchParams(window.location.search).get('workflow');
  return workflow && Object.prototype.hasOwnProperty.call(workflowBotSlug, workflow) ? workflow : null;
}

function readFeature(): Feature {
  const raw = new URLSearchParams(window.location.search).get('feature');
  if (raw === 'market') return 'marketplace';
  if (raw === 'selfie') return 'celebrity';
  if (raw === 'marketplace' || raw === 'music' || raw === 'work' || raw === 'study' || raw === 'assistant' || raw === 'billing' || raw === 'medicine' || raw === 'video' || raw === 'celebrity' || raw === 'realty' || raw === 'photo' || raw === 'advert') return raw;
  return 'home';
}

export function MiniApp() {
  const [feature, setFeature] = useState<Feature>(readFeature);
  const [selectedWorkflow, setSelectedWorkflow] = useState<string | null>(() => readFeature() === 'work' ? readWorkWorkflow() : null);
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
    url.searchParams.delete('workflow');
    setSelectedWorkflow(null);
    const state = { miniappRoute: true, miniappFeature: next, miniappWorkflow: null };
    if (replace) window.history.replaceState(state, '', `${url.pathname}${url.search}${url.hash}`);
    else window.history.pushState(state, '', `${url.pathname}${url.search}${url.hash}`);
    setFeature(next);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }, []);

  const selectWorkWorkflow = useCallback((workflow: string | null) => {
    const currentState = window.history.state as { miniappRoute?: boolean; miniappFeature?: Feature; miniappWorkflow?: string | null } | null;
    if (!workflow && currentState?.miniappRoute && currentState.miniappFeature === 'work' && currentState.miniappWorkflow) {
      window.history.back();
      return;
    }
    const url = new URL(window.location.href);
    if (workflow) url.searchParams.set('workflow', workflow);
    else url.searchParams.delete('workflow');
    const state = { miniappRoute: true, miniappFeature: 'work', miniappWorkflow: workflow };
    if (workflow) window.history.pushState(state, '', `${url.pathname}${url.search}${url.hash}`);
    else window.history.replaceState(state, '', `${url.pathname}${url.search}${url.hash}`);
    setSelectedWorkflow(workflow);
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
    const onPopState = () => {
      const next = readFeature();
      setFeature(next);
      setSelectedWorkflow(next === 'work' ? readWorkWorkflow() : null);
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const handleBack = useCallback(() => {
    if (feature === 'work' && selectedWorkflow) {
      selectWorkWorkflow(null);
      return;
    }
    const state = window.history.state as { miniappRoute?: boolean; miniappFeature?: Feature } | null;
    if (state?.miniappRoute && state.miniappFeature === feature) window.history.back();
    else navigate('home', true);
  }, [feature, navigate, selectWorkWorkflow, selectedWorkflow]);

  useEffect(() => {
    const telegramBack = window.Telegram?.WebApp?.BackButton;
    if (!telegramBack) return undefined;
    const goBack = () => handleBack();
    if (feature === 'home') telegramBack.hide();
    else { telegramBack.show(); telegramBack.onClick(goBack); }
    return () => { telegramBack.offClick(goBack); };
  }, [feature, handleBack]);

  const requestAuth = () => setAuthError('Не вижу активную Telegram-сессию. Перезапустите WebApp через кнопку NEYRONIX в чате с ботом.');
  const billingHref = '?feature=billing';
  const textTasks = useMemo(() => tasks.filter((task) => task.kind === 'text'), [tasks]);
  const websiteUrl = `${window.location.origin}/`;
  const modeGuide = feature !== 'home' && feature !== 'billing' ? modeGuides[feature] : undefined;

  const openWebsite = (mode?: Mode) => {
    const telegram = window.Telegram?.WebApp;
    const target = mode ? new URL(websiteModePath[mode], window.location.origin) : new URL(websiteUrl);
    if (mode) target.searchParams.set('from', 'miniapp');
    if (mode === 'work' && selectedWorkflow) target.searchParams.set('workflow', selectedWorkflow);
    const url = target.toString();
    if (telegram?.openLink) telegram.openLink(url);
    else window.open(url, '_blank', 'noopener,noreferrer');
  };

  const openBotMode = (mode: Mode) => {
    const slug = mode === 'work' && selectedWorkflow ? workflowBotSlug[selectedWorkflow] : telegramModeSlug[mode];
    const url = `https://t.me/neyronixbot?start=${encodeURIComponent(`studio_${slug}`)}`;
    const telegram = window.Telegram?.WebApp;
    if (telegram?.openTelegramLink) telegram.openTelegramLink(url);
    else window.location.assign(url);
  };

  return (
    <main className="miniapp-root">
      <header className="miniapp-topbar">
        <button type="button" className="miniapp-brand" onClick={() => navigate('home')} aria-label="NEYRONIX — главная"><span>N</span><strong>NEYRONIX</strong></button>
        <div className="miniapp-topbar-actions">
          {authenticated && <button className="miniapp-balance" type="button" onClick={() => navigate('billing')}>{credits === null ? 'Баланс' : `${credits} кр.`}</button>}
          {feature === 'home' && <button type="button" className="miniapp-site-link" onClick={() => openWebsite()}>Сайт ↗</button>}
        </div>
      </header>

      <section className="miniapp-content">
        {!authReady && <div className="miniapp-loading">Подключаем Telegram-аккаунт…</div>}
        {authError && <div className="miniapp-auth-notice" role="status">{authError}</div>}

        {feature !== 'home' && feature !== 'billing' && <section className="miniapp-mode-controls" aria-label="Навигация по направлению">
          <button type="button" className="miniapp-back-to-modes" onClick={handleBack}>
            {feature === 'work' && selectedWorkflow ? '← Работа / Бизнес' : '← Все направления'}
          </button>
        </section>}

        {feature === 'home' && <>
          <section className="miniapp-welcome"><span className="miniapp-eyebrow">AI-СТУДИЯ NEYRONIX</span><h1>Что делаем сегодня?</h1><p>Выберите направление и нужную функцию. Работать можно здесь, запустить сценарий в Telegram-боте или открыть этот раздел на сайте.</p></section>
          <div className="miniapp-mode-grid">{modeCards.map((card) => <button key={card.id} type="button" className="miniapp-mode-card" onClick={() => navigate(card.id)}><span>{card.icon}</span><strong>{card.title}</strong><small>{card.description}</small><b>Открыть →</b></button>)}</div>
          <section className="miniapp-account-card"><div><span className="miniapp-eyebrow">МОЁ ПРОСТРАНСТВО</span><h2>{authenticated ? `${credits ?? '—'} кредитов` : 'Баланс и история'}</h2><p>{authenticated ? `${tasks.length} последних задач · общий аккаунт WebApp и сайта` : 'Войдите через Telegram WebApp, чтобы увидеть баланс и результаты.'}</p></div><button type="button" onClick={() => navigate('billing')}>Личный кабинет →</button></section>
        </>}

        {feature === 'marketplace' && <MarketplaceWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} />}
        {feature === 'music' && <MusicWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} />}
        {feature === 'work' && <WorkWorkspace key={selectedWorkflow || 'work-tools'} isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} onRefresh={loadAccount} billingHref={billingHref} initialWorkflow={selectedWorkflow || undefined} onWorkflowSelect={selectWorkWorkflow} onOpenMarketplace={() => navigate('marketplace')} />}
        {feature === 'study' && <TextWorkspace mode="study" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} onRefresh={loadAccount} billingHref={billingHref} />}
        {feature === 'assistant' && <TextWorkspace mode="assistant" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} onRefresh={loadAccount} billingHref={billingHref} />}
        {feature === 'medicine' && <MedicalWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} />}
        {feature === 'celebrity' && <SelfieWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} />}
        {modeGuide && <section className="miniapp-mode-guide" aria-label={modeGuide.title}>
          <span className="miniapp-eyebrow">ВОЗМОЖНОСТИ НАПРАВЛЕНИЯ</span><h1>{modeGuide.title}</h1><p>{modeGuide.description}</p>
          <ul>{modeGuide.tasks.map((task) => <li key={task}>{task}</li>)}</ul>
          <small>Посмотрите доступные задачи, затем выберите, где продолжить.</small>
        </section>}
        {feature === 'billing' && <BillingWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} />}

        {feature !== 'home' && feature !== 'billing' && <section className="miniapp-mode-destinations" aria-label="Где продолжить">
          <p>Где продолжить работу?</p>
          <button type="button" className="miniapp-launch-telegram" onClick={() => openBotMode(feature)}>Запустить в Telegram ↗</button>
          <button type="button" className="miniapp-open-site" onClick={() => openWebsite(feature)}>Открыть на сайте ↗</button>
        </section>}
      </section>

      <nav className="miniapp-bottom-nav" aria-label="Разделы WebApp">
        {([
          ['home', '⌂', 'Главная'], ['music', '♫', 'Музыка'], ['marketplace', '🛍', 'Маркет'], ['work', '▣', 'Работа'], ['billing', '◉', 'Баланс'],
        ] as Array<[Feature, string, string]>).map(([id, icon, label]) => <button key={id} type="button" className={feature === id ? 'active' : ''} onClick={() => navigate(id)}><span>{icon}</span><small>{label}</small></button>)}
      </nav>
    </main>
  );
}
