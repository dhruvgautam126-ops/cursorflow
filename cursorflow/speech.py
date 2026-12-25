"""Continuous zero-dependency Windows speech recognition via System.Speech.

Uses a synchronous ``SpeechRecognitionEngine.Recognize(TimeSpan)`` loop inside
Windows PowerShell 5.1 with a structured command grammar (never mixes in
unweighted ``DictationGrammar``, which caused Windows SAPI to drop command
matches and return empty results) and avoids ``add_SpeechRecognized`` event
scriptblocks (which silently fail on background .NET threads in PS 5.1).

Supports both live microphone input and ``wave_file=...`` virtual-voice input
for deterministic end-to-end testing. Never auto-stops until ``stop()`` is
called (or the virtual wave file reaches EOF).
"""

from __future__ import annotations

import subprocess
import sys
import threading
from typing import Callable

_PS_SCRIPT = r"""
param([string]$WaveFile = "")
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
try {
    if ($WaveFile -and (Test-Path $WaveFile)) {
        $engine.SetInputToWaveFile($WaveFile)
    } else {
        $engine.SetInputToDefaultAudioDevice()
    }
} catch {
    [Console]::Out.WriteLine("ERR no default microphone available")
    [Console]::Out.Flush()
    exit 1
}

# Build a fast, high-accuracy structured command grammar (no conflicting DictationGrammar).
$verbs = New-Object System.Speech.Recognition.Choices @("open", "launch", "start", "go to", "visit")
$targets = New-Object System.Speech.Recognition.Choices @(
    "google", "youtube", "github", "chatgpt", "claude", "gemini", "gmail",
    "instagram", "spotify", "whatsapp", "netflix", "amazon", "reddit",
    "maps", "drive", "twitter", "linkedin", "wikipedia", "openrouter",
    "chrome", "google chrome", "edge", "microsoft edge", "firefox", "brave",
    "notepad", "calculator", "explorer", "file explorer", "vs code",
    "cursor", "claude desktop", "command prompt", "powershell", "paint",
    "task manager", "terminal", "settings"
)
$preps = New-Object System.Speech.Recognition.Choices @("in", "on")
$browsers = New-Object System.Speech.Recognition.Choices @("chrome", "google chrome", "edge", "microsoft edge", "firefox", "brave")

$openSimple = New-Object System.Speech.Recognition.GrammarBuilder
$openSimple.Append($verbs)
$openSimple.Append($targets)

$openInBrowser = New-Object System.Speech.Recognition.GrammarBuilder
$openInBrowser.Append($verbs)
$openInBrowser.Append($targets)
$openInBrowser.Append($preps)
$openInBrowser.Append($browsers)

$quick = New-Object System.Speech.Recognition.Choices @(
    "scroll down", "scroll up", "page down", "page up",
    "copy", "paste", "undo", "save", "stop", "pause"
)

$all = New-Object System.Speech.Recognition.Choices
$all.Add($openSimple)
$all.Add($openInBrowser)
$all.Add((New-Object System.Speech.Recognition.GrammarBuilder $quick))

$grammar = New-Object System.Speech.Recognition.Grammar((New-Object System.Speech.Recognition.GrammarBuilder $all))
$grammar.Name = "CursorFlowCommands"
$engine.LoadGrammar($grammar)

$engine.InitialSilenceTimeout = [TimeSpan]::Zero
$engine.BabbleTimeout = [TimeSpan]::Zero
$engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(420)
$engine.EndSilenceTimeoutAmbiguous = [TimeSpan]::FromMilliseconds(550)

[Console]::Out.WriteLine("READY")
[Console]::Out.Flush()

while ($true) {
    if ($WaveFile) {
        try {
            $res = $engine.Recognize([TimeSpan]::FromSeconds(6))
        } catch {
            break
        }
        if ($null -eq $res) {
            break
        }
        if ($res.Text -and $res.Confidence -ge 0.30) {
            [Console]::Out.WriteLine("TEXT $($res.Text)")
            [Console]::Out.Flush()
        }
    } else {
        $lvl = 0
        try { $lvl = [int]$engine.AudioLevel } catch { $lvl = 0 }
        [Console]::Out.WriteLine("LEVEL $lvl")
        [Console]::Out.Flush()
        try {
            $res = $engine.Recognize([TimeSpan]::FromMilliseconds(450))
        } catch {
            Start-Sleep -Milliseconds 100
            continue
        }
        if ($null -ne $res -and $res.Text -and $res.Confidence -ge 0.30) {
            [Console]::Out.WriteLine("TEXT $($res.Text)")
            [Console]::Out.Flush()
        }
    }
}
$engine.Dispose()
[Console]::Out.WriteLine("DONE")
[Console]::Out.Flush()
"""


class ContinuousSpeechListener:
    """Keeps listening continuously until ``stop()`` is called (or WAV EOF)."""

    def __init__(
        self,
        on_text: Callable[[str], None],
        on_level: Callable[[float], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        *,
        wave_file: str | None = None,
    ) -> None:
        self._on_text = on_text
        self._on_level = on_level
        self._on_status = on_status
        self._wave_file = wave_file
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
        script = _PS_SCRIPT
        if self._wave_file:
            escaped = self._wave_file.replace("'", "''")
            script = f"$WaveFile = '{escaped}'\n" + script.replace('param([string]$WaveFile = "")', "")
        try:
            self._proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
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

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the reader thread to finish (used with virtual wave files)."""
        if self._thread is None:
            return True
        self._thread.join(timeout=timeout)
        return not self._thread.is_alive()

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
                elif line == "DONE":
                    break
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
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
