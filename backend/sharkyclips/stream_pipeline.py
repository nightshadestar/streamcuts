"""SharkyClips VOD processing for the manual publishing workspace."""
from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import channels, config, llm
from .easy import post_text
from .errors import SharkyClipsError
from .project import read_json, write_json_atomic
from .stream_render import render
from .textutil import sentences

SIGNALS = {"chat": "реакции чата", "audio": "пик громкости", "laughter": "смех",
           "speech": "выразительная речь", "transcript": "реплика в расшифровке",
           "game": "игровое событие", "audio_events": "реакция в звуке"}
HEADLINES = {"chat_wild": "всплеск реакций чата", "big_laugh": "смех", "funny": "шутка",
             "scream": "резкая реакция", "hype_voice": "эмоциональная речь", "fail": "неудача в игре",
             "explanation": "связное объяснение", "big_reaction": "заметная реакция"}
STOP_WORDS = set("который которые поэтому потому просто очень сейчас ничего вообще когда тогда потом здесь "
                 "чтобы какой после можно будем будет такой своих нужно этого".split())


def vod_source(text: str) -> tuple[str, str]:
    text = text.strip()
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
        valid = parts.scheme == "https" and not parts.username and not parts.password and parts.port in (None, 443)
        path = parts.path.strip("/").split("/")
    except ValueError:
        valid, host, path = False, "", []
    if valid and host in {"youtube.com", "youtu.be"}:
        vid = path[0] if host == "youtu.be" else parse_qs(parts.query).get("v", [""])[0]
        if host == "youtube.com" and len(path) == 2 and path[0] in {"live", "shorts"}:
            vid = path[1]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            return f"youtube:{vid}", f"https://www.youtube.com/watch?v={vid}"
    if valid and host == "twitch.tv" and len(path) == 2 and path[0] == "videos" and path[1].isdigit():
        return f"twitch:{path[1]}", f"https://www.twitch.tv/videos/{path[1]}"
    if valid and host == "kick.com" and len(path) in (2, 3) and path[-2] in {"video", "videos"}:
        if re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", path[-1]):
            vid = path[-1].lower()
            slug = f"{path[0]}/" if len(path) == 3 and re.fullmatch(r"[A-Za-z0-9_-]+", path[0]) else ""
            return f"kick:{vid}", f"https://kick.com/{slug}{'videos' if slug else 'video'}/{vid}"
    raise SharkyClipsError("Вставьте HTTPS-ссылку на запись YouTube, Twitch или Kick.")


def fallback(transcript: dict, duration: float) -> dict:
    lines = sentences(transcript, 0, duration)
    if not lines:
        return {"id": "c01", "rank": 1, "start": 0.0, "end": min(30.0, duration), "text": "", "fallback": True}
    best = (0, 0, 0)
    tail = 0
    count = 0
    for head, line in enumerate(lines):
        while tail < len(lines) and lines[tail]["end"] - line["start"] <= 36:
            count += len(lines[tail]["text"].split())
            tail += 1
        if tail == head:
            tail += 1
            continue
        natural_start = (not head or lines[head - 1]["text"].endswith((".", "!", "?", "…"))
                         or line["start"] - lines[head - 1]["end"] > 0.9)
        if natural_start and count > best[0]:
            best = (count, head, tail - 1)
        count -= len(line["text"].split())
    _, head, tail = best
    start = max(0.0, lines[head]["start"] - 0.3)
    end = min(duration, lines[tail]["end"] + 0.5, start + 36)
    return {"id": "c01", "rank": 1, "start": start, "end": end,
            "text": " ".join(line["text"] for line in sentences(transcript, start, end)), "fallback": True}


def post(candidate: dict, transcript: dict) -> str:
    pub = candidate.get("publish") or {}
    text = " ".join(candidate.get("text", "").split())
    lines = [line["text"].strip() for line in sentences(transcript, candidate["start"], candidate["end"])]
    title = next(iter(pub.get("titles") or []), "") or (lines[0] if lines else text) or "Фрагмент стрима"
    title = title[:1].upper() + title[1:]
    if len(title) > 85:
        title = title[:82].rsplit(" ", 1)[0].rstrip(".,!?:") + "…"
    description = re.sub(r"(?<!\w)#[\w]+", "", pub.get("description") or "").strip()
    if not description:
        description = " ".join(lines[1:3] or lines[:1]) or text or "Короткий момент из записи стрима."
        if len(description) > 230:
            description = description[:227].rsplit(" ", 1)[0].rstrip(".,!?:") + "…"
    keywords = Counter(t for t in re.findall(r"[а-яёa-z]{5,}", text.casefold()) if t not in STOP_WORDS)
    tags = list(dict.fromkeys([*(pub.get("hashtags") or []), *(t for t, _ in keywords.most_common(3)),
                               "стрим", "нарезка"]))[:5]
    return post_text(title, description, tags)


