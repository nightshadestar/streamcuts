"""Compose a clip and an independent looping background with FFmpeg."""
from __future__ import annotations

from pathlib import Path

from . import audio, config
from .clips import ClipOptions, Geometry, build_ass, clip_words
from .errors import SharkyClipsError, require_tool
from .project import read_json_shared, replace_retry, write_json_atomic
from .render import run_ffmpeg

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


def background(template: dict, job_id: str) -> tuple[Path, float]:
    folder = Path(template["background"])
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS),
                   key=lambda p: p.name.casefold())
    if not files:
        raise SharkyClipsError("В папке фонов нет видео. Добавьте MP4, MOV, MKV, WEBM или M4V.")
    rotation = config.config_dir() / "stream-background.json"
    last = read_json_shared(rotation, {}) or {}
    previous = Path(last.get("file", ""))
    if last.get("job") == job_id and previous in files:
        return previous, float(last["offset"])
    index = (files.index(previous) + 1) % len(files) if previous in files else 0
    chosen = files[index]
    info = audio.probe(chosen)
    duration = info["duration"] or 0
    if not info["width"] or duration < 0.1:
        raise SharkyClipsError(f"Фон не содержит пригодной видеодорожки: {chosen.name}")
    phase = (float(last.get("phase", 0)) + 0.381966) % 1
    offset = round(phase * (duration - 0.08), 3)
    write_json_atomic(rotation, {"job": job_id, "file": str(chosen), "phase": phase, "offset": offset})
    return chosen, offset


def panel(index: int, height: int, mode: str, x: int, y: int, output: str) -> str:
    size = f"1080:{height}"
    if mode == "cover":
        resize = (f"scale={size}:force_original_aspect_ratio=increase:force_divisible_by=2,"
                  f"crop={size}:(iw-ow)*{x/100}:(ih-oh)*{y/100}")
    else:
        resize = (f"scale={size}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                  f"pad={size}:(ow-iw)/2:(oh-ih)/2")
    return (f"[{index}:v:0]settb=AVTB,setpts=PTS-STARTPTS,fps=30,"
            f"scale='max(2,trunc(iw*sar/2)*2)':ih,setsar=1,{resize},setsar=1,format=yuv420p[{output}]")


def render(project, clip: dict, template: dict, dest: Path, job_id: str, progress) -> dict:
    source = project.source_path
    if not source:
        raise SharkyClipsError("Исходный файл пропал. Проверьте путь и повторите задание.")
    bg, offset = background(template, job_id)
    length = clip["end"] - clip["start"]
    if length <= 0:
        raise SharkyClipsError("Границы фрагмента не образуют клип.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    words = clip_words(project.load_transcript(), clip["start"], clip["end"])
    options = ClipOptions(subtitles=template["style"], hook=False, speaker_colors=False,
                          caption_font="Arial", caption_color=template["color"])
    ass = dest.parent / "captions.ass"
    if words:
        geo = Geometry(cap_y=round(1920 * template["caption_y"] / 100), scale=template["caption_size"] / 100)
        ass.write_text(build_ass(words, length, options, "split", "ru", "", geo=geo), encoding="utf-8-sig")

    top = 2 * round(1920 * template["top"] / 200)
    graph = [panel(0, top, template["source_fit"], template["source_x"], template["source_y"], "top"),
             panel(1, 1920 - top, template["background_fit"], 50, 50, "bottom"),
             "[top][bottom]vstack=inputs=2:shortest=1,setsar=1[stack]"]
    video = "stack"
    command = [require_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-progress", "pipe:1", "-nostats", "-filter_complex_threads", "2",
               "-ss", f"{clip['start']:.3f}", "-i", str(source),
               "-stream_loop", "-1", "-ss", str(offset), "-i", str(bg)]
    if template["banner"]:
        command += ["-i", template["banner"]]
        graph += ["[2:v:0]format=rgba,scale=960:235:force_original_aspect_ratio=decrease[banner]",
                  "[stack][banner]overlay=(W-w)/2:40[branded]"]
        video = "branded"
    if words:
        graph.append(f"[{video}]ass=captions.ass[captioned]")
        video = "captioned"
    partial = dest.with_name("clip.partial.mp4")
    command += ["-filter_complex", ";".join(graph), "-map", f"[{video}]", "-map", "0:a:0",
                "-t", f"{length:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                str(partial)]
    code, error = run_ffmpeg(command, length, lambda t: progress(t / length), cwd=dest.parent)
    if code or not partial.is_file():
        partial.unlink(missing_ok=True)
        raise SharkyClipsError("FFmpeg не смог собрать клип.", error.strip()[-900:])
    replace_retry(partial, dest)
    return {"background": bg.name, "background_offset": offset, "captions": bool(words)}
