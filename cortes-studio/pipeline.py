"""
Cortes Studio - motor de edição.

Transforma um corte de filme em um vídeo vertical (Reels/Shorts/TikTok) com:
legenda animada, narração (voz IA ou arquivo), som original baixo, música de
fundo, título, marca d'água, barra de progresso e efeitos.
"""
from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
FONTS_DIR = APP_DIR / "fonts"
FONT_NAME = "Anton"
W, H, FPS = 1080, 1920, 30

VOICES = [
    {"id": "pt-BR-AntonioNeural", "label": "Antônio (masculina, BR)"},
    {"id": "pt-BR-FranciscaNeural", "label": "Francisca (feminina, BR)"},
    {"id": "pt-BR-ThalitaMultilingualNeural", "label": "Thalita (feminina, BR)"},
    {"id": "pt-PT-DuarteNeural", "label": "Duarte (masculina, PT)"},
    {"id": "pt-PT-RaquelNeural", "label": "Raquel (feminina, PT)"},
    {"id": "en-US-AndrewMultilingualNeural", "label": "Andrew (multilíngue)"},
    {"id": "en-US-AvaMultilingualNeural", "label": "Ava (multilíngue)"},
]


class PipelineError(Exception):
    """Erro com mensagem amigável para mostrar na tela."""


# --------------------------------------------------------------------------- #
# ffmpeg
# --------------------------------------------------------------------------- #
_FFMPEG: str | None = None


def _has_libass(exe: str) -> bool:
    try:
        out = subprocess.run([exe, "-hide_banner", "-filters"], capture_output=True,
                             text=True, timeout=20, **_no_window()).stdout
        return " subtitles " in out
    except Exception:
        return False


def _no_window() -> dict:
    if sys.platform == "win32":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


def ffmpeg_exe() -> str:
    """Acha um ffmpeg com suporte a legendas (libass)."""
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG
    candidates = []
    local = APP_DIR / "ffmpeg" / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if local.exists():
        candidates.append(str(local))
    if shutil.which("ffmpeg"):
        candidates.append(shutil.which("ffmpeg"))
    try:
        import imageio_ffmpeg
        candidates.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        pass
    for c in candidates:
        if _has_libass(c):
            _FFMPEG = c
            return c
    raise PipelineError(
        "Não encontrei o FFmpeg com suporte a legendas. Rode o instalador "
        "novamente (ele instala o pacote imageio-ffmpeg) ou instale o FFmpeg.")


def run_ffmpeg(args: list[str], cwd: Path | None = None, total: float | None = None,
               on_progress=None) -> None:
    cmd = [ffmpeg_exe(), "-hide_banner", "-y", "-nostdin"]
    if total and on_progress:
        cmd += ["-progress", "pipe:1", "-nostats"]
    cmd += args
    proc = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", **_no_window())
    err_lines: list[str] = []

    import threading

    def _drain_err():
        for line in proc.stderr:
            err_lines.append(line)
            if len(err_lines) > 200:
                del err_lines[:100]

    t = threading.Thread(target=_drain_err, daemon=True)
    t.start()
    for line in proc.stdout:
        if total and on_progress and line.startswith("out_time_us="):
            try:
                us = int(line.split("=", 1)[1])
                on_progress(min(1.0, us / 1e6 / total))
            except ValueError:
                pass
    proc.wait()
    t.join(timeout=5)
    if proc.returncode != 0:
        tail = "".join(err_lines[-25:])
        raise PipelineError(f"O FFmpeg falhou:\n{tail}")


@dataclass
class MediaInfo:
    duration: float
    width: int
    height: int
    has_audio: bool
    has_video: bool


