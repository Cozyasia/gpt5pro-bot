import { TopBar } from '../../components/TopBar';

export function Landing() {
  const platformUrl = `${window.location.origin}/`;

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
            <a
              className="button primary"
              href={platformUrl}
              target="_blank"
              rel="noreferrer"
              onClick={(event) => {
                const webApp = window.Telegram?.WebApp;
                if (webApp?.openLink) {
                  event.preventDefault();
                  webApp.openLink(platformUrl, { try_instant_view: false });
                }
              }}
            >
              Открыть платформу в веб-браузере
            </a>
            <a className="button ghost" href="/app?section=models&demo=1">Открыть демо сайта</a>
          </div>
          <a className="model-catalog-cta" href="/app?section=models&demo=1">Открыть каталог AI-моделей ↗</a>
          <a className="model-catalog-cta" href="/app?section=scenarios&demo=1">Посмотреть Telegram-сценарии ↗</a>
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
      <section className="shell model-preview">
        <div><div className="eyebrow">Единый модельный слой</div><h2>Выбирайте инструмент под задачу</h2><p>Текст, изображения, видео, голос и специализированные рабочие пространства собраны в одном каталоге NEYRONIX.</p></div>
        <div className="hero-actions"><a className="button primary" href="/app?section=models&demo=1">Перейти к моделям</a><a className="button ghost" href="/app?section=scenarios&demo=1">К сценариям Telegram</a></div>
      </section>
    </main>
  );
}
