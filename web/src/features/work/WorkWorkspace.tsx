import { ComponentProps, useState } from 'react';
import { Task } from '../../api/client';
import { TextWorkspace } from '../text/TextWorkspace';
import { ModelHub } from '../models/ModelHub';
import { WorkToolWorkspace } from './WorkToolWorkspace';
import './WorkWorkspace.css';

type Workflow = NonNullable<ComponentProps<typeof TextWorkspace>['workWorkflow']>;
type Props = {
  isAuthenticated?: boolean;
  onRequireAuth?: () => void;
  initialTasks?: Task[];
  balanceCredits?: number | null;
  unlimited?: boolean | null;
  onRefresh?: () => Promise<void>;
  billingHref?: string;
  onOpenMarketplace?: () => void;
  initialWorkflow?: string;
  onWorkflowSelect?: (workflow: string | null) => void;
  embeddedMedia?: boolean;
  mediaTasks?: Task[];
};

const workflows: Record<string, Workflow> = {
  research: { id: 'research', title: 'Поиск в интернете / исследование', description: 'Актуальные сведения с реальными источниками. Закрытый пилот владельца.', placeholder: 'Что найти и проанализировать? Укажите период и регион.', suggestions: ['Сводка новостей за сегодня','Найди актуальные данные и источники','Сравни последние публикации'], instructions: 'Проведи фактическое исследование по запросу; не выдумывай источники.' },
  document: {
    id: 'document', title: 'Письмо или документ',
    description: 'Подготовьте деловой черновик с нужным адресатом, тоном и проверкой недостающих данных.',
    placeholder: 'Кому пишем, зачем, какие факты и требования важно сохранить?',
    suggestions: ['Ответить клиенту', 'Составить коммерческое предложение', 'Отредактировать письмо'],
    instructions: 'Ты бизнес-редактор NEYRONIX. Подготовь точный деловой документ на русском. Сохраняй исходные факты, не выдумывай суммы, сроки, обязательства и юридические условия. Если сведений не хватает, оставь понятные поля [указать ...]. Сначала дай тему/название, затем готовый черновик, затем коротко перечисли данные, которые нужно проверить перед отправкой.',
  },
  analytics: {
    id: 'analytics', title: 'Аналитика и сводка',
    description: 'Разберите вставленные данные и получите выводы, ограничения и следующие действия.',
    placeholder: 'Вставьте текст, таблицу или отчёт. Укажите вопрос, на который нужно ответить.',
    suggestions: ['Сделай краткое резюме', 'Найди отклонения и риски', 'Сравни периоды или варианты'],
    instructions: 'Ты бизнес-аналитик NEYRONIX. Анализируй только предоставленные данные. Не придумывай значения и причинно-следственные связи. Дай: 1) короткое резюме для руководителя, 2) ключевые цифры и наблюдения, 3) отклонения или противоречия, 4) ограничения данных, 5) до пяти практических рекомендаций. Для каждого вывода укажи, на каких данных он основан; если данных недостаточно, скажи, чего не хватает.',
  },
  plan: {
    id: 'plan', title: 'План проекта и ToDo',
    description: 'Разложите цель на этапы, приоритеты, зависимости и ближайшие шаги.',
    placeholder: 'Опишите результат, срок, участников, ограничения и уже известные задачи.',
    suggestions: ['Собери план запуска', 'Разбей задачу на этапы', 'Составь список дел на неделю'],
    instructions: 'Ты операционный менеджер NEYRONIX. Преобразуй вводные в исполнимый план. Покажи цель и критерий готовности; таблицу задач с приоритетом, ответственным (если он указан), сроком (не придумывай даты), зависимостями и статусом; риски и вопросы; первые три действия на ближайший рабочий день. Если срок или владелец не указан, обозначь это как «назначить», а не выдумывай.',
  },
  checklist: {
    id: 'checklist', title: 'Чек-лист / инструкция',
    description: 'Превратите повторяемую задачу в проверяемый порядок действий с ответственными и критериями готовности.',
    placeholder: 'Какой процесс нужно описать, кто его выполняет и какой результат считается готовым?',
    suggestions: ['Чек-лист запуска проекта', 'Инструкция для нового сотрудника', 'Проверка готовности перед публикацией'],
    instructions: 'Ты операционный менеджер NEYRONIX. Составь рабочий чек-лист или SOP по запросу. Сначала укажи цель, область применения, входные материалы и условия старта. Затем дай нумерованные действия: что сделать, кто отвечает (только если указан, иначе «назначить»), ожидаемый результат и критерий проверки. Отдельно добавь стоп-условия, типичные ошибки, контроль качества и финальную отметку «готово». Не выдумывай сроки, роли, регламенты и факты; неизвестное помечай [уточнить].',
  },
  brief: {
    id: 'brief', title: 'Идеи и бриф',
    description: 'Соберите рабочий бриф и варианты идеи для продукта, услуги или кампании.',
    placeholder: 'Опишите продукт, аудиторию, цель, ограничения, бюджет или площадки, если известны.',
    suggestions: ['Собери бриф проекта', 'Предложи идеи кампании', 'Подготовь план тестирования'],
    instructions: 'Ты стратег NEYRONIX. Сначала собери краткий бриф: цель, аудитория, предложение, доказательства, ограничения и неизвестные данные. Затем предложи три различающиеся идеи, для каждой укажи сообщение, канал, формат и простой способ проверить спрос. Не выдавай предположения о рынке за факты; отдельно пометь гипотезы и вопросы к заказчику.',
  },
  presentation: {
    id: 'presentation', title: 'Презентация PDF / PPTX',
    description: 'Задайте тему и аудиторию, добавьте фотографии при необходимости, получите PDF и редактируемый PPTX.',
    placeholder: 'Тема, аудитория, цель, число слайдов и факты, которые обязательно включить.',
    suggestions: ['Сделай презентацию для клиента', 'Подготовь питч проекта', 'Собери отчёт для руководителя'],
    instructions: 'Ты редактор деловых презентаций NEYRONIX. Создай логичную структуру слайдов для указанной аудитории и цели. На каждый слайд дай короткий заголовок-вывод, текст без перегруза, подтверждающие факты только из исходных данных, рекомендацию по визуалу и заметки докладчика. Не выдумывай статистику. Если пользователь не указал число слайдов, предложи компактную структуру на 8 слайдов. Недостающие факты помечай как требующие уточнения.',
  },
  catalog: {
    id: 'catalog', title: 'Каталог с фотографиями PDF / PPTX',
    description: 'Укажите позиции и характеристики, добавьте фотографии по порядку, скачайте каталог в PDF и PPTX.',
    placeholder: 'Вставьте список позиций и известные факты. Укажите аудиторию и порядок каталога.',
    suggestions: ['Собери каталог объектов', 'Структурируй список услуг', 'Напиши описания товаров'],
    instructions: 'Ты редактор коммерческих каталогов NEYRONIX. Упорядочь переданные позиции, для каждой подготовь короткое название, описание, подтверждённые характеристики и призыв к следующему шагу. Не выдумывай цены, свойства и наличие; отсутствующие значения пометь [уточнить]. Сформируй готовые страницы каталога по подтверждённым данным. Не добавляй пустых страниц.',
  },
  ugc: {
    id: 'ugc', title: 'UGC-реклама: сценарий',
    description: 'Получите хук, реплики, действия героя и план кадров для короткого рекламного ролика.',
    placeholder: 'Товар, аудитория, площадка, длительность, обязательные факты и запреты.',
    suggestions: ['Сценарий на 15 секунд', 'Сценарий на 30 секунд', 'Несколько вариантов хука'],
    instructions: 'Ты креативный продюсер короткой UGC-рекламы NEYRONIX. Подготовь: три хука, сценарий по секундам, естественные реплики героя, действия в кадре, список планов, титры и CTA. Используй только подтверждённые свойства товара. Не добавляй медицинских, финансовых или иных неподтверждённых обещаний. В конце дай отдельный краткий production brief для съёмки или AI-генерации.',
  },
  service: {
    id: 'service', title: 'Реклама услуг: концепция',
    description: 'Соберите рекламное предложение и сценарий под услугу и целевого клиента.',
    placeholder: 'Услуга, район/рынок, клиент, сильные стороны, подтверждённые условия и цель рекламы.',
    suggestions: ['Сценарий ролика', 'Текст объявления', 'Предложение для клиента'],
    instructions: 'Ты маркетолог NEYRONIX. Подготовь понятную концепцию рекламы услуги: аудитория, её задача, ценностное предложение на основе фактов пользователя, три варианта первого сообщения, короткий сценарий ролика и CTA. Не обещай результат, цену или сроки, которых нет во вводных. Отделяй подтверждённые факты от гипотез.',
  },
  property: {
    id: 'property', title: 'Недвижимость: рекламный сценарий',
    description: 'Сформируйте маршрут показа объекта, текст диктора и список кадров по исходным фактам.',
    placeholder: 'Тип объекта, район, факты, условия, аудитория и длительность обзора.',
    suggestions: ['Сценарий обзора на 30 секунд', 'Текст диктора', 'Порядок кадров для тура'],
    instructions: 'Ты продюсер рекламы недвижимости NEYRONIX. Создай сценарий обзора объекта: хук, последовательность планов от входа к ключевым зонам, текст диктора, титры и финальный CTA. Используй только данные пользователя; не выдумывай расстояния, вид, оснащение, цену и доступность. Неизвестные сведения вынеси в список вопросов перед публикацией.',
  },
  logo: {
    id: 'logo', title: 'Логотип: бриф и концепции',
    description: 'Подготовьте направление дизайна, варианты знака и точное ТЗ для генерации или дизайнера.',
    placeholder: 'Название бренда, ниша, аудитория, желаемые цвета, стиль и где будет использоваться логотип.',
    suggestions: ['Минималистичный знак', 'Премиальный стиль', 'Нужны варианты слогана'],
    instructions: 'Ты бренд-дизайнер NEYRONIX. Подготовь короткий дизайн-бриф, три различающиеся концепции логотипа, палитру с HEX-кодами, типографическое направление, что не использовать и готовый промпт для создания изображения. Не утверждай, что изображение логотипа уже сгенерировано.',
  },
};

