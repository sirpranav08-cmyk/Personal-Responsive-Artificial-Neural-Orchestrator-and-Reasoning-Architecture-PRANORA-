"""Meeting Attendant, Live Transcription & Summarization for Google Meet and Zoom.

Supports:
- Joining Google Meet & Zoom links (Playwright browser bot with auto-mute & caption
  scraping when available, with automatic fallback to Chrome/Zoom desktop launch).
- Live audio capture (WASAPI loopback / Stereo Mix / microphone fallback) piped
  through VERONICA's faster-whisper STT engine.
- Audio file / manual transcript ingestion.
- Structured AI summarization (Executive Summary, Key Decisions, Action Items)
  using the active VERONICA provider/persona, with extractive fallback if offline.
"""
from __future__ import annotations

import asyncio
import difflib
import io
import logging
import math
import re
import struct
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

from . import config, db, pc_control, persona

log = logging.getLogger("veronica.meeting")

MEETING_PROFILE_DIR = config.DATA_DIR / "meeting_browser_profile"

_MEET_URL_RE = re.compile(r"(https?://meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}[^\s]*)", re.IGNORECASE)
_MEET_CODE_RE = re.compile(r"\b([a-z]{3}-[a-z]{4}-[a-z]{3})\b", re.IGNORECASE)
_ZOOM_URL_RE = re.compile(r"((?:https?://(?:[\w.-]+\.)?zoom\.(?:us|com)/[jw]/[^\s]+)|(?:zoommtg://[^\s]+))", re.IGNORECASE)
_GENERIC_URL_RE = re.compile(r"(https?://[^\s]+)", re.IGNORECASE)
_ZOOM_ID_RE = re.compile(r"\b(\d{9,11})\b")


def parse_meeting_target(raw_text: str) -> tuple[str, str, str] | None:
    """Extract (platform, normalized_url, default_title) from a URL or command string."""
    text = (raw_text or "").strip()
    if not text:
        return None

    m_meet = _MEET_URL_RE.search(text)
    if m_meet:
        url = m_meet.group(1).rstrip(".,;)")
        code_m = _MEET_CODE_RE.search(url)
        title = f"Google Meet ({code_m.group(1).lower()})" if code_m else "Google Meet"
        return "google_meet", url, title

    m_zoom = _ZOOM_URL_RE.search(text)
    if m_zoom:
        url = m_zoom.group(1).rstrip(".,;)")
        id_m = _ZOOM_ID_RE.search(url)
        title = f"Zoom Meeting ({id_m.group(1)})" if id_m else "Zoom Meeting"
        return "zoom", url, title

    m_code = _MEET_CODE_RE.search(text)
    if m_code and any(k in text.lower() for k in ("meet", "google", "attend", "join")):
        code = m_code.group(1).lower()
        return "google_meet", f"https://meet.google.com/{code}", f"Google Meet ({code})"

    if "zoom" in text.lower():
        id_m = _ZOOM_ID_RE.search(text)
        if id_m:
            mid = id_m.group(1)
            return "zoom", f"https://zoom.us/j/{mid}", f"Zoom Meeting ({mid})"

    m_gen = _GENERIC_URL_RE.search(text)
    if m_gen:
        url = m_gen.group(1).rstrip(".,;)")
        lower = url.lower()
        if "meet.google" in lower:
            return "google_meet", url, "Google Meet"
        if "zoom." in lower:
            return "zoom", url, "Zoom Meeting"
        return "other", url, "Online Meeting"

    return None


def _pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _pcm_rms(pcm_bytes: bytes) -> float:
    count = len(pcm_bytes) // 2
    if count <= 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm_bytes[: count * 2])
    mean_sq = sum(s * s for s in samples) / count
    return math.sqrt(mean_sq)


def _extractive_fallback_summary(transcript: str, title: str) -> str:
    """Offline deterministic summary when no external/local LLM is reachable."""
    lines = [ln.strip() for ln in transcript.splitlines() if ln.strip()]
    if not lines:
        return "No transcript content available to summarize."

    clean_lines = [re.sub(r"^\[\d{2}:\d{2}(?::\d{2})?\]\s*", "", ln) for ln in lines]
    overview = " ".join(clean_lines[:3])[:450]
    actions = [
        ln for ln in clean_lines
        if any(kw in ln.lower() for kw in ("will ", "todo", "action", "need to", "assign", "deadline", "follow up", "send ", "fix ", "build "))
    ][:6]
    decisions = [
        ln for ln in clean_lines
        if any(kw in ln.lower() for kw in ("decided", "agreed", "approved", "confirmed", "finalize", "ship", "choose"))
    ][:5]

    out = [f"## Executive Summary — {title}", overview or clean_lines[0]]
    out.append("\n## Key Decisions")
    out.extend(f"- {d}" for d in decisions) if decisions else out.append("- No explicit decisions detected in transcript.")
    out.append("\n## Action Items")
    out.extend(f"- {a}" for a in actions) if actions else out.append("- Review captured transcript for follow-up assignments.")
    return "\n".join(out)


