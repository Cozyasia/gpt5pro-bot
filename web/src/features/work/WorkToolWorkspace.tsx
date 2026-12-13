import { useEffect, useRef, useState } from 'react';
import { apiClient, Task } from '../../api/client';

type Props = {
  tool: 'analysis' | 'voice' | 'continuation' | 'dub' | 'lipsync' | 'direct_lipsync';
  isAuthenticated?: boolean;
  onRequireAuth?: () => void;
  initialTasks?: Task[];
  onRefresh?: () => Promise<void>;
  onBack?: () => void;
  study?: boolean;
};
type Quote = { credits: number; estimate_token: string; payload: Record<string, unknown>; key: string };
const docMimes: Record<string, string> = {
  pdf: 'application/pdf', docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', txt: 'text/plain', csv: 'text/csv',
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp',
};
const audioMimes: Record<string, string> = {
  webm: 'audio/webm', ogg: 'audio/ogg', oga: 'audio/ogg', mp3: 'audio/mpeg', m4a: 'audio/mp4',
  mp4: 'audio/mp4', wav: 'audio/wav', aac: 'audio/aac',
};
const terminal = (task: Task) => ['completed', 'retryable', 'failed'].includes(task.state);
const textOf = (task: Task | null) => {
  if (typeof task?.result === 'string') return task.result;
  const result = task?.result as {text?: string} | null;
  return result?.text || '';
};

