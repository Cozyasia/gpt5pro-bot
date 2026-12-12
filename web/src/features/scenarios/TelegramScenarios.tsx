import { useEffect, useMemo, useState } from 'react';
import { apiClient, TelegramScenario } from '../../api/client';

type Props = { demo?: boolean; mode?: string };

const modePresets: Record<string, { category: string; query: string }> = {
  video: { category: 'video', query: '' },
  realty: { category: 'business', query: 'недвижимости' },
  photo: { category: 'creative', query: 'Фото-мастерская' },
  advert: { category: 'business', query: 'Реклама товара' },
};

const fallbackScenarios: TelegramScenario[] = [
  { id: 'telegram-chat-documents', name: 'Чат и документы', category: 'work', description: 'Разбор PDF, DOCX, таблиц, скриншотов, перевод и подготовка материалов.', steps: ['Отправьте задачу или файл', 'Выберите режим обработки', 'Получите ответ и сохраните его в истории'], model_ids: ['gpt-chat', 'speech-studio'], tags: ['PDF', 'DOCX', 'анализ'], icon: '💬', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-photo-studio', name: 'Фото-мастерская', category: 'creative', description: 'Генерация, ретушь, замена фона, дорисовка и подготовка визуалов.', steps: ['Загрузите изображение или опишите идею', 'Выберите стиль и формат', 'Получите готовый визуал'], model_ids: ['openai-images', 'midjourney-workflow'], tags: ['фото', 'ретушь', 'фон'], icon: '🎨', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-photo-animation', name: 'Оживить фото', category: 'video', description: 'Превращение фотографии в короткий ролик с выбором подходящего видео-движка.', steps: ['Загрузите фото', 'Опишите движение и формат', 'Выберите Runway, Kling или Sora 2'], model_ids: ['runway-image-video', 'kling-video', 'sora-2-video'], tags: ['image→video', 'оживление'], icon: '🎞️', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-short-video', name: 'Reels / Shorts', category: 'video', description: 'Сценарий, раскадровка и короткий ролик по тексту, фото или голосовому описанию.', steps: ['Назовите тему, стиль и длительность', 'Уточните формат 9:16 или 16:9', 'Получите сцены и финальный ролик'], model_ids: ['kling-video', 'sora-2-video'], tags: ['ролик', 'сценарий', '9:16'], icon: '▶️', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-video-translation-lipsync', name: 'Перевод видео и Lip Sync', category: 'video', description: 'Перевод речи, озвучка и синхронизация губ для подготовленного видео.', steps: ['Загрузите исходный ролик', 'Выберите язык и голос', 'Получите переведённую версию'], model_ids: ['speech-studio', 'heygen-video'], tags: ['перевод', 'озвучка', 'lip sync'], icon: '🗣️', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-product-ad', name: 'Реклама товара', category: 'business', description: 'Бриф, карточки товара, UGC-сценарий и рекламный ролик на основе референсов.', steps: ['Загрузите фото товара', 'Опишите аудиторию и задачу', 'Получите сценарий, визуалы и проморолик'], model_ids: ['gpt-chat', 'openai-images', 'kling-video'], tags: ['UGC', 'маркетплейс', 'реклама'], icon: '📣', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-real-estate-video', name: 'Видеообзор недвижимости', category: 'business', description: 'Сборка сценария и короткого видеообзора объекта из фотографий и описания.', steps: ['Добавьте фото объекта', 'Передайте характеристики и локацию', 'Получите текст, озвучку и монтажный план'], model_ids: ['gpt-chat', 'speech-studio', 'kling-video'], tags: ['недвижимость', 'обзор'], icon: '🏠', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-music-video', name: 'Музыка и вокальный клип', category: 'creative', description: 'Идея, текст, музыка, вокальная дорожка и визуальный клип в одном сценарии.', steps: ['Опишите жанр и настроение', 'Подготовьте текст или референс', 'Получите аудио и план клипа'], model_ids: ['suno-music', 'kling-video', 'speech-studio'], tags: ['музыка', 'вокал', 'клип'], icon: '🎵', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
  { id: 'telegram-medical-review', name: 'AI-Медицина', category: 'medicine', description: 'Справочное объяснение анализов, выписок, МРТ и КТ с сохранением контекста беседы.', steps: ['Отправьте материал', 'Задайте вопрос простыми словами', 'Сохраните вывод и вопросы врачу'], model_ids: ['ai-medicine', 'gpt-chat'], tags: ['медкарта', 'анализы', 'архив'], icon: '🩺', launch_url: 'https://t.me/neyronixbot', channel: 'telegram', warning: 'AI не заменяет врача, диагноз и очную консультацию.' },
  { id: 'telegram-selfie-star', name: 'Селфи со звездой', category: 'creative', description: 'Постановочное AI-селфи с выбранной знаменитостью, героем или сценой.', steps: ['Загрузите своё фото', 'Выберите сцену и персонажа', 'Получите готовое AI-селфи в чате'], model_ids: ['ai-selfie', 'openai-images'], tags: ['селфи', 'персонажи', 'фото'], icon: '⭐', launch_url: 'https://t.me/neyronixbot', channel: 'telegram', warning: 'Это художественная AI-сцена, а не доказательство реальной встречи или рекламной поддержки.' },
  { id: 'telegram-marketplace-card', name: 'Карточка товара', category: 'business', description: 'Подготовка описания, преимуществ, инфографики и контента для маркетплейса.', steps: ['Загрузите фото и характеристики', 'Выберите площадку и стиль', 'Получите комплект карточки'], model_ids: ['gpt-chat', 'openai-images'], tags: ['карточка', 'инфографика', 'Ozon'], icon: '🛍️', launch_url: 'https://t.me/neyronixbot', channel: 'telegram' },
];

const categoryLabels: Record<string, string> = {
  all: 'Все сценарии', creative: 'Творчество', video: 'Видео', business: 'Бизнес', work: 'Работа', medicine: 'Медицина',
};

function ScenarioCard({ scenario }: { scenario: TelegramScenario }) {
  return <article className="scenario-card">
    <div className="scenario-card-top"><span className="scenario-icon">{scenario.icon}</span><span className="scenario-channel">Telegram-сценарий</span></div>
    <h2>{scenario.name}</h2>
    <p>{scenario.description}</p>
    <div className="scenario-steps">{scenario.steps.map((step, index) => <div key={step}><b>{String(index + 1).padStart(2, '0')}</b><span>{step}</span></div>)}</div>
    {scenario.warning && <div className="scenario-warning">⚠️ {scenario.warning}</div>}
    <a className="button primary" href={scenario.launch_url}>Запустить в Telegram ↗</a>
  </article>;
}

export function TelegramScenarios({ demo = false, mode }: Props) {
  const preset = mode ? modePresets[mode] : undefined;
  const [scenarios, setScenarios] = useState<TelegramScenario[]>(fallbackScenarios);
  const [categories, setCategories] = useState<Array<{ id: string; label: string }>>([]);
  const [category, setCategory] = useState(preset?.category || 'all');
  const [query, setQuery] = useState(preset?.query || '');

  useEffect(() => {
    if (demo) return;
    void apiClient.getScenarios().then((response) => { setScenarios(response.items); setCategories(response.categories); }).catch(() => undefined);
  }, [demo]);

  const filtered = useMemo(() => scenarios.filter((scenario) => {
    const matchesCategory = category === 'all' || scenario.category === category;
    const haystack = `${scenario.name} ${scenario.description} ${scenario.tags.join(' ')}`.toLowerCase();
    return matchesCategory && (!query.trim() || haystack.includes(query.trim().toLowerCase()));
  }), [category, query, scenarios]);
  const categoryItems = categories.length ? categories : Object.entries(categoryLabels).map(([id, label]) => ({ id, label }));

  return <section className="telegram-scenarios" aria-label="Готовые Telegram-сценарии">
    <div className="scenario-hero"><div><div className="eyebrow">Готовые пользовательские маршруты</div><h1>Каталог сценариев</h1><p>Здесь собраны не нейросети, а готовые функции NEYRONIX: медицина, селфи, реклама, документы, видео и музыка. Выберите сценарий — Telegram продолжит работу с нужным конвейером.</p><div className="model-hero-actions"><a className="button ghost" href="/app?section=models">← Каталог моделей</a><a className="model-inline-link" href="https://t.me/neyronixbot">Открыть бота ↗</a></div></div><div className="scenario-hero-orb"><span>✦</span><small>готовые маршруты</small></div></div>
    <div className="scenario-toolbar"><div className="model-categories">{categoryItems.map((item) => <button key={item.id} className={category === item.id ? 'active' : ''} type="button" onClick={() => setCategory(item.id)}>{item.label}</button>)}</div><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Найти сценарий…" aria-label="Поиск Telegram-сценариев" /></div>
    <div className="scenario-grid">{filtered.map((scenario) => <ScenarioCard key={scenario.id} scenario={scenario} />)}</div>
    {filtered.length === 0 && <div className="empty-card">По этому запросу сценариев пока не найдено.</div>}
    <p className="model-hub-note">Сценарий — это готовая пользовательская функция. Каталог моделей находится отдельно и показывает конкретные AI-движки и их возможности.</p>
  </section>;
}
