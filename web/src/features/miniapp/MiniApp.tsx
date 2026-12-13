import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiClient, clearSession, getTelegramHandoff, hasSession, Task } from '../../api/client';
import { BillingWorkspace } from '../billing/BillingWorkspace';
import { MarketplaceWorkspace } from '../marketplace/MarketplaceWorkspace';
import { MusicWorkspace } from '../music/MusicWorkspace';
import { MusicClipWorkspace } from '../music/MusicClipWorkspace';
import { ModelHub } from '../models/ModelHub';
import { WorkToolWorkspace } from '../work/WorkToolWorkspace';
import { AvatarWorkspace } from '../video/AvatarWorkspace';
import { CharacterWorkspace } from '../video/CharacterWorkspace';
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
const modeCards: Array<{ id: Mode; art: string; icon: string; title: string; description: string; role: string; greeting: string }> = [
  { id: 'medicine', art: 'medicine', icon: '🩺', title: 'AI-Медицина', description: 'Анализы, документы и вопросы врачу', role: 'Врач', greeting: 'Помогу разобрать медицинские документы и подготовить вопросы врачу.' },
  { id: 'video', art: 'video', icon: '🎬', title: 'AI-Видео', description: 'Клипы, ролики и оживление фото', role: 'Режиссёр', greeting: 'Выберем модель, зададим сцену и получим видео здесь.' },
  { id: 'marketplace', art: 'market', icon: '🛍️', title: 'Маркетплейсы', description: 'Фото товара, инфографика и видеообзор', role: 'Дизайнер', greeting: 'Подготовим материалы для карточки товара и посмотрим результат.' },
  { id: 'celebrity', art: 'celebrity', icon: '⭐', title: 'Селфи со звездой', description: 'Совместные AI-фото и сцены', role: 'Фотограф', greeting: 'Добавьте своё фото, выберите сцену и получите готовое изображение.' },
  { id: 'realty', art: 'realty', icon: '🏡', title: 'Недвижимость', description: 'Сценарий обзора и видео объекта', role: 'Оператор', greeting: 'Соберём текст и план показа, затем можно перейти к генерации видео.' },
  { id: 'photo', art: 'photo', icon: '🎨', title: 'AI-Фотостудия', description: 'Изображения, эффекты и обработка', role: 'Художник', greeting: 'Опишите визуал или добавьте референс — создайте результат в этом окне.' },
  { id: 'music', art: 'music', icon: '♫', title: 'Музыка', description: 'Песни, вокал и инструментальные треки', role: 'Продюсер', greeting: 'Выберите тип музыки, опишите идею и получите аудиофайл.' },
  { id: 'study', art: 'study', icon: '🎓', title: 'Учёба', description: 'Задачи, объяснения и обучение', role: 'Преподаватель', greeting: 'Разберём тему или задачу по шагам и сохраним ответ в истории.' },
  { id: 'work', art: 'work', icon: '💼', title: 'Работа', description: 'Документы, аналитика и рабочие сценарии', role: 'Консультант', greeting: 'Выберите рабочий инструмент и доведите запрос до готового результата.' },
  { id: 'assistant', art: 'assistant', icon: '✦', title: 'AI-Ассистент', description: 'Чат, поиск и помощь с задачами', role: 'Помощник', greeting: 'Сформулируйте вопрос, уточните задачу и получите ответ прямо здесь.' },
  { id: 'advert', art: 'advert', icon: '📣', title: 'Реклама товара', description: 'Короткий проморолик по фото и описанию', role: 'Маркетолог', greeting: 'Добавьте товар, напишите проверенные факты и соберите видеообъявление.' },
];
const telegramModeSlug: Record<Mode, string> = {
  marketplace: 'market', music: 'music', work: 'work', study: 'study', assistant: 'assistant',
  medicine: 'medicine', video: 'video', celebrity: 'celebrity', realty: 'realty', photo: 'photo', advert: 'advert',
};
const websiteModePath: Record<Mode, string> = {
  marketplace: '/app?feature=marketplace', music: '/app?feature=music', work: '/app?feature=work',
  study: '/app?feature=study', assistant: '/app?feature=assistant', medicine: '/app?feature=medicine',
  celebrity: '/app?feature=selfie', video: '/app?section=scenarios&mode=video',
  realty: '/app?feature=work&workflow=property', photo: '/app?section=models&category=image',
  advert: '/app?feature=marketplace&output=video',
};
const robotSpriteUrl = 'https://raw.githubusercontent.com/Cozyasia/gpt5pro-bot/studio-static-menu/web/neyro-cards.png?v=a113a8f59fc5';
const robotPositions: Record<string, string> = {
  medicine: '0% 0%', video: '33.333333% 0%', market: '66.666667% 0%', celebrity: '100% 0%',
  realty: '0% 50%', photo: '33.333333% 50%', music: '66.666667% 50%', study: '100% 50%',
  work: '33.333333% 100%', assistant: '66.666667% 100%', advert: '100% 100%',
};
const robotSpriteOffset = (art: string) => {
  const [x = 0, y = 0] = (robotPositions[art] || '0% 0%').split(' ').map((value) => Number.parseFloat(value) || 0);
  return { left: `${-x * 3}%`, top: `${-y * 2}%` };
};
const workflowBotSlug: Record<string, string> = {
  document: 'work_doc', analytics: 'work_report', analysis_file: 'work_report', voice: 'work_voice', plan: 'work_plan', checklist: 'work_checklist', brief: 'work_idea',
  presentation: 'work_presentation', catalog: 'work_catalog', ugc: 'advert', service: 'advert', property: 'realty', logo: 'work_logo', retouch: 'work_retouch',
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
  const [musicTool,setMusicTool]=useState<'music'|'clip'>('music');
  const [videoTool,setVideoTool] = useState<'create'|'continue'|'dub'|'lipsync'|'avatar'|'direct_lipsync'|'character'>('create');
  const [selectedWorkflow, setSelectedWorkflow] = useState<string | null>(() => readFeature() === 'work' ? readWorkWorkflow() : null);
  const [authenticated, setAuthenticated] = useState(hasSession());
  const [authReady, setAuthReady] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [credits, setCredits] = useState<number | null>(null);
  const [unlimited,setUnlimited] = useState<boolean|null>(null);

  const loadAccount = useCallback(async () => {
    const [balance, recentTasks] = await Promise.all([apiClient.getBalance(), apiClient.getTasks()]);
    setCredits(balance.credits);
    setUnlimited(balance.unlimited ?? null);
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
      setAuthError('Откройте WebApp через меню NEYRONIX в Telegram, чтобы войти и пользоваться балансом WebApp.');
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
    if (feature === 'music' && musicTool === 'clip') {setMusicTool('music'); return;}
    if (feature === 'video' && videoTool !== 'create') {setVideoTool('create'); return;}
    if (feature === 'work' && selectedWorkflow) {
      selectWorkWorkflow(null);
      return;
    }
    const state = window.history.state as { miniappRoute?: boolean; miniappFeature?: Feature } | null;
    if (state?.miniappRoute && state.miniappFeature === feature) window.history.back();
    else navigate('home', true);
  }, [feature, navigate, selectWorkWorkflow, selectedWorkflow, videoTool, musicTool]);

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
  const activeMode = feature === 'home' || feature === 'billing' ? null : modeCards.find((card) => card.id === feature) || null;

  const openWebsite = (mode?: Mode) => {
    const telegram = window.Telegram?.WebApp;
    const target = mode === 'work' && selectedWorkflow === 'retouch' ? new URL('/app?section=models&category=image', window.location.origin) : mode ? new URL(websiteModePath[mode], window.location.origin) : new URL(websiteUrl);
    if (mode) target.searchParams.set('from', 'miniapp');
    if (mode === 'work' && selectedWorkflow && selectedWorkflow !== 'retouch') target.searchParams.set('workflow', selectedWorkflow);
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
          {authenticated && <button className="miniapp-balance" type="button" onClick={() => navigate('billing')}>{unlimited===true?'∞ Безлимит':credits === null ? 'Баланс' : `${credits} кр.`}</button>}
          {feature === 'home' && <button type="button" className="miniapp-site-link" onClick={() => openWebsite()}>Сайт ↗</button>}
        </div>
      </header>

      <section className="miniapp-content">
        {!authReady && <div className="miniapp-loading">Подключаем Telegram-аккаунт…</div>}
        {authError && <div className="miniapp-auth-notice" role="status">{authError}</div>}

        {feature !== 'home' && feature !== 'billing' && <section className="miniapp-mode-controls" aria-label="Навигация по направлению">
          <button type="button" className="miniapp-back-to-modes" onClick={handleBack}>
            {feature === 'music' && musicTool === 'clip' ? '← Музыка' : feature === 'video' && videoTool !== 'create' ? '← AI-Видео' : feature === 'work' && selectedWorkflow ? '← Работа / Бизнес' : '← Все направления'}
          </button>
        </section>}

        {feature === 'home' && <>
          <section className="miniapp-welcome"><span className="miniapp-eyebrow">✦ ТВОЯ НЕЙРОСТУДИЯ</span><h1>Идеи становятся реальностью</h1><p>Выбери направление и работай прямо здесь. Запустить сценарий в Telegram или открыть его на сайте можно в любой момент.</p></section>
          <h2 className="miniapp-section-title">Выбери направление</h2>
          <div className="miniapp-mode-grid">{modeCards.map((card) => <button key={card.id} type="button" className="miniapp-mode-card" onClick={() => navigate(card.id)}>
            <span className="miniapp-mode-art" aria-hidden="true"><img className="miniapp-sprite-image" src={robotSpriteUrl} alt="" referrerPolicy="no-referrer" style={robotSpriteOffset(card.art)} /><i>{card.icon}</i></span>
            <span className="miniapp-mode-card-copy"><strong>{card.title}</strong><small>{card.description}</small><b>● доступно <em>↗</em></b></span>
          </button>)}</div>
          <section className="miniapp-account-card"><div><span className="miniapp-eyebrow">МОЁ ПРОСТРАНСТВО</span><h2>{authenticated ? unlimited===true?'Безлимитный тариф':`${credits ?? '—'} кредитов` : 'Баланс и история'}</h2><p>{authenticated ? `${tasks.length} последних задач · общий аккаунт WebApp и сайта` : 'Войдите через Telegram WebApp, чтобы увидеть баланс и результаты.'}</p></div><button type="button" onClick={() => navigate('billing')}>Личный кабинет →</button></section>
        </>}

        {activeMode && <section className="miniapp-robot-detail" aria-label={activeMode.title}>
          <div className="miniapp-robot-detail-art" aria-hidden="true"><img className="miniapp-sprite-image" src={robotSpriteUrl} alt="" referrerPolicy="no-referrer" style={robotSpriteOffset(activeMode.art)} /><span>{activeMode.icon} {activeMode.role}</span></div>
          <h1>{activeMode.title}</h1>
          <p className="miniapp-robot-subtitle">{activeMode.description}</p>
          <p className="miniapp-robot-greeting">Нейро-Ботик — {activeMode.role}: «{activeMode.greeting}»</p>
        </section>}

        {feature === 'marketplace' && <MarketplaceWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} />}
        {feature === 'music' && <><div className="text-suggestions" aria-label="Музыкальные сценарии"><button type="button" onClick={()=>setMusicTool('music')}>Создать музыку {musicTool==='music'?'✓':''}</button><button type="button" onClick={()=>{setMusicTool('clip');if(authenticated)void loadAccount().catch(()=>undefined);}}>Музыкальный клип {musicTool==='clip'?'✓':''}</button></div>{musicTool==='music'?<MusicWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} />:<MusicClipWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} onRefresh={loadAccount} />}</>}
        {feature === 'work' && <WorkWorkspace key={selectedWorkflow || 'work-tools'} isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} unlimited={unlimited} onRefresh={loadAccount} billingHref={billingHref} initialWorkflow={selectedWorkflow || undefined} onWorkflowSelect={selectWorkWorkflow} embeddedMedia mediaTasks={tasks} onOpenMarketplace={() => navigate('marketplace')} />}
        {feature === 'study' && <TextWorkspace mode="study" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} unlimited={unlimited} onRefresh={loadAccount} billingHref={billingHref} />}
        {feature === 'assistant' && <TextWorkspace mode="assistant" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} unlimited={unlimited} onRefresh={loadAccount} billingHref={billingHref} />}
        {feature === 'medicine' && <MedicalWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} />}
        {feature === 'celebrity' && <SelfieWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} />}
        {feature === 'video' && <><div className="text-suggestions" aria-label="Видеосценарии"><button type="button" onClick={()=>setVideoTool('create')}>Создать видео {videoTool==='create'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('continue')}>Продолжить MP4 {videoTool==='continue'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('dub')}>Перевод и озвучка {videoTool==='dub'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('lipsync')}>Перевод + Lip Sync {videoTool==='lipsync'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('direct_lipsync')}>Lip Sync по тексту {videoTool==='direct_lipsync'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('avatar')}>Говорящий аватар {videoTool==='avatar'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('character')}>Замена персонажа {videoTool==='character'?'✓':''}</button></div>{videoTool==='create'?<ModelHub key="video-models" initialCategory="video" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} />:videoTool==='character'?<CharacterWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} onRefresh={loadAccount} />:videoTool==='avatar'?<AvatarWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} onRefresh={loadAccount} />:<WorkToolWorkspace key={videoTool} tool={videoTool==="continue"?"continuation":videoTool} isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} onRefresh={loadAccount} />}</>}
        {feature === 'photo' && <ModelHub key="image-models" initialCategory="image" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} />}
        {feature === 'realty' && <>
          <WorkWorkspace key="realty-script" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={textTasks} balanceCredits={credits} unlimited={unlimited} onRefresh={loadAccount} billingHref={billingHref} initialWorkflow="property" onOpenMarketplace={() => navigate('marketplace')} />
          <section className="miniapp-extra-workflow"><h2>Создать видео по фото объекта</h2><p>Выберите доступную видео-модель, загрузите исходный кадр и получите результат здесь.</p><ModelHub key="realty-video" initialCategory="video" isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} /></section>
        </>}
        {feature === 'advert' && <MarketplaceWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} initialTasks={tasks} billingHref={billingHref} initialOutput="video" advertisingMode />}
        {feature === 'billing' && <BillingWorkspace isAuthenticated={authenticated} onRequireAuth={requestAuth} />}

        {feature !== 'home' && feature !== 'billing' && <section className="miniapp-mode-destinations" aria-label="Где продолжить">
          <p>Где продолжить работу?</p>
          <button type="button" className="miniapp-launch-telegram" onClick={() => openBotMode(feature)}>Открыть в Telegram ↗</button>
          <button type="button" className="miniapp-open-site" onClick={() => openWebsite(feature)}>Перейти на сайт ↗</button>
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