def probe(path: str | Path) -> MediaInfo:
    """Lê duração/resolução usando só o ffmpeg (sem ffprobe)."""
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", **_no_window())
    txt = p.stderr
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
    dur = 0.0
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    w = h = 0
    has_video = False
    for line in txt.splitlines():
        if "Video:" in line and "attached pic" not in line:
            mm = re.search(r"(\d{2,5})x(\d{2,5})", line)
            if mm:
                w, h = int(mm.group(1)), int(mm.group(2))
                has_video = True
                rot = re.search(r"rotate\s*:\s*(-?\d+)", txt) or re.search(
                    r"rotation of (-?\d+(?:\.\d+)?)", txt)
                if rot and abs(int(float(rot.group(1)))) in (90, 270):
                    w, h = h, w
                break
    has_audio = bool(re.search(r"Stream #.*Audio:", txt))
    if dur <= 0:
        raise PipelineError("Não consegui ler esse arquivo. Ele é um vídeo/áudio válido?")
    return MediaInfo(dur, w, h, has_audio, has_video)


def extract_audio_wav(src: str | Path, dst: Path, start: float = 0, dur: float | None = None):
    args = []
    if start:
        args += ["-ss", f"{start:.3f}"]
    if dur:
        args += ["-t", f"{dur:.3f}"]
    args += ["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(dst)]
    run_ffmpeg(args)


def extract_frames(src: str | Path, out_dir: Path, start: float, dur: float, n: int = 4) -> list[Path]:
    out = []
    for i in range(n):
        t = start + dur * (i + 0.5) / n
        f = out_dir / f"frame_{i}.jpg"
        run_ffmpeg(["-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1",
                    "-vf", "scale=640:-2", "-q:v", "4", str(f)])
        if f.exists():
            out.append(f)
    return out


def make_thumbnail(src: str | Path, dst: Path, at: float):
    run_ffmpeg(["-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1",
                "-vf", "scale=480:-2", "-q:v", "4", str(dst)])


# --------------------------------------------------------------------------- #
# Transcrição (faster-whisper)
# --------------------------------------------------------------------------- #
_WHISPER = {}


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Segment:
    text: str
    start: float
    end: float
    words: list[Word] = field(default_factory=list)


def transcribe(wav: Path, model_size: str = "small", language: str | None = None,
               log=print) -> tuple[list[Segment], str]:
    from faster_whisper import WhisperModel

    if model_size not in _WHISPER:
        log(f"Carregando modelo de transcrição '{model_size}' (na 1ª vez ele é baixado)...")
        _WHISPER[model_size] = WhisperModel(model_size, device="auto", compute_type="int8")
    model = _WHISPER[model_size]
    # Lê o WAV 16 kHz mono direto (evita depender da versão do PyAV)
    import wave

    import numpy as np

    with wave.open(str(wav), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if audio.size < 1600:
        return [], language or "pt"
    segs, info = model.transcribe(audio, language=language or None, word_timestamps=True,
                                  vad_filter=True, beam_size=5)
    out: list[Segment] = []
    for s in segs:
        words = [Word(w.word.strip(), float(w.start), float(w.end)) for w in (s.words or [])
                 if w.word.strip()]
        out.append(Segment(s.text.strip(), float(s.start), float(s.end), words))
    return out, info.language


# --------------------------------------------------------------------------- #
# Narração (edge-tts, com gTTS de reserva)
# --------------------------------------------------------------------------- #
async def _edge_tts(text: str, voice: str, rate: str, pitch: str, mp3: Path) -> list[Word]:
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words: list[Word] = []
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                st = chunk["offset"] / 1e7
                words.append(Word(chunk["text"], st, st + chunk["duration"] / 1e7))
    return words


def synthesize(text: str, voice: str, rate_pct: int, pitch_hz: int, mp3: Path,
               log=print) -> list[Word] | None:
    """Gera a narração. Retorna as palavras com tempo (ou None se precisar transcrever)."""
    rate = f"{rate_pct:+d}%"
    pitch = f"{pitch_hz:+d}Hz"
    try:
        words = asyncio.run(_edge_tts(text, voice, rate, pitch, mp3))
        if mp3.exists() and mp3.stat().st_size > 1000:
            return words
        raise RuntimeError("áudio vazio")
    except Exception as e:  # noqa: BLE001
        log(f"Voz Microsoft indisponível ({e}). Usando voz reserva (Google)...")
        try:
            from gtts import gTTS

            lang = voice.split("-")[0] if voice else "pt"
            tld = "com.br" if voice.startswith("pt-BR") else "pt" if voice.startswith("pt-PT") else "com"
            gTTS(text=text, lang=lang, tld=tld).save(str(mp3))
            return None
        except Exception as e2:  # noqa: BLE001
            raise PipelineError(f"Não consegui gerar a narração. Verifique a internet. ({e2})")


# --------------------------------------------------------------------------- #
# Legendas ASS
# --------------------------------------------------------------------------- #
def _ass_color(hex_color: str, alpha: int = 0) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_escape(s: str) -> str:
    return s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def group_words(words: list[Word], max_words: int, max_chars: int) -> list[list[Word]]:
    groups: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        cur_len = sum(len(x.text) + 1 for x in cur)
        gap = (w.start - cur[-1].end) if cur else 0
        if cur and (len(cur) >= max_words or cur_len + len(w.text) > max_chars or gap > 0.7):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?…]$", w.text):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def words_from_segments(segments: list[Segment]) -> list[Word]:
    out: list[Word] = []
    for s in segments:
        if s.words:
            out.extend(s.words)
        else:
            out.extend(spread_text(s.text, s.start, s.end))
    return out


def spread_text(text: str, start: float, end: float) -> list[Word]:
    """Distribui palavras de um texto ao longo de um intervalo (proporcional ao tamanho)."""
    toks = text.split()
    if not toks:
        return []
    total = sum(len(t) + 1 for t in toks)
    t = start
    out = []
    for tok in toks:
        d = (end - start) * (len(tok) + 1) / total
        out.append(Word(tok, t, t + d))
        t += d
    return out


def build_ass(path: Path, *, words: list[Word], offset: float, total: float, s: dict) -> None:
    font_size = int(s.get("sub_size", 92))
    color = s.get("sub_color", "#FFFFFF")
    hl = s.get("sub_highlight", "#FFE600")
    style = s.get("sub_style", "karaoke")
    upper = s.get("sub_upper", True)
    pos = s.get("sub_position", "baixo")
    margin_v = {"baixo": 520, "meio": 860, "rodape": 260}.get(pos, 520)
    max_words = int(s.get("sub_words", 3))

    title = (s.get("title") or "").strip()
    title_size = int(s.get("title_size", 74))
    title_color = s.get("title_color", "#FFFFFF")
    title_box = s.get("title_box", True)
    title_box_color = s.get("title_box_color", "#E50914")
    title_dur = float(s.get("title_duration", 0) or 0)  # 0 = vídeo todo
    watermark = (s.get("watermark") or "").strip()

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {W}",
        f"PlayResY: {H}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{FONT_NAME},{font_size},{_ass_color(color)},{_ass_color(hl)},&H00000000,"
        f"&H96000000,0,0,0,0,100,100,1,0,1,6,3,2,70,70,{margin_v},1",
        (f"Style: Title,{FONT_NAME},{title_size},{_ass_color(title_color)},&H00FFFFFF,"
         f"{_ass_color(title_box_color)},&H00000000,0,0,0,0,100,100,1,0,3,18,0,8,80,80,250,1")
        if title_box else
        (f"Style: Title,{FONT_NAME},{title_size},{_ass_color(title_color)},&H00FFFFFF,"
         f"&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,6,3,8,80,80,250,1"),
        f"Style: Mark,{FONT_NAME},44,&H50FFFFFF,&H00FFFFFF,&H90000000,&H00000000,0,0,0,0,"
        f"100,100,2,0,1,2,0,2,40,40,90,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    if title:
        t_end = min(total, title_dur) if title_dur > 0 else total
        txt = _ass_escape(title.upper() if upper else title)
        lines.append(f"Dialogue: 2,{_ass_time(0)},{_ass_time(t_end)},Title,,0,0,0,,"
                     f"{{\\fad(250,250)}}{txt}")
    if watermark:
        lines.append(f"Dialogue: 1,{_ass_time(0)},{_ass_time(total)},Mark,,0,0,0,,"
                     f"{_ass_escape(watermark)}")

    hl_tag = f"\\c{_ass_color(hl)}"
    base_tag = f"\\c{_ass_color(color)}"
    for g in group_words(words, max_words, 22 if max_words <= 3 else 32):
        g_start = g[0].start + offset
        g_end = g[-1].end + offset
        if g_end - g_start < 0.25:
            g_end = g_start + 0.25
        toks = [_ass_escape(w.text.upper() if upper else w.text) for w in g]
        toks = [re.sub(r"[,;]$", "", t) for t in toks]
        if style == "karaoke":
            for i, w in enumerate(g):
                ws = w.start + offset
                we = (g[i + 1].start + offset) if i + 1 < len(g) else g_end
                parts = []
                for j, tk in enumerate(toks):
                    if j == i:
                        parts.append(f"{{{hl_tag}\\fscx112\\fscy112}}{tk}{{{base_tag}\\fscx100\\fscy100}}")
                    else:
                        parts.append(tk)
                pop = "\\t(0,80,\\fscx104\\fscy104)\\t(80,160,\\fscx100\\fscy100)" if i == 0 else ""
                lines.append(f"Dialogue: 0,{_ass_time(ws)},{_ass_time(we)},Sub,,0,0,0,,"
                             f"{{{pop}}}{' '.join(parts)}")
        elif style == "pop":
            lines.append(f"Dialogue: 0,{_ass_time(g_start)},{_ass_time(g_end)},Sub,,0,0,0,,"
                         f"{{\\fscx70\\fscy70\\t(0,120,\\fscx100\\fscy100)}}{' '.join(toks)}")
        else:  # classica
            lines.append(f"Dialogue: 0,{_ass_time(g_start)},{_ass_time(g_end)},Sub,,0,0,0,,"
                         f"{' '.join(toks)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Claude (roteiro + tradução) - opcional
# --------------------------------------------------------------------------- #
CLAUDE_MODEL = "claude-opus-5-5"


def _claude_json(api_key: str, content: list, schema: dict, system: str) -> dict:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    kwargs = dict(
        model=CLAUDE_MODEL,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "medium",
                       "format": {"type": "json_schema", "schema": schema}},
    )
    try:
        resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                           fallbacks="default", **kwargs)
    except anthropic.AuthenticationError:
        raise PipelineError("Chave da API do Claude inválida. Confira em Configurações.")
    except anthropic.RateLimitError:
        raise PipelineError("Limite de uso da API do Claude atingido. Tente de novo em instantes.")
    except anthropic.APIConnectionError:
        raise PipelineError("Sem conexão com a API do Claude. Verifique a internet.")
    except anthropic.APIStatusError as e:
        raise PipelineError(f"Erro da API do Claude ({e.status_code}): {e.message}")
    if resp.stop_reason == "refusal":
        raise PipelineError("O Claude recusou gerar esse conteúdo. Tente outro trecho/descrição.")
    text = "".join(b.text for b in resp.content if b.type == "text")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise PipelineError("A resposta do Claude veio incompleta. Tente novamente.")


