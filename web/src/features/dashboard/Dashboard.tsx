import { useCallback, useEffect, useState } from 'react';
import { apiClient, apiMediaUrl, clearSession, getTelegramHandoff, hasSession, Project, Task, TelegramLoginChallenge } from '../../api/client';
import { TopBar } from '../../components/TopBar';
import { MedicalWorkspace } from '../medical/MedicalWorkspace';
import { ModelHub } from '../models/ModelHub';
import { TelegramScenarios } from '../scenarios/TelegramScenarios';
import { SelfieWorkspace } from '../selfie/SelfieWorkspace';
import { MarketplaceWorkspace } from '../marketplace/MarketplaceWorkspace';
import { BillingWorkspace } from '../billing/BillingWorkspace';
import { MusicWorkspace } from '../music/MusicWorkspace';
import { MusicClipWorkspace } from '../music/MusicClipWorkspace';
import { VideoWorkspace } from '../video/VideoWorkspace';
import { StudyWorkspace } from '../study/StudyWorkspace';
import { TextWorkspace } from '../text/TextWorkspace';
import type { TextMode } from '../text/TextWorkspace';
import { WorkWorkspace } from '../work/WorkWorkspace';

const TELEGRAM_LOGIN_PENDING_KEY = 'neyronix_telegram_login_pending';
type PendingTelegramLogin = { state: string; nonce: string; codeVerifier: string; expiresAt: number };

const encodeBase64Url = (bytes: Uint8Array) =>
  btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '');

const createPkcePair = async () => {
  const codeVerifier = encodeBase64Url(window.crypto.getRandomValues(new Uint8Array(32)));
  const digest = await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(codeVerifier));
  return { codeVerifier, codeChallenge: encodeBase64Url(new Uint8Array(digest)) };
};


const ACTIVE_TASK_STATES = new Set(['draft', 'ready_for_confirmation', 'queued', 'running', 'partial_success', 'assembling']);

function taskKindLabel(kind: string) {
  const labels: Record<string, string> = {
    text: 'Текст',
    image: 'Изображение',
    video: 'Видео',
    audio: 'Аудио',
    selfie: 'Селфи со звездой',
    marketplace: 'Карточка товара',
  };
  return labels[kind] || 'AI-задача';
}

function taskStateLabel(state: string) {
  if (state === 'completed') return 'Готово';
  if (state === 'retryable') return 'Не завершено · можно повторить';
  if (state === 'failed') return 'Ошибка';
  if (state === 'cancelled') return 'Отменено';
  if (state === 'refunded') return 'Кредиты возвращены';
  return 'В обработке';
}

function taskResultText(result: unknown): string | null {
  if (typeof result === 'string') return result;
  if (!result || typeof result !== 'object' || Array.isArray(result)) return null;
  const value = result as Record<string, unknown>;
  for (const key of ['text', 'content', 'output_text', 'message']) {
    if (typeof value[key] === 'string') return value[key] as string;
  }
  return null;
}

