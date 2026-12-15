"""Success / failure / latency of each upstream provider, for the diagnostics endpoint."""
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, Optional

_lock = threading.Lock()
_stats: Dict[str, Dict[str, Any]] = {
    name: {"last_success": None, "last_failure": None, "consecutive_failures": 0, "latencies": deque(maxlen=10)}
    for name in ("OPENAQ", "DATA_GOV_IN", "OPEN_METEO", "NASA_FIRMS")
}


def record(provider: str, ok: bool, latency: Optional[float] = None) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _lock:
        s = _stats[provider]
        s["last_success" if ok else "last_failure"] = now
        s["consecutive_failures"] = 0 if ok else s["consecutive_failures"] + 1
        if latency is not None:
            s["latencies"].append(latency)


def snapshot() -> Dict[str, Any]:
    out = {}
    with _lock:
        for name, s in _stats.items():
            lat = s["latencies"]
            if s["last_success"] is None and s["last_failure"] is None:
                status = "NOT_CALLED"
            else:
                status = "HEALTHY" if s["consecutive_failures"] == 0 else (
                    "DEGRADED" if s["consecutive_failures"] < 3 else "UNHEALTHY")
            out[name] = {"status": status, "consecutive_failures": s["consecutive_failures"],
                         "average_latency_s": round(sum(lat) / len(lat), 3) if lat else None,
                         "last_success": s["last_success"], "last_failure": s["last_failure"]}
    return out