def ai_script(api_key: str, *, transcript: list[Segment], frames: list[Path], duration: float,
              hint: str, tone: str, lang_out: str = "português do Brasil") -> dict:
    words_target = int(max(15, min(duration, 90) * 2.4))
    tr = "\n".join(f"[{s.start:05.1f}-{s.end:05.1f}] {s.text}" for s in transcript) or "(sem falas)"
    content: list = []
    for f in frames:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.b64encode(f.read_bytes()).decode()}})
    content.append({"type": "text", "text": (
        f"Estas são imagens de uma cena de filme/série com {duration:.0f} segundos.\n"
        f"Informações do usuário sobre a cena: {hint or '(nenhuma)'}\n"
        f"Transcrição das falas originais:\n{tr}\n\n"
        f"Escreva, em {lang_out}, para um vídeo curto de Instagram Reels:\n"
        f"1. 'titulo': um gancho curto (máx. 7 palavras) que aparece no topo do vídeo.\n"
        f"2. 'narracao': o texto que um narrador vai falar sobre a cena, com cerca de "
        f"{words_target} palavras (cabe em ~{duration:.0f}s de fala). Comece com uma frase que "
        f"prenda a atenção nos primeiros 2 segundos, conte o contexto/curiosidade da cena e "
        f"termine com uma chamada para seguir o perfil. Tom: {tone}. Texto corrido, sem "
        f"emojis, sem indicações de cena, só o que será falado.\n"
        f"3. 'legenda_post': a legenda do post com 2-3 linhas e 5-8 hashtags relevantes.\n"
        f"Se não souber de qual filme é, não invente nomes: fale da cena em si.")})
    schema = {
        "type": "object",
        "properties": {
            "titulo": {"type": "string"},
            "narracao": {"type": "string"},
            "legenda_post": {"type": "string"},
        },
        "required": ["titulo", "narracao", "legenda_post"],
        "additionalProperties": False,
    }
    system = ("Você é roteirista de um perfil de Instagram que posta cortes de filmes com "
              "narração. Escreve textos naturais para serem falados em voz alta, envolventes "
              "e sem exageros.")
    return _claude_json(api_key, content, schema, system)