const textTools = [
  { id: 'research', icon: '🔎', name: 'Интернет-поиск', detail: 'Свежие данные, анализ и ссылки · закрытый пилот', group: 'Тексты и управление' },
  { id: 'document', icon: '📄', name: 'Письмо / документ', detail: 'Ответ клиенту, коммерческое предложение, редактура', group: 'Тексты и управление' },
  { id: 'analytics', icon: '📊', name: 'Аналитика / сводка', detail: 'Выводы по данным, ограничения и следующие шаги', group: 'Тексты и управление' },
  { id: 'plan', icon: '🗂', name: 'План / ToDo', detail: 'Этапы, приоритеты, зависимости и ближайшие действия', group: 'Тексты и управление' },
  { id: 'checklist', icon: '☑️', name: 'Чек-лист / инструкция', detail: 'Порядок действий, критерии проверки и условия готовности', group: 'Тексты и управление' },
  { id: 'brief', icon: '💡', name: 'Идеи / бриф', detail: 'Цель, аудитория, гипотезы и способы проверки', group: 'Тексты и управление' },
  { id: 'presentation', icon: '📊', name: 'Презентация', detail: 'Готовые слайды, фотографии, заметки и экспорт PDF/PPTX', group: 'Материалы для клиента' },
  { id: 'catalog', icon: '📕', name: 'Каталог', detail: 'Каталог позиций с фото и экспорт PDF/PPTX', group: 'Материалы для клиента' },
  { id: 'ugc', icon: '📱', name: 'UGC-реклама', detail: 'Хуки, реплики и сцены для ролика', group: 'Реклама и контент' },
  { id: 'service', icon: '🏢', name: 'Реклама услуг', detail: 'Предложение и сценарий продвижения', group: 'Реклама и контент' },
  { id: 'property', icon: '🏡', name: 'Реклама недвижимости', detail: 'Маршрут показа, кадры и текст диктора', group: 'Реклама и контент' },
  { id: 'logo', icon: '🎨', name: 'Логотип: бриф', detail: 'Концепции и ТЗ; создание изображения — в Telegram', group: 'Дизайн и речь' },
];

