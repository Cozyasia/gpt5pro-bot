import { useState } from 'react';
import { Task } from '../../api/client';
import { TextWorkspace } from '../text/TextWorkspace';
import { WorkToolWorkspace } from '../work/WorkToolWorkspace';

type Props = {isAuthenticated:boolean;onRequireAuth:()=>void;tasks:Task[];balanceCredits:number|null;unlimited:boolean|null;onRefresh:()=>Promise<void>;billingHref?:string};
export function StudyWorkspace({tasks,...props}:Props){
  const [tool,setTool]=useState<'chat'|'file'>('chat');
  return <>
    <div className="text-suggestions" aria-label="Учебные сценарии">
      <button type="button" onClick={()=>setTool('chat')}>Вопрос и объяснение {tool==='chat'?'✓':''}</button>
      <button type="button" onClick={()=>setTool('file')}>Задание по фото или документу {tool==='file'?'✓':''}</button>
    </div>
    {tool==='chat'?<TextWorkspace mode="study" initialTasks={tasks.filter(t=>t.kind==='text')} {...props}/>:<WorkToolWorkspace tool="analysis" study initialTasks={tasks} isAuthenticated={props.isAuthenticated} onRequireAuth={props.onRequireAuth} onRefresh={props.onRefresh} onBack={()=>setTool('chat')}/>}
  </>;
}