def ai_translate(api_key: str, segments: list[Segment], lang_out: str = "português do Brasil") -> list[str]:
    if not segments:
        return []
    items = [{"i": i, "t": s.text} for i, s in enumerate(segments)]
    schema = {
        "type": "object",
        "properties": {"linhas": {"type": "array", "items": {"type": "string"}}},
        "required": ["linhas"],
        "additionalProperties": False,
    }
    content = [{"type": "text", "text": (
        f"Traduza cada fala para {lang_out}, natural e curta como legenda de filme. "
        f"Devolva 'linhas' com exatamente {len(items)} itens, na mesma ordem.\n"
        + json.dumps(items, ensure_ascii=False))}]
    out = _claude_json(api_key, content, schema, "Você é tradutor profissional de legendas.")
    lines = out.get("linhas", [])
    if len(lines) != len(segments):
        lines = (lines + [s.text for s in segments])[:len(segments)]
    return lines


# --------------------------------------------------------------------------- #
# Render principal
# --------------------------------------------------------------------------- #
def parse_time(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    v = str(v).strip().replace(",", ".")
    parts = v.split(":")
    try:
        parts_f = [float(p) for p in parts]
    except ValueError:
        raise PipelineError(f"Tempo inválido: '{v}'. Use 1:23 ou 83.")
    secs = 0.0
    for p in parts_f:
        secs = secs * 60 + p
    return secs


def render(job, video: Path, s: dict, *, music: Path | None = None,
           narration_file: Path | None = None, api_key: str = "") -> Path:
    """job tem: .dir (Path), .log(msg), .progress(frac, etapa), .out_path (Path)."""
    work: Path = job.dir
    info = probe(video)
    if not info.has_video:
        raise PipelineError("Esse arquivo não tem imagem de vídeo.")

    start = parse_time(s.get("start")) or 0.0
    end = parse_time(s.get("end"))
    if start >= info.duration:
        raise PipelineError("O início do corte é depois do fim do vídeo.")
    if end is None or end > info.duration:
        end = info.duration
    if end - start < 1:
        raise PipelineError("O corte precisa ter pelo menos 1 segundo.")
    clip_dur = end - start
    job.log(f"Corte: {start:.1f}s até {end:.1f}s ({clip_dur:.1f}s)")

    whisper_size = s.get("whisper_model", "small")
    narr_mode = s.get("narration_mode", "none")      # none | tts | file
    subs_src = s.get("subs_source", "auto")          # auto | narracao | falas | none
    narr_offset = float(s.get("narration_offset", 0.4) or 0)

    # ---------- 1. Narração ----------
    narr_audio: Path | None = None
    narr_words: list[Word] | None = None
    narr_dur = 0.0
    if narr_mode == "tts" and (s.get("narration_text") or "").strip():
        job.progress(0.05, "Gerando a voz do narrador")
        narr_audio = work / "narracao.mp3"
        narr_words = synthesize(s["narration_text"].strip(), s.get("voice", VOICES[0]["id"]),
                                int(s.get("voice_rate", 8)), int(s.get("voice_pitch", 0)),
                                narr_audio, log=job.log)
    elif narr_mode == "file" and narration_file:
        narr_audio = narration_file
    if narr_audio:
        narr_dur = probe(narr_audio).duration
        job.log(f"Narração: {narr_dur:.1f}s")

    total = max(clip_dur, narr_offset + narr_dur + 0.6) if narr_audio else clip_dur
    if s.get("end_on_narration") and narr_audio:
        total = min(total, narr_offset + narr_dur + 0.8)
        total = max(total, 1.0)
    freeze = max(0.0, total - clip_dur)
    if freeze > 0.05:
        job.log(f"A narração é maior que o corte: congelando o último quadro por {freeze:.1f}s")

    # ---------- 2. Legendas ----------
    if subs_src == "auto":
        subs_src = "narracao" if narr_audio else "falas"
    words: list[Word] = []
    words_offset = 0.0
    if subs_src == "narracao" and narr_audio:
        if narr_words:
            words = narr_words
        else:
            job.progress(0.12, "Transcrevendo a narração para a legenda")
            wav = work / "narr16k.wav"
            extract_audio_wav(narr_audio, wav)
            segs, _ = transcribe(wav, whisper_size, s.get("narration_lang") or None, log=job.log)
            words = words_from_segments(segs)
        words_offset = narr_offset
    elif subs_src == "falas" and info.has_audio:
        job.progress(0.12, "Transcrevendo as falas do vídeo")
        wav = work / "falas16k.wav"
        extract_audio_wav(video, wav, start, clip_dur)
        lang = s.get("speech_lang") or None
        segs, detected = transcribe(wav, whisper_size, lang, log=job.log)
        job.log(f"Idioma detectado nas falas: {detected}")
        if s.get("translate") and api_key and segs and not detected.startswith("pt"):
            job.progress(0.25, "Traduzindo as falas com o Claude")
            lines = ai_translate(api_key, segs)
            words = []
            for seg, line in zip(segs, lines):
                words.extend(spread_text(line, seg.start, seg.end))
        else:
            if s.get("translate") and not api_key:
                job.log("Tradução ignorada: configure a chave da API do Claude.")
            words = words_from_segments(segs)
    job.log(f"Legenda: {len(words)} palavras")

    ass = work / "legenda.ass"
    build_ass(ass, words=words, offset=words_offset, total=total, s=s)
    (work / "fonts").mkdir(exist_ok=True)
    for f in FONTS_DIR.glob("*.ttf"):
        shutil.copy(f, work / "fonts" / f.name)

    # ---------- 3. Filtros de vídeo ----------
    layout = s.get("layout", "blur")
    zoom = float(s.get("zoom", 6)) / 100.0         # % de zoom ao longo do vídeo
    fg_scale = float(s.get("video_scale", 100)) / 100.0

    vf = [f"[0:v]setpts=PTS-STARTPTS,fps={FPS}"]
    if freeze > 0.05:
        vf[0] += f",tpad=stop_mode=clone:stop_duration={freeze:.3f}"
    vf[0] += ",setsar=1"
    if layout == "blur":
        fgw = int(W * fg_scale) // 2 * 2
        vf[0] += "[base]"
        vf.append("[base]split[a][b]")
        vf.append(f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                  f"boxblur=25:3,eq=brightness=-0.12:saturation=1.1[bg]")
        vf.append(f"[b]scale={fgw}:{H}:force_original_aspect_ratio=decrease,"
                  f"scale=trunc(iw/2)*2:trunc(ih/2)*2[fg]")
        vf.append("[bg][fg]overlay=(W-w)/2:(H-h)/2[comp]")
    elif layout == "crop":
        vf[0] += (f",scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[comp]")
    else:  # barras pretas
        vf[0] += (f",scale={W}:{H}:force_original_aspect_ratio=decrease,"
                  f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black[comp]")

    chain = "[comp]"
    post = []
    if zoom > 0:
        post.append(f"scale=w='trunc({W}*(1+{zoom:.4f}*t/{total:.3f})/2)*2':h=-2:eval=frame,"
                    f"crop={W}:{H}")
    if s.get("cinematic", True):
        post.append("eq=contrast=1.06:saturation=1.12:gamma=0.98,vignette=PI/5")
    if s.get("sharpen", True):
        post.append("unsharp=5:5:0.6")
    post.append("setsar=1,subtitles=legenda.ass:fontsdir=fonts")
    fade_in = 0.35
    post.append(f"fade=t=in:st=0:d={fade_in}")
    if s.get("fade_out", True):
        post.append(f"fade=t=out:st={max(0, total - 0.5):.3f}:d=0.5")
    vf.append(f"{chain}{','.join(post)}[v1]")
    last_v = "[v1]"
    if s.get("progress_bar", True):
        bar_color = s.get("bar_color", "#FFE600").lstrip("#")
        vf.append(f"color=c=0x{bar_color}:s={W}x12:r={FPS}:d={total:.3f}[bar]")
        vf.append(f"{last_v}[bar]overlay=x='-w+w*t/{total:.3f}':y=H-12:eof_action=pass[v2]")
        last_v = "[v2]"

    # ---------- 4. Áudio ----------
    inputs = ["-ss", f"{start:.3f}", "-t", f"{clip_dur:.3f}", "-i", str(video)]
    idx = 1
    af = []
    mix = []
    orig_vol = float(s.get("original_volume", 20)) / 100.0
    narr_idx = music_idx = None
    if narr_audio:
        inputs += ["-i", str(narr_audio)]
        narr_idx = idx
        idx += 1
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        music_idx = idx
        idx += 1

    duck = bool(s.get("ducking", True)) and narr_idx is not None
    if narr_idx is not None:
        d = int(narr_offset * 1000)
        n_split = "[nA][nB][nC]" if duck else "[nA]"
        af.append(f"[{narr_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                  f"volume={float(s.get('narration_volume', 100)) / 100:.3f},"
                  f"adelay={d}|{d},apad=whole_dur={total:.3f}"
                  + (f",asplit=3{n_split}" if duck else "[nA]"))
        mix.append("[nA]")
    if info.has_audio and orig_vol > 0:
        af.append(f"[0:a]aresample=48000,aformat=channel_layouts=stereo,"
                  f"volume={orig_vol:.3f},apad=whole_dur={total:.3f}[o0]")
        if duck:
            af.append("[o0][nB]sidechaincompress=threshold=0.03:ratio=6:attack=15:release=350[o1]")
            mix.append("[o1]")
        else:
            mix.append("[o0]")
    elif duck:
        af.append("[nB]anullsink")
    if music_idx is not None:
        mv = float(s.get("music_volume", 20)) / 100.0
        af.append(f"[{music_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                  f"volume={mv:.3f},atrim=0:{total:.3f}[m0]")
        if duck:
            af.append("[m0][nC]sidechaincompress=threshold=0.03:ratio=4:attack=15:release=400[m1]")
            mix.append("[m1]")
        else:
            mix.append("[m0]")
    elif duck:
        af.append("[nC]anullsink")
    if not mix:
        af.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{total:.3f}[silence]")
        mix.append("[silence]")
    af.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=longest:normalize=0,"
              f"atrim=0:{total:.3f},loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
              f"afade=t=in:d=0.2,afade=t=out:st={max(0, total - 0.5):.3f}:d=0.5[aout]")

    graph = ";".join(vf + af)
    (work / "filtro.txt").write_text(graph, encoding="utf-8")

    out = job.out_path
    args = inputs + [
        "-filter_complex", graph,
        "-map", last_v, "-map", "[aout]",
        "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", s.get("preset", "medium"), "-crf", str(s.get("crf", 19)),
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", str(out),
    ]
    job.progress(0.3, "Renderizando o vídeo")
    run_ffmpeg(args, cwd=work, total=total,
               on_progress=lambda f: job.progress(0.3 + 0.68 * f, "Renderizando o vídeo"))
    job.log(f"Pronto: {out.name} ({total:.1f}s, {out.stat().st_size / 1e6:.1f} MB)")
    return out
