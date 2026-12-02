import datetime
import threading
import time
from typing import Any, Optional

from app.ingestion import IngestionPipeline


class InputFolderWatcher:
    """
    Background daemon watcher that monitors INPUT_DIR at regular intervals,
    triggers IngestionPipeline automatically, and reports status and recent events.
    """

    def __init__(self, pipeline: IngestionPipeline, poll_interval: float = 5.0):
        self.pipeline = pipeline
        self.poll_interval = max(0.5, float(poll_interval))

        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._scan_lock = threading.Lock()

        self.is_running: bool = False
        self.is_processing: bool = False
        self.last_scan_at: Optional[str] = None
        self.processed_count: int = 0
        self.failed_count: int = 0
        self.recent_events: list[dict[str, Any]] = []
        self.scan_progress: dict[str, Any] = {
            "total": 0,
            "current": 0,
            "current_file": None,
            "processed": 0,
            "duplicates": 0,
            "failed": 0,
        }

    def _log_event(self, event_type: str, message: str, details: Optional[dict] = None) -> None:
        event = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "type": event_type,
            "message": message,
            "details": details or {},
        }
        self.recent_events.append(event)
        if len(self.recent_events) > 100:
            self.recent_events = self.recent_events[-100:]

    def start(self) -> None:
        """Starts the folder watcher daemon thread."""
        if self.is_running:
            return

        self._stop_event.clear()
        self.is_running = True
        self._thread = threading.Thread(target=self._run_loop, name="InputWatcherThread", daemon=True)
        self._thread.start()
        self._log_event("info", f"Watcher avviato (intervallo polling: {self.poll_interval}s)")

    def stop(self, timeout: float = 2.0) -> None:
        """Stops the folder watcher daemon thread cleanly."""
        if not self.is_running:
            return

        self.is_running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._log_event("info", "Watcher arrestato.")

    def trigger_scan_now(self) -> dict:
        """Manually triggers an immediate scan of the input folder."""
        if not self._scan_lock.acquire(blocking=False):
            return {
                "status": "already_processing",
                "message": "Scansione già in corso in background.",
                "processed": [],
                "duplicates": [],
                "failed": [],
            }

        try:
            self.is_processing = True
            scan_time = datetime.datetime.now(datetime.timezone.utc).isoformat()
            self.last_scan_at = scan_time

            def _on_progress(prog: dict[str, Any]) -> None:
                self.scan_progress = prog

            result = self.pipeline.scan_and_process_input_dir(progress_callback=_on_progress)

            num_proc = len(result.get("processed", []))
            num_dups = len(result.get("duplicates", []))
            num_fail = len(result.get("failed", []))

            self.processed_count += num_proc
            self.failed_count += num_fail

            if num_proc > 0 or num_dups > 0 or num_fail > 0:
                self._log_event(
                    "scan_completed",
                    f"Scansione completata: {num_proc} elaborati, {num_dups} duplicati, {num_fail} errori.",
                    {
                        "processed": [p.get("title") for p in result.get("processed", [])],
                        "duplicates": [d.get("title") for d in result.get("duplicates", [])],
                        "failed": [f.get("file") for f in result.get("failed", [])],
                    },
                )

            return result

        finally:
            self.is_processing = False
            self._scan_lock.release()

    def _run_loop(self) -> None:
        """Continuous polling loop running in the daemon thread."""
        while not self._stop_event.is_set():
            try:
                self.trigger_scan_now()
            except Exception as e:
                self._log_event("error", f"Eccezione durante la scansione: {e}")

            # Sleep wait checking the stop flag
            self._stop_event.wait(self.poll_interval)

    def get_status(self) -> dict:
        """Returns the current state and metrics of the watcher."""
        return {
            "is_running": self.is_running,
            "is_processing": self.is_processing,
            "last_scan_at": self.last_scan_at,
            "processed_count": self.processed_count,
            "failed_count": self.failed_count,
            "scan_progress": dict(self.scan_progress),
            "recent_events": list(self.recent_events[-20:]),
        }