def card(candidate: dict) -> dict:
    judge = candidate.get("llm") or {}
    score = (candidate.get("publish") or {}).get("viral_score")
    headline = HEADLINES.get((candidate.get("headline") or {}).get("code"))
    by_signal = sorted((candidate.get("signal_scores") or {}).items(), key=lambda p: -p[1])
    reason = judge.get("what_happens") or headline or next(
        (SIGNALS[s] for s, strength in by_signal if s in SIGNALS and strength >= 0.18), None)
    if candidate.get("marked"):
        reason = "Отметка стримера"
    return {"start": candidate["start"], "end": candidate["end"], "score": score,
            "weak": bool(candidate.get("fallback") or not candidate.get("text", "").strip()
                         or (score is not None and (score < 65 or judge.get("self_contained") is False))
                         or (score is None and candidate.get("hype_raw", 0) < 0.18)),
            "reason": reason or ("Наиболее связный доступный отрезок речи" if candidate.get("text")
                                 else "Момент из записи без распознанной речи")}


def process(params: dict, folder: Path, job_id: str, stage) -> dict:
    from .analyze import analyze_project
    from .highlights import run_highlights
    from .ingest import ingest
    from .transcribe import transcribe_project

    stage("importing")
    try:
        project = ingest(params["source"])
    except (OSError, SharkyClipsError) as exc:
        if params["kind"] == "url":
            raise SharkyClipsError(str(exc), "Если ссылка не скачивается, загрузите файл или укажите путь на ПК.") from exc
        raise
    meta = project.load_meta()
    duration = meta.get("duration") or 0
    if not meta.get("width") or duration < 0.25:
        raise SharkyClipsError("В записи нет пригодной видеодорожки.")
    if meta.get("download_incomplete") or not channels.verify(params.get("expected"), duration):
        raise SharkyClipsError("Скачана только часть записи.", "Повторите загрузку или используйте локальный файл.")

    stage("transcribing")
    transcribe_project(project, lang="ru", model=os.environ.get("STREAM_WHISPER_MODEL") or
                       config.get("transcribe_model") or "auto")
    transcript = project.load_transcript()
    stage("selecting")
    highlights = run_highlights(project, top=5, fetch_chat=params["kind"] == "url")
    candidates = highlights["candidates"]
    if not candidates:
        candidates = [fallback(transcript, duration)]
        highlights["candidates"] = candidates
        write_json_atomic(project.dir / "highlights.json", highlights)

    models = llm.installed_models() if config.get("llm_enabled") else []
    warning = ""
    if models and llm.choose_model() in models and any(c.get("text", "").strip() for c in candidates):
        stage("writing")
        try:
            analyze_project(project, out_lang="ru", ranks=[c["rank"] for c in candidates[:5]],
                            translate=False, refine=not candidates[0].get("fallback"))
            candidates = read_json(project.dir / "highlights.json")["candidates"]
        except (OSError, SharkyClipsError) as exc:
            warning = f"Текст из речи. Модель Ollama не завершила анализ: {exc}"
    else:
        warning = "Текст собран из речи. Локальная модель Ollama не подключена."
    candidates.sort(key=lambda c: (not c.get("marked"), not bool(c.get("text", "").strip()),
                                   (c.get("llm") or {}).get("self_contained") is False,
                                   -(c.get("publish") or {}).get("viral_score", 0), c["rank"]))
    best = candidates[0]
    if not warning and not (best.get("publish") or {}).get("titles"):
        warning = "Текст собран из речи. Ollama не подготовила заголовок для этого фрагмента."
    stage("rendering", 0)
    media = render(project, best, params["template"], folder / "clip.mp4", job_id,
                   lambda progress: stage("rendering", progress))
    return {"title": params.get("title") or meta["title"], "moments": [card(c) for c in candidates[:3]],
            "post": post(best, transcript), "warning": warning, **media}
