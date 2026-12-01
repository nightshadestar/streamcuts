"""The single-user manual publishing dashboard."""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import unquote
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import channels, config, instance
from ..errors import SharkyClipsError
from ..project import read_json_shared, write_json_atomic
from ..stream_pipeline import process, vod_source
from ..stream_render import VIDEO_EXTENSIONS
from .auth import LanGuard, router as auth_router
from .jobs import ACTIVE, Job, JobManager

os.environ.setdefault("SHARKYCLIPS_HOME", str(Path.home() / ".streamcuts"))
QUEUE_LOCK = threading.RLock()
WAKE = threading.Event()
ROOT = config.config_dir()
LOG = logging.getLogger(__name__)
MAX_UPLOAD = 60 * 1024**3


class Template(BaseModel):
    background: str = Field("", max_length=1000)
    banner: str = Field("", max_length=1000)
    top: int = Field(60, ge=25, le=75)
    source_fit: Literal["cover", "contain"] = "cover"
    source_x: int = Field(50, ge=0, le=100)
    source_y: int = Field(50, ge=0, le=100)
    background_fit: Literal["cover", "contain"] = "cover"
    caption_y: int = Field(57, ge=12, le=88)
    caption_size: int = Field(75, ge=40, le=110)
    style: Literal["bold", "karaoke", "clean", "minimal", "pop"] = "bold"
    color: str = Field("#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")


class Input(BaseModel):
    kind: Literal["url", "file"]
    source: str = Field(min_length=1, max_length=1500)


class ChannelInput(BaseModel):
    source: str = Field(min_length=1, max_length=250)
    platform: Literal["kick", "youtube", "twitch"]


def folder_for(job_id: str) -> Path:
    return ROOT / "results" / job_id


def local_path(value: str) -> Path:
    value = value.strip().strip('"')
    if value.startswith(("\\\\", "//")):
        raise SharkyClipsError("Укажите путь к локальному диску компьютера, на котором запущена программа.")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise SharkyClipsError("Укажите полный путь на компьютере, на котором запущена программа.")
    return path.resolve()


def template_path() -> Path:
    return ROOT / "stream-template.json"


def current_template(required: bool = False) -> dict:
    tpl = Template.model_validate(read_json_shared(template_path(), {}) or {}).model_dump()
    if required:
        if not tpl["background"]:
            raise SharkyClipsError("Сохраните папку с видео для нижней части в разделе «Шаблон».")
        if not Path(tpl["background"]).is_dir():
            raise SharkyClipsError("Папка фонов недоступна на компьютере обработки.")
        if tpl["banner"] and not Path(tpl["banner"]).is_file():
            raise SharkyClipsError("PNG-баннер недоступен на компьютере обработки.")
    return tpl


def submit(params: dict, *, job_id: str | None = None, attempt: int = 1) -> Job:
    def run(job: Job):
        folder = folder_for(job.id)
        manifest = folder / "result.json"
        if manifest.is_file() and (folder / "clip.mp4").is_file():
            return read_json_shared(manifest)
        result = process(params, folder, job.id,
                         lambda stage, progress=None: jobs.update(job, stage=stage, progress=progress))
        write_json_atomic(manifest, result)
        return result

    return jobs.submit("stream_clip", "gpu", None, params, run, key=params.get("vod"),
                       job_id=job_id, attempt=attempt, persist=True)


def find_vod(key: str) -> Job | None:
    matching = [job for job in jobs.jobs() if job.params.get("vod") == key]
    return max(matching, key=lambda job: job.created, default=None)


def bind_vod(rec: dict, job: Job) -> None:
    status = "clipping" if job.status in ACTIVE else job.status
    rec.update(status=status, stream_job=job.id, stream_error=(job.error or {}).get("message"))


def from_channel(data: dict, now: float) -> None:
    while pending := channels.next_waiting(data, now):
        key, rec = pending
        known = find_vod(key)
        if known:
            bind_vod(rec, known)
            channels.save(data)
            continue
        try:
            tpl = current_template(required=True)
        except SharkyClipsError:
            return  # the intended VOD remains queued until a valid template is saved
        if not channels.disk_ok(rec.get("duration"), config.workspace_dir())[0]:
            rec.update(status="waiting_disk", note="Мало места на диске для скачивания VOD.")
            channels.save(data)
            return
        try:
            _, source = vod_source(rec.get("url") or "")
        except SharkyClipsError as exc:
            rec.update(status="error", stream_error=exc.message)
            channels.save(data)
            continue
        job = submit({"kind": "url", "source": source, "vod": key, "expected": rec.get("duration"),
                      "title": rec.get("title"), "template": tpl})
        bind_vod(rec, job)
        channels.save(data)