const telegramTools = [
  { icon: '📊', title: 'Аналитика по файлу или скриншоту', detail: 'Загрузите PDF, Word, Excel, CSV или фото и получите анализ здесь.', slug: 'work_report' },
  { icon: '📑', title: 'Презентация PDF + PPTX', detail: 'Мастер собирает слайды, добавляет материалы и экспортирует готовый файл.', slug: 'work_presentation' },
  { icon: '📕', title: 'Каталог PDF + PPTX', detail: 'Соберите каталог из позиций и фотографий с готовым экспортом.', slug: 'work_catalog' },
  { icon: '🎨', title: 'Создать изображение логотипа', detail: 'Подготовьте бриф и запустите генерацию фирменного визуала.', slug: 'work_logo' },
  { icon: '🧽', title: 'Убрать водяной знак или объект', detail: 'Загрузите фото и укажите, что удалить или восстановить.', slug: 'work_retouch' },
  { icon: '🗣', title: 'Диктовка и озвучка ответов', detail: 'Запишите голос, распознайте речь или озвучьте текст с получением MP3.', slug: 'work_voice' },
];

export function WorkWorkspace({ isAuthenticated = false, onRequireAuth, initialTasks = [], balanceCredits = null, unlimited = null, onRefresh, billingHref = '/app?section=billing', onOpenMarketplace, initialWorkflow, onWorkflowSelect, embeddedMedia = false, mediaTasks = [] }: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(() => initialWorkflow && (workflows[initialWorkflow] || ['analysis_file','voice'].includes(initialWorkflow) || (embeddedMedia && initialWorkflow === 'retouch')) ? initialWorkflow : null);
  const selected = selectedId ? workflows[selectedId] : undefined;
  const selectWorkflow = (workflow: string | null) => {
    setSelectedId(workflow);
    onWorkflowSelect?.(workflow);
  };
  if (selectedId === 'analysis_file' || selectedId === 'voice') {
    return <WorkToolWorkspace key={selectedId} tool={selectedId === 'analysis_file' ? 'analysis' : 'voice'} isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={mediaTasks.length ? mediaTasks : initialTasks} onRefresh={onRefresh} onBack={() => selectWorkflow(null)} />;
  }
  if (embeddedMedia && selectedId === 'retouch') {
    return <section className="work-workspace" aria-label="Ретушь изображений">
      <button type="button" className="button ghost" onClick={() => selectWorkflow(null)}>← Работа / Бизнес</button>
      <section className="miniapp-extra-workflow"><h2>Ретушь и удаление объектов</h2><p>Загрузите собственное изображение или файл, на редактирование которого у вас есть разрешение. Опишите, что убрать или восстановить. Выберите доступную модель, рассчитайте стоимость и подтвердите запуск.</p>
        <ModelHub key="work-retouch" workspaceScope="work-retouch" requireImageReference initialCategory="image" isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={mediaTasks} />
      </section>
    </section>;
  }
  if (selected) {
    return <>
      <TextWorkspace key={selectedId} exportDeck={selectedId === "presentation" || selectedId === "catalog"} mode="work" workWorkflow={selected} onBackToWorkTools={() => selectWorkflow(null)} isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={initialTasks} balanceCredits={balanceCredits} unlimited={unlimited} onRefresh={onRefresh} billingHref={billingHref} />
      {embeddedMedia && selectedId === 'property' && <section className="miniapp-extra-workflow"><h2>Создать видео по фото объекта</h2><p>Загрузите исходный кадр объекта, опишите сцену и проверьте стоимость до запуска. Сохраняйте фактические характеристики недвижимости.</p><ModelHub key="property-video" workspaceScope="property-video" initialCategory="video" isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={mediaTasks} /></section>}
      {embeddedMedia && selectedId === 'logo' && <section className="miniapp-extra-workflow"><h2>Создать логотип</h2><p>Перенесите утверждённую концепцию в описание изображения или напишите свой запрос. При необходимости добавьте референс. После расчёта подтвердите генерацию и получите изображение здесь.</p>
        <ModelHub key="work-logo" workspaceScope="work-logo" initialCategory="image" isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={mediaTasks} />
      </section>}
    </>;
  }

  const startBot = (payload: string) => {
    const url = `https://t.me/neyronixbot?start=${encodeURIComponent(`studio_${payload}`)}`;
    const telegram = window.Telegram?.WebApp;
    if (telegram?.openTelegramLink) telegram.openTelegramLink(url);
    else window.location.assign(url);
  };

  const groups = [...new Set(textTools.map((tool) => tool.group))];
  return (
    <section className="work-workspace" aria-label="Работа и бизнес">
      <header className="work-hero">
        <div><div className="eyebrow">РАБОЧИЕ ИНСТРУМЕНТЫ NEYRONIX</div><h1>Работа / Бизнес</h1><p>Выберите результат: документ, анализ, план, инструкция, презентация или рекламный сценарий. Сначала подготовьте вводные, затем проверьте расчёт стоимости и отдельно подтвердите запуск.</p></div>
        <div className="work-hero-orb" aria-hidden="true">💼</div>
      </header>
      <div className="work-workflow-note"><strong>Как устроен рабочий сценарий</strong><span>Каждая карточка задаёт формат результата и вопросы для исходных данных. Система сохраняет факты, отдельно помечает неизвестное и не запускает платную задачу до вашего подтверждения.</span></div>

      {groups.map((group) => (
        <section className="work-tool-group" key={group}>
          <div className="work-group-title"><span>{group}</span>{group === 'Материалы для клиента' && <small>Готовые файлы · PDF и редактируемый PPTX</small>}</div>
          <div className="work-tool-grid">
            {textTools.filter((tool) => tool.group === group).map((tool) => (
              <button type="button" className="work-tool-card" key={tool.id} onClick={() => selectWorkflow(tool.id)}>
                <span className="work-tool-icon">{tool.icon}</span><strong>{embeddedMedia && tool.id === 'logo' ? 'Логотип: бриф и изображение' : tool.name}</strong><span>{embeddedMedia && tool.id === 'logo' ? 'Концепция, ТЗ и генерация изображения здесь' : tool.detail}</span><b>Открыть сценарий →</b>
              </button>
            ))}
          </div>
        </section>
      ))}

      <section className="work-tool-group">
        <div className="work-group-title"><span>Товары и изображения</span><small>Карточки товаров и видеообзоры</small></div>
        <div className="work-tool-grid">
          <button type="button" className="work-tool-card" onClick={onOpenMarketplace}>
            <span className="work-tool-icon">🛍️</span><strong>Карточки товара и видеообзор</strong>
            <span>Фото товара → инфографика или рекламное видео. Выберите площадку, добавьте материалы и проверьте результат.</span>
            <b>Открыть Marketplace →</b>
          </button>
        </div>
      </section>

      <section className="work-tool-group">
        <div className="work-group-title"><span>Файлы, визуалы и производство</span><small>{embeddedMedia ? "Рабочие формы и дополнительные сценарии Telegram" : "Рабочие формы и дополнительные сценарии Telegram"}</small></div>
        <div className="work-tool-grid">
          {telegramTools.map((item) => (
            <article className="work-tool-card work-tool-card--bot" key={item.slug}>
              <span className="work-tool-icon">{item.icon}</span><strong>{item.title}</strong><span>{item.detail}</span>
              {(item.slug === 'work_report' || item.slug === 'work_voice') && <button type="button" onClick={() => selectWorkflow(item.slug === 'work_report' ? 'analysis_file' : 'voice')}>Работать здесь →</button>}
              {(item.slug === "work_presentation" || item.slug === "work_catalog") && <button type="button" onClick={() => selectWorkflow(item.slug === "work_presentation" ? "presentation" : "catalog")}>Работать здесь →</button>}{embeddedMedia && (item.slug === 'work_logo' || item.slug === 'work_retouch') && <button type="button" onClick={() => selectWorkflow(item.slug === 'work_logo' ? 'logo' : 'retouch')}>Работать здесь →</button>}
              <button type="button" onClick={() => startBot(item.slug)}>Открыть этот сценарий в Telegram ↗</button>
            </article>
          ))}
        </div>
      </section>

      <p className="work-tool-footnote">{embeddedMedia ? "Логотипы, ретушь, презентации, каталоги, анализ файлов и голосовые инструменты доступны здесь. Telegram — дополнительный вариант. " : "Презентации, каталоги, анализ файлов и голосовые инструменты доступны здесь. Telegram — дополнительный вариант. "}Кредиты списываются только после отдельного подтверждения.</p>
    </section>
  );
}
