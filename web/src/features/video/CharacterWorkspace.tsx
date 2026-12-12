import { useEffect, useState } from 'react';
import { apiClient, Task } from '../../api/client';

type Props={isAuthenticated:boolean;onRequireAuth:()=>void;initialTasks:Task[];onRefresh:()=>Promise<void>};
type Quote={credits:number;estimate_token:string;payload:Record<string,unknown>;kind:string;key:string};
const terminal=(t:Task)=>['completed','failed','retryable','cancelled','refunded'].includes(t.state);
const character=(t:Task)=>t.kind==='character_anchor'||t.kind==='character_video';
const labels=['Исходный MP4 (3–10 секунд, до 12 МБ)','Фото анфас','Фото в три четверти','Фото в полный рост'];
const types:Record<string,string>={mp4:'video/mp4',jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',webp:'image/webp'};

export function CharacterWorkspace({isAuthenticated,onRequireAuth,initialTasks,onRefresh}:Props){
  const [status,setStatus]=useState<{anchor:boolean;video:boolean}|null>(null);
  const [files,setFiles]=useState<(File|null)[]>([null,null,null,null]);
  const [brief,setBrief]=useState('');
  const [consent,setConsent]=useState(false);
  const [noSpeech,setNoSpeech]=useState(false);
  const [approved,setApproved]=useState(false);
  const [quote,setQuote]=useState<Quote|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [task,setTask]=useState<Task|null>(null);
  const [media,setMedia]=useState<string|null>(null);
  const [history,setHistory]=useState<Task[]>(initialTasks.filter(character));
  const invalidate=()=>{setQuote(null);setError('');setApproved(false);};
  useEffect(()=>{let active=true;void apiClient.getCharacterStatus().then(r=>{if(active)setStatus(r);}).catch(()=>{if(active)setStatus({anchor:false,video:false});});return()=>{active=false;};},[]);
  useEffect(()=>{setHistory(old=>{const map=new Map(old.map(t=>[t.id,t]));initialTasks.filter(character).forEach(t=>map.set(t.id,t));return [...map.values()].sort((a,b)=>(b.created_at||'').localeCompare(a.created_at||''));});},[initialTasks]);
  useEffect(()=>{if(!task&&isAuthenticated){const current=initialTasks.find(t=>character(t)&&!terminal(t));if(current)setTask(current);}},[initialTasks,task,isAuthenticated]);
  useEffect(()=>{if(!task||terminal(task)||!isAuthenticated)return;let active=true;let timer:number;const poll=async()=>{try{const next=await apiClient.getTask(task.id);if(!active)return;setTask(next);setHistory(old=>[next,...old.filter(t=>t.id!==next.id)]);if(terminal(next)){void onRefresh().catch(()=>undefined);return;}}catch{if(active)setError('Связь прервалась. Проверяем существующую задачу.');}if(active)timer=window.setTimeout(poll,3000);};timer=window.setTimeout(poll,1000);return()=>{active=false;window.clearTimeout(timer);};},[task?.id,task?.state,isAuthenticated,onRefresh]);
  useEffect(()=>{setMedia(null);setApproved(false);if(!task||task.state!=='completed'||!isAuthenticated)return;let active=true;let url:string|null=null;void (task.kind==='character_anchor'?apiClient.downloadCharacterAnchor(task.id):apiClient.downloadVideo(task.id)).then(value=>{url=value;if(active)setMedia(value);else URL.revokeObjectURL(value);}).catch(()=>{if(active)setError('Файл недоступен. Повторите выбор задачи в истории.');});return()=>{active=false;if(url)URL.revokeObjectURL(url);};},[task?.id,task?.state,isAuthenticated]);
  const choose=(file:File|null,index:number)=>{
    invalidate();
    if(!file){setFiles(old=>old.map((f,i)=>i===index?null:f));return;}
    const mime=types[file.name.split('.').pop()?.toLowerCase()||''];
    if(!mime||(index===0?mime!=='video/mp4':!mime.startsWith('image/'))||!file.size||file.size>(index===0?12_000_000:10_000_000)){setError('Неверный формат или размер файла.');return;}
    setFiles(old=>old.map((f,i)=>i===index?new File([file],file.name,{type:mime}):f));
  };
  const calculateAnchor=async()=>{
    if(!isAuthenticated){onRequireAuth();return;}
    if(busy||!status?.anchor||!files.every(Boolean)||!consent||!noSpeech)return;
    setBusy(true);invalidate();
    try{
      const projects=await apiClient.getProjects();
      const project=projects.find(p=>p.name==='Character Pack')||await apiClient.createProject('Character Pack');
      const ids:string[]=[];
      for(const file of files){if(!file)throw new Error('Выберите все четыре файла');const asset=await apiClient.createAsset(project.id,file);await apiClient.uploadAsset(asset.id,file);ids.push(asset.id);}
      const payload={asset_ids:ids,prompt:brief.trim(),consent:true,no_visible_speech:true,work_workflow:'character_anchor'};
      const q=await apiClient.estimate('character_anchor',payload);
      setQuote({...q,payload,kind:'character_anchor',key:'character-'+crypto.randomUUID()});
    }catch(e){setError(e instanceof Error?e.message:'Не удалось рассчитать стоимость.');}
    finally{setBusy(false);}
  };
  const calculateVideo=async()=>{
    if(!isAuthenticated){onRequireAuth();return;}
    if(busy||!status?.video||!approved||!media||task?.kind!=='character_anchor'||task.state!=='completed')return;
    setBusy(true);setError('');setQuote(null);
    try{
      const payload={anchor_id:task.id,approved:true,work_workflow:'character_video'};
      const q=await apiClient.estimate('character_video',payload);
      setQuote({...q,payload,kind:'character_video',key:'character-'+crypto.randomUUID()});
    }catch(e){setError(e instanceof Error?e.message:'Не удалось рассчитать видео.');}
    finally{setBusy(false);}
  };
  const run=async()=>{
    if(!quote||busy||!isAuthenticated||(quote.kind==='character_video'&&!approved))return;
    setBusy(true);setError('');
    try{
      const result=await apiClient.confirm({kind:quote.kind,payload:quote.payload,estimated_credits:quote.credits,estimate_token:quote.estimate_token,idempotency_key:quote.key});
      const next:Task={...result,kind:quote.kind,created_at:new Date().toISOString()};
      setTask(next);setHistory(old=>[next,...old.filter(t=>t.id!==next.id)]);setQuote(null);setApproved(false);
      void onRefresh().catch(()=>undefined);
    }catch(e){setError(e instanceof Error?e.message:'Не удалось запустить задачу.');}
    finally{setBusy(false);}
  };
  const download=async()=>{
    if(!task)return;
    try{
      const f=await apiClient.createVideoDownload(task.id);
      const tg=window.Telegram?.WebApp;
      if(tg?.downloadFile)tg.downloadFile({url:f.url,file_name:f.file_name},accepted=>{if(!accepted)setError('Скачивание не подтверждено.');});
      else if(tg?.openLink)tg.openLink(f.url);
      else{const a=document.createElement('a');a.href=f.url;a.download=f.file_name;a.rel='noreferrer';document.body.appendChild(a);a.click();a.remove();}
    }catch(e){setError(e instanceof Error?e.message:'Не удалось скачать MP4.');}
  };
  const quoteView=(kind:string)=>quote?.kind===kind?<div className="text-quote"><strong>{quote.credits} кр.</strong><p>Запуск только после отдельного подтверждения. Возможен расход лимитов провайдера.</p><button className="button primary" type="button" disabled={busy||(kind==='character_video'&&!approved)} onClick={()=>void run()}>{kind==='character_anchor'?'Подтвердить создание кадра':'Подтвердить и создать видео'}</button></div>:null;
  return <section className="text-workspace">
    <header className="text-workspace-heading"><div><div className="eyebrow">Закрытый тест · Character Pack / Runway</div><h1>Замена персонажа в видео</h1><p>Три фотографии формируют образ героя. Сначала вы утверждаете контрольный кадр, потом отдельно запускаете видеоредактирование.</p></div></header>
    <p>{status===null?'Проверяем провайдеров…':status.anchor?'Контрольный кадр доступен владельцу.':'Создание кадра недоступно: провайдер не готов.'} {status&& (status.video?'Runway настроен.':'Runway пока недоступен.')}</p>
    <section className="text-workspace-form">
      <h2>1. Исходник и Character Pack</h2>
      {labels.map((label,i)=><label className="text-prompt" key={label}><span>{label}{i>0?' · JPEG, PNG, WebP до 10 МБ':''}</span><input type="file" accept={i===0?'.mp4':'.jpg,.jpeg,.png,.webp'} disabled={busy} onChange={e=>choose(e.target.files?.[0]||null,i)}/>{files[i]&&<small>{files[i]?.name}</small>}</label>)}
      <label className="text-prompt"><span>Что сохранить в образе (необязательно)</span><textarea rows={3} maxLength={700} value={brief} disabled={busy} onChange={e=>{setBrief(e.target.value);invalidate();}}/></label>
      <label><input type="checkbox" checked={consent} disabled={busy} onChange={e=>{setConsent(e.target.checked);invalidate();}}/> Имею право использовать исходное видео и внешность всех людей.</label>
      <label><input type="checkbox" checked={noSpeech} disabled={busy} onChange={e=>{setNoSpeech(e.target.checked);invalidate();}}/> В ролике нет видимой речи и вокала; отдельный Lip Sync пока не включён.</label>
      <button className="button primary" type="button" disabled={busy||!status?.anchor||!files.every(Boolean)||!consent||!noSpeech} onClick={()=>void calculateAnchor()}>Рассчитать контрольный кадр</button>
      {quoteView('character_anchor')}
    </section>
    {task&&<section className="text-task-result"><h2>{task.kind==='character_anchor'?'2. Контрольный кадр':'3. Итоговое видео'}</h2>
      {task.state==='completed'?task.kind==='character_anchor'?<>
        {media&&<img src={media} alt="Контрольный кадр для утверждения" style={{width:'100%',maxHeight:480,objectFit:'contain'}}/>}
        <p>Проверьте лицо, одежду, положение героя и фон. Утверждение относится к этому кадру и этому исходнику.</p>
        <label><input type="checkbox" checked={approved} disabled={busy||!media} onChange={e=>{setApproved(e.target.checked);setQuote(null);}}/> Утверждаю этот кадр для видеогенерации.</label>
        <button className="button primary" type="button" disabled={busy||!approved||!media||!status?.video} onClick={()=>void calculateVideo()}>Рассчитать создание видео</button>
        {quoteView('character_video')}
      </>:<>{media&&<video controls playsInline src={media} style={{width:'100%',maxHeight:420}}/>}<button type="button" className="button primary" onClick={()=>void download()}>Скачать MP4 ↓</button></>:<p>{task.error||(terminal(task)?'Задача не завершилась.':'Обработка…')}</p>}
    </section>}
    {error&&<p className="alert" role="alert">{error}</p>}
    <section className="text-workspace-history"><h2>История</h2>{history.map(t=><button type="button" key={t.id} className="text-history-item" disabled={busy} onClick={()=>{invalidate();setTask(t);}}><span><strong>{t.kind==='character_anchor'?'Контрольный кадр':'Видео с заменой героя'}</strong><small>{t.state==='completed'?'Готово':terminal(t)?'Не завершено':'В обработке'}</small></span><b>→</b></button>)}</section>
  </section>;
}
