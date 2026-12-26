from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user, get_database
from app.db import Database
from app.models import ChatMessage, Conversation, User
from app.services.projects import OwnershipError, ProjectService


router = APIRouter(prefix="/api/v1", tags=["chat"])


class ConversationCreate(BaseModel):
    project_id: str
    title: str = Field(default="New conversation", min_length=1, max_length=160)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=50_000)
    role: str = Field(default="user", pattern="^(user|assistant|system)$")


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    try:
        ProjectService(db).get_project(user.id, payload.project_id)
    except OwnershipError as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc
    conversation = Conversation(
        user_id=user.id,
        project_id=payload.project_id,
        title=payload.title.strip(),
    )
    with db.session() as session:
        session.add(conversation)
        session.flush()
    return {"id": conversation.id, "title": conversation.title}


@router.post("/conversations/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
def create_message(
    conversation_id: str,
    payload: MessageCreate,
    user: User = Depends(get_current_user),
    db: Database = Depends(get_database),
):
    with db.session() as session:
        conversation = session.get(Conversation, conversation_id)
        if conversation is None or conversation.user_id != user.id:
            raise HTTPException(status_code=404, detail="Conversation not found")
        message = ChatMessage(
            user_id=user.id,
            conversation_id=conversation_id,
            role=payload.role,
            content=payload.content.strip(),
        )
        session.add(message)
        session.flush()
    return {"id": message.id, "role": message.role, "content": message.content}