class MeetingSession:
    """Tracks one live attended meeting session (browser bot + audio capture)."""

    def __init__(
        self,
        meeting_id: str,
        platform: str,
        url: str,
        capture_mode: str = "auto",
        auto_mute: bool = True,
    ) -> None:
        self.meeting_id = meeting_id
        self.platform = platform
        self.url = url
        self.capture_mode = capture_mode
        self.auto_mute = auto_mute
        self.stop_event = threading.Event()
        self.browser_active = False
        self.audio_active = False
        self.audio_source = "none"
        self.last_status = "starting"
        self.last_error: str | None = None
        self._seen_captions: list[str] = []
        self._audio_thread: threading.Thread | None = None
        self._browser_task: asyncio.Task | None = None

    def _dedup_and_append(self, text: str, source_tag: str = "") -> None:
        clean = re.sub(r"\s+", " ", (text or "").strip())
        if len(clean) < 3:
            return
        for prev in self._seen_captions[-10:]:
            if clean == prev or difflib.SequenceMatcher(None, clean.lower(), prev.lower()).ratio() > 0.88:
                return
        self._seen_captions.append(clean)
        if len(self._seen_captions) > 60:
            self._seen_captions = self._seen_captions[-60:]
        stamp = time.strftime("%H:%M")
        line = f"[{stamp}] {f'({source_tag}) ' if source_tag else ''}{clean}"
        db.append_meeting_transcript(self.meeting_id, line)

    def start_audio_thread(self) -> None:
        if self.capture_mode == "manual":
            return
        self._audio_thread = threading.Thread(target=self._audio_loop, daemon=True)
        self._audio_thread.start()

    def _pick_capture_device(self, sd: Any) -> tuple[int | None, str]:
        """Prefer system loopback / Stereo Mix if exposed, else default input mic."""
        try:
            devices = sd.query_devices()
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) <= 0:
                    continue
                name = str(dev.get("name") or "").lower()
                if any(tag in name for tag in ("stereo mix", "loopback", "what u hear", "cable output", "blackhole", "voicemeeter")):
                    return idx, f"system_audio ({dev['name']})"
        except Exception:
            pass
        return None, "microphone"

    def _try_wasapi_loopback_loop(self) -> bool:
        """Capture Windows system speaker output directly via PyAudioWPatch if installed."""
        try:
            import pyaudiowpatch as pyaudio  # type: ignore
            from .voice.stt import _transcribe_sync, stt_import_error
        except Exception:
            return False

        if stt_import_error():
            self.audio_source = "no_whisper"
            return True

        p = pyaudio.PyAudio()
        try:
            wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
            loopback = None
            if not default_speakers.get("isLoopbackDevice"):
                for dev in p.get_loopback_device_info_generator():
                    if default_speakers["name"] in dev["name"]:
                        loopback = dev
                        break
            else:
                loopback = default_speakers
            if not loopback:
                return False

            rate = int(loopback["defaultSampleRate"])
            channels = int(loopback["maxInputChannels"]) or 2
            self.audio_source = f"wasapi_loopback ({loopback['name']})"
            self.audio_active = True
            stream = p.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                frames_per_buffer=1024,
                input=True,
                input_device_index=loopback["index"],
            )
            try:
                chunk_seconds = 7
                while not self.stop_event.is_set():
                    frames: list[bytes] = []
                    steps = max(1, int(rate / 1024 * chunk_seconds))
                    for _ in range(steps):
                        if self.stop_event.is_set():
                            break
                        frames.append(stream.read(1024, exception_on_overflow=False))
                    if self.stop_event.is_set() or not frames:
                        break
                    raw = b"".join(frames)
                    # Downmix stereo -> mono int16 if needed
                    if channels >= 2:
                        import numpy as np
                        arr = np.frombuffer(raw, dtype=np.int16).reshape(-1, channels)
                        mono = arr.mean(axis=1).astype(np.int16).tobytes()
                    else:
                        mono = raw
                    if _pcm_rms(mono) < 80:
                        continue
                    wav = _pcm_to_wav(mono, sample_rate=rate)
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                        tmp.write(wav)
                        tmp_path = tmp.name
                    try:
                        res = _transcribe_sync(tmp_path, config.WHISPER_MODEL, "en")
                        text = (res.get("text") or "").strip()
                        if text:
                            self._dedup_and_append(text)
                    finally:
                        Path(tmp_path).unlink(missing_ok=True)
            finally:
                stream.stop_stream()
                stream.close()
            return True
        except Exception as exc:
            self.last_error = f"WASAPI loopback unavailable ({exc})"
            return False
        finally:
            self.audio_active = False
            p.terminate()

    def _audio_loop(self) -> None:
        if self._try_wasapi_loopback_loop():
            return

        try:
            import sounddevice as sd
            import numpy as np
            from .voice.stt import _transcribe_sync, stt_import_error
        except Exception as exc:
            self.audio_source = "unavailable"
            self.last_error = f"Audio capture dependency unavailable: {exc}"
            return

        if stt_import_error():
            self.audio_source = "no_whisper"
            return

        dev_idx, source_label = self._pick_capture_device(sd)
        self.audio_source = source_label

        # If falling back to microphone while always-on wake service owns it, pause wake briefly
        wake_paused = False
        wake_mgr = None
        if dev_idx is None:
            try:
                from . import wake_service
                wake_mgr = wake_service.get_manager()
                st = wake_mgr.status()
                if st.get("running"):
                    wake_mgr.stop()
                    wake_paused = True
                    time.sleep(0.5)
            except Exception:
                wake_paused = False

        sample_rate = 16000
        chunk_seconds = 7
        frames_needed = sample_rate * chunk_seconds
        self.audio_active = True

        try:
            while not self.stop_event.is_set():
                try:
                    recording = sd.rec(
                        frames_needed,
                        samplerate=sample_rate,
                        channels=1,
                        dtype="int16",
                        device=dev_idx,
                    )
                    waited = 0.0
                    while waited < chunk_seconds and not self.stop_event.is_set():
                        time.sleep(0.35)
                        waited += 0.35
                    sd.wait()
                    if self.stop_event.is_set():
                        break
                    pcm = np.asarray(recording, dtype=np.int16).tobytes()
                    if _pcm_rms(pcm) < 90:
                        continue
                    wav = _pcm_to_wav(pcm, sample_rate=sample_rate)
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                        tmp.write(wav)
                        tmp_path = tmp.name
                    try:
                        res = _transcribe_sync(tmp_path, config.WHISPER_MODEL, "en")
                        text = (res.get("text") or "").strip()
                        if text:
                            self._dedup_and_append(text)
                    finally:
                        Path(tmp_path).unlink(missing_ok=True)
                except Exception as exc:
                    self.last_error = f"Mic/Audio unavailable ({exc}) — use 'Capture Tab Audio' in Meetings UI"
                    time.sleep(3.0)
        finally:
            self.audio_active = False
            if wake_paused and wake_mgr is not None:
                try:
                    wake_mgr.start()
                except Exception:
                    pass

    async def run_browser_bot(self) -> None:
        """Open in Real Chrome (with optional CDP caption scraping) or Automated Chrome Bot."""
        if self.capture_mode in ("auto", "real_chrome"):
            # Try attaching to an already-running Real Chrome with remote debugging first
            attached = False
            try:
                from playwright.async_api import async_playwright
                async with async_playwright() as p:
                    try:
                        browser = await p.chromium.connect_over_cdp("http://127.0.0.1:9222", timeout=1500)
                        attached = True
                    except Exception:
                        browser = None
                    if browser is not None:
                        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
                        page = await ctx.new_page()
                        await self._drive_meeting_page(page)
                        return
            except Exception:
                pass
            if not attached:
                msg = await asyncio.to_thread(pc_control._open_url, self.url, prefer_chrome=True)
                self.last_status = "opened_in_real_chrome" if msg else "browser_launch_failed"
                db.update_meeting(self.meeting_id, capture_mode=f"real_chrome+{self.audio_source}")
                return

        try:
            from playwright.async_api import async_playwright
        except Exception:
            msg = await asyncio.to_thread(pc_control._open_url, self.url, prefer_chrome=True)
            self.last_status = "opened_in_real_chrome" if msg else "browser_launch_failed"
            db.update_meeting(self.meeting_id, capture_mode=f"real_chrome+{self.audio_source}")
            return

        MEETING_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        launch_args = [
            "--use-fake-ui-for-media-stream",
            "--disable-blink-features=AutomationControlled",
        ]
        try:
            async with async_playwright() as p:
                context = None
                # Prefer Real Chrome ("chrome") and Edge ("msedge") over Chrome for Testing (None)
                for ch in ("chrome", "msedge", None):
                    try:
                        kwargs: dict[str, Any] = {
                            "user_data_dir": str(MEETING_PROFILE_DIR),
                            "headless": False,
                            "args": launch_args,
                            "ignore_default_args": ["--enable-automation"],
                        }
                        if ch:
                            kwargs["channel"] = ch
                        context = await p.chromium.launch_persistent_context(**kwargs)
                        break
                    except Exception:
                        continue
                if context is None:
                    raise RuntimeError("No Playwright browser runtime available")
                page = context.pages[0] if context.pages else await context.new_page()
                try:
                    await self._drive_meeting_page(page)
                finally:
                    await context.close()
        except Exception as exc:
            self.last_error = f"Browser automation fallback ({exc})"
            log.warning("Meeting Playwright bot fallback: %s", exc)
            await asyncio.to_thread(pc_control._open_url, self.url, prefer_chrome=True)
        finally:
            self.browser_active = False

    async def _drive_meeting_page(self, page: Any) -> None:
        self.browser_active = True
        self.last_status = "joining"

        target_url = self.url
        if self.platform == "zoom" and "/j/" in target_url and "/wc/join/" not in target_url:
            target_url = target_url.replace("/j/", "/wc/join/")

        await page.goto(target_url, timeout=45000)
        await asyncio.sleep(3.0)

        if self.auto_mute:
            for sel in (
                "button[aria-label*='Turn off microphone' i]",
                "button[aria-label*='Mute' i]",
                "button[aria-label*='Turn off camera' i]",
                "button[aria-label*='Stop video' i]",
            ):
                try:
                    btn = await page.query_selector(sel)
                    if btn:
                        await btn.click()
                        await asyncio.sleep(0.3)
                except Exception:
                    pass

        for join_sel in (
            "button:has-text('Join now')",
            "button:has-text('Ask to join')",
            "button:has-text('Join from Your Browser')",
            "button:has-text('Join')",
        ):
            try:
                jbtn = await page.query_selector(join_sel)
                if jbtn:
                    await jbtn.click()
                    self.last_status = "in_meeting"
                    break
            except Exception:
                pass

        await asyncio.sleep(3.0)
        for cap_sel in (
            "button[aria-label*='Turn on captions' i]",
            "button[aria-label*='Captions' i]",
            "button:has-text('Show captions')",
        ):
            try:
                cbtn = await page.query_selector(cap_sel)
                if cbtn:
                    await cbtn.click()
                    break
            except Exception:
                pass

        caption_selectors = (
            "[aria-live='polite']",
            ".iOzk7",
            ".a4cQT",
            ".caption-window",
            ".live-transcription-text",
        )
        while not self.stop_event.is_set() and not page.is_closed():
            for sel in caption_selectors:
                try:
                    elems = await page.query_selector_all(sel)
                    for el in elems[-4:]:
                        txt = (await el.inner_text() or "").strip()
                        if txt and len(txt) > 4:
                            self._dedup_and_append(txt, source_tag="caption")
                except Exception:
                    pass
            await asyncio.sleep(2.5)

    def stop(self) -> None:
        self.stop_event.set()
        if self._browser_task and not self._browser_task.done():
            self._browser_task.cancel()


