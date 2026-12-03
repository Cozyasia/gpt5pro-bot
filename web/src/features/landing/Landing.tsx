import { TopBar } from '../../components/TopBar';

export function Landing() {
  return (
    <main>
      <TopBar />
      <section className="hero shell">
        <div className="hero-copy">
          <div className="eyebrow">Текст · изображения · видео · голос</div>
          <h1>Все AI-инструменты в одном NEYRONIX</h1>
          <p className="hero-lead">
            Создавайте тексты, изображения и рабочие материалы в одном проекте, а затем продолжайте в Telegram или web.
          </p>
          <div className="hero-actions">
            <a className="button primary" href="/app">Начать в web</a>
            <a className="button ghost" href="https://t.me/neyronixbot">Открыть Telegram</a>
          </div>
        </div>
        <div className="hero-orb" aria-label="NEYRONIX AI">
          <div className="orb-ring"><span>N</span></div>
          <small>единое AI-ядро</small>
        </div>
      </section>
      <section className="shell section-grid">
        <article className="feature-card"><span>💬</span><h2>Чат и документы</h2><p>Объяснение, анализ, конспекты и рабочие материалы с сохранением контекста.</p></article>
        <article className="feature-card"><span>🖼️</span><h2>Изображения</h2><p>Генерация и редактирование визуалов с сохранением результата в проекте.</p></article>
        <article className="feature-card"><span>📁</span><h2>Проекты</h2><p>История, файлы, задачи и баланс доступны из web и Telegram.</p></article>
      </section>
    </main>
  );
}
