"""
Cortes Studio - servidor local com interface no navegador.

Rode:  python app.py   (ou use INICIAR-WINDOWS.bat / iniciar-mac-linux.sh)
Abre automaticamente http://127.0.0.1:7860
"""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

import pipeline as pl

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "dados"
UPLOADS = DATA_DIR / "uploads"
JOBS_DIR = DATA_DIR / "trabalhos"
OUTPUT_DIR = APP_DIR / "VIDEOS-PRONTOS"
CONFIG_FILE = DATA_DIR / "config.json"
for d in (UPLOADS, JOBS_DIR, OUTPUT_DIR):
    d.mkdir(parents=True, exist_ok=True)


def _cleanup_old(days: float = 3):
    """Apaga envios e arquivos temporários antigos (os vídeos prontos ficam)."""
    limit = time.time() - days * 86400
    for f in list(UPLOADS.iterdir()) + list(JOBS_DIR.iterdir()):
        try:
            if f.stat().st_mtime < limit or f.name.startswith("preview_"):
                shutil.rmtree(f) if f.is_dir() else f.unlink()
        except OSError:
            pass


_cleanup_old()

PORT = int(os.environ.get("CORTES_PORT", "7860"))
app = Flask(__name__, static_folder=str(APP_DIR / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024 * 1024  # 4 GB


# ------------------------------------------------------------------ config
def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def api_key() -> str:
    return load_config().get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY", "")


# ------------------------------------------------------------------ uploads
SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _upload_path(fid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}(\.[A-Za-z0-9]{1,5})?", fid or ""):
        abort(400, "arquivo inválido")
    p = UPLOADS / fid
    if not p.exists():
        abort(404, "arquivo não encontrado (envie de novo)")
    return p


@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        abort(400, "nenhum arquivo")
    ext = Path(f.filename).suffix.lower()[:6]
    ext = ext if re.fullmatch(r"\.[a-z0-9]{1,5}", ext) else ""
    fid = uuid.uuid4().hex + ext
    dst = UPLOADS / fid
    f.save(dst)
    try:
        info = pl.probe(dst)
    except pl.PipelineError as e:
        dst.unlink(missing_ok=True)
        return jsonify(error=str(e)), 400
    thumb = None
    if info.has_video:
        tp = UPLOADS / (fid + ".jpg")
        try:
            pl.make_thumbnail(dst, tp, min(1.0, info.duration / 3))
            thumb = f"/api/file/{fid}/thumb"
        except Exception:
            pass
    return jsonify(id=fid, name=f.filename, duration=info.duration, width=info.width,
                   height=info.height, has_audio=info.has_audio, has_video=info.has_video,
                   thumb=thumb, url=f"/api/file/{fid}")


@app.get("/api/file/<fid>")
def get_file(fid):
    return send_file(_upload_path(fid), conditional=True)


@app.get("/api/file/<fid>/thumb")
def get_thumb(fid):
    _upload_path(fid)
    p = UPLOADS / (fid + ".jpg")
    if not p.exists():
        abort(404)
    return send_file(p)


# ------------------------------------------------------------------ jobs
class Job:
    def __init__(self, kind: str, params: dict):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.params = params
        self.dir = JOBS_DIR / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.status = "na fila"
        self.step = "Aguardando"
        self.pct = 0.0
        self.logs: list[str] = []
        self.error: str | None = None
        self.result: dict | None = None
        self.out_path: Path | None = None
        self.created = time.time()

    def log(self, msg: str):
        line = time.strftime("%H:%M:%S ") + msg
        self.logs.append(line)
        print(f"[{self.id}] {msg}", flush=True)

    def progress(self, frac: float, step: str):
        self.pct = max(self.pct, min(1.0, frac))
        if step != self.step:
            self.step = step
            self.log(step + "...")

    def to_json(self):
        return dict(id=self.id, kind=self.kind, status=self.status, step=self.step,
                    pct=round(self.pct * 100, 1), logs=self.logs[-40:], error=self.error,
                    result=self.result)


JOBS: dict[str, Job] = {}
Q: "queue.Queue[Job]" = queue.Queue()


def _run_render(job: Job):
    p = job.params
    s = p["settings"]
    video = _upload_path(p["video"])
    music = _upload_path(p["music"]) if p.get("music") else None
    narr = _upload_path(p["narration_file"]) if p.get("narration_file") else None
    base = SAFE.sub("_", Path(p.get("name") or "video").stem)[:40] or "video"
    job.out_path = OUTPUT_DIR / f"{base}_{time.strftime('%Y%m%d-%H%M%S')}_reels.mp4"
    pl.render(job, video, s, music=music, narration_file=narr, api_key=api_key())
    caption = (s.get("post_caption") or "").strip()
    if caption:
        job.out_path.with_suffix(".txt").write_text(caption, encoding="utf-8")
    job.result = dict(video=f"/api/jobs/{job.id}/video", file=job.out_path.name,
                      folder=str(OUTPUT_DIR))


def _run_script(job: Job):
    p = job.params
    key = api_key()
    if not key:
        raise pl.PipelineError("Para gerar roteiro com IA, coloque sua chave da API do Claude "
                               "em Configurações (ícone de engrenagem).")
    video = _upload_path(p["video"])
    info = pl.probe(video)
    start = pl.parse_time(p.get("start")) or 0.0
    end = pl.parse_time(p.get("end")) or info.duration
    end = min(end, info.duration)
    dur = max(1.0, end - start)
    segs = []
    if info.has_audio:
        job.progress(0.1, "Ouvindo as falas da cena")
        wav = job.dir / "falas16k.wav"
        pl.extract_audio_wav(video, wav, start, dur)
        segs, lang = pl.transcribe(wav, p.get("whisper_model", "small"), None, log=job.log)
        job.log(f"{len(segs)} falas encontradas (idioma: {lang})")
    job.progress(0.5, "Olhando as imagens da cena")
    frames = pl.extract_frames(video, job.dir, start, dur, 4)
    job.progress(0.65, "Escrevendo o roteiro com o Claude")
    target = float(p.get("target_seconds") or dur)
    res = pl.ai_script(key, transcript=segs, frames=frames, duration=target,
                       hint=p.get("hint", ""), tone=p.get("tone", "envolvente e curioso"))
    job.result = res
    job.pct = 1.0


def worker():
    while True:
        job = Q.get()
        job.status = "processando"
        try:
            if job.kind == "render":
                _run_render(job)
            else:
                _run_script(job)
            job.status = "pronto"
            job.pct = 1.0
            job.step = "Concluído"
        except pl.PipelineError as e:
            job.status = "erro"
            job.error = str(e)
            job.log("ERRO: " + str(e))
        except Exception as e:  # noqa: BLE001
            job.status = "erro"
            job.error = f"Erro inesperado: {e}"
            job.log(traceback.format_exc())
        finally:
            if job.kind == "render" and job.status == "pronto" and not load_config().get("keep_temp"):
                for f in job.dir.glob("*"):
                    if f.is_file() and f.suffix in (".wav", ".mp3", ".jpg"):
                        f.unlink(missing_ok=True)


threading.Thread(target=worker, daemon=True).start()


@app.post("/api/render")
def api_render():
    p = request.get_json(force=True)
    if not p.get("video"):
        abort(400, "envie um vídeo")
    _upload_path(p["video"])
    job = Job("render", p)
    JOBS[job.id] = job
    Q.put(job)
    return jsonify(job.to_json())


@app.post("/api/script")
def api_script():
    p = request.get_json(force=True)
    if not p.get("video"):
        abort(400, "envie um vídeo")
    _upload_path(p["video"])
    job = Job("script", p)
    JOBS[job.id] = job
    Q.put(job)
    return jsonify(job.to_json())


@app.get("/api/jobs/<jid>")
def api_job(jid):
    job = JOBS.get(jid) or abort(404)
    return jsonify(job.to_json())


@app.get("/api/jobs/<jid>/video")
def api_job_video(jid):
    job = JOBS.get(jid) or abort(404)
    if not job.out_path or not job.out_path.exists():
        abort(404)
    dl = request.args.get("download") == "1"
    return send_file(job.out_path, conditional=True, as_attachment=dl,
                     download_name=job.out_path.name)


@app.post("/api/open-folder")
def open_folder():
    try:
        if sys.platform == "win32":
            os.startfile(str(OUTPUT_DIR))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", str(OUTPUT_DIR)])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(OUTPUT_DIR)])
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=str(e), folder=str(OUTPUT_DIR))
    return jsonify(ok=True, folder=str(OUTPUT_DIR))


# ------------------------------------------------------------------ voz
@app.post("/api/voice-preview")
def voice_preview():
    p = request.get_json(force=True)
    text = (p.get("text") or "Olá! Essa é a voz que vai narrar os seus vídeos.").strip()[:300]
    out = JOBS_DIR / f"preview_{uuid.uuid4().hex[:8]}.mp3"
    try:
        pl.synthesize(text, p.get("voice", pl.VOICES[0]["id"]), int(p.get("rate", 8)),
                      int(p.get("pitch", 0)), out, log=print)
    except pl.PipelineError as e:
        return jsonify(error=str(e)), 400
    return send_file(out, mimetype="audio/mpeg")


# ------------------------------------------------------------------ config / info
@app.get("/api/info")
def info():
    cfg = load_config()
    try:
        ff = pl.ffmpeg_exe()
        ff_ok = True
    except pl.PipelineError as e:
        ff, ff_ok = str(e), False
    k = api_key()
    return jsonify(voices=pl.VOICES, ffmpeg_ok=ff_ok, ffmpeg=ff, output_dir=str(OUTPUT_DIR),
                   has_api_key=bool(k), api_key_hint=(k[:7] + "…" + k[-4:]) if k else "",
                   keep_temp=bool(cfg.get("keep_temp")))


@app.post("/api/config")
def set_config():
    p = request.get_json(force=True)
    cfg = load_config()
    if "anthropic_api_key" in p:
        cfg["anthropic_api_key"] = (p["anthropic_api_key"] or "").strip()
    if "keep_temp" in p:
        cfg["keep_temp"] = bool(p["keep_temp"])
    save_config(cfg)
    return info()


@app.get("/fonts/<name>")
def fonts(name):
    return send_from_directory(APP_DIR / "fonts", name)


@app.get("/")
def index():
    return send_from_directory(APP_DIR / "static", "index.html")


@app.errorhandler(400)
@app.errorhandler(404)
def _err(e):
    return jsonify(error=getattr(e, "description", str(e))), e.code


def main():
    url = f"http://127.0.0.1:{PORT}"
    print("=" * 60)
    print("  CORTES STUDIO rodando em", url)
    print("  Vídeos prontos em:", OUTPUT_DIR)
    print("  Para fechar, feche esta janela (ou Ctrl+C).")
    print("=" * 60, flush=True)
    if not os.environ.get("CORTES_NO_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)


if __name__ == "__main__":
    main()
