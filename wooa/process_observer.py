"""C3 process observer: read-only snapshot, no elevation, never terminates.

Each field that cannot be read is recorded as None with a reason. Per-process
memory values are never summed into a system total (design 7.3).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import psutil

from .models import ErrorCode, ProcessRecord, ProcessSnapshot, StageError

# Core Windows and security processes. Matching any of these marks the
# process protected; this list is deliberately conservative (over-inclusive).
PROTECTED_NAMES = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "services.exe", "lsass.exe", "lsaiso.exe", "winlogon.exe",
    "svchost.exe", "fontdrvhost.exe", "dwm.exe", "memory compression", "memcompression",
    "secure system", "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe",
    "mpdefendercoreservice.exe", "smartscreen.exe", "spoolsv.exe",
    "audiodg.exe", "wudfhost.exe", "sihost.exe", "ctfmon.exe", "explorer.exe",
}

# Plain-language explanations shown inline (NFR-13). Descriptive only.
EXPLANATIONS = {
    "svchost.exe": "Service Host: Windows runs many background services inside copies of this program.",
    "msmpeng.exe": "Microsoft Defender antivirus engine (security software).",
    "dwm.exe": "Desktop Window Manager: draws windows and visual effects on screen.",
    "explorer.exe": "Windows Explorer: the taskbar, Start menu and File Explorer windows.",
    "lsass.exe": "Local Security Authority: handles Windows sign-in and security policy.",
    "csrss.exe": "Client/Server Runtime: a core part of Windows that must keep running.",
    "memory compression": "Windows compresses rarely used memory here to save RAM.",
    "memcompression": "Windows compresses rarely used memory here to save RAM.",
    "system": "The Windows kernel and drivers.",
    "searchindexer.exe": "Windows Search indexer: builds the index used when you search files.",
    "msedge.exe": "Microsoft Edge web browser (each tab/extension can be a separate process).",
    "chrome.exe": "Google Chrome web browser (each tab/extension can be a separate process).",
    "msedgewebview2.exe": "Edge WebView2: lets other apps show web content using Edge.",
    "runtimebroker.exe": "Runtime Broker: checks permissions for Microsoft Store apps.",
    "ollama.exe": "Ollama local model runtime (used by this assistant's AI stage, if running).",
}

FIELDS = ("name", "exe", "username", "create_time", "memory_info")


def _read_field(proc: psutil.Process, field: str):
    try:
        value = getattr(proc, field)()
        if field == "memory_info":
            value = value.rss
        if value in ("", None):
            return None, "not reported by Windows"
        return value, None
    except psutil.AccessDenied:
        return None, "access denied (standard-user privileges)"
    except psutil.ZombieProcess:
        return None, "process is a zombie"
    except psutil.NoSuchProcess:
        raise
    except OSError as e:
        return None, f"OS error: {e}"


def classify(rec: ProcessRecord) -> None:
    name = (rec.name or "").lower()
    if rec.pid in (0, 4):
        rec.protected, rec.protected_reason = True, "core Windows process id"
    elif name in PROTECTED_NAMES:
        rec.protected, rec.protected_reason = True, "core Windows or security process name"
    elif rec.exe and rec.exe.lower().startswith(("c:\\windows\\system32", "c:\\windows\\syswow64")):
        rec.protected, rec.protected_reason = True, "runs from the Windows system folder"
    rec.identity_known = rec.name is not None and rec.exe is not None
    rec.explanation = EXPLANATIONS.get(name)


def capture() -> ProcessSnapshot:
    t0 = time.perf_counter()
    sample_time = datetime.now(timezone.utc)
    errors: list[StageError] = []
    try:
        vm = psutil.virtual_memory()
        total, used = vm.total, vm.total - vm.available
    except Exception as e:  # pragma: no cover - defensive
        total = used = None
        errors.append(StageError(code=ErrorCode.ACCESS_DENIED, message=f"system memory unavailable: {e}"))

    records: list[ProcessRecord] = []
    for proc in psutil.process_iter():
        try:
            values, missing = {}, {}
            with proc.oneshot():
                for f in FIELDS:
                    v, reason = _read_field(proc, f)
                    values[f] = v
                    if reason:
                        missing["memory_bytes" if f == "memory_info" else f] = reason
            rec = ProcessRecord(
                pid=proc.pid, name=values["name"], exe=values["exe"],
                username=values["username"], create_time=values["create_time"],
                memory_bytes=values["memory_info"], unavailable=missing,
            )
            classify(rec)
            records.append(rec)
        except psutil.NoSuchProcess:
            continue  # exited during the snapshot; not an error

    return ProcessSnapshot(
        sample_time=sample_time,
        total_ram=total,
        system_used_memory=used,
        system_memory_metric="total - available (psutil.virtual_memory)",
        memory_metric_name="RSS / working set bytes (psutil memory_info().rss)",
        processes=records,
        errors=errors,
        duration_s=round(time.perf_counter() - t0, 3),
    )
