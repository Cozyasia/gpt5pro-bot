import { useEffect, useState } from 'react';
import { apiClient, Task } from '../../api/client';

type Props={isAuthenticated:boolean;onRequireAuth:()=>void;initialTasks:Task[];onRefresh:()=>Promise<void>};
type Quote={credits:number;estimate_token:string;payload:Record<string,unknown>;key:string};
const terminal=(t:Task)=>['completed','failed','retryable','cancelled','refunded'].includes(t.state);
const audioTypes:Record<string,string>={mp3:'audio/mpeg',m4a:'audio/mp4',wav:'audio/wav',ogg:'audio/ogg',webm:'audio/webm',aac:'audio/aac'};
const imageTypes:Record<string,string>={jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',webp:'image/webp'};

export function AvatarWorkspace({isAuthenticated,onRequireAuth,initialTasks,onRefresh}:Props){
  const [ready,setReady]=useState<boolean|null>(null);
  const [image,setImage]=useState<File|null>(null);
  const [audio,setAudio]=useState<File|null>(null);
  const [operation,setOperation]=useState<'text'|'audio'>('text');
  const [prompt,setPrompt]=useState('');
  const [voice,setVoice]=useState('alloy');
  const [consent,setConsent]=useState(false);
  const [quote,setQuote]=useState<Quote|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [task,setTask]=useState<Task|null>(null);
  const [history,setHistory]=useState<Task[]>(initialTasks.filter(t=>t.kind==='talking_avatar'));
  const [media,setMedia]=useState<string|null>(null);
  useEffect(()=>{let active=true;void apiClient.getAvatarStatus().then(r=>{if(active)setReady(r.ready);}).catch(()=>{if(active)setReady(false);});return()=>{active=false;};},[]);
  useEffect(()=>{setHistory(old=>{const map=new Map(old.map(t=>[t.id,t]));initialTasks.filter(t=>t.kind==='talking_avatar').forEach(t=>map.set(t.id,t));return [...map.values()].sort((a,b)=>(b.created_at||'').localeCompare(a.created_at||''));});},[initialTasks]);
  useEffect(()=>{if(!task&&isAuthenticated){const active=initialTasks.find(t=>t.kind==='talking_avatar'&&!terminal(t));if(active)setTask(active);}},[initialTasks,task,isAuthenticated]);
  useEffect(()=>{if(!task||terminal(task)||!isAuthenticated)return;let active=true;let timer:number;const poll=async()=>{try{const next=await apiClient.getTask(task.id);if(!active)return;setTask(next);setHistory(old=>[next,...old.filter(t=>t.id!==next.id)]);if(terminal(next)){void onRefresh().catch(()=>undefined);return;}}catch{if(active)setError('Связь временно недоступна. Проверяем задачу повторно.');}if(active)timer=window.setTimeout(poll,3000);};timer=window.setTimeout(poll,1000);return()=>{active=false;window.clearTimeout(timer);};},[task?.id,task?.state,isAuthenticated,onRefresh]);
  useEffect(()=>{setMedia(null);if(!task||task.state!=='completed'||!isAuthenticated)return;let active=true;let url:string|null=null;void apiClient.downloadVideo(task.id).then(value=>{url=value;if(active)setMedia(value);else URL.revokeObjectURL(value);}).catch(()=>{if(active)setError('Плеер не открыл MP4. Попробуйте скачать видео.');});return()=>{active=false;if(url)URL.revokeObjectURL(url);};},[task?.id,task?.state,isAuthenticated]);
  const invalidate=()=>{setQuote(null);setError('');};
  const choose=(file:File|null,kind:'image'|'audio')=>{
    invalidate();
    if(!file){if(kind==='image')setImage(null);else setAudio(null);return;}
    const mime=(kind==='image'?imageTypes:audioTypes)[file.name.split('.').pop()?.toLowerCase()||''];
    if(!mime||!file.size||file.size>10_000_000){setError('Выберите поддерживаемый файл до 10 МБ');return;}
    const normalized=new File([file],file.name,{type:mime});
    if(kind==='image')setImage(normalized);else setAudio(normalized);
  };
  const calculate=async()=>{
    if(!isAuthenticated){onRequireAuth();return;}
    if(!ready||busy||!image||!consent||(operation==='text'?!prompt.trim():!audio))return;
    setBusy(true);invalidate();
    try{
      const projects=await apiClient.getProjects();
      const project=projects.find(p=>p.name==='AI-Аватары')||await apiClient.createProject('AI-Аватары');
      const ids:string[]=[];
      for(const file of operation==='audio'?[image,audio!]:[image]){
        const asset=await apiClient.createAsset(project.id,file);
        await apiClient.uploadAsset(asset.id,file);
        ids.push(asset.id);
      }
      const payload={asset_ids:ids,prompt:operation==='text'?prompt.trim():'',operation,voice,consent:true,work_workflow:'avatar'};
      const q=await apiClient.estimate('talking_avatar',payload);
      setQuote({...q,payload,key:'web-avatar-'+crypto.randomUUID()});
    }catch(e){setError(e instanceof Error?e.message:'Не удалось рассчитать стоимость.');}
    finally{setBusy(false);}
  };
  const run=async()=>{
    if(!quote||busy||!isAuthenticated)return;
    setBusy(true);setError('');
    try{
      const result=await apiClient.confirm({kind:'talking_avatar',payload:quote.payload,estimated_credits:quote.credits,estimate_token:quote.estimate_token,idempotency_key:quote.key});
      const next={...result,kind:'talking_avatar',created_at:new Date().toISOString()};
      setTask(next);setHistory(old=>[next,...old.filter(t=>t.id!==next.id)]);setQuote(null);
      void onRefresh().catch(()=>undefined);
    }catch(e){setError(e instanceof Error?e.message:'Не удалось запустить аватар.');}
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
  return <section className="text-workspace">
    <header className="text-workspace-heading"><div><div className="eyebrow">Закрытый тест · HeyGen Avatar IV</div><h1>Говорящий AI-аватар</h1><p>Загрузите фотографию и текст либо запись речи. Сервис создаст говорящего персонажа и готовый MP4.</p></div></header>
    <section className="text-workspace-form">
      <p>{ready===null?'Проверяем доступность сервиса…':ready?'Доступ к генерации проверяется по тарифу владельца.':'Закрытый тест пока не активирован. Генерация и списание заблокированы.'}</p>
      <label className="text-prompt"><span>Фото персонажа (JPEG, PNG, WebP)</span><input type="file" accept=".jpg,.jpeg,.png,.webp" disabled={busy} onChange={e=>choose(e.target.files?.[0]||null,'image')}/></label>
      {image&&<small>{image.name}</small>}
      <div className="text-suggestions"><button type="button" disabled={busy} onClick={()=>{setOperation('text');invalidate();}}>Текст {operation==='text'?'✓':''}</button><button type="button" disabled={busy} onClick={()=>{setOperation('audio');invalidate();}}>Готовое аудио {operation==='audio'?'✓':''}</button></div>
      {operation==='text'?<><label className="text-prompt"><span>Текст для озвучивания (до 300 символов)</span><textarea rows={4} maxLength={300} disabled={busy} value={prompt} onChange={e=>{setPrompt(e.target.value);invalidate();}}/></label><label className="text-prompt"><span>Синтетический голос</span><select value={voice} disabled={busy} onChange={e=>{setVoice(e.target.value);invalidate();}}><option value="alloy">Alloy</option><option value="nova">Nova</option><option value="onyx">Onyx</option></select></label></>:<label className="text-prompt"><span>Аудиозапись 2–15 секунд (MP3, WAV, M4A, OGG, WebM)</span><input type="file" accept=".mp3,.wav,.m4a,.ogg,.webm,.aac" disabled={busy} onChange={e=>choose(e.target.files?.[0]||null,'audio')}/>{audio&&<small>{audio.name}</small>}</label>}
      <label><input type="checkbox" checked={consent} disabled={busy} onChange={e=>{setConsent(e.target.checked);invalidate();}}/> Имею право использовать это изображение и голос.</label>
      <p><small>Пилот: ролик 2–15 секунд. Не является клонированием голоса. Для владельца списание 0 кредитов после подтверждения тарифа; провайдер может расходовать собственные лимиты.</small></p>
      <button className="button primary" type="button" disabled={busy||ready!==true||!image||!consent||(operation==='text'?!prompt.trim():!audio)} onClick={()=>void calculate()}>Рассчитать стоимость</button>
      {quote&&<div className="text-quote"><strong>{quote.credits} кр.</strong><p>Генерация ещё не запущена.</p><button className="button primary" type="button" disabled={busy} onClick={()=>void run()}>Подтвердить и создать</button></div>}
      {error&&<p className="alert" role="alert">{error}</p>}
    </section>
    {task&&<section className="text-task-result"><h2>Результат</h2>{task.state==='completed'?<>{media&&<video controls playsInline src={media} style={{width:'100%',maxHeight:420}}/>}<button type="button" className="button primary" onClick={()=>void download()}>Скачать MP4 ↓</button></>:<p>{task.error||(terminal(task)?'Задача не завершилась.':'Обработка видео…')}</p>}</section>}
    <section className="text-workspace-history"><h2>История аватаров</h2>{history.map(t=><button type="button" key={t.id} className="text-history-item" onClick={()=>{setTask(t);setError('');}}><span><strong>Говорящий аватар</strong><small>{t.state==='completed'?'Готово':terminal(t)?'Не завершено':'В обработке'}</small></span><b>→</b></button>)}</section>
  </section>;
}
