import {useEffect,useRef,useState} from 'react';
import {apiClient,Task} from '../../api/client';

type Props={isAuthenticated:boolean;onRequireAuth:()=>void;initialTasks:Task[];onRefresh:()=>Promise<void>};
type Track={taskId:string;index:number;title:string};
type Quote={credits:number;estimate_token:string;payload:Record<string,unknown>;key:string};
const terminal=(t:Task)=>['completed','failed','retryable','cancelled','refunded'].includes(t.state);
const imageTypes:Record<string,string>={jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',webp:'image/webp'};

export function MusicClipWorkspace({isAuthenticated,onRequireAuth,initialTasks,onRefresh}:Props){
  const [ready,setReady]=useState<boolean|null>(null);
  const [source,setSource]=useState<'suno'|'upload'>('suno');
  const [tasks,setTasks]=useState<Task[]>(initialTasks);
  const [selected,setSelected]=useState('');
  const [audio,setAudio]=useState<File|null>(null);
  const [photo,setPhoto]=useState<File|null>(null);
  const [preview,setPreview]=useState<string|null>(null);
  const [duration,setDuration]=useState<number|null>(null);
  const [start,setStart]=useState(0);
  const [aspect,setAspect]=useState('9:16');
  const [scenes,setScenes]=useState(['','']);
  const [approved,setApproved]=useState(false);
  const [consent,setConsent]=useState(false);
  const [quote,setQuote]=useState<Quote|null>(null);
  const [task,setTask]=useState<Task|null>(null);
  const [media,setMedia]=useState<string|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const audioRef=useRef<HTMLAudioElement>(null);
  const limitRef=useRef<number|null>(null);
  const invalidate=()=>{setQuote(null);setApproved(false);setError('');};
  const merge=(incoming:Task[])=>setTasks(old=>{const m=new Map(old.map(t=>[t.id,t]));incoming.forEach(t=>m.set(t.id,t));return [...m.values()].sort((a,b)=>(b.created_at||'').localeCompare(a.created_at||''));});
  useEffect(()=>{let alive=true;void apiClient.getMusicClipStatus().then(r=>{if(alive)setReady(r.ready);}).catch(()=>{if(alive)setReady(false);});return()=>{alive=false;};},[]);
  useEffect(()=>{merge(initialTasks);},[initialTasks]);
  useEffect(()=>{if(isAuthenticated)void apiClient.getTasks().then(merge).catch(()=>undefined);},[isAuthenticated]);
  const tracks:Track[]=tasks.filter(t=>t.kind==='audio'&&t.state==='completed').flatMap(t=>{const result=t.result as {tracks?:{index:number;title?:string}[]}|undefined;return (result?.tracks||[]).map(x=>({taskId:t.id,index:x.index,title:x.title||'Трек '+(x.index+1)}));});
  const track=tracks.find(t=>t.taskId+':'+t.index===selected);
  const trackId=track?.taskId;
  const trackIndex=track?.index;
  useEffect(()=>{setPreview(null);setDuration(null);limitRef.current=null;let active=true;let url:string|null=null;
    if(source==='upload'&&audio){url=URL.createObjectURL(audio);setPreview(url);}
    else if(source==='suno'&&trackId&&trackIndex!==undefined&&isAuthenticated){void apiClient.downloadMusicTrack(trackId,trackIndex).then(value=>{url=value;if(active)setPreview(value);else URL.revokeObjectURL(value);}).catch(()=>{if(active)setError('Не удалось загрузить трек.');});}
    return()=>{active=false;if(url)URL.revokeObjectURL(url);};
  },[source,audio,trackId,trackIndex,isAuthenticated]);
  useEffect(()=>{if(!task&&isAuthenticated){const current=tasks.find(t=>t.kind==='music_clip'&&!terminal(t));if(current)setTask(current);}},[tasks,task,isAuthenticated]);
  useEffect(()=>{if(!task||terminal(task)||!isAuthenticated)return;let active=true;let timer:number;const poll=async()=>{try{const next=await apiClient.getTask(task.id);if(!active)return;setTask(next);merge([next]);if(terminal(next)){void onRefresh().catch(()=>undefined);return;}}catch{if(active)setError('Связь временно недоступна. Проверяем существующую задачу.');}if(active)timer=window.setTimeout(poll,3000);};timer=window.setTimeout(poll,1000);return()=>{active=false;window.clearTimeout(timer);};},[task?.id,task?.state,isAuthenticated,onRefresh]);
  useEffect(()=>{setMedia(null);if(!task||task.state!=='completed'||!isAuthenticated)return;let active=true;let url:string|null=null;void apiClient.downloadVideo(task.id).then(value=>{url=value;if(active)setMedia(value);else URL.revokeObjectURL(value);}).catch(()=>{if(active)setError('Плеер не открыл MP4. Попробуйте скачать видео.');});return()=>{active=false;if(url)URL.revokeObjectURL(url);};},[task?.id,task?.state,isAuthenticated]);
  const choose=(file:File|null,kind:'audio'|'photo')=>{
    invalidate();
    if(!file){if(kind==='audio')setAudio(null);else setPhoto(null);return;}
    const ext=file.name.split('.').pop()?.toLowerCase()||'';
    const mime=kind==='audio'?(ext==='mp3'?'audio/mpeg':''):imageTypes[ext];
    if(!mime||!file.size||file.size>(kind==='audio'?20_000_000:10_000_000)){setError('Неверный формат или размер файла.');return;}
    const f=new File([file],file.name,{type:mime});
    if(kind==='audio')setAudio(f);else setPhoto(f);
  };
  const playable=!!preview&&duration!==null&&Number.isFinite(duration)&&Number.isInteger(start)&&start>=0&&start<=600&&start+16<=duration+.05;
  const playSegment=()=>{const el=audioRef.current;if(!el||!playable)return;el.currentTime=start;limitRef.current=start+16;void el.play().catch(()=>setError('Не удалось воспроизвести фрагмент.'));};
  const calculate=async()=>{
    if(!isAuthenticated){onRequireAuth();return;}
    if(!ready||busy||!approved||!consent||!playable||scenes.some(s=>!s.trim()))return;
    setBusy(true);setError('');setQuote(null);
    try{
      const payload:Record<string,unknown>={start,aspect,scenes:scenes.map(s=>s.trim()),approved:true,consent:true,work_workflow:'music_clip',asset_ids:[]};
      if(source==='suno'){if(!track)throw new Error('Выберите трек');payload.music_task_id=track.taskId;payload.track_index=track.index;}
      if(source==='upload'||photo){
        const projects=await apiClient.getProjects();
        const project=projects.find(p=>p.name==='Музыкальные клипы')||await apiClient.createProject('Музыкальные клипы');
        const upload=async(file:File)=>{const a=await apiClient.createAsset(project.id,file);await apiClient.uploadAsset(a.id,file);return a.id;};
        if(source==='upload'){if(!audio)throw new Error('Выберите MP3');payload.audio_asset_id=await upload(audio);}
        if(photo)payload.asset_ids=[await upload(photo)];
      }
      const q=await apiClient.estimate('music_clip',payload);
      setQuote({...q,payload,key:'music-clip-'+crypto.randomUUID()});
    }catch(e){setError(e instanceof Error?e.message:'Не удалось рассчитать стоимость.');}
    finally{setBusy(false);}
  };
  const run=async()=>{
    if(!quote||busy||!approved||!isAuthenticated)return;
    setBusy(true);setError('');
    try{
      const result=await apiClient.confirm({kind:'music_clip',payload:quote.payload,estimated_credits:quote.credits,estimate_token:quote.estimate_token,idempotency_key:quote.key});
      const next:Task={...result,kind:'music_clip',created_at:new Date().toISOString()};
      setTask(next);merge([next]);setQuote(null);void onRefresh().catch(()=>undefined);
    }catch(e){setError(e instanceof Error?e.message:'Не удалось запустить клип.');}
    finally{setBusy(false);}
  };
  const download=async()=>{
    if(!task)return;
    try{const f=await apiClient.createVideoDownload(task.id);const tg=window.Telegram?.WebApp;
      if(tg?.downloadFile)tg.downloadFile({url:f.url,file_name:f.file_name},accepted=>{if(!accepted)setError('Скачивание не подтверждено.');});
      else if(tg?.openLink)tg.openLink(f.url);
      else{const a=document.createElement('a');a.href=f.url;a.download=f.file_name;a.rel='noreferrer';document.body.appendChild(a);a.click();a.remove();}
    }catch(e){setError(e instanceof Error?e.message:'Не удалось скачать MP4.');}
  };
  return <section className="text-workspace">
    <header className="text-workspace-heading"><div><div className="eyebrow">Закрытый тест · Suno + Seedance</div><h1>Музыкальный видеоклип</h1><p>Выберите готовую композицию, утвердите 16 секунд музыки и две сцены. Получите один MP4 с оригинальным треком.</p></div></header>
    <p>{ready===null?'Проверяем провайдера…':ready?'Закрытый тест для подтверждённого владельца.':'Генерация пока недоступна.'}</p>
    <section className="text-workspace-form">
      <h2>1. Музыка</h2>
      <div className="text-suggestions"><button type="button" disabled={busy} onClick={()=>{setSource('suno');invalidate();}}>Трек Suno {source==='suno'?'✓':''}</button><button type="button" disabled={busy} onClick={()=>{setSource('upload');invalidate();}}>Загрузить MP3 {source==='upload'?'✓':''}</button></div>
      {source==='suno'?<label className="text-prompt"><span>Готовая композиция из истории</span><select value={selected} disabled={busy} onChange={e=>{setSelected(e.target.value);setStart(0);invalidate();}}><option value="">Выбрать трек</option>{tracks.map(t=><option key={t.taskId+':'+t.index} value={t.taskId+':'+t.index}>{t.title}</option>)}</select>{!tracks.length&&<small>Создайте песню во вкладке «Создать музыку» или загрузите свой MP3.</small>}</label>:<label className="text-prompt"><span>MP3 до 20 МБ</span><input type="file" accept=".mp3" disabled={busy} onChange={e=>{choose(e.target.files?.[0]||null,'audio');setStart(0);}}/>{audio&&<small>{audio.name}</small>}</label>}
      {preview&&<><audio ref={audioRef} controls src={preview} onLoadedMetadata={e=>setDuration(e.currentTarget.duration)} onTimeUpdate={e=>{if(limitRef.current!==null&&e.currentTarget.currentTime>=limitRef.current){e.currentTarget.pause();limitRef.current=null;}}}/><label className="text-prompt"><span>Начало фрагмента (секунды)</span><input type="number" min={0} max={Math.max(0,Math.min(600,Math.floor((duration||16)-16)))} step={1} value={start} disabled={busy} onChange={e=>{setStart(Number(e.target.value));invalidate();}}/></label><button type="button" className="button secondary" disabled={!playable||busy} onClick={playSegment}>Прослушать {start}–{start+16} сек.</button>{duration!==null&&!playable&&<p>Выберите фрагмент не короче 16 секунд.</p>}</>}
      <h2>2. Сценарий</h2>
      <label className="text-prompt"><span>Стартовое фото (необязательно, до 10 МБ)</span><input type="file" accept=".jpg,.jpeg,.png,.webp" disabled={busy} onChange={e=>choose(e.target.files?.[0]||null,'photo')}/>{photo&&<small>{photo.name}</small>}</label>
      <label className="text-prompt"><span>Формат клипа</span><select value={aspect} disabled={busy} onChange={e=>{setAspect(e.target.value);invalidate();}}><option value="9:16">9:16 · Reels / Shorts</option><option value="16:9">16:9 · YouTube</option><option value="1:1">1:1</option></select></label>
      {scenes.map((scene,i)=><label className="text-prompt" key={i}><span>Сцена {i+1} · {i*8}–{(i+1)*8} сек.</span><textarea rows={3} maxLength={700} value={scene} disabled={busy} placeholder={i===0?'Место, герой, камера, настроение':'Продолжение действия, новый ракурс, финал'} onChange={e=>{setScenes(old=>old.map((s,j)=>j===i?e.target.value:s));invalidate();}}/></label>)}
      <p><small>Пилот создаёт музыкальный видеоряд без синхронизации вокала с губами. При генерации сохраняется выбранный звук; модель может менять детали внешности.</small></p>
      <label><input type="checkbox" checked={consent} disabled={busy} onChange={e=>{setConsent(e.target.checked);invalidate();}}/> Имею право использовать музыку и фотографию.</label>
      <label><input type="checkbox" checked={approved} disabled={busy||!playable||scenes.some(s=>!s.trim())} onChange={e=>{setApproved(e.target.checked);setQuote(null);}}/> Утверждаю выбранный фрагмент и обе сцены.</label>
      <button className="button primary" type="button" disabled={busy||!ready||!approved||!consent||!playable||scenes.some(s=>!s.trim())} onClick={()=>void calculate()}>Рассчитать стоимость клипа</button>
      {quote&&<div className="text-quote"><strong>{quote.credits} кр.</strong><p>Две генерации Seedance. Suno повторно не запускается. Возможен расход лимита провайдера.</p><button className="button primary" type="button" disabled={busy||!approved} onClick={()=>void run()}>Подтвердить и создать клип</button></div>}
    </section>
    {task&&<section className="text-task-result"><h2>3. Результат</h2>{task.state==='completed'?<>{media&&<video controls playsInline src={media} style={{width:'100%',maxHeight:420}}/>}<button type="button" className="button primary" onClick={()=>void download()}>Скачать MP4 ↓</button></>:<p>{task.error||(terminal(task)?'Задача не завершилась.':'Генерируем и собираем две сцены…')}</p>}</section>}
    {error&&<p className="alert" role="alert">{error}</p>}
    <section className="text-workspace-history"><h2>История клипов</h2>{tasks.filter(t=>t.kind==='music_clip').map(t=><button type="button" key={t.id} disabled={busy} className="text-history-item" onClick={()=>{setTask(t);setError('');}}><span><strong>Музыкальный клип</strong><small>{t.state==='completed'?'Готово':terminal(t)?'Не завершено':'В обработке'}</small></span><b>→</b></button>)}</section>
  </section>;
}
