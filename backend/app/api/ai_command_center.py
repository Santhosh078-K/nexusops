import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.deps import require_admin, require_operator, require_viewer
from app.models.models import (
    AIAgent,
    AIApproval,
    AIMessage,
    AIModel,
    AIPermission,
    AIProvider,
    AISession,
    AISkill,
    AIToolCall,
    AIUsageLog,
    AuditLog,
    InventoryHost,
    User,
)
from app.services.ai.builtins import seed_ai_command_center
from app.services.ai.orchestrator import (
    SLASH_COMMANDS,
    build_system_prompt,
    parse_slash_command,
    select_plan_and_tools,
)
from app.services.ai.providers import (
    SUPPORTED_PROVIDER_TYPES,
    discover_provider_models,
    is_local_url,
    stream_provider_chat,
    test_provider_connection,
)
from app.services.ai.tools import (
    TOOL_REGISTRY,
    check_tool_permission,
    execute_tool_with_timeout,
)
from app.services.enterprise_service import CredentialEncryptionError, encrypt_secret
from app.services.software_service import redact_secrets

router = APIRouter(prefix="/api/ai/command-center", tags=["AI Command Center"])


def _audit(db: Session, user_id: int, action: str, target: str, details: str) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target, details=redact_secrets(details)[:1000]))


def _serialize_provider(p: AIProvider) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "provider_type": p.provider_type,
        "base_url": p.base_url,
        "has_api_key": bool(p.encrypted_api_key),
        "is_local": p.is_local,
        "is_enabled": p.is_enabled,
        "is_default": p.is_default,
        "timeout_seconds": p.timeout_seconds,
        "temperature": p.temperature,
        "context_limit": p.context_limit,
        "health_status": p.health_status,
        "last_error": p.last_error,
        "last_checked_at": p.last_checked_at.isoformat() if p.last_checked_at else None,
        "models": [
            {
                "id": m.id,
                "model_name": m.model_name,
                "display_name": m.display_name or m.model_name,
                "is_default": m.is_default,
                "context_limit": m.context_limit,
                "supports_tools": m.supports_tools,
            }
            for m in p.models
        ],
    }


def _serialize_agent(a: AIAgent) -> dict:
    return {
        "id": a.id,
        "slug": a.slug,
        "name": a.name,
        "description": a.description,
        "system_instructions": a.system_instructions,
        "provider_id": a.provider_id,
        "model_name": a.model_name,
        "enabled_tools": json.loads(a.enabled_tools_json or "[]"),
        "permission_profile": a.permission_profile,
        "skill_slugs": json.loads(a.skill_slugs_json or "[]"),
        "is_builtin": a.is_builtin,
        "is_enabled": a.is_enabled,
    }