def finish(job: Job) -> None:
    key = job.params.get("vod")
    if not key:
        return
    with QUEUE_LOCK:
        data = channels.load()
        rec = data["vods"].get(key)
        if rec and rec.get("stream_job") == job.id:
            bind_vod(rec, job)
            channels.save(data)


def monitor(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            with QUEUE_LOCK:
                data = channels.load()
                now = time.time()
                for ch in channels.due(data, now):
                    channels.poll(data, ch, now)
                    channels.save(data)
                from_channel(data, now)
        except Exception:
            LOG.exception("Ошибка проверки каналов")
        if stop.is_set():
            return
        WAKE.wait(30)
        WAKE.clear()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global jobs
    lock = instance.acquire()
    if lock is None:
        raise RuntimeError("Программа уже запущена с этой папкой настроек.")
    stop = threading.Event()
    worker = None
    try:
        changes = {}
        if not config.get("workspace_dir"):
            changes["workspace_dir"] = str(ROOT / "projects")
            changes["channel_min_minutes"] = 0
        if url := os.environ.get("STREAM_OLLAMA_URL"):
            changes["ollama_url"] = url
        if model := os.environ.get("STREAM_OLLAMA_MODEL"):
            changes["llm_model"] = model
            changes["llm_fallback_model"] = model
        if changes:
            config.update(**changes)
        config.workspace_dir().mkdir(parents=True, exist_ok=True)
        jobs = JobManager(ROOT / "stream-queue.json")
        jobs.on_finished.append(finish)
        with QUEUE_LOCK:
            jobs.restore(lambda saved: submit(saved["params"], job_id=saved["id"], attempt=saved["attempt"]))
            data = channels.load()
            for key, rec in data["vods"].items():
                job = find_vod(key)
                if job:
                    bind_vod(rec, job)
            channels.save(data)
        worker = threading.Thread(target=monitor, args=(stop,), name="streamcuts-channels", daemon=True)
        worker.start()
        yield
    finally:
        stop.set()
        WAKE.set()
        if worker:
            await run_in_threadpool(worker.join, 1)
        instance.release(lock)


app = FastAPI(title="Стримкат", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(LanGuard)
app.include_router(auth_router)


@app.middleware("http")
async def check_origin(request: Request, call_next):
    # The dashboard can read operator-supplied local paths. Reject public Host names and cross-origin writes.
    host = request.url.hostname
    try:
        addr = ipaddress.ip_address(host or "")
        local = addr.is_private or addr.is_loopback
    except ValueError:
        local = host == "localhost"
    if not local or (request.method not in {"GET", "HEAD"} and
                     request.headers.get("origin") not in (None, f"{request.url.scheme}://{request.url.netloc}")):
        return JSONResponse({"error": "Откройте программу по локальному IP-адресу или localhost."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(SharkyClipsError)
async def friendly_error(_request, exc):
    return JSONResponse({"error": exc.message, "hint": exc.hint}, status_code=400)


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("stream.html"), media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-store"})


@app.get("/api/stream")
def state():
    data = channels.load()
    return {"template": current_template(), "jobs": jobs.list(), "channels": list(data["channels"].values()),
            "pending": [{"title": v.get("title") or k, "status": v.get("status"),
                         "note": v.get("stream_error") or (v.get("note") if v.get("status") == "waiting_disk" else "")}
                        for k, v in data["vods"].items()
                        if v.get("status") in {"queued", "waiting_disk", "error"} and not v.get("stream_job")][-20:]}


@app.put("/api/stream/template")
def save_template(body: Template):
    tpl = body.model_dump()
    for name in ("background", "banner"):
        if tpl[name]:
            value = local_path(tpl[name])
            if name == "background" and not value.is_dir():
                raise SharkyClipsError("Папка фонов не найдена на компьютере обработки.")
            if name == "banner" and (value.suffix.lower() != ".png" or not value.is_file()):
                raise SharkyClipsError("Укажите существующий PNG на компьютере обработки.")
            tpl[name] = str(value)
    with QUEUE_LOCK:
        write_json_atomic(template_path(), tpl)
    WAKE.set()
    return tpl


@app.post("/api/stream/jobs")
def create_job(body: Input):
    if body.kind == "file":
        path = local_path(body.source)
        if path.suffix.lower() not in VIDEO_EXTENSIONS or not path.is_file():
            raise SharkyClipsError("Видеофайл не найден на компьютере обработки.",
                                   "Для файла с ноутбука используйте «Загрузить с устройства».")
        return submit({"kind": "file", "source": str(path), "template": current_template(True)}).to_dict()
    key, source = vod_source(body.source)
    with QUEUE_LOCK:
        data = channels.load()
        previous = find_vod(key)
        if previous:
            return previous.to_dict()
        rec = data["vods"].get(key) or {}
        if rec.get("stream_job"):
            raise SharkyClipsError("Эта запись уже была добавлена в очередь.")
        job = submit({"kind": "url", "source": source, "vod": key, "template": current_template(True)})
        rec.update(platform=key.split(":")[0], vod_id=key.split(":")[1], url=source)
        bind_vod(rec, job)
        data["vods"][key] = rec
        channels.save(data)
        return job.to_dict()


@app.post("/api/stream/upload")
async def upload(request: Request):
    tpl = current_template(True)
    name = unquote(request.headers.get("x-file-name", "")).replace("\\", "/").rsplit("/", 1)[-1]
    ext = Path(name).suffix.lower()
    if ext not in VIDEO_EXTENSIONS:
        raise SharkyClipsError("Поддерживаются MP4, MOV, MKV, WEBM и M4V.")
    if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
        raise HTTPException(415, "Ожидается видеофайл.")
    folder = ROOT / "uploads" / uuid4().hex
    folder.mkdir(parents=True)
    file = folder / ("source" + ext)
    try:
        size = 0
        with file.open("xb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "Максимальный размер файла — 60 ГиБ.")
                await run_in_threadpool(target.write, chunk)
        if not size:
            raise SharkyClipsError("Файл пуст.")
        return submit({"kind": "file", "source": str(file), "title": Path(name).stem[:160],
                       "template": tpl}).to_dict()
    except BaseException:
        file.unlink(missing_ok=True)
        folder.rmdir()
        raise


@app.post("/api/stream/jobs/{job_id}/retry")
def retry(job_id: str):
    with QUEUE_LOCK:
        old = jobs.get(job_id)
        if not old or old.status != "error":
            raise HTTPException(409, "Повторить можно задание с ошибкой.")
        key = old.params.get("vod")
        if key and (newer := find_vod(key)) and newer.id != old.id:
            return newer.to_dict()
        if old.detail.get("replacement"):
            replacement = jobs.get(old.detail["replacement"])
            if replacement:
                return replacement.to_dict()
        job = submit({**old.params, "template": current_template(True)}, attempt=old.attempt + 1)
        jobs.update(old, detail={"replacement": job.id})
        if key:
            data = channels.load()
            rec = data["vods"].get(key)
            if rec:
                bind_vod(rec, job)
                channels.save(data)
        return job.to_dict()


@app.get("/api/stream/jobs/{job_id}/video")
def clip_file(job_id: str, download: bool = False):
    if not re.fullmatch(r"j[0-9]+", job_id):
        raise HTTPException(404)
    folder = folder_for(job_id)
    file = folder / "clip.mp4"
    if not (folder / "result.json").is_file() or not file.is_file():
        raise HTTPException(404, "Клип ещё не готов.")
    return FileResponse(file, media_type="video/mp4", filename=f"streamcut-{job_id}.mp4" if download else None)


@app.post("/api/stream/channels")
def add_channel(body: ChannelInput):
    info = channels.lookup(body.source, body.platform)
    with QUEUE_LOCK:
        data = channels.load()
        if info["id"] not in data["channels"]:
            data["channels"][info["id"]] = channels.new_channel(info, False, time.time(), yt_kinds="live")
            channels.save(data)
    WAKE.set()
    return {"id": info["id"]}


@app.post("/api/stream/channels/{channel_id}/check")
def check_channel(channel_id: str):
    with QUEUE_LOCK:
        data = channels.load()
        ch = data["channels"].get(channel_id)
        if not ch:
            raise HTTPException(404, "Канал не найден.")
        ch["next_check"] = time.time()
        channels.save(data)
    WAKE.set()
    return {"queued": True}


@app.delete("/api/stream/channels/{channel_id}")
def remove_channel(channel_id: str):
    with QUEUE_LOCK:
        data = channels.load()
        data["channels"].pop(channel_id, None)
        channels.save(data)
    return {"removed": True}
