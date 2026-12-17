"""whisper.cpp with the model kept loaded between sentences.

The CLI adapter starts whisper-cli for every utterance, which reloads the model each
time (about 1.5 s for large-v3-turbo on a GPU). This adapter starts whisper-server
once and posts each utterance to it over localhost, so only the transcription itself
is paid per sentence. Same settings as the CLI: Dutch only, never translate, beam 5,
Silero VAD. Audio never leaves this computer.
"""
from __future__ import annotations

import atexit
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from ..audio import inspect_wav
from ..paths import project_path
from .base import Transcription
from .whisper_cpp_engine import WhisperCppEngine


def server_binary_for(config: dict[str, Any]) -> Path:
    return project_path(config["binary_path"]).with_name("whisper-server.exe")


def _kill_with_parent(process: subprocess.Popen) -> None:
    """Windows: put the server in a job that closes when this Python process ends.

    Without it, closing the console window would leave whisper-server running and
    holding GPU memory.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.OpenProcess.restype = wintypes.HANDLE

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimits),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        job = kernel32.CreateJobObjectW(None, None)
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        handle = kernel32.OpenProcess(0x0001 | 0x0100, False, process.pid)  # TERMINATE | SET_QUOTA
        kernel32.AssignProcessToJobObject(job, handle)
        kernel32.CloseHandle(handle)
        _JOBS.append(job)  # the handle must stay open for as long as we live
    except Exception:
        pass  # best effort; close() and atexit still stop the server normally


_JOBS: list[Any] = []


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class WhisperServerEngine(WhisperCppEngine):
    def __init__(
        self,
        name: str,
        config: dict[str, Any],
        start_timeout: float = 120.0,
        beam_size: int = 5,
    ) -> None:
        super().__init__(name, config)
        self.server_path = server_binary_for(config)
        if not self.server_path.is_file():
            raise FileNotFoundError(f"whisper-server ontbreekt: {self.server_path}")
        self.start_timeout = start_timeout
        # One request at a time; the live app already uses a single inference queue.
        self.request_lock = threading.Lock()
        # Restarts after a crash, shown in the app's status.
        self.restarts = 0
        self.restarting = False
        command = [
            str(self.server_path),
            "-m", str(self.model_path),
            "--host", "127.0.0.1",
            "-l", "nl",
            "-t", str(min(self.threads, 8)),
        ]
        # Beam 5 for the final sentence (same as the CLI); greedy for fast live words.
        if beam_size > 1:
            command += ["-bs", str(beam_size), "-bo", str(beam_size)]
        else:
            command += ["-bs", "-1", "-bo", "1"]
        if self.vad_model_path is not None:
            command.extend([
                "--vad",
                "--vad-model", str(self.vad_model_path),
                "--vad-threshold", str(self.config.get("vad_threshold", 0.5)),
                "--vad-min-speech-duration-ms", str(self.config.get("vad_min_speech_ms", 250)),
                "--vad-min-silence-duration-ms", str(self.config.get("vad_min_silence_ms", 350)),
                "--vad-max-speech-duration-s", str(self.config.get("vad_max_speech_seconds", 15)),
                # The live app already cut the sentence; extra padding keeps soft first and last sounds.
                "--vad-speech-pad-ms", str(max(400, int(self.config.get("vad_speech_pad_ms", 150)))),
                "--vad-samples-overlap", str(self.config.get("vad_samples_overlap_seconds", 0.1)),
            ])
        # whisper.cpp only translates with -tr. Deliberately never add it.
        self.command = command
        log_dir = project_path("results/tmp")
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / f"whisper-server-{name}.log"
        self.log = None
        self.process = None
        atexit.register(self.close)
        self._start_server()

    def _start_server(self) -> None:
        """Start whisper-server on a fresh port and wait until the model is loaded."""
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}/inference"
        if self.log is None or self.log.closed:
            self.log = open(self.log_path, "a", encoding="utf-8", errors="replace")
        started = time.perf_counter()
        self.process = subprocess.Popen(
            self.command + ["--port", str(self.port)],
            stdout=self.log,
            stderr=subprocess.STDOUT,
            cwd=str(self.server_path.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        _kill_with_parent(self.process)
        deadline = started + self.start_timeout
        while True:
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"whisper-server stopte bij het laden (code {self.process.returncode}); "
                    f"zie {self.log_path}"
                )
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=1).close()
                break
            except (urllib.error.URLError, OSError):
                if time.perf_counter() > deadline:
                    self._stop_process()
                    raise RuntimeError("whisper-server startte niet op tijd")
                time.sleep(0.25)
        self.model_load_seconds = time.perf_counter() - started

    def _post(self, wav_bytes: bytes) -> str:
        boundary = uuid.uuid4().hex
        fields = {"language": "nl", "response_format": "json", "temperature": "0.0"}
        body = bytearray()
        for key, value in fields.items():
            body += (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
                f"{value}\r\n"
            ).encode()
        body += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n"
        ).encode()
        body += wav_bytes + f"\r\n--{boundary}--\r\n".encode()
        request = urllib.request.Request(
            self.url,
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with self.request_lock, urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if "error" in payload:
            raise RuntimeError(str(payload["error"]))
        return str(payload.get("text", "")).strip()

    def server_alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def restart(self) -> None:
        """Start the server again after it crashed (GPU driver hiccup, out of memory)."""
        with self.request_lock:
            if self.server_alive():
                return
            self.restarting = True
            try:
                self._stop_process()
                self._start_server()
                self.restarts += 1
            finally:
                self.restarting = False

    def transcribe(self, audio_file: str | Path, near_live: bool = False) -> Transcription:
        audio = inspect_wav(audio_file)
        started = time.perf_counter()
        wav_bytes = Path(audio.path).read_bytes()
        try:
            text = self._post(wav_bytes)
            status, error = "ok", None
        except Exception as exc:  # report like the CLI adapter, never crash the app
            text, status, error = "", "error", f"{type(exc).__name__}: {exc}"
            if not self.server_alive():
                # The server died: start it again and retry this sentence once.
                try:
                    self.restart()
                    text = self._post(wav_bytes)
                    status, error = "ok", None
                except Exception as retry_exc:
                    error = f"{type(retry_exc).__name__}: {retry_exc}"
        elapsed = time.perf_counter() - started
        return Transcription(
            engine=self.name,
            audio_file=str(audio.path),
            audio_seconds=audio.duration_seconds,
            transcript_raw=text,
            processing_seconds=elapsed,
            realtime_factor=elapsed / max(audio.duration_seconds, 1e-9),
            model_load_seconds=0.0,
            peak_rss_mb=0.0,
            cpu_average_percent=0.0,
            cpu_peak_percent=0.0,
            exit_status=status,
            first_text_seconds=elapsed if text else None,
            final_text_seconds=elapsed,
            error=error,
        )

    def _stop_process(self) -> None:
        process = getattr(self, "process", None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()

    def close(self) -> None:
        self._stop_process()
        log = getattr(self, "log", None)
        if log is not None and not log.closed:
            log.close()
