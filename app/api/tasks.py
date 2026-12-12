"""Thin task HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.errors import (
    InstructionLimitError,
    TaskNotActiveError,
    TaskNotFoundError,
    TaskStoppedError,
)
from app.core.task_manager import TaskManager
from app.schemas.task import (
    InstructionAcceptedResponse,
    InstructionCreateRequest,
    TaskCreatedResponse,
    TaskCreateRequest,
    TaskStateResponse,
    TaskStopResponse,
    enforce_max_chars,
)
from app.security.auth import Principal, require_principal
from app.security.limits import enforce_generation_admission, enforce_rate_limit

router = APIRouter(prefix="/api", tags=["tasks"])


@router.post(
    "/tasks",
    response_model=TaskCreatedResponse,
    status_code=202,
    summary="Create a task and start its first generation",
)
async def create_task(
    payload: TaskCreateRequest,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> TaskCreatedResponse:
    settings = request.app.state.settings
    try:
        enforce_max_chars(payload.prompt, settings.max_prompt_chars, "prompt")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    manager: TaskManager = request.app.state.task_manager
    repository = request.app.state.repository
    await enforce_generation_admission(request, repository, principal)
    return await manager.create_task(payload.prompt, owner_id=principal.user_id)


@router.get(
    "/tasks/{task_id}",
    response_model=TaskStateResponse,
    summary="Read the authoritative task snapshot",
)
async def get_task(
    task_id: str,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> TaskStateResponse:
    manager: TaskManager = request.app.state.task_manager
    try:
        return await manager.get_snapshot(task_id, owner_id=principal.user_id)
    except TaskNotFoundError:
        raise HTTPException(status_code=404, detail="Task not found") from None


@router.post(
    "/tasks/{task_id}/instructions",
    response_model=InstructionAcceptedResponse,
    status_code=202,
    summary="Accept a live instruction and request safe replacement",
)
async def add_instruction(
    task_id: str,
    payload: InstructionCreateRequest,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> InstructionAcceptedResponse:
    settings = request.app.state.settings
    try:
        enforce_max_chars(
            payload.content,
            settings.max_instruction_chars,
            "instruction",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    await enforce_rate_limit(
        request,
        bucket="instruction-request",
        subject=principal.user_id,
        limit=settings.rate_limit_instruction_requests,
    )
    manager: TaskManager = request.app.state.task_manager
    try:
        return await manager.add_instruction(
            task_id,
            payload.content,
            client_instruction_id=payload.client_instruction_id,
            owner_id=principal.user_id,
        )
    except TaskNotFoundError:
        raise HTTPException(status_code=404, detail="Task not found") from None
    except TaskStoppedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except InstructionLimitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post(
    "/tasks/{task_id}/stop",
    response_model=TaskStopResponse,
    status_code=202,
    summary="Stop generation and preserve the latest useful draft",
)
async def stop_task(
    task_id: str,
    request: Request,
    principal: Principal = Depends(require_principal),
) -> TaskStopResponse:
    await enforce_rate_limit(
        request,
        bucket="stop-request",
        subject=principal.user_id,
        limit=request.app.state.settings.rate_limit_instruction_requests,
    )
    manager: TaskManager = request.app.state.task_manager
    try:
        return await manager.stop_task(task_id, owner_id=principal.user_id)
    except TaskNotFoundError:
        raise HTTPException(status_code=404, detail="Task not found") from None
    except TaskNotActiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