export function WorkToolWorkspace({tool, isAuthenticated = false, onRequireAuth, initialTasks = [], onRefresh, onBack, study = false}: Props) {
  const isTranslation = tool === 'dub' || tool === 'lipsync';
  const directLip = tool === 'direct_lipsync';
  const requiresConsent = tool === 'lipsync' || directLip;
  const isVideo = tool === 'continuation' || isTranslation || directLip;
  const [consent,setConsent]=useState(false);
  const [pilot,setPilot]=useState(false);
  const kind = directLip ? 'video_lipsync' : tool === 'dub' ? 'video_dub' : tool === 'lipsync' ? 'video_translate_lipsync' : isVideo ? 'video_continue' : tool === 'analysis' ? 'work_analysis' : 'work_speech';
  const matches = (t: Task) => t.kind === kind && (tool !== 'analysis' || (study ? t.work_workflow === 'study_file' : t.work_workflow !== 'study_file'));
  const [language,setLanguage] = useState('ru');
  const [operation, setOperation] = useState<'transcribe'|'synthesize'>('transcribe');
  const [prompt, setPrompt] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [ready, setReady] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [task, setTask] = useState<Task | null>(null);
  const [history, setHistory] = useState<Task[]>(initialTasks.filter(matches));
  const [audio, setAudio] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordPending, setRecordPending] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const recordTimer = useRef<number | null>(null);
  const alive = useRef(true);
  const needsFile = isVideo || tool === 'analysis' || operation === 'transcribe';
  const needsPrompt = directLip || tool === 'continuation' || tool === 'analysis' || (tool === 'voice' && operation === 'synthesize');

  useEffect(() => {
    alive.current = true;
    const status = isTranslation || directLip ? apiClient.getTranslationStatus().then(s=>{if(alive.current)setPilot(s.owner_pilot);return directLip?s.direct_lipsync:tool==='dub'?s.dub:s.lipsync;}) : isVideo ? apiClient.getVideoToolsStatus().then(s => s.continuation) : apiClient.getWorkToolsStatus().then(s => tool === 'analysis' ? s.analysis : s.speech);
    void status.then(value => {if(alive.current) setReady(value);}).catch(() => {if(alive.current) setReady(false);});
    return () => {
      alive.current = false;
      if (recordTimer.current !== null) window.clearTimeout(recordTimer.current);
      if (recorder.current && recorder.current.state !== 'inactive') recorder.current.stop();
      stream.current?.getTracks().forEach(t => t.stop());
    };
  }, [tool]);

  useEffect(() => {
    setHistory(prev => {
      const byId = new Map(prev.map(t => [t.id,t]));
      initialTasks.filter(matches).forEach(t => byId.set(t.id,t));
      return [...byId.values()].sort((a,b) => (b.created_at || '').localeCompare(a.created_at || ''));
    });
  }, [initialTasks, kind]);

  useEffect(() => {
    if (!isAuthenticated || task) return;
    const pending = initialTasks.find(t => matches(t) && !terminal(t));
    if (pending) setTask(pending);
  }, [initialTasks, isAuthenticated, task, kind]);

  useEffect(() => {
    if (!task || terminal(task) || !isAuthenticated) return;
    let active = true;
    let timer: number;
    const poll = async () => {
      try {
        const latest = await apiClient.getTask(task.id);
        if (!active) return;
        setTask(latest);
        setHistory(prev => [latest,...prev.filter(t => t.id !== latest.id)]);
        if (terminal(latest)) {
          setNotice(latest.state === 'completed' ? 'Результат готов.' : '');
          void onRefresh?.().catch(() => undefined);
          return;
        }
      } catch {
        if (active) setNotice('Связь временно недоступна. Проверяем состояние задачи повторно.');
      }
      if (active) timer = window.setTimeout(poll, 2500);
    };
    timer = window.setTimeout(poll, 800);
    return () => {active = false; window.clearTimeout(timer);};
  }, [task?.id, task?.state, isAuthenticated, onRefresh]);

  const audioAvailable = task?.state === 'completed' && Boolean(isVideo ? (task.result as {video_url?: string} | null)?.video_url : (task.result as {audio_url?: string} | null)?.audio_url);
  useEffect(() => {
    setAudio(null);
    if (!task || !audioAvailable || !isAuthenticated) return;
    let active = true;
    let objectUrl: string | null = null;
    void (isVideo ? apiClient.downloadVideo(task.id) : apiClient.downloadWorkSpeech(task.id)).then(url => {
      objectUrl = url;
      if (active) setAudio(url);
      else URL.revokeObjectURL(url);
    }).catch(e => { if (active) setError(e instanceof Error ? e.message : 'Аудиофайл недоступен.'); });
    return () => {active = false; if (objectUrl) URL.revokeObjectURL(objectUrl);};
  }, [task?.id, audioAvailable, isAuthenticated]);

  const selectFile = (selected: File | null) => {
    setQuote(null); setError(''); setNotice('');
    if (!selected) {setFile(null); return;}
    const suffix = selected.name.split('.').pop()?.toLowerCase() || '';
    const types = isVideo ? {mp4:'video/mp4'} as Record<string,string> : tool === 'analysis' ? docMimes : audioMimes;
    const mime = types[suffix];
    if (!mime || !selected.size || selected.size > (isVideo ? 25_000_000 : 10_000_000)) {
      setError(isVideo ? 'Выберите MP4 размером до 25 МБ.' : 'Выберите поддерживаемый файл размером до 10 МБ.'); return;
    }
    setFile(new File([selected],selected.name,{type:mime}));
  };

  const startRecord = async () => {
    setError(''); setQuote(null);
    if (!isAuthenticated) {onRequireAuth?.(); return;}
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('В этом браузере запись недоступна. Загрузите готовое аудио.'); return;
    }
    setRecordPending(true);
    try {
      const mic = await navigator.mediaDevices.getUserMedia({audio:true});
      if (!alive.current) {mic.getTracks().forEach(t => t.stop()); return;}
      stream.current = mic;
      const supported = ['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'].find(m => MediaRecorder.isTypeSupported(m));
      const r = supported ? new MediaRecorder(mic,{mimeType:supported}) : new MediaRecorder(mic);
      recorder.current = r;
      const chunks: Blob[] = [];
      r.ondataavailable = e => {if(e.data.size) chunks.push(e.data);};
      r.onstop = () => {
        mic.getTracks().forEach(t => t.stop());
        stream.current = null; recorder.current = null;
        if(recordTimer.current !== null) window.clearTimeout(recordTimer.current);
        if(!alive.current) return;
        setRecording(false);
        const mime = (r.mimeType || chunks[0]?.type || 'audio/webm').split(';')[0];
        const ext = mime === 'audio/mp4' ? 'm4a' : mime === 'audio/ogg' ? 'ogg' : 'webm';
        selectFile(new File(chunks,'recording.'+ext,{type:mime}));
      };
      r.start(); setRecording(true);
      recordTimer.current = window.setTimeout(() => {if(r.state !== 'inactive') r.stop();},119000);
    } catch {stream.current?.getTracks().forEach(t=>t.stop()); setError('Нет доступа к микрофону. Можно загрузить готовое аудио.');}
    finally {if(alive.current) setRecordPending(false);}
  };
  const stopRecord = () => {if(recorder.current?.state === 'recording') recorder.current.stop();};

  const calculate = async () => {
    if (busy || !ready || (requiresConsent && !consent) || (needsFile && !file) || (needsPrompt && !prompt.trim())) return;
    if (!isAuthenticated) {onRequireAuth?.(); return;}
    setBusy(true); setError(''); setQuote(null); setNotice('');
    try {
      const payload: Record<string, unknown> = {prompt: needsPrompt ? prompt.trim() : '', work_workflow:isVideo ? kind : tool === 'analysis' ? (study ? 'study_file' : 'analysis_file') : 'voice'};
      if(tool === 'voice') payload.operation=operation;
      if(isTranslation) payload.operation=language;
      if(requiresConsent) payload.consent=consent;
      if(needsFile && file) {
        const projects=await apiClient.getProjects();
        const project=projects.find(p=>p.name==='Рабочие материалы') || await apiClient.createProject('Рабочие материалы');
        const asset=await apiClient.createAsset(project.id,file);
        await apiClient.uploadAsset(asset.id,file);
        payload.asset_ids=[asset.id];
      }
      const estimate=await apiClient.estimate(kind,payload);
      setQuote({...estimate,payload,key:'web-work-'+crypto.randomUUID()});
    } catch(e) {setError(e instanceof Error ? e.message : 'Не удалось рассчитать стоимость.');}
    finally {setBusy(false);}
  };

  const run = async () => {
    if(!quote || busy || !isAuthenticated) return;
    setBusy(true);setError('');setNotice('');
    try {
      const accepted=await apiClient.confirm({kind,payload:quote.payload,estimated_credits:quote.credits,estimate_token:quote.estimate_token,idempotency_key:quote.key});
      const next:Task={...accepted,prompt:String(quote.payload.prompt || ''),work_workflow:String(quote.payload.work_workflow),created_at:new Date().toISOString()};
      setTask(next);setHistory(prev=>[next,...prev.filter(t=>t.id!==next.id)]);setQuote(null);setNotice('Задача принята.');
      void onRefresh?.().catch(()=>undefined);
    } catch(e) {setError(e instanceof Error ? e.message : 'Не удалось запустить задачу.');}
    finally {setBusy(false);}
  };

  const download = async () => {
    if(!task || busy) return;
    setBusy(true);setError('');
    try {
      const f=await (isVideo ? apiClient.createVideoDownload(task.id) : apiClient.createWorkSpeechDownload(task.id));
      const tg=window.Telegram?.WebApp;
      if(tg?.downloadFile) tg.downloadFile({url:f.url,file_name:f.file_name}, accepted=>{if(!accepted)setNotice('Скачивание не подтверждено.');});
      else if(tg?.openLink) tg.openLink(f.url);
      else {const a=document.createElement('a');a.href=f.url;a.download=f.file_name;a.rel='noreferrer';document.body.appendChild(a);a.click();a.remove();}
    } catch(e) {setError(e instanceof Error ? e.message : 'Не удалось скачать MP3.');}
    finally {setBusy(false);}
  };
  const switchOperation = (next:'transcribe'|'synthesize') => {setOperation(next);setQuote(null);setFile(null);setPrompt('');setError('');setNotice('');};
  const title=directLip?'Lip Sync по тексту':tool==='dub'?'Перевод и новая озвучка':tool==='lipsync'?'Перевод + Kling Lip Sync':isVideo?'Продолжить видео':tool==='analysis'?(study?'Задание по фото или документу':'Аналитика по файлу или скриншоту'):'Диктовка и озвучивание';
  const answer=textOf(task);

  return <section className="text-workspace" aria-label={title}>
    <header className="text-workspace-heading"><div><div className="eyebrow">Рабочий сценарий NEYRONIX</div><h1>{title}</h1>
      <p>{tool==='dub'?'Выберите язык и загрузите видео с речью. Новая синтетическая озвучка заменит исходный звук; движение губ останется прежним.':directLip?'Загрузите короткое видео с одним человеком и напишите его новую реплику. Kling синхронизирует губы с синтетическим голосом.':tool==='lipsync'?'Перевод короткого видео с новой озвучкой и синхронизацией губ одного говорящего человека.':isVideo?'Добавьте исходный MP4 и опишите следующее действие. Seedance создаст 8 секунд от последнего кадра, затем сервис соберёт один ролик.':tool==='analysis'?(study?'Загрузите фотографию задания или учебный документ. Попросите объяснить решение, составить конспект или тренировочный тест.':'Загрузите документ, таблицу или фотографию и задайте вопрос. Ответ появится прямо здесь.'):'Запишите или загрузите голосовое сообщение, либо превратите текст в MP3.'}</p></div></header>
    <section className="text-workspace-form">
      {onBack && <button className="work-back-button" type="button" onClick={onBack}>{study?'← Учёба':'← Все инструменты «Работа»'}</button>}
      {ready===null && <p role="status">Проверяем доступность сервиса…</p>}
      {ready===false && <p className="alert" role="status">Сервис временно недоступен. Платная генерация заблокирована.</p>}
      {tool==='voice' && <div className="text-suggestions">
        <button type="button" disabled={busy||recording||recordPending} onClick={()=>switchOperation('transcribe')}>Распознать речь {operation==='transcribe'?'✓':''}</button>
        <button type="button" disabled={busy||recording||recordPending} onClick={()=>switchOperation('synthesize')}>Озвучить текст {operation==='synthesize'?'✓':''}</button>
      </div>}
      {needsFile && <label className="text-prompt"><span>{requiresConsent?'Исходный MP4 · 2–10 секунд, до 25 МБ':isVideo?'Исходный MP4 · 2–60 секунд, до 25 МБ':tool==='analysis'?'Файл PDF, DOCX, XLSX, CSV, TXT или изображение':'Аудио до 2 минут (MP3, M4A, WAV, OGG, WebM)'}</span>
        <input type="file" accept={isVideo?'.mp4':tool==='analysis'?'.pdf,.docx,.xlsx,.csv,.txt,.png,.jpg,.jpeg,.webp':'.mp3,.m4a,.mp4,.wav,.ogg,.oga,.webm,.aac'} disabled={busy||recording||recordPending} onChange={e=>{selectFile(e.target.files?.[0]||null);e.target.value='';}} />
      </label>}
      {tool==='voice' && operation==='transcribe' && <div className="text-quote-actions">
        <button type="button" className="button ghost" disabled={busy||recordPending||ready!==true} onClick={()=>recording?stopRecord():void startRecord()}>{recordPending?'Запрашиваем микрофон…':recording?'Остановить запись':'Записать голос'}</button>
        {recording && <span role="status">Идёт запись (до 2 минут)</span>}
      </div>}
      {needsFile&&file&&<p>{file.name} · {(file.size/1024).toFixed(0)} КБ <button type="button" disabled={busy||recording} onClick={()=>selectFile(null)}>Удалить</button></p>}
      {tool==='analysis'&&<small>Один файл до 10 МБ. PDF — до 60 страниц с текстом; скан без текста загрузите как фото. Excel — сохранённые значения, без исполнения формул.</small>}
      {isTranslation && <label className="text-prompt"><span>Язык перевода</span><select value={language} disabled={busy} onChange={e=>{setLanguage(e.target.value);setQuote(null);setError('');}}><option value="ru">Русский</option><option value="en">Английский</option><option value="th">Тайский</option><option value="es">Испанский</option></select></label>}
      {requiresConsent&&<><label><input type="checkbox" checked={consent} disabled={busy} onChange={e=>{setConsent(e.target.checked);setQuote(null);}}/> Подтверждаю право изменять видео и голос.</label>{pilot&&<small>Закрытый тест для подтверждённого владельца. 0 кредитов NEYRONIX; возможен расход лимита провайдера.</small>}</>}
      {needsPrompt&&<label className="text-prompt"><span>{directLip?'Текст новой реплики (до 250 символов)':isVideo?'Что происходит в следующем фрагменте?':tool==='analysis'?(study?'Что нужно объяснить или решить?':'Что нужно проанализировать?'):'Текст для озвучивания'}</span><textarea rows={6} maxLength={directLip?250:4000} value={prompt} disabled={busy} onChange={e=>{setPrompt(e.target.value);setQuote(null);setError('');}} placeholder={directLip?'Напишите точную реплику персонажа':isVideo?'Например: камера плавно отъезжает, персонаж продолжает движение':tool==='analysis'?(study?'Например: прочитай условие и объясни решение по шагам':'Например: найди риски, выдели цифры и укажи страницы источника'):'Введите текст на русском или другом языке'}/></label>}
      <button type="button" className="button primary text-calculate" disabled={busy||ready!==true||recording||recordPending||(requiresConsent&&!consent)||(needsFile&&!file)||(needsPrompt&&!prompt.trim())} onClick={()=>void calculate()}>Рассчитать стоимость</button>
      {quote&&<div className="text-quote"><strong>{quote.credits} кр.</strong><p>Запуск только после отдельного подтверждения.</p><button type="button" className="button primary" disabled={busy} onClick={()=>void run()}>Подтвердить и запустить</button></div>}
      {error&&<p className="alert" role="alert">{error}</p>}{notice&&<p className="medical-notice" role="status">{notice}</p>}
    </section>
    {task&&<section className="text-task-result" aria-live="polite"><h2>Результат</h2>
      {task.state==='completed'?<><div className="text-task-answer">{answer}</div>{audio&&(isVideo?<video controls playsInline src={audio} style={{width:'100%',maxHeight:420}}/>:<audio controls src={audio}/>)}
      {audioAvailable&&<button type="button" className="button primary" disabled={busy} onClick={()=>void download()}>{isVideo?'Скачать MP4 ↓':'Скачать MP3 ↓'}</button>}
      {answer&&!audioAvailable&&<button type="button" className="button ghost" onClick={()=>void navigator.clipboard.writeText(answer).then(()=>setNotice('Текст скопирован.')).catch(()=>setNotice('Выделите и скопируйте текст вручную.'))}>Копировать текст</button>}</>:terminal(task)?<p className="alert">{task.error||'Задача не завершилась.'}</p>:<p>{task.error || 'Обрабатываем запрос…'}</p>}
    </section>}
    <section className="text-workspace-history"><h2>История · {title}</h2>{history.length?history.slice(0,20).map(t=><button type="button" key={t.id} className="text-history-item" onClick={()=>{setTask(t);setError('');setNotice('');}}><span><strong>{t.prompt||(isTranslation?title:isVideo?'Продолжение видео':'Голосовая запись')}</strong><small>{t.state==='completed'?'Готово':terminal(t)?'Не завершено':'В обработке'}{t.created_at?' · '+new Date(t.created_at).toLocaleString('ru-RU'):''}</small></span><b>→</b></button>):<p>Здесь появятся ваши результаты.</p>}</section>
  </section>;
}
