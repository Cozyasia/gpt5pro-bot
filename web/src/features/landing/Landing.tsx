import { MouseEvent as ReactMouseEvent, useEffect, useMemo, useState } from 'react';
import { apiClient, ModelDefinition } from '../../api/client';
import { TopBar } from '../../components/TopBar';

const MODEL_COLLATOR = new Intl.Collator('ru', { sensitivity: 'base', numeric: true });
const categoryLabels: Record<string, string> = {
  text: 'Текст',
  image: 'Изображения',
  video: 'Видео',
  audio: 'Голос',
  specialized: 'Специализированные',
};
const categoryCards = [
  { id: 'text', icon: '✦', title: 'Текст и документы', text: 'Объяснения, анализ файлов, идеи, переводы и рабочие материалы.' },
  { id: 'image', icon: '◈', title: 'Изображения', text: 'Создание и редактирование визуалов по описанию или референсу.' },
  { id: 'video', icon: '▶', title: 'Видео', text: 'Генерация роликов из текста и изображений, когда модель поддерживает этот режим.' },
  { id: 'audio', icon: '◉', title: 'Голос и музыка', text: 'Озвучка, работа с речью и музыкальные инструменты в одном каталоге.' },
];
const examples = [
  { category: 'text', icon: '✦', title: 'Подготовить документ', prompt: 'Разобрать файл и собрать главное в короткий план' },
  { category: 'image', icon: '◈', title: 'Создать визуал', prompt: 'Описать стиль, загрузить референс и выбрать модель' },
  { category: 'video', icon: '▶', title: 'Оживить изображение', prompt: 'Добавить движение к кадру и получить ролик' },
  { category: 'audio', icon: '◉', title: 'Работать с голосом', prompt: 'Надиктовать идею, распознать речь или подготовить озвучку' },
];

function openInBrowser(event: ReactMouseEvent<HTMLAnchorElement>, url: string) {
  const webApp = window.Telegram?.WebApp;
  if (webApp?.initData && webApp.openLink) {
    event.preventDefault();
    webApp.openLink(url, { try_instant_view: false });
  }
}