function TaskResult({ task }: { task: Task }) {
  const value = task.result && typeof task.result === 'object' && !Array.isArray(task.result)
    ? task.result as Record<string, unknown>
    : {};
  const videoUrl = typeof value.video_url === 'string'
    ? value.video_url
    : task.kind === 'video' && typeof value.url === 'string' ? value.url : null;
  const imageUrl = typeof value.image_url === 'string'
    ? value.image_url
    : typeof value.url === 'string' && !videoUrl ? value.url : null;
  const protectedVideo = Boolean(videoUrl?.startsWith('/api/v1/tasks/'));
  const protectedSelfie = task.kind === 'selfie' && Boolean(imageUrl?.startsWith('/api/v1/selfie/tasks/'));
  const [mediaUrl, setMediaUrl] = useState<string | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);

  useEffect(() => {
    let disposed = false;
    let objectUrl: string | null = null;
    setMediaUrl(null);
    setMediaError(null);
    if (!protectedVideo && !protectedSelfie) return undefined;
    const request = protectedVideo ? apiClient.downloadVideo(task.id) : apiClient.downloadSelfieImage(task.id);
    void request
      .then((url) => {
        objectUrl = url;
        if (disposed) URL.revokeObjectURL(url);
        else setMediaUrl(url);
      })
      .catch((reason) => {
        if (!disposed) setMediaError(reason instanceof Error ? reason.message : 'Не удалось загрузить результат.');
      });
    return () => {
      disposed = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [protectedVideo, protectedSelfie, task.id]);

  const text = taskResultText(task.result);
  if (text !== null) {
    if (!text.trim()) return <p className="task-history-error">Задача завершилась без текстового результата.</p>;
    const preview = text.length > 900 ? text.slice(0, 900) + '…' : text;
    return (
      <div className="task-result-block">
        <pre className="task-result-preview">{preview}</pre>
        {text.length > 900 && <details className="task-result-full"><summary>Читать полностью</summary><pre>{text}</pre></details>}
      </div>
    );
  }

  if (videoUrl) {
    const url = protectedVideo ? mediaUrl : apiMediaUrl(videoUrl);
    if (!url) return <p>{mediaError || 'Загружаем видео…'}</p>;
    return (
      <div className="task-result-media">
        <video src={url} controls playsInline />
        <a className="task-result-link" href={url} download={'neyronix-' + task.id + '.mp4'}>Скачать видео</a>
      </div>
    );
  }

  if (imageUrl) {
    const url = protectedSelfie ? mediaUrl : apiMediaUrl(imageUrl);
    if (!url) return <p>{mediaError || 'Загружаем изображение…'}</p>;
    return (
      <div className="task-result-media">
        <img src={url} alt="Результат генерации" />
        <a className="task-result-link" href={url} download={'neyronix-' + task.id + '.png'}>Скачать изображение</a>
      </div>
    );
  }

  if (task.result == null) return <p className="task-history-error">Задача завершилась, но результат не вернулся.</p>;
  return <pre className="task-result-preview">{JSON.stringify(task.result, null, 2)}</pre>;
}

function TaskHistoryItem({ task }: { task: Task }) {
  const [showMedia, setShowMedia] = useState(false);
  const isMedia = task.kind === 'video' || task.kind === 'image' || task.kind === 'selfie';
  const date = task.created_at
    ? new Date(task.created_at).toLocaleString('ru-RU', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
    : null;

  return (
    <article className={'task-row task-row-' + task.state}>
      <div className="task-row-heading">
        <div className="task-row-title">
          <strong>{taskKindLabel(task.kind)}</strong>
          {task.prompt && <p title={task.prompt}>{task.prompt}</p>}
        </div>
        <div className="task-row-meta">
          <span className={'task-state-pill task-state-' + task.state}>{taskStateLabel(task.state)}</span>
          {date && <time>{date}</time>}
        </div>
      </div>
      {task.state === 'completed' && task.result != null && (
        isMedia ? (
          <div className="task-result-controls">
            <button className="task-result-toggle" type="button" aria-expanded={showMedia} onClick={() => setShowMedia((shown) => !shown)}>
              {showMedia ? 'Скрыть результат' : 'Посмотреть результат'}
            </button>
            {showMedia && <TaskResult task={task} />}
          </div>
        ) : <TaskResult task={task} />
      )}
      {task.state === 'completed' && task.result == null && <TaskResult task={task} />}
      {ACTIVE_TASK_STATES.has(task.state) && <p className="task-history-note">Кредиты зарезервированы на время генерации. Если задача завершится с ошибкой, они автоматически вернутся.</p>}
      {task.state === 'retryable' && <p className="task-history-note">Кредиты возвращены. Запустите новую задачу из каталога моделей.</p>}
      {task.error && <p className="task-history-error">Задача завершилась с ошибкой. Код задачи: <code>{task.id}</code>. Проверьте баланс и возврат резерва в <a href="/app?section=billing">личном кабинете</a>.</p>}
    </article>
  );
}

function ReturnToModes() {
  const openedFromMiniApp = new URLSearchParams(window.location.search).get('from') === 'miniapp';
  if (!openedFromMiniApp && !window.Telegram?.WebApp?.initData) return null;
  return <a className="medicine-back-link" href="/miniapp.html">← К направлениям NEYRONIX</a>;
}

function AuthDialog({ open, loginReady, loginBusy, error, onLogin, onClose }: {
  open: boolean;
  loginReady: boolean;
  loginBusy: boolean;
  error: string | null;
  onLogin: () => void;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <div className="auth-modal-backdrop">
      <section className="auth-modal" role="dialog" aria-modal="true" aria-labelledby="auth-modal-title">
        <button className="auth-modal-close" type="button" onClick={onClose} aria-label="Закрыть">×</button>
        <div className="eyebrow">Личный кабинет</div>
        <h2 id="auth-modal-title">Войти или создать аккаунт</h2>
        <p>Войдите через Telegram. При первом входе профиль NEYRONIX создастся автоматически — в кабинете будут ваши проекты, история и кредиты.</p>
        <button className="button primary auth-button" type="button" onClick={onLogin} disabled={!loginReady || loginBusy}>
          {loginBusy ? 'Ожидаем ответ Telegram…' : loginReady ? 'Продолжить через Telegram' : 'Подготавливаем безопасный вход…'}
        </button>
        {loginBusy && <p className="auth-wait">Подтвердите вход в Telegram, затем вернитесь в эту вкладку.</p>}
        {error && <p className="auth-error" role="alert">{error}</p>}
        <small>Авторизация проходит на стороне Telegram. NEYRONIX получает основные данные профиля, но не получает доступ к номеру телефона или сообщениям.</small>
      </section>
    </div>
  );
}

export function Dashboard() {
  const searchParams = new URLSearchParams(window.location.search);
  const mainHomeHref = searchParams.get('from') === 'miniapp' ? '/miniapp.html' : '/app';
  const featureMedicine = searchParams.get('feature') === 'medicine';
  const featureSelfie = searchParams.get('feature') === 'selfie';
  const featureMarketplace = searchParams.get('feature') === 'marketplace';
  const featureMusic = searchParams.get('feature') === 'music';
  const featureVideo = searchParams.get('feature') === 'video' || (searchParams.get('section') === 'scenarios' && searchParams.get('mode') === 'video');
  const [musicTool,setMusicTool]=useState<'music'|'clip'>('music');
  const requestedTextMode = searchParams.get('feature');
  const featureTextMode: TextMode | null = requestedTextMode === 'study' || requestedTextMode === 'work' || requestedTextMode === 'assistant' ? requestedTextMode : null;
  const sectionScenarios = searchParams.get('section') === 'scenarios' && !featureVideo;
  const sectionBilling = searchParams.get('section') === 'billing';
  const [isAuthenticated, setIsAuthenticated] = useState(hasSession());
  const sectionModels = searchParams.get('section') === 'models'
    || (!isAuthenticated && !sectionScenarios && !sectionBilling && !featureMedicine && !featureSelfie && !featureMarketplace && !featureMusic && !featureVideo && !featureTextMode);
  const [credits, setCredits] = useState<number | null>(null);
  const [unlimited,setUnlimited]=useState<boolean|null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(
    searchParams.get('auth') === '1' || searchParams.has('code') || searchParams.has('error'),
  );
  const [authReady, setAuthReady] = useState(false);
  const [loginChallenge, setLoginChallenge] = useState<TelegramLoginChallenge | null>(null);
  const [loginChallengeError, setLoginChallengeError] = useState<string | null>(null);
  const [loginBusy, setLoginBusy] = useState(false);

  const closeAuthDialog = () => {
    setAuthRequired(false);
    const url = new URL(window.location.href);
    if (url.searchParams.has('auth')) {
      url.searchParams.delete('auth');
      window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
    }
  };

  const loadCabinet = useCallback(async () => {
    const [balance, loadedProjects, loadedTasks] = await Promise.all([
      apiClient.getBalance(), apiClient.getProjects(), apiClient.getTasks(),
    ]);
    setCredits(balance.credits);
    setUnlimited(balance.unlimited ?? null);
    setProjects(loadedProjects);
    setTasks(loadedTasks);
  }, []);

  useEffect(() => {
    if (!isAuthenticated || !tasks.some((task) => ACTIVE_TASK_STATES.has(task.state))) return undefined;
    let cancelled = false;
    let timer: number;
    const refresh = async () => {
      try { await loadCabinet(); } catch { /* keep checking while this task is active */ }
      if (!cancelled) timer = window.setTimeout(refresh, 2500);
    };
    timer = window.setTimeout(refresh, 1800);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [isAuthenticated, tasks, loadCabinet]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get('code');
    const state = params.get('state');
    const oauthError = params.get('error');
    if (!code && !oauthError) return;

    const cleanUrl = new URL(window.location.href);
    ['code', 'state', 'error', 'error_description'].forEach((key) => cleanUrl.searchParams.delete(key));
    cleanUrl.searchParams.set('auth', '1');
    window.history.replaceState({}, '', `${cleanUrl.pathname}${cleanUrl.search}${cleanUrl.hash}`);
    setAuthRequired(true);

    if (oauthError) {
      window.sessionStorage.removeItem(TELEGRAM_LOGIN_PENDING_KEY);
      setLoginChallengeError('Вход через Telegram не был завершён. Попробуйте ещё раз.');
      return;
    }

    let pending: PendingTelegramLogin | null = null;
    try {
      const saved = window.sessionStorage.getItem(TELEGRAM_LOGIN_PENDING_KEY);
      pending = saved ? JSON.parse(saved) as PendingTelegramLogin : null;
    } catch { /* malformed or unavailable session storage */ }
    window.sessionStorage.removeItem(TELEGRAM_LOGIN_PENDING_KEY);

    if (!code || !state || !pending || pending.state !== state || pending.expiresAt < Date.now()) {
      setLoginChallengeError('Подтверждение Telegram не вернулось. Запустите вход ещё раз.');
      return;
    }

    setLoginBusy(true);
    setLoginChallengeError(null);
    void apiClient.loginWithTelegramCode({
      code,
      state,
      nonce: pending.nonce,
      code_verifier: pending.codeVerifier,
    })
      .then(loadCabinet)
      .then(() => {
        setIsAuthenticated(true);
        setError(null);
        closeAuthDialog();
      })
      .catch((reason) => {
        clearSession();
        setLoginChallengeError(reason instanceof Error ? reason.message : 'Не удалось войти через Telegram.');
      })
      .finally(() => setLoginBusy(false));
  }, []);

  useEffect(() => {
    const initData = window.Telegram?.WebApp?.initData || getTelegramHandoff();
    if (!initData && !hasSession()) {
      setIsAuthenticated(false);
      setAuthReady(true);
      return;
    }
    const login = initData ? apiClient.loginWithTelegram(initData) : Promise.resolve(null);
    void login
      .then(loadCabinet)
      .then(() => setIsAuthenticated(true))
      .catch(() => {
        clearSession();
        setIsAuthenticated(false);
        setError('Сессия истекла. Войдите через Telegram ещё раз.');
      })
      .finally(() => setAuthReady(true));
  }, []);

  useEffect(() => {
    if (!authRequired) return;
    let active = true;
    setLoginChallenge(null);
    if (!searchParams.has('code') && !searchParams.has('error')) setLoginChallengeError(null);
    void apiClient.createTelegramLoginChallenge()
      .then((challenge) => { if (active) setLoginChallenge(challenge); })
      .catch((reason) => {
        if (active) setLoginChallengeError(reason instanceof Error ? reason.message : 'Не удалось подготовить вход через Telegram.');
      });
    return () => { active = false; };
  }, [authRequired]);

  useEffect(() => {
    if (!authRequired) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeAuthDialog();
    };
    document.addEventListener('keydown', closeOnEscape);
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', closeOnEscape);
      document.body.style.overflow = '';
    };
  }, [authRequired]);

  useEffect(() => {
    if (authReady && isAuthenticated && searchParams.get('auth') === '1') closeAuthDialog();
  }, [authReady, isAuthenticated]);

  const startTelegramLogin = async () => {
    const challenge = loginChallenge;
    if (!challenge) {
      setLoginChallengeError('Форма входа Telegram ещё загружается. Обновите страницу через несколько секунд.');
      return;
    }
    const clientId = Number(challenge.client_id);
    if (!Number.isSafeInteger(clientId) || clientId <= 0) {
      setLoginChallengeError('Не настроен Client ID для входа через Telegram.');
      return;
    }
    setLoginBusy(true);
    setLoginChallengeError(null);

    if (challenge.flow === 'authorization_code') {
      try {
        if (!challenge.state || !challenge.redirect_uri) {
          throw new Error('Не удалось подготовить безопасный возврат на сайт.');
        }
        const { codeVerifier, codeChallenge } = await createPkcePair();
        window.sessionStorage.setItem(TELEGRAM_LOGIN_PENDING_KEY, JSON.stringify({
          state: challenge.state,
          nonce: challenge.nonce,
          codeVerifier,
          expiresAt: Date.now() + 5 * 60 * 1000,
        }));
        const authUrl = new URL('https://oauth.telegram.org/auth');
        authUrl.searchParams.set('response_type', 'code');
        authUrl.searchParams.set('client_id', String(clientId));
        authUrl.searchParams.set('redirect_uri', challenge.redirect_uri);
        authUrl.searchParams.set('scope', 'openid profile');
        authUrl.searchParams.set('state', challenge.state);
        authUrl.searchParams.set('nonce', challenge.nonce);
        authUrl.searchParams.set('code_challenge', codeChallenge);
        authUrl.searchParams.set('code_challenge_method', 'S256');
        window.location.assign(authUrl.toString());
      } catch (reason) {
        window.sessionStorage.removeItem(TELEGRAM_LOGIN_PENDING_KEY);
        setLoginBusy(false);
        setLoginChallengeError(reason instanceof Error ? reason.message : 'Не удалось начать вход через Telegram.');
      }
      return;
    }

    const telegramLogin = window.Telegram?.Login;
    if (!telegramLogin) {
      setLoginBusy(false);
      setLoginChallengeError('Форма входа Telegram ещё загружается. Обновите страницу через несколько секунд.');
      return;
    }
    const popupTimeout = window.setTimeout(() => {
      telegramLogin.close?.();
      setLoginBusy(false);
      setLoginChallengeError('Telegram не вернул подтверждение за 2 минуты. Запустите вход ещё раз.');
    }, 120_000);
    try {
      telegramLogin.auth(
        { client_id: clientId, scope: ['profile'], lang: 'ru', nonce: challenge.nonce },
        (result) => {
          window.clearTimeout(popupTimeout);
          if (!result.id_token) {
            setLoginBusy(false);
            setLoginChallengeError(result.error ? 'Вход через Telegram отменён.' : 'Telegram не вернул подтверждение входа.');
            return;
          }
          void apiClient.loginWithTelegramIdToken(result.id_token, challenge.nonce)
            .then(loadCabinet)
            .then(() => {
              setIsAuthenticated(true);
              setError(null);
              closeAuthDialog();
            })
            .catch((reason) => {
              clearSession();
              setLoginChallengeError(reason instanceof Error ? reason.message : 'Не удалось войти через Telegram.');
            })
            .finally(() => setLoginBusy(false));
        },
      );
    } catch (reason) {
      window.clearTimeout(popupTimeout);
      setLoginBusy(false);
      setLoginChallengeError(reason instanceof Error ? reason.message : 'Не удалось открыть Telegram.');
    }
  };

  const authDialog = (
    <AuthDialog
      open={authRequired}
      loginReady={Boolean(loginChallenge)}
      loginBusy={loginBusy}
      error={loginChallengeError}
      onLogin={startTelegramLogin}
      onClose={closeAuthDialog}
    />
  );

  if (!authReady && isAuthenticated) return <main className="cabinet"><TopBar cabinet authenticated={false} onLogin={() => setAuthRequired(true)} /><section className="shell auth-page"><div className="auth-card"><p>Загружаем ваше пространство…</p></div></section>{authDialog}</main>;

  if (sectionBilling) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a href="/app#projects">Проекты</a><a className="active" href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <BillingWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?section=models#model-hub">+</a><a className="active" href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (sectionModels) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a className="active" href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a href="/app#projects">Проекты</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <ModelHub isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a className="active" href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?section=models#model-hub">+</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (sectionScenarios) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a className="active" href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a href="/app#projects">Проекты</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <TelegramScenarios mode={searchParams.get('mode') || undefined} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Модели</a><a className="active" href="/app?section=scenarios">Сценарии</a><a href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?section=scenarios#scenarios">+</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureMedicine) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a className="active" href="/app?feature=medicine">AI-Медицина</a><a href="/app#projects">Проекты</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <MedicalWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a className="active" href="/app?feature=medicine">🩺 Медицина</a><a href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?feature=medicine#chat">+</a><a href="/app#projects">Проекты</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureSelfie) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a className="active" href="/app?feature=selfie">Селфи со звездой</a><a href="/app#projects">Проекты</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <SelfieWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a className="active" href="/app?feature=selfie">⭐ Селфи</a><a href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?feature=selfie#selfie-form">+</a><a href="/app#projects">Проекты</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureMarketplace) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a className="active" href="/app?feature=marketplace">Marketplace</a><a href="/app#projects">Проекты</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <MarketplaceWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} initialOutput={searchParams.get('output') === 'video' ? 'video' : undefined} advertisingMode={searchParams.get('output') === 'video'} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a className="active" href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?feature=marketplace">+</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureTextMode) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=study" className={featureTextMode === 'study' ? 'active' : ''}>Учёба</a><a href="/app?feature=work" className={featureTextMode === 'work' ? 'active' : ''}>Работа</a><a href="/app?feature=assistant" className={featureTextMode === 'assistant' ? 'active' : ''}>AI-Ассистент</a><a href="/app?feature=marketplace">Marketplace</a><a href="/app?feature=music">Музыка</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          {featureTextMode === 'work'
            ? <WorkWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks.filter(task=>task.kind==="text")} mediaTasks={tasks} embeddedMedia balanceCredits={credits} unlimited={unlimited} onRefresh={loadCabinet} onOpenMarketplace={() => { window.location.assign('/app?feature=marketplace'); }} initialWorkflow={searchParams.get('workflow') || undefined} />
            : featureTextMode === 'study' ? <StudyWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} tasks={tasks} balanceCredits={credits} unlimited={unlimited} onRefresh={loadCabinet} /> : <TextWorkspace mode={featureTextMode} isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks.filter(task=>task.kind==="text")} balanceCredits={credits} unlimited={unlimited} onRefresh={loadCabinet} />}
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a className="active" href={'/app?feature=' + featureTextMode}>{featureTextMode === 'study' ? '🎓 Учёба' : featureTextMode === 'work' ? '💼 Работа' : '🧠 Ассистент'}</a><a className="create" href={'/app?feature=' + featureTextMode + '#text-form'}>+</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureVideo) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell"><aside className="sidebar"><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a className="active" href="/app?feature=video">AI-Видео</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside><section className="dashboard-content"><ReturnToModes /><h1>AI-Видео</h1><VideoWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} tasks={tasks} onRefresh={loadCabinet} /></section></div>
      {authDialog}
    </main>
  );

  if (featureMusic) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a className="active" href="/app?feature=music">Музыка</a><a href="/app#projects">Проекты</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <div className="text-suggestions" aria-label="Музыкальные сценарии"><button type="button" onClick={()=>setMusicTool('music')}>Создать музыку {musicTool==='music'?'✓':''}</button><button type="button" onClick={()=>setMusicTool('clip')}>Музыкальный клип {musicTool==='clip'?'✓':''}</button></div>{musicTool==='music'?<MusicWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} />:<MusicClipWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} onRefresh={loadCabinet} />}
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a className="active" href="/app?feature=music">♫ Музыка</a><a className="create" href="/app?feature=music">+</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a className="active" href={mainHomeHref}>Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app?feature=marketplace">Marketplace</a><a href="#projects">Проекты</a><a href="/app?section=billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToModes />
          <div className="dashboard-heading"><div><div className="eyebrow">Рабочее пространство</div><h1>Добро пожаловать в NEYRONIX</h1></div><a className="button primary" href="/app?section=models">+ Новая задача</a></div>
          {error && <div className="alert" role="alert">{error}</div>}
          <div className="stats-row"><div className="stat-card"><span>Баланс</span><strong>{unlimited===true?'Безлимит':credits === null ? '—' : `${credits} кредитов`}</strong><small>Доступно сейчас · <a href="/app?section=billing">Личный кабинет</a></small></div><div className="stat-card"><span>Проекты</span><strong>{projects.length}</strong><small>Рабочих пространств</small></div><div className="stat-card accent"><span>История</span><strong>{tasks.length}</strong><small>Последних задач</small></div></div>
          <section className="workspace-card" id="chat"><div><div className="eyebrow">Выбор AI-модели</div><h2>Что создаём сегодня?</h2><p>Выберите нейросеть в каталоге, изучите её возможности и получите результат в истории задач.</p></div><a className="button primary" href="/app?section=models">Выбрать нейросеть</a></section>
          
          <section id="projects" className="projects-section"><div className="section-title"><h2>Последние проекты</h2></div>{projects.length === 0 ? <div className="empty-card">Проектов пока нет. Результаты генераций сохраняются в истории задач ниже.</div> : <div className="project-list">{projects.map(project => <a className="project-card" key={project.id} href={`#project-${project.id}`}><span className="project-icon">✦</span><span><strong>{project.name}</strong><small>Открыть проект</small></span><span>→</span></a>)}</div>}</section>
          <section id="history" className="projects-section"><div className="section-title"><h2>История задач</h2></div>{tasks.length === 0 ? <div className="empty-card">Здесь появятся созданные тексты, изображения и документы.</div> : <div className="task-list">{tasks.map(task => <TaskHistoryItem key={task.id} task={task} />)}</div>}</section>
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href={mainHomeHref}>Главная</a><a href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a href="/app?feature=marketplace">🛍️ Маркет</a><a className="create" href="/app?section=models">+</a><a href="/app?section=billing">Профиль</a></nav>
      {authDialog}
    </main>
  );
}
