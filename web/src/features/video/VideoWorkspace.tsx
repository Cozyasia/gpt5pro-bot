import { useState } from 'react';
import { Task } from '../../api/client';
import { ModelHub } from '../models/ModelHub';
import { WorkToolWorkspace } from '../work/WorkToolWorkspace';
import { AvatarWorkspace } from './AvatarWorkspace';
import { CharacterWorkspace } from './CharacterWorkspace';

export type VideoTool = 'create'|'continue'|'dub'|'lipsync'|'avatar'|'direct_lipsync'|'character';
type Props = { isAuthenticated: boolean; onRequireAuth: () => void; tasks: Task[]; onRefresh: () => Promise<void>; tool?: VideoTool; onToolChange?: (tool: VideoTool) => void };

export function VideoWorkspace({isAuthenticated,onRequireAuth,tasks,onRefresh,tool,onToolChange}: Props) {
  const [localTool,setLocalTool] = useState<VideoTool>('create');
  const videoTool=tool ?? localTool;
  const setVideoTool=onToolChange ?? setLocalTool;
  return (<><div className="text-suggestions" aria-label="Видеосценарии"><button type="button" onClick={()=>setVideoTool('create')}>Создать видео {videoTool==='create'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('continue')}>Продолжить MP4 {videoTool==='continue'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('dub')}>Перевод и озвучка {videoTool==='dub'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('lipsync')}>Перевод + Lip Sync {videoTool==='lipsync'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('direct_lipsync')}>Lip Sync по тексту {videoTool==='direct_lipsync'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('avatar')}>Говорящий аватар {videoTool==='avatar'?'✓':''}</button><button type="button" onClick={()=>setVideoTool('character')}>Замена персонажа {videoTool==='character'?'✓':''}</button></div>{videoTool==='create'?<ModelHub key="video-models" initialCategory="video" isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={tasks} />:videoTool==='character'?<CharacterWorkspace isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={tasks} onRefresh={onRefresh} />:videoTool==='avatar'?<AvatarWorkspace isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={tasks} onRefresh={onRefresh} />:<WorkToolWorkspace key={videoTool} tool={videoTool==="continue"?"continuation":videoTool} isAuthenticated={isAuthenticated} onRequireAuth={onRequireAuth} initialTasks={tasks} onRefresh={onRefresh} />}</>);
}
