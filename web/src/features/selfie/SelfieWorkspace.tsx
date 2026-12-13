import { ChangeEvent, FormEvent, useEffect, useRef, useState } from 'react';
import { apiClient, Project, Task } from '../../api/client';

type Props = { isAuthenticated?: boolean; onRequireAuth?: () => void; initialTasks?: Task[] };
type Preset = 'celebrity' | 'character' | 'movie' | 'luxury' | 'ads' | 'custom';

const presets: Array<{ id: Preset; icon: string; title: string; description: string }> = [
  { id: 'celebrity', icon: '⭐', title: 'Со звездой', description: 'Постановочное фан-селфи' },
  { id: 'character', icon: '🦸', title: 'Киногерой', description: 'Персонаж или вселенная' },
  { id: 'movie', icon: '🎬', title: 'Премьера', description: 'Красная дорожка и кино' },
  { id: 'luxury', icon: '🏝️', title: 'Travel / luxury', description: 'Отель, яхта или курорт' },
  { id: 'ads', icon: '📣', title: 'Рекламный кадр', description: 'Коммерческий стиль без фейковой поддержки' },
  { id: 'custom', icon: '✦', title: 'Свой сценарий', description: 'Опишите сцену своими словами' },
];

const starterPrompts: Record<Preset, string> = {
  celebrity: 'селфи с известным актёром на красной дорожке, вечерний свет, естественная улыбка',
  character: 'селфи с любимым киногероем в атмосфере большой премьеры',
  movie: 'селфи на премьере фильма рядом с актёром, вспышки фотографов на фоне',
  luxury: 'селфи на яхте на закате рядом с известной персоной, премиальный travel-стиль',
  ads: 'премиальный рекламный кадр с героем и знаменитостью, без текста и логотипов',
  custom: '',
};

function isCompleted(task: Task | null) {
  return task?.state === 'completed';
}

