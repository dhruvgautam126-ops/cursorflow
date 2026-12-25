"""CursorFlow task runner with natural-language command parser, browser targeting,
Start Menu shortcut discovery, custom LLM API gateway, Safety Guard, and report-back.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus

from .config import CursorFlowConfig
from .connectors import get_connector
from .cursor import CursorOverlay
from .safety import Verdict, evaluate_action

KNOWN_SITES: dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "gmail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "reddit": "https://www.reddit.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "openrouter": "https://openrouter.ai",
    "instagram": "https://www.instagram.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in",
    "spotify": "https://open.spotify.com",
    "whatsapp": "https://web.whatsapp.com",
    "wikipedia": "https://www.wikipedia.org",
    "stack overflow": "https://stackoverflow.com",
}

SEARCH_TEMPLATES: dict[str, str] = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "yt": "https://www.youtube.com/results?search_query={q}",
    "github": "https://github.com/search?q={q}",
    "reddit": "https://www.reddit.com/search/?q={q}",
    "amazon": "https://www.amazon.in/s?k={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "spotify": "https://open.spotify.com/search/{q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "google maps": "https://www.google.com/maps/search/{q}",
}

BROWSERS: dict[str, list[str]] = {
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    ],
    "google chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    ],
    "edge": [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "microsoft edge": [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "firefox": [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
    ],
    "brave": [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
    ],
}

KNOWN_APPS: dict[str, str] = {
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "google chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "firefox": r"C:\Program Files\Mozilla Firefox\firefox.exe",
    "microsoft edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "brave": r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "settings": "ms-settings:",
    "vs code": r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    "vscode": r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    "visual studio code": r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    "cursor": r"%LOCALAPPDATA%\Programs\cursor\Cursor.exe",
    "claude desktop": r"%LOCALAPPDATA%\Programs\Claude\claude.exe",
}

_BROWSER_NAMES_RX = r"(?:google\s+chrome|microsoft\s+edge|chrome|edge|firefox|brave)"
_POLITE_PREFIX_RE = re.compile(
    r"^(?:please\s+|hey\s+cursor\s*flow[,\s]+|cursor\s*flow[,\s]+|can\s+you\s+|could\s+you\s+|go\s+ahead\s+and\s+|just\s+|now\s+)+",
    re.I,
)
_CHAIN_SPLIT_RE = re.compile(
    r"(?:\s+(?:and\s+then|then)\s+|\s*[,;]\s+(?=(?:open|launch|start|search|go\s+to|visit)\b)|\s+and\s+(?=(?:open|launch|start|search|go\s+to|visit)\b))",
    re.I,
)
_PLAY_RE = re.compile(
    rf"^play\s+(.+?)(?:\s+(?:on|in)\s+(?:youtube|yt))?(?:\s+(?:in|on|using|with)\s+({_BROWSER_NAMES_RX}))?$",
    re.I,
)
_SEARCH_ON_IN_RE = re.compile(
    rf"^(?:search|find|look\s+up)\s+(.+?)\s+(?:on|in)\s+([a-zA-Z0-9 ._-]+?)(?:\s+(?:in|on|using|with)\s+({_BROWSER_NAMES_RX}))?$",
    re.I,
)
_SEARCH_SIMPLE_RE = re.compile(
    rf"^(?:search(?:\s+for|\s+google\s+for)?|google)\s+(.+?)(?:\s+(?:in|on|using|with)\s+({_BROWSER_NAMES_RX}))?$",
    re.I,
)
_OPEN_IN_BROWSER_RE = re.compile(
    rf"^(?:open|launch|start|go\s+to|visit)\s+(.+?)\s+(?:in|on|using|with)\s+({_BROWSER_NAMES_RX})$",
    re.I,
)
_OPEN_RE = re.compile(
    r"^(?:open|launch|start|go\s+to|visit)\s+(.+?)(?:\s+from\s+(?:my\s+)?(?:desktop|pc|computer))?$",
    re.I,
)
_BROWSER_FIRST_RE = re.compile(
    rf"^(?:open|launch|use)\s+({_BROWSER_NAMES_RX})\s+(?:and\s+)?(?:open|go\s+to|visit)\s+(.+)$",
    re.I,
)


def _find_browser_exe(browser_name: str) -> str | None:
    low = browser_name.strip().lower()
    for raw in BROWSERS.get(low, []):
        expanded = os.path.expandvars(raw)
        if Path(expanded).is_file():
            return expanded
    for candidate in (f"{low}.exe", "msedge.exe" if "edge" in low else ""):
        if candidate:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def _find_shortcut(app_name: str) -> Path | None:
    """Fuzzy-match an installed Start Menu or Desktop .lnk shortcut."""
    target = app_name.strip().lower()
    if not target:
        return None
    roots = [
        Path.home() / "OneDrive" / "Desktop",
        Path.home() / "Desktop",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    partial: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for p in root.rglob("*.lnk"):
                stem = p.stem.lower()
                if stem == target:
                    return p
                if partial is None and target in stem:
                    partial = p
        except OSError:
            continue
    return partial


def _find_app_target(app_name: str) -> tuple[str, str] | None:
    """Return ('exe'|'shortcut'|'uri', path) for a known/installed Windows app."""
    low = app_name.strip().strip(" .\"'").lower()
    if not low or low in KNOWN_SITES:
        return None
    direct = KNOWN_APPS.get(low)
    if direct:
        if direct.endswith(":"):
            return ("uri", direct)
        expanded = os.path.expandvars(direct)
        if Path(expanded).is_file():
            return ("exe", expanded)
        found = shutil.which(expanded)
        if found:
            return ("exe", found)
    # Fallback: check Start Menu & Desktop shortcuts
    lnk = _find_shortcut(low)
    if lnk is not None:
        return ("shortcut", str(lnk))
    return None


def _resolve_url(target: str) -> str:
    clean = target.strip().strip("\"' .")
    low = clean.lower()
    if low in KNOWN_SITES:
        return KNOWN_SITES[low]
    if low.startswith(("http://", "https://")):
        return clean
    if "." in low and " " not in low:
        return f"https://{clean}"
    return f"https://www.google.com/search?q={quote_plus(clean)}"


def _open_url(url: str, browser: str | None = None) -> tuple[bool, str]:
    if browser:
        exe = _find_browser_exe(browser)
        if exe:
            subprocess.Popen(
                [exe, url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
            return True, f"Opened {url} in {browser.title()}"
    webbrowser.open(url)
    note = f"Opened {url} in default browser" + (f" ({browser.title()} not found)" if browser else "")
    return True, note


def resolve_youtube_video_url(query: str, timeout_s: float = 6.0) -> str:
    """Resolve a YouTube query to the top matching watch URL, falling back to search results."""
    search_url = SEARCH_TEMPLATES["youtube"].format(q=quote_plus(query))
    req = urllib.request.Request(
        search_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            html = resp.read(1_500_000).decode("utf-8", errors="ignore")
        # Prefer the first primary videoRenderer videoId so the top episode plays directly.
        m = re.search(r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html)
        if not m:
            m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html)
        if m:
            return f"https://www.youtube.com/watch?v={m.group(1)}"
    except (urllib.error.URLError, TimeoutError, OSError):
        pass
    return search_url


@dataclass(frozen=True)
class ParsedCommand:
    kind: str  # "open_url" | "open_app" | "search" | "play_youtube" | "llm"
    target: str = ""
    query: str = ""
    browser: str | None = None


def parse_command(text: str) -> ParsedCommand:
    """Parse natural-language commands like 'open YouTube in Chrome' or 'play <video>' cleanly."""
    clean = _POLITE_PREFIX_RE.sub("", (text or "").strip()).strip().rstrip(".!")
    if not clean:
        return ParsedCommand("llm", target="")

    # 1. "play <video> [on youtube] [in chrome]" -> resolves directly to top /watch?v=... URL
    m_play = _PLAY_RE.match(clean)
    if m_play:
        query = m_play.group(1).strip().strip("\"'")
        browser = m_play.group(2).strip() if m_play.group(2) else None
        # Strip trailing "on youtube" if regex didn't separate it from browser
        query = re.sub(r"\s+(?:on|in)\s+(?:youtube|yt)$", "", query, flags=re.I).strip()
        return ParsedCommand(
            "play_youtube",
            target=SEARCH_TEMPLATES["youtube"].format(q=quote_plus(query)),
            query=query,
            browser=browser,
        )

    # 2. "open Chrome and go to YouTube" / "use Edge to open GitHub"
    m_bf = _BROWSER_FIRST_RE.match(clean)
    if m_bf:
        browser, dest = m_bf.group(1).strip(), m_bf.group(2).strip()
        return ParsedCommand("open_url", target=_resolve_url(dest), browser=browser)

    # 2. "search <query> on youtube [in chrome]" / "play <song> on youtube"
    m_so = _SEARCH_ON_IN_RE.match(clean)
    if m_so:
        query, site, browser = m_so.group(1).strip(), m_so.group(2).strip().lower(), m_so.group(3)
        if site in BROWSERS:
            return ParsedCommand(
                "search",
                target=SEARCH_TEMPLATES["google"].format(q=quote_plus(query)),
                query=query,
                browser=browser or site,
            )
        if site in SEARCH_TEMPLATES:
            return ParsedCommand(
                "search",
                target=SEARCH_TEMPLATES[site].format(q=quote_plus(query)),
                query=query,
                browser=browser.strip() if browser else None,
            )

    # 3. "open YouTube in Chrome" / "open google.com on Edge"
    m_ob = _OPEN_IN_BROWSER_RE.match(clean)
    if m_ob:
        dest, browser = m_ob.group(1).strip(), m_ob.group(2).strip()
        return ParsedCommand("open_url", target=_resolve_url(dest), browser=browser)

    # 4. "search <query> [in chrome]" / "google <query>"
    m_ss = _SEARCH_SIMPLE_RE.match(clean)
    if m_ss:
        query = m_ss.group(1).strip().strip("\"'")
        browser = m_ss.group(2).strip() if m_ss.group(2) else None
        return ParsedCommand(
            "search",
            target=SEARCH_TEMPLATES["google"].format(q=quote_plus(query)),
            query=query,
            browser=browser,
        )

    # 5. "open <site or app>"
    m_op = _OPEN_RE.match(clean)
    if m_op:
        dest = m_op.group(1).strip().strip("\"'")
        low = dest.lower()
        if low in KNOWN_SITES or low.startswith(("http://", "https://")) or ("." in low and " " not in low):
            return ParsedCommand("open_url", target=_resolve_url(dest))
        if _find_app_target(dest) is not None:
            return ParsedCommand("open_app", target=dest)
        # If it looks like a short website phrase (e.g. "open youtube"), treat as URL/search instead of error!
        return ParsedCommand("search", target=SEARCH_TEMPLATES["google"].format(q=quote_plus(dest)), query=dest)

    return ParsedCommand("llm", target=clean)


@dataclass
class TaskReport:
    task: str
    mode: str
    status: str  # "completed" | "blocked" | "cancelled" | "stopped"
    duration_ms: float
    verdict: Verdict
    steps: list[str] = field(default_factory=list)
    summary: str = ""

    def format_markdown(self) -> str:
        lines = [
            "### CursorFlow Task Report",
            f"- **Task:** `{self.task}`",
            f"- **Mode:** `{self.mode}`",
            f"- **Status:** **{self.status.upper()}** ({self.duration_ms:.1f} ms)",
            f"- **Safety:** `{self.verdict.decision}` ({self.verdict.category}) — {self.verdict.reason}",
        ]
        if self.steps:
            lines.append("- **Steps:**")
            for s in self.steps:
                lines.append(f"  - {s}")
        if self.summary:
            lines.append(f"- **Summary:** {self.summary}")
        return "\n".join(lines)


def _gateway_endpoint(cfg: CursorFlowConfig) -> tuple[str, str | None]:
    conn = get_connector(cfg.provider)
    base_url = (cfg.custom_base_url or (conn.base_url if conn else "") or "").rstrip("/")
    api_key = cfg.get_api_key(cfg.provider) or cfg.get_api_key("custom")
    return base_url, api_key


def _call_gateway(cfg: CursorFlowConfig, task: str) -> tuple[str | None, str | None]:
    """Call configured OpenAI-compatible gateway. Returns (reply, error_message)."""
    base_url, api_key = _gateway_endpoint(cfg)
    if not base_url:
        return None, "No gateway base URL configured (set it in Settings → API Connector)."
    if not api_key and cfg.provider not in ("ollama", "lmstudio"):
        key_name = cfg.env_key_name(cfg.provider) or "CURSORFLOW_API_KEY"
        return None, f"No API key found for {cfg.provider} ({key_name}). Add it in Settings → API Connector."

    url = f"{base_url}/chat/completions"
    payload = {
        "model": cfg.model,
        "messages": [
            {
                "role": "system",
                "content": "You are CursorFlow, a concise desktop assistant. Reply in 1-2 short sentences with the exact action or answer.",
            },
            {"role": "user", "content": task},
        ],
        "max_tokens": 220,
        "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=14) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            choices = data.get("choices") or []
            if choices:
                return ((choices[0].get("message") or {}).get("content") or "").strip(), None
            return None, "Gateway returned an empty response."
    except urllib.error.HTTPError as exc:
        return None, f"Gateway HTTP {exc.code}: {exc.reason}"
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        return None, f"Gateway error: {exc}"


def test_gateway(cfg: CursorFlowConfig) -> tuple[bool, str, float]:
    """Ping the configured LLM gateway and return (ok, message, latency_ms)."""
    t0 = time.perf_counter()
    reply, err = _call_gateway(cfg, "Reply with the single word: OK")
    ms = (time.perf_counter() - t0) * 1000
    if reply:
        return True, f"Connected ({ms:.0f} ms): {reply[:60]}", ms
    return False, err or "No response from gateway.", ms


class TaskRunner:
    def __init__(self, cfg: CursorFlowConfig) -> None:
        self.cfg = cfg
        self.stop_event = threading.Event()
        self._reports: list[TaskReport] = []

    def emergency_stop(self) -> None:
        self.stop_event.set()

    def clear_stop(self) -> None:
        self.stop_event.clear()

    @property
    def reports(self) -> list[TaskReport]:
        return list(self._reports)

    def execute(
        self,
        task: str,
        *,
        animate: bool = True,
        confirm_cb: Callable[[Verdict, str], bool] | None = None,
        log_cb: Callable[[str], None] | None = None,
    ) -> TaskReport:
        t0 = time.perf_counter()
        self.clear_stop()
        steps: list[str] = []

        def emit(msg: str) -> None:
            steps.append(msg)
            if log_cb:
                log_cb(msg)

        verdict = evaluate_action(task, self.cfg)
        emit(f"Safety check: {verdict.decision} ({verdict.category})")

        if verdict.decision == "block":
            report = TaskReport(
                task=task,
                mode=self.cfg.mode,
                status="blocked",
                duration_ms=(time.perf_counter() - t0) * 1000,
                verdict=verdict,
                steps=steps,
                summary=verdict.reason,
            )
            self._reports.append(report)
            return report

        if verdict.decision == "confirm":
            allowed = confirm_cb(verdict, task) if confirm_cb else False
            if not allowed:
                emit("User cancelled action at Safety Guard prompt.")
                report = TaskReport(
                    task=task,
                    mode=self.cfg.mode,
                    status="cancelled",
                    duration_ms=(time.perf_counter() - t0) * 1000,
                    verdict=verdict,
                    steps=steps,
                    summary="Cancelled by user before execution.",
                )
                self._reports.append(report)
                return report
            emit("User approved action.")

        parts = [p.strip() for p in _CHAIN_SPLIT_RE.split(task.strip()) if p.strip()]
        if not parts:
            parts = [task.strip()]

        overlay: CursorOverlay | None = CursorOverlay(style=self.cfg.cursor_style) if animate else None
        summaries: list[str] = []
        try:
            if overlay:
                overlay.move_to(640, 320, label="LOADING", action="loading", animate=False)
            for idx, part in enumerate(parts):
                if self.stop_event.is_set():
                    return self._stopped(task, t0, verdict, steps)
                parsed = parse_command(part)
                if parsed.kind == "play_youtube":
                    if self.cfg.mode != "dry-run":
                        watch_url = resolve_youtube_video_url(parsed.query)
                        _ok, msg = _open_url(watch_url, browser=parsed.browser)
                        summaries.append(msg)
                    else:
                        btxt = f" in {parsed.browser.title()}" if parsed.browser else ""
                        summaries.append(f"[dry-run] Would resolve & play '{parsed.query}' on YouTube{btxt}")
                    emit(summaries[-1])
                elif parsed.kind in ("open_url", "search"):
                    if self.cfg.mode != "dry-run":
                        _ok, msg = _open_url(parsed.target, browser=parsed.browser)
                        summaries.append(msg)
                    else:
                        btxt = f" in {parsed.browser.title()}" if parsed.browser else ""
                        summaries.append(f"[dry-run] Would open {parsed.target}{btxt}")
                    emit(summaries[-1])
                elif parsed.kind == "open_app":
                    found = _find_app_target(parsed.target)
                    if found is None:
                        summaries.append(f"Could not locate app '{parsed.target}' on this PC.")
                    elif self.cfg.mode != "dry-run":
                        kind, path = found
                        try:
                            if kind == "shortcut" or kind == "uri":
                                os.startfile(path)  # type: ignore[attr-defined]
                            else:
                                subprocess.Popen(
                                    [path],
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                                )
                            summaries.append(f"Opened {parsed.target}")
                        except OSError as exc:
                            summaries.append(f"Failed to open {parsed.target}: {exc}")
                    else:
                        summaries.append(f"[dry-run] Would open app {parsed.target}")
                    emit(summaries[-1])
                else:
                    reply, err = _call_gateway(self.cfg, part)
                    if reply:
                        summaries.append(reply)
                        emit(f"AI ({self.cfg.provider}/{self.cfg.model}): {reply}")
                    else:
                        summaries.append(err or f"Planned '{part}' in {self.cfg.mode} mode.")
                        emit(summaries[-1])
                if idx < len(parts) - 1 and self._wait(0.08):
                    return self._stopped(task, t0, verdict, steps)

            if overlay:
                overlay.pulse("done", "DONE")
                self._wait(0.22)
        finally:
            if overlay:
                overlay.close()

        emit("Report generated")
        report = TaskReport(
            task=task,
            mode=self.cfg.mode,
            status="completed",
            duration_ms=(time.perf_counter() - t0) * 1000,
            verdict=verdict,
            steps=steps,
            summary=" | ".join(summaries),
        )
        self._reports.append(report)
        return report

    def _wait(self, duration_s: float) -> bool:
        return self.stop_event.wait(timeout=duration_s)

    def _stopped(self, task: str, t0: float, verdict: Verdict, steps: list[str]) -> TaskReport:
        steps.append("Emergency stop triggered (Esc ×2).")
        report = TaskReport(
            task=task,
            mode=self.cfg.mode,
            status="stopped",
            duration_ms=(time.perf_counter() - t0) * 1000,
            verdict=verdict,
            steps=steps,
            summary="Stopped immediately via Double-Escape emergency stop.",
        )
        self._reports.append(report)
        return report