def _serialize_session(s: AISession) -> dict:
    return {
        "id": s.id,
        "session_uuid": s.session_uuid,
        "title": s.title,
        "user_id": s.user_id,
        "agent_id": s.agent_id,
        "provider_id": s.provider_id,
        "model_name": s.model_name,
        "host_id": s.host_id,
        "is_archived": s.is_archived,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


def _get_owned_session(db: Session, session_uuid: str, user: User) -> AISession:
    sess = db.query(AISession).filter(AISession.session_uuid == session_uuid).first()
    if not sess:
        raise HTTPException(status_code=404, detail="AI session not found")
    if user.role != "administrator" and sess.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this AI session")
    return sess


def _resolve_provider_and_model(
    db: Session,
    session: AISession,
    agent: Optional[AIAgent],
) -> tuple[AIProvider, str]:
    provider_id = session.provider_id or (agent.provider_id if agent else None)
    provider = None
    if provider_id:
        provider = db.query(AIProvider).filter(AIProvider.id == provider_id, AIProvider.is_enabled.is_(True)).first()
    if not provider:
        provider = db.query(AIProvider).filter(AIProvider.is_default.is_(True), AIProvider.is_enabled.is_(True)).first()
    if not provider:
        provider = db.query(AIProvider).filter(AIProvider.is_enabled.is_(True)).first()
    if not provider:
        raise HTTPException(status_code=400, detail="No enabled AI provider configured.")

    model_name = session.model_name or (agent.model_name if agent else None)
    if not model_name:
        default_m = next((m for m in provider.models if m.is_default), None)
        model_name = default_m.model_name if default_m else (provider.models[0].model_name if provider.models else "llama3")
    return provider, model_name


# ---------------------------------------------------------------------------
# Bootstrap / Metadata
# ---------------------------------------------------------------------------

@router.get("/meta")
def get_command_center_meta(db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    seed_ai_command_center(db)
    tools = []
    for spec in TOOL_REGISTRY.values():
        allowed, req_approval, risk = check_tool_permission(db, user, spec.name)
        tools.append(
            {
                "name": spec.name,
                "description": spec.description,
                "risk_level": risk,
                "allowed": allowed,
                "requires_approval": req_approval,
                "timeout_seconds": spec.timeout_seconds,
                "input_schema": spec.input_schema,
            }
        )
    pending_approvals = db.query(AIApproval).filter(AIApproval.status == "pending").count()
    return {
        "slash_commands": SLASH_COMMANDS,
        "tools": tools,
        "pending_approvals": pending_approvals,
    }


# ---------------------------------------------------------------------------
# Providers & Models
# ---------------------------------------------------------------------------

class ProviderIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    provider_type: str = Field(default="ollama")
    base_url: str = Field(..., min_length=8, max_length=512)
    api_key: Optional[str] = None
    is_enabled: bool = True
    is_default: bool = False
    timeout_seconds: int = Field(default=60, ge=5, le=300)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    context_limit: Optional[int] = Field(default=None, ge=256, le=200000)


class ProviderUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    base_url: Optional[str] = Field(default=None, min_length=8, max_length=512)
    api_key: Optional[str] = None
    clear_api_key: bool = False
    is_enabled: Optional[bool] = None
    is_default: Optional[bool] = None
    timeout_seconds: Optional[int] = Field(default=None, ge=5, le=300)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    context_limit: Optional[int] = Field(default=None, ge=256, le=200000)


@router.get("/providers")
def list_providers(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    seed_ai_command_center(db)
    rows = db.query(AIProvider).order_by(AIProvider.is_default.desc(), AIProvider.id.asc()).all()
    return [_serialize_provider(p) for p in rows]


@router.post("/providers", status_code=status.HTTP_201_CREATED)
def create_provider(
    payload: ProviderIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if payload.provider_type not in SUPPORTED_PROVIDER_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported provider_type. Allowed: {sorted(SUPPORTED_PROVIDER_TYPES)}")
    if db.query(AIProvider).filter(AIProvider.name == payload.name.strip()).first():
        raise HTTPException(status_code=409, detail="Provider name already exists")

    enc_key = None
    if payload.api_key and payload.api_key.strip():
        try:
            enc_key = encrypt_secret(payload.api_key.strip())
        except CredentialEncryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    if payload.is_default:
        db.query(AIProvider).update({"is_default": False}, synchronize_session=False)

    prov = AIProvider(
        name=payload.name.strip(),
        provider_type=payload.provider_type,
        base_url=payload.base_url.strip().rstrip("/"),
        encrypted_api_key=enc_key,
        is_local=is_local_url(payload.base_url) if payload.provider_type in {"ollama", "openai_compatible"} else False,
        is_enabled=payload.is_enabled,
        is_default=payload.is_default,
        timeout_seconds=payload.timeout_seconds,
        temperature=payload.temperature,
        context_limit=payload.context_limit,
        created_by=admin.id,
    )
    db.add(prov)
    db.flush()
    _audit(db, admin.id, "AI_PROVIDER_CREATED", prov.name, f"type={prov.provider_type} local={prov.is_local}")
    db.commit()
    db.refresh(prov)
    return _serialize_provider(prov)


@router.patch("/providers/{provider_id}")
def update_provider(
    provider_id: int,
    payload: ProviderUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prov = db.query(AIProvider).filter(AIProvider.id == provider_id).first()
    if not prov:
        raise HTTPException(status_code=404, detail="AI provider not found")
    if payload.name is not None:
        prov.name = payload.name.strip()
    if payload.base_url is not None:
        prov.base_url = payload.base_url.strip().rstrip("/")
        if prov.provider_type in {"ollama", "openai_compatible"}:
            prov.is_local = is_local_url(prov.base_url)
    if payload.clear_api_key:
        prov.encrypted_api_key = None
    elif payload.api_key and payload.api_key.strip():
        try:
            prov.encrypted_api_key = encrypt_secret(payload.api_key.strip())
        except CredentialEncryptionError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
    if payload.is_enabled is not None:
        prov.is_enabled = payload.is_enabled
    if payload.is_default is True:
        db.query(AIProvider).filter(AIProvider.id != prov.id).update({"is_default": False}, synchronize_session=False)
        prov.is_default = True
    elif payload.is_default is False:
        prov.is_default = False
    if payload.timeout_seconds is not None:
        prov.timeout_seconds = payload.timeout_seconds
    if payload.temperature is not None:
        prov.temperature = payload.temperature
    if payload.context_limit is not None:
        prov.context_limit = payload.context_limit

    _audit(db, admin.id, "AI_PROVIDER_UPDATED", prov.name, f"enabled={prov.is_enabled} default={prov.is_default}")
    db.commit()
    db.refresh(prov)
    return _serialize_provider(prov)


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prov = db.query(AIProvider).filter(AIProvider.id == provider_id).first()
    if not prov:
        raise HTTPException(status_code=404, detail="AI provider not found")
    _audit(db, admin.id, "AI_PROVIDER_DELETED", prov.name, f"id={prov.id}")
    db.delete(prov)
    db.commit()


@router.post("/providers/{provider_id}/test")
async def test_and_sync_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    prov = db.query(AIProvider).filter(AIProvider.id == provider_id).first()
    if not prov:
        raise HTTPException(status_code=404, detail="AI provider not found")
    res = await test_provider_connection(prov)
    now = datetime.now(timezone.utc)
    prov.health_status = res["health_status"]
    prov.last_error = res["error"]
    prov.last_checked_at = now
    if res["ok"] and res["models"]:
        existing = {m.model_name for m in prov.models}
        for mname in res["models"]:
            if mname not in existing:
                db.add(AIModel(provider_id=prov.id, model_name=mname, display_name=mname, is_default=len(existing) == 0))
                existing.add(mname)
    _audit(db, admin.id, "AI_PROVIDER_TESTED", prov.name, f"ok={res['ok']} models={res['model_count']}")
    db.commit()
    db.refresh(prov)
    return {"test": res, "provider": _serialize_provider(prov)}


# ---------------------------------------------------------------------------
# Agents & Skills
# ---------------------------------------------------------------------------

class AgentIn(BaseModel):
    slug: str = Field(..., min_length=2, max_length=64, pattern="^[a-z0-9-]+$")
    name: str = Field(..., min_length=2, max_length=128)
    description: Optional[str] = None
    system_instructions: str = Field(..., min_length=5, max_length=8000)
    provider_id: Optional[int] = None
    model_name: Optional[str] = None
    enabled_tools: List[str] = Field(default_factory=list)
    permission_profile: str = Field(default="read_only", pattern="^(read_only|low_risk|operator|admin)$")
    skill_slugs: List[str] = Field(default_factory=list)
    is_enabled: bool = True


class AgentUpdateIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=128)
    description: Optional[str] = None
    system_instructions: Optional[str] = Field(default=None, min_length=5, max_length=8000)
    provider_id: Optional[int] = None
    model_name: Optional[str] = None
    enabled_tools: Optional[List[str]] = None
    permission_profile: Optional[str] = Field(default=None, pattern="^(read_only|low_risk|operator|admin)$")
    skill_slugs: Optional[List[str]] = None
    is_enabled: Optional[bool] = None


@router.get("/agents")
def list_agents(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    seed_ai_command_center(db)
    rows = db.query(AIAgent).order_by(AIAgent.is_builtin.desc(), AIAgent.name.asc()).all()
    return [_serialize_agent(a) for a in rows]


@router.post("/agents", status_code=status.HTTP_201_CREATED)
def create_agent(
    payload: AgentIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if db.query(AIAgent).filter(AIAgent.slug == payload.slug).first():
        raise HTTPException(status_code=409, detail="Agent slug already exists")
    invalid_tools = [t for t in payload.enabled_tools if t not in TOOL_REGISTRY]
    if invalid_tools:
        raise HTTPException(status_code=400, detail=f"Unknown tools: {invalid_tools}")
    agent = AIAgent(
        slug=payload.slug,
        name=payload.name.strip(),
        description=payload.description,
        system_instructions=payload.system_instructions,
        provider_id=payload.provider_id,
        model_name=payload.model_name,
        enabled_tools_json=json.dumps(payload.enabled_tools),
        permission_profile=payload.permission_profile,
        skill_slugs_json=json.dumps(payload.skill_slugs),
        is_builtin=False,
        is_enabled=payload.is_enabled,
        created_by=admin.id,
    )
    db.add(agent)
    _audit(db, admin.id, "AI_AGENT_CREATED", agent.slug, f"tools={len(payload.enabled_tools)}")
    db.commit()
    db.refresh(agent)
    return _serialize_agent(agent)


@router.patch("/agents/{agent_id}")
def update_agent(
    agent_id: int,
    payload: AgentUpdateIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    agent = db.query(AIAgent).filter(AIAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="AI agent not found")
    if payload.enabled_tools is not None:
        invalid_tools = [t for t in payload.enabled_tools if t not in TOOL_REGISTRY]
        if invalid_tools:
            raise HTTPException(status_code=400, detail=f"Unknown tools: {invalid_tools}")
        agent.enabled_tools_json = json.dumps(payload.enabled_tools)
    if payload.name is not None:
        agent.name = payload.name.strip()
    if payload.description is not None:
        agent.description = payload.description
    if payload.system_instructions is not None:
        agent.system_instructions = payload.system_instructions
    if payload.provider_id is not None:
        agent.provider_id = payload.provider_id
    if payload.model_name is not None:
        agent.model_name = payload.model_name
    if payload.permission_profile is not None:
        agent.permission_profile = payload.permission_profile
    if payload.skill_slugs is not None:
        agent.skill_slugs_json = json.dumps(payload.skill_slugs)
    if payload.is_enabled is not None:
        agent.is_enabled = payload.is_enabled

    _audit(db, admin.id, "AI_AGENT_UPDATED", agent.slug, f"enabled={agent.is_enabled}")
    db.commit()
    db.refresh(agent)
    return _serialize_agent(agent)


@router.delete("/agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    agent = db.query(AIAgent).filter(AIAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="AI agent not found")
    if agent.is_builtin:
        raise HTTPException(status_code=400, detail="Built-in agents cannot be deleted (disable instead).")
    _audit(db, admin.id, "AI_AGENT_DELETED", agent.slug, f"id={agent.id}")
    db.delete(agent)
    db.commit()


@router.get("/skills")
def list_skills(db: Session = Depends(get_db), user: User = Depends(require_viewer)):
    seed_ai_command_center(db)
    rows = db.query(AISkill).order_by(AISkill.name.asc()).all()
    out = []
    for s in rows:
        allowed_roles = json.loads(s.allowed_roles_json or "[]")
        if user.role == "administrator" or user.role in allowed_roles:
            out.append(
                {
                    "slug": s.slug,
                    "name": s.name,
                    "description": s.description,
                    "allowed_roles": allowed_roles,
                }
            )
    return out


# ---------------------------------------------------------------------------
# Sessions & Messages
# ---------------------------------------------------------------------------

class SessionIn(BaseModel):
    title: Optional[str] = Field(default="New conversation", max_length=255)
    agent_id: Optional[int] = None
    provider_id: Optional[int] = None
    model_name: Optional[str] = None
    host_id: Optional[int] = None


class SessionUpdateIn(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    agent_id: Optional[int] = None
    provider_id: Optional[int] = None
    model_name: Optional[str] = None
    host_id: Optional[int] = None
    clear_host: bool = False
    is_archived: Optional[bool] = None


@router.get("/sessions")
def list_sessions(
    search: Optional[str] = Query(default=None),
    include_archived: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    q = db.query(AISession)
    if user.role != "administrator":
        q = q.filter(AISession.user_id == user.id)
    if not include_archived:
        q = q.filter(AISession.is_archived.is_(False))
    if search and search.strip():
        q = q.filter(AISession.title.ilike(f"%{search.strip()}%"))
    return [_serialize_session(s) for s in q.order_by(AISession.updated_at.desc(), AISession.id.desc()).limit(100).all()]


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_session(
    payload: SessionIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    seed_ai_command_center(db)
    agent_id = payload.agent_id
    if agent_id is None:
        default_agent = db.query(AIAgent).filter(AIAgent.slug == "sysadmin").first()
        agent_id = default_agent.id if default_agent else None
    sess = AISession(
        session_uuid=str(uuid.uuid4()),
        title=(payload.title or "New conversation").strip(),
        user_id=user.id,
        agent_id=agent_id,
        provider_id=payload.provider_id,
        model_name=payload.model_name,
        host_id=payload.host_id,
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return _serialize_session(sess)


@router.get("/sessions/{session_uuid}")
def get_session_detail(
    session_uuid: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    sess = _get_owned_session(db, session_uuid, user)
    approvals = {
        a.tool_call_id: {
            "id": a.id,
            "status": a.status,
            "summary": a.summary,
            "target_hosts": a.target_hosts,
            "risk_level": a.risk_level,
            "review_note": a.review_note,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in db.query(AIApproval).filter(AIApproval.session_id == sess.id).all()
    }
    return {
        "session": _serialize_session(sess),
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "plan_summary": m.plan_summary,
                "slash_command": m.slash_command,
                "status": m.status,
                "model_name": m.model_name,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in sess.messages
        ],
        "tool_calls": [
            {
                "id": tc.id,
                "message_id": tc.message_id,
                "tool_name": tc.tool_name,
                "risk_level": tc.risk_level,
                "arguments": json.loads(tc.arguments_json or "{}"),
                "result": json.loads(tc.result_json) if tc.result_json else None,
                "status": tc.status,
                "error_message": tc.error_message,
                "duration_ms": tc.duration_ms,
                "approval": approvals.get(tc.id),
                "created_at": tc.created_at.isoformat() if tc.created_at else None,
            }
            for tc in sess.tool_calls
        ],
    }


@router.patch("/sessions/{session_uuid}")
def update_session(
    session_uuid: str,
    payload: SessionUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    sess = _get_owned_session(db, session_uuid, user)
    if payload.title is not None:
        sess.title = payload.title.strip()
    if payload.agent_id is not None:
        sess.agent_id = payload.agent_id
    if payload.provider_id is not None:
        sess.provider_id = payload.provider_id
    if payload.model_name is not None:
        sess.model_name = payload.model_name
    if payload.clear_host:
        sess.host_id = None
    elif payload.host_id is not None:
        sess.host_id = payload.host_id
    if payload.is_archived is not None:
        sess.is_archived = payload.is_archived
    db.commit()
    db.refresh(sess)
    return _serialize_session(sess)


@router.delete("/sessions/{session_uuid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_uuid: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    sess = _get_owned_session(db, session_uuid, user)
    db.delete(sess)
    db.commit()


@router.get("/sessions/{session_uuid}/export")
def export_session(
    session_uuid: str,
    fmt: str = Query(default="markdown", pattern="^(markdown|json)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    sess = _get_owned_session(db, session_uuid, user)
    if fmt == "json":
        return JSONResponse(
            content={
                "session": _serialize_session(sess),
                "messages": [
                    {"role": m.role, "content": m.content, "created_at": m.created_at.isoformat() if m.created_at else None}
                    for m in sess.messages
                ],
            }
        )
    lines = [f"# {sess.title}", ""]
    for m in sess.messages:
        lines.append(f"## {m.role.upper()}")
        lines.append(m.content)
        lines.append("")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown")


# ---------------------------------------------------------------------------
# Streaming Chat & Tool Execution Lifecycle (SSE)
# ---------------------------------------------------------------------------

class StreamChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)


class ProposeToolIn(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    summary: Optional[str] = None


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/sessions/{session_uuid}/stream")
async def stream_session_chat(
    session_uuid: str,
    payload: StreamChatIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    sess = _get_owned_session(db, session_uuid, user)
    agent = db.query(AIAgent).filter(AIAgent.id == sess.agent_id).first() if sess.agent_id else None
    provider, model_name = _resolve_provider_and_model(db, sess, agent)

    slash_cmd, clean_prompt = parse_slash_command(payload.message)
    safe_user_content = redact_secrets(payload.message)

    user_msg = AIMessage(
        session_id=sess.id,
        role="user",
        content=safe_user_content,
        slash_command=slash_cmd,
        status="completed",
    )
    db.add(user_msg)
    if sess.title == "New conversation":
        sess.title = safe_user_content[:60].strip() or "New conversation"
    sess.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user_msg)

    plan_text, proposed_tools = select_plan_and_tools(
        prompt=clean_prompt or payload.message,
        slash_cmd=slash_cmd,
        agent=agent,
        host_id=sess.host_id,
    )

    # Capture primitives before streaming generator runs
    sess_id = sess.id
    user_id = user.id
    agent_slug = agent.slug if agent else "sysadmin"
    provider_id = provider.id

    async def event_stream():
        stream_db = SessionLocal()
        started = time.monotonic()
        assistant_content_parts: List[str] = []
        tool_evidence: List[Dict[str, Any]] = []
        try:
            yield _sse("plan", {"plan": plan_text, "slash_command": slash_cmd, "proposed_tools": [t for t, _ in proposed_tools]})

            s_obj = stream_db.get(AISession, sess_id)
            u_obj = stream_db.get(User, user_id)
            a_obj = stream_db.get(AIAgent, agent.id) if agent else None
            p_obj = stream_db.get(AIProvider, provider_id)

            assistant_msg = AIMessage(
                session_id=sess_id,
                role="assistant",
                content="",
                plan_summary=plan_text,
                slash_command=slash_cmd,
                status="streaming",
                model_name=model_name,
            )
            stream_db.add(assistant_msg)
            stream_db.commit()
            stream_db.refresh(assistant_msg)

            # Execute allowed read-only/low-risk tools; queue approvals for restricted tools
            for tool_name, tool_args in proposed_tools:
                allowed, req_approval, risk = check_tool_permission(stream_db, u_obj, tool_name)
                if not allowed:
                    continue
                tc = AIToolCall(
                    session_id=sess_id,
                    message_id=assistant_msg.id,
                    tool_name=tool_name,
                    risk_level=risk,
                    arguments_json=json.dumps(tool_args),
                    status="pending_approval" if req_approval else "running",
                )
                stream_db.add(tc)
                stream_db.commit()
                stream_db.refresh(tc)

                if req_approval:
                    appr = AIApproval(
                        tool_call_id=tc.id,
                        session_id=sess_id,
                        requested_by_id=user_id,
                        risk_level=risk,
                        summary=f"Execute tool '{tool_name}'",
                        target_hosts=json.dumps(tool_args.get("host_ids") or []),
                        status="pending",
                    )
                    stream_db.add(appr)
                    stream_db.commit()
                    yield _sse("approval_required", {"tool_call_id": tc.id, "approval_id": appr.id, "tool_name": tool_name, "arguments": tool_args, "risk_level": risk})
                    continue

                t_status, t_res, t_err, t_ms = await execute_tool_with_timeout(stream_db, u_obj, tool_name, tool_args)
                tc.status = t_status
                tc.result_json = json.dumps(t_res) if t_res is not None else None
                tc.error_message = t_err
                tc.duration_ms = t_ms
                tc.completed_at = datetime.now(timezone.utc)
                stream_db.commit()

                ev = {"tool_call_id": tc.id, "tool_name": tool_name, "status": t_status, "result": t_res, "error": t_err, "duration_ms": t_ms}
                tool_evidence.append(ev)
                yield _sse("tool_call", ev)

            sys_prompt = build_system_prompt(stream_db, user=u_obj, agent=a_obj, session=s_obj, tool_evidence=tool_evidence)
            history = [
                {"role": m.role, "content": m.content}
                for m in s_obj.messages[-16:]
                if m.id != assistant_msg.id and m.role in {"user", "assistant"} and m.content
            ]

            disconnected = False
            async for token in stream_provider_chat(p_obj, model_name, history, system_prompt=sys_prompt):
                if await request.is_disconnected():
                    disconnected = True
                    break
                assistant_content_parts.append(token)
                yield _sse("token", {"text": token})

            final_text = "".join(assistant_content_parts)
            assistant_msg.content = final_text
            assistant_msg.status = "stopped" if disconnected else "completed"
            s_obj.updated_at = datetime.now(timezone.utc)
            dur_ms = int((time.monotonic() - started) * 1000)
            stream_db.add(
                AIUsageLog(
                    session_id=sess_id,
                    user_id=user_id,
                    provider_id=provider_id,
                    model_name=model_name,
                    agent_slug=agent_slug,
                    prompt_chars=len(safe_user_content),
                    completion_chars=len(final_text),
                    duration_ms=dur_ms,
                    status=assistant_msg.status,
                )
            )
            stream_db.commit()
            yield _sse("done", {"message_id": assistant_msg.id, "status": assistant_msg.status, "duration_ms": dur_ms})
        except Exception as exc:
            stream_db.rollback()
            safe_err = redact_secrets(f"{type(exc).__name__}: {str(exc)}")[:400]
            yield _sse("error", {"detail": safe_err})
        finally:
            stream_db.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/sessions/{session_uuid}/tools/execute")
async def request_or_execute_tool(
    session_uuid: str,
    payload: ProposeToolIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_operator),
):
    sess = _get_owned_session(db, session_uuid, user)
    allowed, req_approval, risk = check_tool_permission(db, user, payload.tool_name)
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Tool '{payload.tool_name}' is not permitted for role '{user.role}'.")

    tc = AIToolCall(
        session_id=sess.id,
        tool_name=payload.tool_name,
        risk_level=risk,
        arguments_json=json.dumps(payload.arguments),
        status="pending_approval" if req_approval else "running",
    )
    db.add(tc)
    db.flush()

    if req_approval:
        target_hosts = json.dumps(payload.arguments.get("host_ids") or [])
        appr = AIApproval(
            tool_call_id=tc.id,
            session_id=sess.id,
            requested_by_id=user.id,
            risk_level=risk,
            summary=payload.summary or f"Execute {payload.tool_name}",
            target_hosts=target_hosts,
            status="pending",
        )
        db.add(appr)
        _audit(db, user.id, "AI_APPROVAL_REQUESTED", payload.tool_name, f"session={sess.session_uuid} args={json.dumps(payload.arguments)[:300]}")
        db.commit()
        return {"status": "pending_approval", "tool_call_id": tc.id, "approval_id": appr.id, "risk_level": risk}

    status_str, result, err, dur_ms = await execute_tool_with_timeout(db, user, payload.tool_name, payload.arguments)
    tc.status = status_str
    tc.result_json = json.dumps(result) if result is not None else None
    tc.error_message = err
    tc.duration_ms = dur_ms
    tc.completed_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": status_str, "tool_call_id": tc.id, "result": result, "error": err, "duration_ms": dur_ms}


# ---------------------------------------------------------------------------
# Approvals Queue
# ---------------------------------------------------------------------------

class ApprovalDecisionIn(BaseModel):
    review_note: Optional[str] = Field(default=None, max_length=500)


@router.get("/approvals")
def list_approvals(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(require_viewer),
):
    q = db.query(AIApproval)
    if user.role != "administrator":
        q = q.filter(AIApproval.requested_by_id == user.id)
    if status_filter:
        q = q.filter(AIApproval.status == status_filter)
    rows = q.order_by(AIApproval.id.desc()).limit(100).all()
    tc_map = {
        tc.id: tc
        for tc in db.query(AIToolCall).filter(AIToolCall.id.in_([r.tool_call_id for r in rows])).all()
    } if rows else {}
    return [
        {
            "id": a.id,
            "tool_call_id": a.tool_call_id,
            "session_id": a.session_id,
            "tool_name": tc_map[a.tool_call_id].tool_name if a.tool_call_id in tc_map else None,
            "arguments": json.loads(tc_map[a.tool_call_id].arguments_json or "{}") if a.tool_call_id in tc_map else {},
            "risk_level": a.risk_level,
            "summary": a.summary,
            "target_hosts": a.target_hosts,
            "status": a.status,
            "review_note": a.review_note,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
        }
        for a in rows
    ]


@router.post("/approvals/{approval_id}/approve")
async def approve_ai_action(
    approval_id: int,
    payload: ApprovalDecisionIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    appr = db.query(AIApproval).filter(AIApproval.id == approval_id).first()
    if not appr:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if appr.status != "pending":
        raise HTTPException(status_code=400, detail=f"Approval is already '{appr.status}'")
    tc = db.get(AIToolCall, appr.tool_call_id)
    if not tc:
        raise HTTPException(status_code=404, detail="Associated tool call not found")

    now = datetime.now(timezone.utc)
    appr.status = "approved"
    appr.reviewed_by_id = admin.id
    appr.review_note = payload.review_note
    appr.reviewed_at = now
    tc.status = "running"
    db.commit()

    args = json.loads(tc.arguments_json or "{}")
    status_str, result, err, dur_ms = await execute_tool_with_timeout(db, admin, tc.tool_name, args)
    tc.status = status_str
    tc.result_json = json.dumps(result) if result is not None else None
    tc.error_message = err
    tc.duration_ms = dur_ms
    tc.completed_at = datetime.now(timezone.utc)
    _audit(db, admin.id, "AI_APPROVAL_APPROVED", tc.tool_name, f"approval={appr.id} status={status_str}")
    db.commit()
    return {"approval_id": appr.id, "status": "approved", "tool_status": status_str, "result": result, "error": err}


@router.post("/approvals/{approval_id}/reject")
def reject_ai_action(
    approval_id: int,
    payload: ApprovalDecisionIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    appr = db.query(AIApproval).filter(AIApproval.id == approval_id).first()
    if not appr:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if appr.status != "pending":
        raise HTTPException(status_code=400, detail=f"Approval is already '{appr.status}'")
    tc = db.get(AIToolCall, appr.tool_call_id)
    now = datetime.now(timezone.utc)
    appr.status = "rejected"
    appr.reviewed_by_id = admin.id
    appr.review_note = payload.review_note
    appr.reviewed_at = now
    if tc:
        tc.status = "rejected"
        tc.completed_at = now
    _audit(db, admin.id, "AI_APPROVAL_REJECTED", tc.tool_name if tc else str(appr.id), f"note={payload.review_note or ''}")
    db.commit()
    return {"approval_id": appr.id, "status": "rejected"}


@router.get("/usage")
def get_usage_summary(db: Session = Depends(get_db), _: User = Depends(require_viewer)):
    rows = db.query(AIUsageLog).order_by(AIUsageLog.id.desc()).limit(100).all()
    return {
        "total_calls": len(rows),
        "total_prompt_chars": sum(r.prompt_chars for r in rows),
        "total_completion_chars": sum(r.completion_chars for r in rows),
        "recent": [
            {
                "id": r.id,
                "agent_slug": r.agent_slug,
                "model_name": r.model_name,
                "status": r.status,
                "duration_ms": r.duration_ms,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows[:20]
        ],
    }