export function SelfieWorkspace({ isAuthenticated = false, onRequireAuth, initialTasks = [] }: Props) {
  const [preset, setPreset] = useState<Preset>('celebrity');
  const [prompt, setPrompt] = useState(starterPrompts.celebrity);
  const [reference, setReference] = useState<File | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [history, setHistory] = useState<Task[]>([]);
  const [task, setTask] = useState<Task | null>(null);
  const [resultUrl, setResultUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [quote,setQuote]=useState<{payload:Record<string,unknown>;credits:number;token:string;key:string;reference:File}|null>(null);
  const activeQuote=quote && quote.reference===reference && quote.payload.prompt===prompt.trim() && quote.payload.preset===preset?quote:null;
  const [tab, setTab] = useState<'create' | 'history'>('create');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const resultUrlRef = useRef<string | null>(null);

  useEffect(() => () => {
    if (resultUrlRef.current) URL.revokeObjectURL(resultUrlRef.current);
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      setHistory([]);
      return;
    }
    if (initialTasks.length > 0) {
      setHistory(initialTasks.filter((item) => item.kind === 'selfie'));
      return;
    }
    void apiClient.getTasks().then((tasks) => setHistory(tasks.filter((item) => item.kind === 'selfie'))).catch(() => undefined);
  }, [isAuthenticated, initialTasks]);

  const choosePreset = (next: Preset) => {
    setQuote(null);setPreset(next);
    if (!prompt.trim() || Object.values(starterPrompts).includes(prompt.trim())) setPrompt(starterPrompts[next]);
  };

  const handleReference = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] || null;
    event.target.value = '';
    if (!file) return;
    if (!['image/png','image/jpeg','image/webp'].includes(file.type)) { setError('Загрузите изображение в формате JPG, PNG или WEBP.'); return; }
    if (!file.size || file.size > 12*1024*1024) { setError('Фото должно быть до 12 МБ.'); return; }
    setQuote(null);
    setError(null);
    setReference(file);
    setNotice('Селфи добавлено. Теперь выберите сцену и запустите генерацию.');
  };

  const pollTask = async (taskId: string) => {
    for (let attempt = 0; attempt < 180; attempt += 1) {
      const current = await apiClient.getTask(taskId);
      setTask(current);
      if (current.state === 'completed' || current.state === 'retryable' || current.state === 'failed') return current;
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }
    throw new Error('Генерация занимает больше обычного времени. Откройте вкладку «История» через минуту.');
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || !reference || !prompt.trim()) return;
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы создать селфи. Фото и описание останутся в форме.');
      onRequireAuth?.();
      return;
    }
    setBusy(true); setError(null); setNotice(null);
    try {
      let selected=activeQuote;
      if(!selected){
      const projects = await apiClient.getProjects();
      const targetProject = projects.find((item) => item.name === 'AI-Селфи') || await apiClient.createProject('AI-Селфи');
      setProject(targetProject);
      const asset = await apiClient.createAsset(targetProject.id, reference);
      await apiClient.uploadAsset(asset.id, reference);
      const payload = {
        project_id: targetProject.id,
        asset_ids: [asset.id],
        reference_asset_id: asset.id,
        prompt: prompt.trim(),
        preset,
      };
      const estimate = await apiClient.estimate('selfie', payload);
      setQuote({payload,credits:estimate.credits,token:estimate.estimate_token,key:`web-selfie-${crypto.randomUUID()}`,reference});
      return;
      }
      const confirmed = await apiClient.confirm({kind:'selfie',payload:selected.payload,idempotency_key:selected.key,estimated_credits:selected.credits,estimate_token:selected.token});
      setQuote(null);
      if(resultUrlRef.current){URL.revokeObjectURL(resultUrlRef.current);resultUrlRef.current=null;setResultUrl(null);}
      setTask(confirmed);
      const completed = await pollTask(confirmed.id);
      if (!isCompleted(completed)) throw new Error(completed.error || 'Не удалось создать AI-селфи');
      const url = await apiClient.downloadSelfieImage(completed.id);
      resultUrlRef.current = url;
      setResultUrl(url);
      setNotice('AI-селфи готово и сохранено в истории задач.');
      setHistory((items) => [completed, ...items.filter((item) => item.id !== completed.id)]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось создать AI-селфи');
    } finally { setBusy(false); }
  };

  const openHistoryImage = async (item: Task) => {
    if (!isAuthenticated) {
      setNotice('Войдите через Telegram, чтобы открыть сохранённые результаты.');
      onRequireAuth?.();
      return;
    }
    if (item.state !== 'completed' || busy) return;
    setBusy(true); setError(null);
    try {
      const url = await apiClient.downloadSelfieImage(item.id);
      if (resultUrlRef.current) URL.revokeObjectURL(resultUrlRef.current);
      resultUrlRef.current = url; setResultUrl(url); setTask(item); setTab('create');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось открыть изображение'); }
    finally { setBusy(false); }
  };

  const download=async()=>{if(!task || task.state!=='completed')return;try{const file=await apiClient.createSelfieDownload(task.id);const tg=window.Telegram?.WebApp;if(tg?.downloadFile)tg.downloadFile({url:file.url,file_name:file.file_name},accepted=>{if(!accepted)setNotice('Скачивание не подтверждено.');});else if(tg?.openLink)tg.openLink(file.url);else{const a=document.createElement('a');a.href=file.url;a.download=file.file_name;a.rel='noreferrer';document.body.appendChild(a);a.click();a.remove();}}catch(e){setError(e instanceof Error?e.message:'Не удалось скачать селфи');}};
  return (
    <section className="selfie-workspace" aria-label="Селфи со звездой">
      <div className="selfie-heading">
        <div><div className="eyebrow">⭐ Личная AI-фотостудия</div><h1>Селфи со звездой</h1><p>Загрузите своё фото, опишите сцену — NEYRONIX соберёт реалистичный постановочный AI-кадр.</p></div>
        <div className="selfie-badge">🤳 Нейро-Ботик · Фотограф</div>
      </div>
      <div className="selfie-warning">⚠️ Это художественная AI-сцена, а не доказательство реальной встречи, рекламы или поддержки знаменитостью. Используйте только своё фото или материал с разрешением.</div>
      {error && <div className="alert" role="alert">{error}</div>}
      {notice && <div className="medical-notice" role="status">{notice}</div>}
      <div className="selfie-tabs" role="tablist" aria-label="Разделы AI-селфи">
        <button className={tab === 'create' ? 'active' : ''} type="button" onClick={() => setTab('create')}>✨ Создать</button>
        <button className={tab === 'history' ? 'active' : ''} type="button" onClick={() => setTab('history')}>📚 История</button>
      </div>

      {tab === 'create' && <form id="selfie-form" className="selfie-form" onSubmit={submit}>
        <div className="selfie-reference-card">
          <div><div className="section-kicker">01 · Референс</div><h2>Добавьте своё селфи</h2><p>Лучше всего работает чёткое фото лица при хорошем освещении.</p></div>
          <label className="selfie-upload">{reference ? '✓ Заменить селфи' : '📸 Загрузить селфи'}<input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleReference} /></label>
          {reference && <div className="selfie-file"><span>🖼️</span><span><strong>{reference.name}</strong><small>{Math.round(reference.size / 1024)} КБ · готово к обработке</small></span></div>}
        </div>
        <div className="selfie-section"><div className="section-kicker">02 · Формат сцены</div><h2>Какой кадр создаём?</h2><div className="selfie-presets">{presets.map((item) => <button key={item.id} type="button" className={`selfie-preset ${preset === item.id ? 'active' : ''}`} onClick={() => choosePreset(item.id)}><span>{item.icon}</span><strong>{item.title}</strong><small>{item.description}</small></button>)}</div></div>
        <div className="selfie-section"><div className="section-kicker">03 · Сценарий</div><label className="selfie-prompt"><span>Опишите, с кем и где вы хотите оказаться</span><textarea value={prompt} onChange={(event) => {setQuote(null);setPrompt(event.target.value);}} placeholder="Например: селфи с известным актёром на красной дорожке, вечерний свет, естественная улыбка" rows={5} maxLength={2000} /></label><small className="selfie-hint">Можно написать имя знаменитости, персонажа, место, одежду и настроение. Текст и логотипы в изображение не добавляются.</small></div>
        {activeQuote && <div role="status" className="medical-notice">Стоимость: {activeQuote.credits} кредитов. Генерация ещё не запущена.<button type="button" className="button ghost" disabled={busy} onClick={()=>setQuote(null)}>Отменить расчёт</button></div>}<div className="selfie-submit-row"><span>{activeQuote?`${activeQuote.credits} кредитов`:'Стоимость уточняется перед запуском'}</span><button className="button primary" type="submit" disabled={busy || !reference || !prompt.trim()}>{busy ? 'Обрабатываем…' : activeQuote?'Подтвердить и создать AI-селфи ✨':'Рассчитать стоимость'}</button></div>
      </form>}

      {tab === 'create' && resultUrl && <section className="selfie-result" aria-live="polite"><div className="section-title"><div><div className="section-kicker">Результат</div><h2>Ваш AI-кадр</h2></div><span className="selfie-status">● готово</span></div><img src={resultUrl} alt="Сгенерированное AI-селфи" /><p>Изображение создано генеративной моделью и доступно в истории задач.</p><button className="button primary" type="button" onClick={()=>void download()}>Скачать изображение ↓</button></section>}

      {tab === 'history' && <section className="selfie-history"><div className="section-title"><div><div className="section-kicker">Сохранённые работы</div><h2>История AI-селфи</h2></div><span className="archive-count">{history.length} работ</span></div>{history.length === 0 ? <div className="empty-card">{isAuthenticated ? 'Здесь появятся созданные AI-селфи. Начните с загрузки своего фото.' : <>Войдите через Telegram, чтобы увидеть сохранённые AI-селфи. <button className="button secondary" type="button" onClick={onRequireAuth}>Войти через Telegram</button></>}</div> : <div className="selfie-history-list">{history.map((item) => <button type="button" className="selfie-history-row" key={item.id} onClick={() => void openHistoryImage(item)} disabled={busy || item.state !== 'completed'}><span className="selfie-history-icon">⭐</span><span><strong>{item.state === 'completed' ? 'AI-селфи готово' : 'Обработка AI-селфи'}</strong><small>{item.state === 'completed' ? 'Открыть изображение' : item.state}</small></span><b>→</b></button>)}</div>}</section>}
      {project && <small className="selfie-project-note">Проект: {project.name}</small>}
    </section>
  );
}
