import { FormEvent, useEffect, useState } from 'react';
import { apiClient, clearSession, getTelegramHandoff, hasSession, Project, Task, TelegramLoginChallenge } from '../../api/client';
import { TopBar } from '../../components/TopBar';
import { MedicalWorkspace } from '../medical/MedicalWorkspace';
import { ModelHub } from '../models/ModelHub';
import { TelegramScenarios } from '../scenarios/TelegramScenarios';
import { SelfieWorkspace } from '../selfie/SelfieWorkspace';

function ReturnToCatalog() {
  if (!window.Telegram?.WebApp?.initData) return null;
  return <a className="medicine-back-link" href="/app">← Вернуться в WebApp</a>;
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
          {loginBusy ? 'Подтверждаем вход…' : loginReady ? 'Продолжить через Telegram' : 'Подготавливаем безопасный вход…'}
        </button>
        {error && <p className="auth-error" role="alert">{error}</p>}
        <small>Авторизация проходит на стороне Telegram. NEYRONIX получает основные данные профиля, но не получает доступ к номеру телефона или сообщениям.</small>
      </section>
    </div>
  );
}

export function Dashboard() {
  const searchParams = new URLSearchParams(window.location.search);
  const featureMedicine = searchParams.get('feature') === 'medicine';
  const featureSelfie = searchParams.get('feature') === 'selfie';
  const sectionScenarios = searchParams.get('section') === 'scenarios';
  const [isAuthenticated, setIsAuthenticated] = useState(hasSession());
  const sectionModels = searchParams.get('section') === 'models'
    || (!isAuthenticated && !sectionScenarios && !featureMedicine && !featureSelfie);
  const [credits, setCredits] = useState<number | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [prompt, setPrompt] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(searchParams.get('auth') === '1');
  const [authReady, setAuthReady] = useState(false);
  const [loginChallenge, setLoginChallenge] = useState<TelegramLoginChallenge | null>(null);
  const [loginChallengeError, setLoginChallengeError] = useState<string | null>(null);
  const [loginBusy, setLoginBusy] = useState(false);
  const [busy, setBusy] = useState(false);

  const closeAuthDialog = () => {
    setAuthRequired(false);
    const url = new URL(window.location.href);
    if (url.searchParams.has('auth')) {
      url.searchParams.delete('auth');
      window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
    }
  };

  const loadCabinet = async () => {
    const [balance, loadedProjects, loadedTasks] = await Promise.all([
      apiClient.getBalance(), apiClient.getProjects(), apiClient.getTasks(),
    ]);
    setCredits(balance.credits);
    setProjects(loadedProjects);
    setTasks(loadedTasks);
  };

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
    setLoginChallengeError(null);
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

  const startTelegramLogin = () => {
    const challenge = loginChallenge;
    const telegramLogin = window.Telegram?.Login;
    if (!challenge || !telegramLogin) {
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
    telegramLogin.auth(
      { client_id: clientId, scope: ['profile'], lang: 'ru', nonce: challenge.nonce },
      (result) => {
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
  };

  const createText = async (event: FormEvent) => {
    event.preventDefault();
    if (!prompt.trim()) return;
    setBusy(true); setError(null);
    try {
      const payload = { prompt: prompt.trim() };
      const estimate = await apiClient.estimate('text', payload);
      await apiClient.confirm({ kind: 'text', payload, idempotency_key: `web-${crypto.randomUUID()}`, estimated_credits: estimate.credits, estimate_token: estimate.estimate_token });
      setPrompt(''); await loadCabinet();
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось создать задачу'); }
    finally { setBusy(false); }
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

  if (sectionModels) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href="/app">Главная</a><a className="active" href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="/app#projects">Проекты</a><a href="/app#billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToCatalog />
          <ModelHub isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href="/app">Главная</a><a className="active" href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a className="create" href="/app?section=models#model-hub">+</a><a href="/app#billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (sectionScenarios) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href="/app">Главная</a><a href="/app?section=models">Каталог моделей</a><a className="active" href="/app?section=scenarios">Готовые сценарии</a><a href="/app#projects">Проекты</a><a href="/app#billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToCatalog />
          <TelegramScenarios />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href="/app">Главная</a><a href="/app?section=models">Модели</a><a className="active" href="/app?section=scenarios">Сценарии</a><a className="create" href="/app?section=scenarios#scenarios">+</a><a href="/app#billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureMedicine) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href="/app">Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a className="active" href="/app?feature=medicine">AI-Медицина</a><a href="/app#projects">Проекты</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToCatalog />
          <MedicalWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href="/app">Главная</a><a className="active" href="/app?feature=medicine">🩺 Медицина</a><a className="create" href="/app?feature=medicine#chat">+</a><a href="/app#projects">Проекты</a><a href="/app#billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  if (featureSelfie) return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a href="/app">Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a className="active" href="/app?feature=selfie">Селфи со звездой</a><a href="/app#projects">Проекты</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToCatalog />
          <SelfieWorkspace isAuthenticated={isAuthenticated} onRequireAuth={() => setAuthRequired(true)} initialTasks={tasks} />
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href="/app">Главная</a><a className="active" href="/app?feature=selfie">⭐ Селфи</a><a className="create" href="/app?feature=selfie#selfie-form">+</a><a href="/app#projects">Проекты</a><a href="/app#billing">Профиль</a></nav>
      {authDialog}
    </main>
  );

  return (
    <main className="cabinet">
      <TopBar cabinet authenticated={isAuthenticated} onLogin={() => setAuthRequired(true)} />
      <div className="cabinet-layout shell">
        <aside className="sidebar"><div className="profile-chip"><span className="avatar">N</span><span>Мой NEYRONIX</span></div><nav aria-label="Основная навигация"><a className="active" href="/app">Главная</a><a href="/app?section=models">Каталог моделей</a><a href="/app?section=scenarios">Готовые сценарии</a><a href="#chat">Чат</a><a href="#create">Создать</a><a href="#projects">Проекты</a><a href="#billing">Кредиты и тариф</a></nav></aside>
        <section className="dashboard-content">
          <ReturnToCatalog />
          <div className="dashboard-heading"><div><div className="eyebrow">Рабочее пространство</div><h1>Добро пожаловать в NEYRONIX</h1></div><a className="button primary" href="#create">+ Создать</a></div>
          {error && <div className="alert" role="alert">{error}</div>}
          <div className="stats-row"><div className="stat-card"><span>Баланс</span><strong>{credits === null ? '—' : `${credits} кредитов`}</strong><small>Доступно сейчас</small></div><div className="stat-card"><span>Проекты</span><strong>{projects.length}</strong><small>Рабочих пространств</small></div><div className="stat-card accent"><span>История</span><strong>{tasks.length}</strong><small>Последних задач</small></div></div>
          <section className="workspace-card" id="chat"><div><div className="eyebrow">Универсальный чат</div><h2>Что создаём сегодня?</h2><p>Опишите задачу обычными словами, а NEYRONIX сохранит её в истории.</p></div><a className="button primary" href="#create">Начать</a></section>
          <section id="create" className="create-panel"><div className="section-title"><h2>Создать текст</h2><span>от 1 кредита</span></div><form onSubmit={createText}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder="Например: составь краткое коммерческое предложение..." rows={4} /><button className="button primary" disabled={busy || !prompt.trim()}>{busy ? 'Запускаем…' : 'Оценить и создать'}</button></form></section>
          <section id="projects" className="projects-section"><div className="section-title"><h2>Последние проекты</h2></div>{projects.length === 0 ? <div className="empty-card">Проектов пока нет — начните с первой задачи.</div> : <div className="project-list">{projects.map(project => <a className="project-card" key={project.id} href={`#project-${project.id}`}><span className="project-icon">✦</span><span><strong>{project.name}</strong><small>Открыть проект</small></span><span>→</span></a>)}</div>}</section>
          <section id="billing" className="projects-section"><div className="section-title"><h2>История задач</h2></div>{tasks.length === 0 ? <div className="empty-card">Здесь появятся созданные тексты, изображения и документы.</div> : <div className="task-list">{tasks.map(task => <div className="task-row" key={task.id}><strong>{task.kind}</strong><span>{task.state}</span>{task.error && <small>{task.error}</small>}</div>)}</div>}</section>
        </section>
      </div>
      <nav className="mobile-nav" aria-label="Мобильная навигация"><a href="/app">Главная</a><a href="/app?section=models">Модели</a><a href="/app?section=scenarios">Сценарии</a><a className="create" href="#create">+</a><a href="#billing">Профиль</a></nav>
      {authDialog}
    </main>
  );
}
