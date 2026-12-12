"""Conversation API.

Conversations are an additive layer over the existing task/generation system:
every user turn creates a normal task, and the existing snapshot + SSE endpoints
remain the source of truth for live generation state.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.errors import ActiveGenerationExistsError, TaskNotFoundError
from app.core.task_manager import TaskManager
from app.database.records import ConversationMessageRecord
from app.database.repository import Repository
from app.schemas.task import (
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationMessageCreateResponse,
    ConversationMessageResponse,
    ConversationSummaryResponse,
    TaskCreateRequest,
    enforce_max_chars,
)
from app.security.auth import Principal, require_principal
from app.security.limits import enforce_generation_admission, enforce_rate_limit

router = APIRouter(prefix="/api", tags=["conversations"])

_ACTIVE_STATUSES = {"GENERATING", "UPDATE_PENDING", "REVISING", "CANCELLING"}


def _summary(record) -> ConversationSummaryResponse:
    return ConversationSummaryResponse(
        id=record.id,
        title=record.title,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _message(record: ConversationMessageRecord) -> ConversationMessageResponse:
    return ConversationMessageResponse(
        id=record.id,
        conversation_id=record.conversation_id,
        task_id=record.task_id,
        role=record.role,
        content=record.content,
        sequence_no=record.sequence_no,
        created_at=record.created_at,
    )


def _derive_title(prompt: str) -> str:
    collapsed = " ".join(prompt.split())
    if len(collapsed) <= 80:
        return collapsed or "New chat"
    return collapsed[:77].rstrip() + "..."


@router.post(
    "/conversations",
    response_model=ConversationSummaryResponse,
    status_code=201,
    summary="Create a conversation",
)
async def create_conversation(
    payload: ConversationCreateRequest,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> ConversationSummaryResponse:
    repository: Repository = request.app.state.repository
    await enforce_rate_limit(
        request,
        bucket="conversation-create",
        subject=principal.user_id,
        limit=request.app.state.settings.rate_limit_conversation_requests,
    )
    title = payload.title.strip() if payload.title and payload.title.strip() else "New chat"
    conversation = await repository.create_conversation(
        title=title, owner_id=principal.user_id
    )
    return _summary(conversation)


@router.get(
    "/conversations",
    response_model=list[ConversationSummaryResponse],
    summary="List recent conversations",
)
async def list_conversations(
    request: Request,
    principal: Principal = Depends(require_principal),
) -> list[ConversationSummaryResponse]:
    repository: Repository = request.app.state.repository
    conversations = await repository.list_conversations(owner_id=principal.user_id)
    return [_summary(conversation) for conversation in conversations]


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Get a conversation with stored messages and active task state",
)
async def get_conversation(
    conversation_id: str,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> ConversationDetailResponse:
    repository: Repository = request.app.state.repository
    task_manager: TaskManager = request.app.state.task_manager

    conversation = await repository.get_conversation(
        conversation_id, owner_id=principal.user_id
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    messages = await repository.list_conversation_messages(conversation_id)

    active_task_id = None
    active_task = None
    latest = await repository.get_latest_task_for_conversation(conversation_id)
    if latest is not None and latest.status.value in _ACTIVE_STATUSES:
        active_task_id = latest.id
        try:
            active_task = await task_manager.get_snapshot(
                latest.id, owner_id=principal.user_id
            )
        except TaskNotFoundError:
            active_task = None

    return ConversationDetailResponse(
        conversation=_summary(conversation),
        messages=[_message(message) for message in messages],
        active_task_id=active_task_id,
        active_task=active_task,
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=ConversationMessageCreateResponse,
    status_code=202,
    summary="Send a user message and start a new generation task",
)
async def create_message(
    conversation_id: str,
    payload: TaskCreateRequest,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> ConversationMessageCreateResponse:
    repository: Repository = request.app.state.repository
    task_manager: TaskManager = request.app.state.task_manager
    settings = request.app.state.settings

    conversation = await repository.get_conversation(
        conversation_id, owner_id=principal.user_id
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    try:
        enforce_max_chars(payload.prompt, settings.max_prompt_chars, "prompt")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    active = await repository.get_active_task_for_conversation(conversation_id)
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail="This conversation already has an active generation.",
        )

    await enforce_generation_admission(request, repository, principal)
    try:
        created = await task_manager.create_task(
            payload.prompt,
            conversation_id=conversation_id,
            owner_id=principal.user_id,
        )
    except ActiveGenerationExistsError:
        raise HTTPException(
            status_code=409,
            detail="This conversation already has an active generation.",
        ) from None
    if conversation.title == "New chat":
        await repository.update_conversation_title(
            conversation_id, _derive_title(payload.prompt)
        )

    return ConversationMessageCreateResponse(
        conversation_id=conversation_id,
        task_id=created.task_id,
        status=created.status,
        generation_version=created.generation_version,
    )
