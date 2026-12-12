"""agent-service: voice assistant (LLM tool-calling agent with an offline rule-engine fallback)
+ pluggable speech providers."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from aasha_common.app_factory import create_app
from aasha_common.auth import CurrentUser, optional_user
from aasha_common.languages import as_dicts, validate_language

from .agent.memory import Memory
from .agent.runner import AgentRunner, TurnRequest
from .clients import IssueClient, ServiceError, close_pool, http_pool
from .providers.chat import build_chat_model
from .providers.speech import ProviderError, SpeechRegistry
from .rules import build_rules_graph
from .settings import get_settings

log = logging.getLogger(__name__)
settings = get_settings()
chat = build_chat_model(settings)
speech = SpeechRegistry(settings)
memory = Memory()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if chat:
        await memory.open(settings.database_url)
    app.state.runner = AgentRunner(chat, memory.saver, build_rules_graph())
    log.info("LLM: %s | memory: %s | STT: %s | TTS: %s",
             f"{chat.provider}:{chat.model}" if chat else "none (rule engine)", memory.kind,
             speech.options("stt"), speech.options("tts"))
    yield
    await memory.close()
    await close_pool()


async def issue_service_ready() -> None:
    r = await http_pool().get(f"{settings.issue_service_url}/ready", timeout=2)
    r.raise_for_status()


app = create_app(settings, title="Aasha agent-service", lifespan=lifespan,
                 ready_checks={"issue-service": issue_service_ready})


def get_runner(request: Request) -> AgentRunner:
    runner: AgentRunner | None = getattr(request.app.state, "runner", None)
    if runner is None:
        raise HTTPException(503, "Assistant is starting up, please retry")
    return runner
router = APIRouter(prefix="/api/agent")


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class _LangModel(BaseModel):
    language: str = "en"

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        return validate_language(v)


class TurnIn(_LangModel):
    text: str = Field(max_length=4000)
    session: dict = Field(default_factory=lambda: {"stage": "idle"})
    location: Location | None = None
    photo_url: str | None = None


class TurnOut(BaseModel):
    reply: str
    language: str
    intent: str
    engine: str
    session: dict
    ui: dict = {}


class TTSIn(_LangModel):
    text: str = Field(max_length=2000)
    provider: str | None = None


@router.get("/config")
async def config(runner: AgentRunner = Depends(get_runner)) -> dict:
    breaker = runner.breaker
    return {
        "llm": {"provider": chat.provider if chat else "none", "model": chat.model if chat else None,
                "available": runner.llm_ready, "memory": memory.kind,
                "last_error": breaker.last_error},
        "stt": {"default": speech.default("stt"), "options": speech.options("stt")},
        "tts": {"default": speech.default("tts"), "options": speech.options("tts")},
        "languages": as_dicts(),
    }


@router.post("/turn", response_model=TurnOut)
async def turn(body: TurnIn, user: CurrentUser | None = Depends(optional_user),
               runner: AgentRunner = Depends(get_runner)) -> TurnOut:
    issues = IssueClient(settings.issue_service_url, user.token if user else None)
    req = TurnRequest(text=body.text, language=body.language, session=body.session or {},
                      location=body.location.model_dump() if body.location else None, photo_url=body.photo_url)
    try:
        out = await runner.turn(req, user, issues)
    except ServiceError as exc:
        raise HTTPException(503, "Complaint service is unavailable, please retry") from exc
    return TurnOut(**out)


@router.post("/stt")
async def stt(audio: UploadFile = File(...), language: str = Form("en"), provider: str | None = Form(None)) -> dict:
    try:
        language = validate_language(language)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    name = provider or speech.default("stt")
    engine = speech.stt.get(name)
    if engine is None:
        raise HTTPException(400, f"Server speech-to-text '{name}' is not configured (key not set). "
                                 "Use the browser option or add the provider key.")
    data = await audio.read(15 * 1024 * 1024)
    try:
        text = await engine.transcribe(data, audio.content_type or "audio/wav", language)
    except ProviderError as exc:
        raise HTTPException(502, f"{name} transcription failed: {exc}") from exc
    return {"text": text, "provider": name}


@router.post("/tts")
async def tts(body: TTSIn) -> Response:
    name = body.provider or speech.default("tts")
    engine = speech.tts.get(name)
    if engine is None:
        raise HTTPException(400, f"Server text-to-speech '{name}' is not configured; use the browser voice")
    try:
        audio, mime = await engine.synthesize(body.text, body.language)
    except ProviderError as exc:
        raise HTTPException(502, f"{name} speech synthesis failed: {exc}") from exc
    return Response(content=audio, media_type=mime)


app.include_router(router)
