"""Server-owned bounded conversation context for native text rooms."""
import uuid
from app.models import GenerationTask, TaskState

MAX_TURNS=4
MAX_CONTEXT_CHARS=16000
MODES={"assistant","study"}

def resolve_context(db,user_id,payload):
    # Client cannot supply trusted history/system roles for this native path.
    if "_text_context" in payload:
        raise ValueError("Недопустимый параметр контекста")
    parent=payload.get("parent_task_id")
    if parent is None:
        return []
    mode=payload.get("assistant_mode")
    if mode not in MODES or payload.get("model_id","gpt-chat")!="gpt-chat" or payload.get("work_workflow"):
        raise ValueError("Продолжение доступно только в текстовом диалоге")
    from app.services.live_research import needs_search
    if needs_search(payload):
        raise ValueError("Для интернет-поиска начните новый запрос")
    turns=[]
    seen=set()
    budget=MAX_CONTEXT_CHARS
    with db.session() as s:
        for i in range(MAX_TURNS):
            if parent is None:
                break
            if not isinstance(parent,str) or len(parent)!=36 or parent in seen:
                raise ValueError("Некорректная история диалога")
            try:
                uuid.UUID(parent)
            except ValueError:
                raise ValueError("Некорректная история диалога") from None
            seen.add(parent)
            task=s.get(GenerationTask,parent)
            if task is None or task.user_id!=user_id:
                raise LookupError("Диалог не найден")
            old=task.payload or {}
            if (task.kind!="text" or task.state is not TaskState.COMPLETED
                or old.get("assistant_mode")!=mode or old.get("model_id","gpt-chat")!="gpt-chat"
                or old.get("work_workflow") or needs_search(old)):
                raise ValueError("Выберите завершённый ответ в этом режиме")
            question=old.get("user_prompt") or old.get("prompt")
            answer=task.result
            if not isinstance(question,str) or not question.strip() or not isinstance(answer,str) or not answer.strip():
                raise ValueError("Предыдущий ответ не содержит текст")
            size=len(question)+len(answer)
            if size>budget:
                if not turns:
                    raise ValueError("Предыдущий ответ слишком длинный для продолжения. Начните новый диалог.")
                break
            turns.append([{"role":"user","content":question},{"role":"assistant","content":answer}])
            budget-=size
            parent=old.get("parent_task_id")
    return [message for turn in reversed(turns) for message in turn]
