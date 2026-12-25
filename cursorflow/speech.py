"""Continuous zero-dependency Windows speech recognition via System.Speech.

Runs a lightweight PowerShell helper using Windows' built-in
``System.Speech.Recognition.SpeechRecognitionEngine`` in continuous
``RecognizeMode::Multiple`` mode. It never auto-stops until ``stop()`` is called,
and streams live mic amplitude (``LEVEL <0..100>``) plus recognized phrases
(``TEXT <phrase>``) line-by-line over stdout.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from typing import Callable

_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
try {
    $engine.SetInputToDefaultAudioDevice()
} catch {
    [Console]::Out.WriteLine("ERR no default microphone available")
    [Console]::Out.Flush()
    exit 1
}

# Boost accuracy on common CursorFlow voice commands + open dictation fallback.
$choices = New-Object System.Speech.Recognition.Choices
$choices.Add([string[]]@(
    "open google", "open youtube", "open github", "open chatgpt",
    "open claude", "open gemini", "open gmail", "open chrome",
    "open edge", "open notepad", "open calculator", "open explorer",
    "scroll down", "scroll up", "stop"
))
$gb = New-Object System.Speech.Recognition.GrammarBuilder($choices)
$engine.LoadGrammar((New-Object System.Speech.Recognition.Grammar($gb)))
$engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))

$engine.add_AudioLevelUpdated({
    param($s, $e)
    [Console]::Out.WriteLine("LEVEL $($e.AudioLevel)")
    [Console]::Out.Flush()
})
$engine.add_SpeechRecognized({
    param($s, $e)
    $txt = $e.Result.Text
    if ($txt -and $e.Result.Confidence -ge 0.25) {
        [Console]::Out.WriteLine("TEXT $txt")
        [Console]::Out.Flush()
    }
})

$engine.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
[Console]::Out.WriteLine("READY")
[Console]::Out.Flush()

# Stay alive continuously until parent closes stdin or sends STOP.
while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line -or $line -eq "STOP") {
        break
    }
}
$engine.RecognizeAsyncCancel()
$engine.Dispose()
"""


class ContinuousSpeechListener:
    """Keeps listening continuously until ``stop()`` is called."""

    def __init__(
        self,
        on_text: Callable[[str], None],
        on_level: Callable[[float], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self._on_text = on_text
        self._on_level = on_level
        self._on_status = on_status
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop_flag = threading.Event()

    def start(self) -> bool:
        if sys.platform != "win32":
            if self._on_status:
                self._on_status("Windows only")
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        self._stop_flag.clear()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
            )
        except OSError as exc:
            if self._on_status:
                self._on_status(f"Mic error: {exc}")
            return False

        self._thread = threading.Thread(target=self._read_loop, name="cursorflow-speech", daemon=True)
        self._thread.start()
        return True

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for raw in proc.stdout:
                if self._stop_flag.is_set():
                    break
                line = raw.strip()
                if not line:
                    continue
                if line == "READY":
                    if self._on_status:
                        self._on_status("Listening")
                elif line.startswith("LEVEL "):
                    if self._on_level:
                        try:
                            lvl = max(0.0, min(1.0, int(line[6:]) / 100.0))
                            self._on_level(lvl)
                        except ValueError:
                            pass
                elif line.startswith("TEXT "):
                    phrase = line[5:].strip()
                    if phrase:
                        self._on_text(phrase)
                elif line.startswith("ERR "):
                    if self._on_status:
                        self._on_status(line[4:])
        except Exception:
            pass

    def stop(self) -> None:
        self._stop_flag.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.write("STOP\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