class MeetingManager:
    """Singleton coordinator for active meetings, audio/caption capture, and summaries."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: MeetingSession | None = None

    async def start_meeting(
        self,
        url_or_text: str,
        *,
        title: str | None = None,
        capture_mode: str = "auto",
        auto_mute: bool = True,
    ) -> dict[str, Any]:
        parsed = parse_meeting_target(url_or_text)
        if not parsed:
            raise ValueError("Provide a valid Google Meet or Zoom URL or meeting code/ID.")

        platform, url, default_title = parsed
        clean_title = (title or "").strip() or default_title

        await self.stop_active_meeting(mark_completed=True)

        row = db.create_meeting(
            title=clean_title,
            platform=platform,
            url=url,
            capture_mode=capture_mode,
            status="active",
        )
        session = MeetingSession(
            meeting_id=row["id"],
            platform=platform,
            url=url,
            capture_mode=capture_mode,
            auto_mute=auto_mute,
        )
        with self._lock:
            self._active = session

        session.start_audio_thread()
        if capture_mode in ("auto", "real_chrome", "bot", "browser"):
            try:
                loop = asyncio.get_running_loop()
                session._browser_task = loop.create_task(session.run_browser_bot())
            except RuntimeError:
                pc_control._open_url(url, prefer_chrome=True)
        elif capture_mode != "manual":
            pc_control._open_url(url, prefer_chrome=True)

        return self.status()

    async def stop_active_meeting(self, *, mark_completed: bool = True) -> dict[str, Any] | None:
        with self._lock:
            session = self._active
            self._active = None
        if session is None:
            return None
        session.stop()
        if mark_completed:
            return db.update_meeting(session.meeting_id, status="completed", ended=True)
        return db.get_meeting(session.meeting_id)

    def active_meeting(self) -> dict[str, Any] | None:
        with self._lock:
            session = self._active
        if session is None:
            return None
        return db.get_meeting(session.meeting_id)

    def status(self) -> dict[str, Any]:
        with self._lock:
            session = self._active
        active_row = db.get_meeting(session.meeting_id) if session else None
        return {
            "active": session is not None and not session.stop_event.is_set(),
            "meeting": active_row,
            "browser_active": session.browser_active if session else False,
            "audio_active": session.audio_active if session else False,
            "audio_source": session.audio_source if session else "none",
            "last_status": session.last_status if session else "idle",
            "last_error": session.last_error if session else None,
        }

    async def summarize_meeting(
        self,
        meeting_id: str | None = None,
        *,
        save_to_memory: bool = False,
    ) -> dict[str, Any]:
        target_id = meeting_id
        if not target_id:
            active = self.active_meeting()
            if active:
                target_id = active["id"]
            else:
                recent = db.list_meetings(limit=1)
                if recent:
                    target_id = recent[0]["id"]
        if not target_id:
            raise ValueError("No meeting found to summarize.")

        meeting = db.get_meeting(target_id)
        if not meeting:
            raise ValueError(f"Meeting '{target_id}' not found.")

        transcript = (meeting.get("transcript") or "").strip()
        if not transcript:
            raise ValueError(
                "No meeting transcript captured yet. Speak/record audio, upload an audio file, "
                "or paste transcript text first."
            )

        summary_text = await self._generate_summary_text(transcript, meeting["title"], meeting["platform"])
        updated = db.update_meeting(
            target_id,
            summary=summary_text,
            status="completed" if meeting.get("status") == "active" else meeting.get("status"),
            ended=(meeting.get("status") == "active"),
        )
        if save_to_memory and summary_text:
            short_mem = re.sub(r"\s+", " ", summary_text).strip()[:320]
            db.add_memory(f"{meeting['title']}: {short_mem}", kind="meeting", source="meeting")
        return updated or meeting

    async def _generate_summary_text(self, transcript: str, title: str, platform: str) -> str:
        settings = db.get_settings()
        provider = settings.get("active_provider") or "ollama"
        model = settings.get("active_model") or "llama3.2"

        prompt = (
            f"Meeting Title: {title}\nPlatform: {platform}\n\n"
            "Analyze the following meeting transcript and produce a concise, structured summary with:\n"
            "## Executive Summary\n(2-4 sentences)\n"
            "## Key Decisions\n(bullet points)\n"
            "## Action Items\n(bullet points with owners/deadlines if mentioned)\n"
            "## Open Questions / Follow-Ups\n\n"
            f"Transcript:\n{transcript[:14000]}"
        )
        messages = [
            {"role": "system", "content": persona.system_prompt()},
            {"role": "user", "content": prompt},
        ]

        # Try active LLM provider if it's capable; if PRANAV micro-model is active, try any working LLM first
        try:
            from . import providers
        except Exception:
            return _extractive_fallback_summary(transcript, title)

        candidate_order: list[tuple[str, str]] = []
        if provider != "pranav":
            candidate_order.append((provider, model))
        else:
            for alt in ("openrouter", "ollama", "gemini", "groq", "openai", "anthropic"):
                try:
                    st = await providers.provider_status(alt)
                    if st.get("available"):
                        mods = st.get("models") or []
                        mid = mods[0]["id"] if mods else (model if alt == "ollama" else "")
                        if mid:
                            candidate_order.append((alt, mid))
                except Exception:
                    continue

        for prov, mod in candidate_order:
            try:
                res = await providers.complete(prov, mod, messages, temperature=0.3)
                text = (res.get("text") or "").strip()
                if len(text) >= 20:
                    return text
            except Exception as exc:
                log.warning("Meeting summary LLM (%s/%s) failed: %s", prov, mod, exc)

        return _extractive_fallback_summary(transcript, title)


_manager = MeetingManager()


def get_manager() -> MeetingManager:
    return _manager