export function Landing() {
  const [models, setModels] = useState<ModelDefinition[]>([]);
  const appUrl = `${window.location.origin}/app?section=models`;
  const scenariosUrl = `${window.location.origin}/app?section=scenarios`;

  useEffect(() => {
    let active = true;
    void apiClient.getModels()
      .then((response) => { if (active) setModels(response.items); })
      .catch(() => undefined);
    return () => { active = false; };
  }, []);

  const featuredModels = useMemo(() => models
    .filter((model) => model.web_enabled && model.status === 'ready')
    .sort((left, right) => MODEL_COLLATOR.compare(left.name, right.name))
    .slice(0, 8), [models]);

  return (
    <main className="landing-page">
      <TopBar />
      <section className="landing-hero">
        <div className="landing-hero-glow landing-hero-glow--one" aria-hidden="true" />
        <div className="landing-hero-glow landing-hero-glow--two" aria-hidden="true" />
        <div className="shell landing-hero-inner">
          <div className="landing-hero-copy">
            <div className="landing-kicker"><span /> ТЕКСТ · ИЗОБРАЖЕНИЯ · ВИДЕО · ГОЛОС</div>
            <h1>Сильные AI-инструменты. В одном понятном пространстве.</h1>
            <p>Выберите нейросеть под задачу, посмотрите возможности и начните с готового примера. Каталог открыт для знакомства — Telegram-вход понадобится, когда вы решите запустить генерацию.</p>
            <div className="landing-hero-actions">
              <a className="landing-button landing-button--primary" href="/app?section=models" onClick={(event) => openInBrowser(event, appUrl)}>Смотреть модели <span>↗</span></a>
              <a className="landing-button landing-button--secondary" href="/app?section=scenarios" onClick={(event) => openInBrowser(event, scenariosUrl)}>Готовые сценарии</a>
            </div>
            <div className="landing-trust-row"><span><i>✓</i> Просмотр без регистрации</span><span><i>✓</i> Вход только перед запуском</span></div>
          </div>
          <div className="landing-showcase" aria-label="Обзор платформы NEYRONIX">
            <div className="landing-showcase-frame">
              <video
                className="landing-showcase-video"
                src="https://raw.githubusercontent.com/Cozyasia/gpt5pro-bot/df0c86b58fd255567e802bd2e335473960a1781d/assets/NeyroBot_start_Live_Centered_FullHD-2.mp4"
                poster="https://raw.githubusercontent.com/Cozyasia/gpt5pro-bot/df0c86b58fd255567e802bd2e335473960a1781d/assets/neyronix_welcome.png"
                autoPlay
                muted
                loop
                playsInline
                preload="metadata"
                aria-label="Короткий обзор NEYRONIX"
              />
              <div className="landing-showcase-overlay">
                <span className="showcase-live-dot" />
                <span>NEYRONIX AI STUDIO</span>
                <small>Одна платформа для разных задач</small>
              </div>
              <div className="landing-showcase-chip landing-showcase-chip--top">Подберите модель под задачу</div>
              <div className="landing-showcase-chip landing-showcase-chip--bottom"><span>✦</span> Текст <b>·</b> Картинки <b>·</b> Видео</div>
            </div>
            <div className="landing-showcase-caption"><span className="caption-orb">N</span><span><strong>От идеи к готовому результату</strong><small>Выберите направление и изучите каталог</small></span><span className="caption-arrow">↗</span></div>
          </div>
        </div>
      </section>

      <div className="shell landing-content">
        <section className="landing-capabilities" id="capabilities">
          <div className="landing-section-heading">
            <div><span className="landing-eyebrow">Рабочие направления</span><h2>Одна платформа — разные способы создавать</h2></div>
            <p>Сначала выберите тип задачи. NEYRONIX покажет модели и инструменты, подходящие для неё.</p>
          </div>
          <div className="landing-category-grid">
            {categoryCards.map((item) => (
              <a className={`landing-category-card landing-category-card--${item.id}`} href={`/app?section=models&category=${item.id}`} key={item.id}>
                <span className="landing-category-icon">{item.icon}</span>
                <span className="landing-category-link">Открыть каталог <b>↗</b></span>
                <h3>{item.title}</h3>
                <p>{item.text}</p>
              </a>
            ))}
          </div>
        </section>

        <section className="landing-models" id="models">
          <div className="landing-section-heading">
            <div><span className="landing-eyebrow">Каталог NEYRONIX</span><h2>Модели для реальных задач</h2></div>
            <a className="landing-text-link" href="/app?section=models">Все модели <span>→</span></a>
          </div>
          {featuredModels.length > 0 ? (
            <div className="landing-model-strip">
              {featuredModels.map((model) => (
                <a className="landing-model-card" href={`/app?section=models&category=${model.category}`} key={model.id}>
                  <span className={`landing-model-icon landing-model-icon--${model.category}`}>{model.category === 'video' ? '▶' : model.category === 'image' ? '◈' : model.category === 'audio' ? '◉' : '✦'}</span>
                  <span className="landing-model-copy"><strong>{model.name}</strong><small>{categoryLabels[model.category] || 'AI-инструмент'}</small></span>
                  <span className="landing-model-arrow">↗</span>
                </a>
              ))}
            </div>
          ) : (
            <div className="landing-model-empty"><span>✦</span><p>Откройте каталог, чтобы увидеть модели, доступные сейчас.</p><a href="/app?section=models">Перейти к моделям →</a></div>
          )}
          <div className="landing-model-note"><span>Каталог можно изучить без аккаунта</span><span>Перед генерацией сайт предложит войти через Telegram</span></div>
        </section>

        <section className="landing-examples" id="examples">
          <div className="landing-section-heading">
            <div><span className="landing-eyebrow">Начните с задачи</span><h2>Что можно сделать в NEYRONIX</h2></div>
            <p>Посмотрите направления и примеры — генерация начнётся только после вашего решения.</p>
          </div>
          <div className="landing-example-grid">
            {examples.map((item) => (
              <a className="landing-example-card" href={`/app?section=models&category=${item.category}`} key={item.category}>
                <span className="landing-example-icon">{item.icon}</span>
                <span className="landing-example-tag">{categoryLabels[item.category]}</span>
                <h3>{item.title}</h3>
                <p>{item.prompt}</p>
                <span className="landing-example-cta">Выбрать инструмент <b>↗</b></span>
              </a>
            ))}
          </div>
        </section>

        <section className="landing-scenarios">
          <div className="landing-scenarios-copy">
            <span className="landing-eyebrow">Готовые пользовательские маршруты</span>
            <h2>Когда нужен не отдельный движок, а готовый результат</h2>
            <p>Медицина, селфи со звездой, рекламные материалы, документы и видео собраны отдельно в каталоге сценариев.</p>
          </div>
          <div className="landing-scenario-pills"><span>🩺 AI-Медицина</span><span>⭐ Селфи со звездой</span><span>📣 Реклама</span><span>🎞 Видео</span></div>
          <a className="landing-button landing-button--light" href="/app?section=scenarios">Изучить сценарии <span>↗</span></a>
        </section>

        <section className="landing-how" id="how-it-works">
          <div className="landing-section-heading">
            <div><span className="landing-eyebrow">Простой путь</span><h2>От знакомства до результата — три шага</h2></div>
          </div>
          <div className="landing-steps">
            <article><span>01</span><h3>Выберите направление</h3><p>Посмотрите модели, возможности и примеры без регистрации.</p></article>
            <article><span>02</span><h3>Опишите задачу</h3><p>Выберите модель и подготовьте текст или исходный файл.</p></article>
            <article><span>03</span><h3>Войдите и создайте</h3><p>Подтвердите вход через Telegram и запустите генерацию в своём пространстве.</p></article>
          </div>
        </section>

        <section className="landing-final-cta">
          <div><span className="landing-eyebrow">NEYRONIX</span><h2>Посмотрите, что подойдёт вашей задаче</h2><p>Каталог открыт. Выберите первую модель и начните с примера.</p></div>
          <a className="landing-button landing-button--primary" href="/app?section=models">Открыть каталог <span>↗</span></a>
        </section>
      </div>
      <footer className="landing-footer shell"><a className="brand" href="/"><span className="brand-mark">N</span><span>NEYRONIX</span></a><span>AI-платформа для текста, изображений, видео и голоса</span><a href="/app?section=models">Каталог моделей</a></footer>
    </main>
  );
}
