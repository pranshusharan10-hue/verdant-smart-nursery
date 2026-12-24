"""Guided deterministic failure demonstration runner (dry tomato + no-flow blackout)."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import logging
import threading
import time
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from db import Database
from ingest import TelemetryIngestor
from validation import VALID_FAULTS
from ws import WsHub

logger = logging.getLogger("nursery.demo")

DEMO_ZONE = "tomato"
DEMO_DEVICE = "sim-tomato"
DEMO_DRY_SOIL = 29.0
DEMO_LOW = 35.0
DEMO_HIGH = 55.0
DEMO_BLACKOUT_SECONDS = 20
OTHER_ZONES = ("aloe", "mint", "orchid")

STEP_DEFS = (
    ("prepare", "Prepare dry Tomato with no-flow fault", "Soil <= 35%, no_flow active, pump ON, unlocked"),
    ("blackout", "Interrupt Tomato telemetry (20s blackout)", "Blackout command applied while pump is ON"),
    ("stale", "Detect stale telemetry (>6s)", "Tomato marks stale with no fabricated readings"),
    ("unaffected", "Keep unaffected zones updating", "Aloe, Mint, and Orchid stay fresh and advance seq"),
    ("recover", "Reconnect and capture recovery event", "Automatic return with recovery_summary event"),
    ("cutoff", "Verify local pump shutdown & timestamp", "Locked, pump OFF, timeout_lock, local_cutoff_at recorded"),
    ("lockout", "Verify lockout blocks manual watering", "manual_water rejected with reason timeout_lock"),
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _initial_steps() -> list[dict[str, object]]:
    return [
        {
            "id": sid,
            "label": label,
            "expected": expected,
            "observed": None,
            "status": "pending",
            "started_at": None,
            "completed_at": None,
        }
        for sid, label, expected in STEP_DEFS
    ]


class DemoRunner:
    def __init__(self, db: Database, ingestor: TelemetryIngestor, ws_hub: WsHub | None = None) -> None:
        self._db = db
        self._ingestor = ingestor
        self._ws_hub = ws_hub
        self._lock = threading.Lock()
        self._transition_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._state: dict[str, object] = self._idle_state()

    @staticmethod
    def _idle_state() -> dict[str, object]:
        return {
            "source": "simulated",
            "run_id": None,
            "zone": DEMO_ZONE,
            "status": "idle",
            "summary": None,
            "started_at": None,
            "finished_at": None,
            "restore_available": False,
            "saved_snapshot": None,
            "failure_explanation": None,
            "steps": _initial_steps(),
            "evidence": {},
        }

    def load_latest(self) -> None:
        try:
            with self._db._pool.connection(timeout=2.0) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT payload, status FROM demo_runs ORDER BY started_at DESC LIMIT 1"
                    )
                    row = cur.fetchone()
        except Exception:
            return
        if not row:
            return
        payload = dict(row[0])
        # Mark interrupted running demo as failed so user can safely restore.
        if payload.get("status") in ("running", "restoring"):
            payload["status"] = "failed"
            payload["summary"] = "FAIL"
            payload["failure_explanation"] = "Demo interrupted by API restart; click Restore to recover Tomato."
            payload["restore_available"] = payload.get("saved_snapshot") is not None
            payload["finished_at"] = _utc_now()
        with self._lock:
            self._state = payload

    def get_status(self) -> dict[str, object]:
        with self._lock:
            return deepcopy(self._state)

    def _persist_and_broadcast(self) -> dict[str, object]:
        with self._lock:
            snap = deepcopy(self._state)
        run_id = snap.get("run_id")
        saved = snap.get("saved_snapshot")
        started_at = snap.get("started_at")
        if run_id and saved is not None and started_at:
            try:
                with self._db._pool.connection(timeout=2.0) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO demo_runs (run_id, zone, status, saved_snapshot, payload, started_at, finished_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (run_id) DO UPDATE SET
                                status = EXCLUDED.status,
                                saved_snapshot = EXCLUDED.saved_snapshot,
                                payload = EXCLUDED.payload,
                                updated_at = NOW(),
                                finished_at = EXCLUDED.finished_at
                            """,
                            (
                                run_id,
                                DEMO_ZONE,
                                str(snap["status"]),
                                Jsonb(saved),
                                Jsonb(snap),
                                started_at,
                                snap.get("finished_at"),
                            ),
                        )
                    conn.commit()
            except Exception as exc:
                logger.warning("demo persist failed: %s", exc.__class__.__name__)
        if self._ws_hub is not None:
            self._ws_hub.publish({"type": "demo", "data": snap}, zone=DEMO_ZONE)
        return snap

    def _update_step(
        self,
        step_id: str,
        status: str,
        observed: str | None = None,
        *,
        mark_started: bool = False,
        mark_completed: bool = False,
    ) -> None:
        now = _utc_now()
        with self._lock:
            for step in self._state["steps"]:  # type: ignore[index]
                if step["id"] == step_id:
                    step["status"] = status
                    if observed is not None:
                        step["observed"] = observed
                    if mark_started and not step["started_at"]:
                        step["started_at"] = now
                    if mark_completed:
                        step["completed_at"] = now
                    break
        self._persist_and_broadcast()

    def _set_evidence(self, **kwargs: object) -> None:
        with self._lock:
            ev = dict(self._state.get("evidence") or {})
            ev.update(kwargs)
            self._state["evidence"] = ev
        self._persist_and_broadcast()

    def _send_cmd(
        self,
        action: str,
        params: dict[str, object],
        ttl_seconds: int = 10,
        timeout_s: float = 12.0,
    ) -> dict[str, object]:
        cmd_id = str(uuid4())
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=ttl_seconds)
        record, _ = self._db.create_command(
            cmd_id,
            DEMO_DEVICE,
            DEMO_ZONE,
            action,
            params,
            issued_at,
            expires_at,
        )
        mqtt_payload = {
            "schema_version": 1,
            "command_id": cmd_id,
            "device_id": DEMO_DEVICE,
            "zone": DEMO_ZONE,
            "action": action,
            "params": params,
            "issued_at": issued_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "source": "demo",
        }
        if not self._ingestor.publish_command(DEMO_DEVICE, mqtt_payload):
            self._db.mark_command_failed(cmd_id, "mqtt_unavailable")
            raise RuntimeError("MQTT broker unavailable while sending demo command")
        if self._ws_hub is not None:
            self._ws_hub.publish({"type": "command", "data": record}, zone=DEMO_ZONE)

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self._cancel_event.is_set():
                raise InterruptedError("Demo cancelled")
            cur = self._db.fetch_command(DEMO_ZONE, cmd_id)
            if cur and cur["status"] != "pending":
                return cur
            time.sleep(0.25)
        return self._db.fetch_command(DEMO_ZONE, cmd_id) or record

    def _zones_map(self) -> dict[str, dict[str, object]]:
        return {str(z["zone"]): z for z in self._db.fetch_zones()}

    def start(self) -> tuple[dict[str, object], bool]:
        # Serialize snapshot capture, persistence and thread launch across requests.
        with self._transition_lock:
            return self._start()

    def _start(self) -> tuple[dict[str, object], bool]:
        if not self._ingestor.health_snapshot()["mqtt_connected"]:
            raise ConnectionError("mqtt broker unavailable")
        with self._lock:
            if self._state["status"] in ("running", "restoring"):
                return deepcopy(self._state), False
            # Keep any un-restored snapshot so repeated demo runs never clobber original settings.
            existing_saved = (
                deepcopy(self._state["saved_snapshot"])
                if self._state.get("restore_available") and self._state.get("saved_snapshot")
                else None
            )

        if existing_saved is None:
            zmap = self._zones_map()
            tomato = zmap.get(DEMO_ZONE)
            if not tomato:
                raise LookupError("tomato zone telemetry unavailable")
            latest = tomato["latest"]  # type: ignore[index]
            existing_saved = {
                "soil_percent": latest.get("soil_percent"),
                "low_threshold": latest.get("low_threshold", DEMO_LOW),
                "high_threshold": latest.get("high_threshold", DEMO_HIGH),
                "mode": latest.get("mode", "auto"),
                "rain": bool(latest.get("rain", False)),
                "faults": list(latest.get("faults") or []),
                "locked": bool(latest.get("locked", False)),
            }

        run_id = str(uuid4())
        self._cancel_event = threading.Event()
        with self._lock:
            self._state = {
                "source": "simulated",
                "run_id": run_id,
                "zone": DEMO_ZONE,
                "status": "running",
                "summary": None,
                "started_at": _utc_now(),
                "finished_at": None,
                "restore_available": True,
                "saved_snapshot": existing_saved,
                "failure_explanation": None,
                "steps": _initial_steps(),
                "evidence": {},
            }
        snap = self._persist_and_broadcast()
        t = threading.Thread(target=self._run_demo, args=(run_id,), name="demo-runner", daemon=True)
        self._thread = t
        t.start()
        return snap, True

    def restore(self) -> tuple[dict[str, object], bool]:
        with self._transition_lock:
            return self._restore()

    def _restore(self) -> tuple[dict[str, object], bool]:
        if not self._ingestor.health_snapshot()["mqtt_connected"]:
            raise ConnectionError("mqtt broker unavailable")
        with self._lock:
            if (self._state["status"] == "restoring" or not self._state.get("restore_available")
                    or not self._state.get("saved_snapshot")):
                return deepcopy(self._state), False
            saved = deepcopy(self._state.get("saved_snapshot"))
            run_id = self._state.get("run_id") or str(uuid4())
            self._state["run_id"] = run_id
            self._state["status"] = "restoring"
            self._state["failure_explanation"] = None
            prev_thread = self._thread
        self._cancel_event.set()
        if prev_thread and prev_thread.is_alive() and prev_thread is not threading.current_thread():
            prev_thread.join(timeout=2.0)

        self._cancel_event = threading.Event()
        snap = self._persist_and_broadcast()
        t = threading.Thread(target=self._run_restore, args=(saved,), name="demo-restore", daemon=True)
        self._thread = t
        t.start()
        return snap, True

    def _fail(self, step_id: str, observed: str, explanation: str) -> None:
        self._update_step(step_id, "fail", observed, mark_completed=True)
        with self._lock:
            self._state["status"] = "failed"
            self._state["summary"] = "FAIL"
            self._state["finished_at"] = _utc_now()
            self._state["failure_explanation"] = explanation
            self._state["restore_available"] = True
        self._persist_and_broadcast()

    def _run_demo(self, run_id: str) -> None:
        current_step = "prepare"
        try:
            # Step 1: Prepare deterministic dry tomato with no_flow while pump runs.
            self._update_step("prepare", "running", "Configuring dry Tomato with no_flow fault…", mark_started=True)
            baseline_zones = self._zones_map()
            other_pre_seqs = {
                z: int(baseline_zones[z]["latest"]["seq"])  # type: ignore[index]
                for z in OTHER_ZONES
                if z in baseline_zones
            }
            for action, params in (
                ("reset", {"clear_faults": True}),
                ("set_rain", {"enabled": False}),
                ("set_thresholds", {"low": DEMO_LOW, "high": DEMO_HIGH}),
                ("set_fault", {"fault": "no_flow", "enabled": True}),
                ("set_soil", {"soil_percent": DEMO_DRY_SOIL}),
                ("auto", {}),
            ):
                ack = self._send_cmd(action, params)
                if ack["status"] != "applied":
                    self._fail("prepare", f"{action} -> {ack['status']}", f"Setup command '{action}' was not applied ({ack.get('reason')}).")
                    return

            # Wait for real telemetry confirming dry soil + pump ON + no_flow active.
            pump_row = None
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                if self._cancel_event.is_set():
                    return
                t = self._zones_map().get(DEMO_ZONE)
                if t:
                    lat = t["latest"]  # type: ignore[index]
                    if (
                        not lat.get("locked")
                        and lat.get("pump_on") is True
                        and "no_flow" in (lat.get("faults") or [])
                        and lat.get("soil_percent") is not None
                        and float(lat["soil_percent"]) <= DEMO_LOW
                    ):
                        pump_row = t
                        break
                time.sleep(0.4)
            if pump_row is None:
                self._fail("prepare", "Tomato did not enter watering with no_flow", "Timed out waiting for dry Tomato pump ON telemetry.")
                return
            p_lat = pump_row["latest"]  # type: ignore[index]
            self._set_evidence(
                pump_started_at=p_lat["timestamp"],
                pump_started_seq=p_lat["seq"],
                initial_soil_percent=p_lat["soil_percent"],
            )
            self._update_step(
                "prepare",
                "pass",
                f"Soil {p_lat['soil_percent']}% · no_flow active · pump ON (seq #{p_lat['seq']})",
                mark_completed=True,
            )

            # Step 2: Start 20s blackout while pump is ON.
            current_step = "blackout"
            self._update_step("blackout", "running", "Issuing 20s telemetry blackout on Tomato…", mark_started=True)
            b_ack = self._send_cmd("blackout", {"duration_seconds": DEMO_BLACKOUT_SECONDS})
            if b_ack["status"] != "applied":
                self._fail("blackout", f"blackout -> {b_ack['status']}", f"Blackout command rejected ({b_ack.get('reason')}).")
                return
            blackout_start_mono = time.monotonic()
            blackout_started_at = b_ack.get("acked_at") or _utc_now()
            snap_after_b = self._zones_map().get(DEMO_ZONE)
            pre_blackout_id = int(snap_after_b["latest"]["id"]) if snap_after_b else 0  # type: ignore[index]
            pre_blackout_last_seen = str(snap_after_b["last_seen_at"]) if snap_after_b else ""
            self._set_evidence(
                blackout_started_at=blackout_started_at,
                blackout_duration_seconds=DEMO_BLACKOUT_SECONDS,
                pre_blackout_last_seen_at=pre_blackout_last_seen,
                pre_blackout_id=pre_blackout_id,
            )
            self._update_step(
                "blackout",
                "pass",
                f"Blackout started at {blackout_started_at} (20s, >16s pump timeout)",
                mark_completed=True,
            )

            # Step 3: Wait for real stale detection (>6s) with zero new Tomato rows.
            current_step = "stale"
            self._update_step("stale", "running", "Monitoring Tomato for silence past 6s stale threshold…", mark_started=True)
            stale_deadline = time.monotonic() + 14.0
            stale_obs = None
            while time.monotonic() < stale_deadline:
                if self._cancel_event.is_set():
                    return
                t = self._zones_map().get(DEMO_ZONE)
                if t and bool(t["stale"]):
                    stale_obs = t
                    break
                time.sleep(0.5)
            if stale_obs is None:
                self._fail("stale", "Tomato stayed fresh during blackout", "Expected Tomato to become stale after 6s of telemetry silence.")
                return
            stale_detected_at = _utc_now()
            last_seen_mid = str(stale_obs["last_seen_at"])
            self._set_evidence(
                stale_detected_at=stale_detected_at,
                stale_age_seconds=round(float(stale_obs["age_seconds"]), 1),
                stale_last_seen_at=last_seen_mid,
            )
            self._update_step(
                "stale",
                "pass",
                f"Stale at {round(float(stale_obs['age_seconds']), 1)}s; last-known preserved ({last_seen_mid})",
                mark_completed=True,
            )

            # Step 4: Verify other 3 zones stay fresh and advance seq during Tomato outage.
            current_step = "unaffected"
            self._update_step("unaffected", "running", "Checking Aloe, Mint, and Orchid remain live…", mark_started=True)
            mid_map = self._zones_map()
            other_report: dict[str, dict[str, object]] = {}
            all_others_ok = True
            for oz in OTHER_ZONES:
                info = mid_map.get(oz)
                if not info:
                    all_others_ok = False
                    other_report[oz] = {"ok": False, "reason": "missing"}
                    continue
                cur_seq = int(info["latest"]["seq"])  # type: ignore[index]
                ok = (not bool(info["stale"])) and cur_seq > other_pre_seqs.get(oz, 0)
                if not ok:
                    all_others_ok = False
                other_report[oz] = {"ok": ok, "stale": bool(info["stale"]), "seq": cur_seq, "pre_seq": other_pre_seqs.get(oz, 0)}
            self._set_evidence(other_zones_live=other_report)
            if not all_others_ok:
                self._fail("unaffected", f"Other zones degraded: {other_report}", "One or more unaffected zones stopped updating during Tomato blackout.")
                return
            self._update_step(
                "unaffected",
                "pass",
                ", ".join(f"{z} #{other_report[z]['seq']}" for z in OTHER_ZONES),
                mark_completed=True,
            )

            # Step 5: Wait for automatic reconnection and fresh recovery_summary telemetry.
            current_step = "recover"
            self._update_step("recover", "running", "Waiting for Tomato automatic return after blackout…", mark_started=True)
            rec_deadline = time.monotonic() + 25.0
            rec_row = None
            while time.monotonic() < rec_deadline:
                if self._cancel_event.is_set():
                    return
                items, _ = self._db.fetch_zone_history(DEMO_ZONE, limit=5)
                for row in items:
                    if int(row["id"]) > pre_blackout_id and isinstance(row.get("recovery_summary"), dict):
                        rec_row = row
                        break
                if rec_row is not None:
                    break
                time.sleep(0.5)
            if rec_row is None:
                self._fail("recover", "No recovery_summary telemetry received", "Tomato did not deliver a post-blackout recovery packet within timeout.")
                return
            recovery_duration_s = round(time.monotonic() - blackout_start_mono, 2)
            rec_summary = dict(rec_row["recovery_summary"])  # type: ignore[arg-type]
            self._set_evidence(
                recovered_at=rec_row["received_at"],
                recovered_seq=rec_row["seq"],
                recovery_duration_seconds=recovery_duration_s,
                suppressed_ticks=rec_summary.get("suppressed_ticks"),
                suppressed_commands=rec_summary.get("suppressed_commands"),
                recovery_decisions=rec_summary.get("decisions"),
            )
            self._update_step(
                "recover",
                "pass",
                f"Recovered in {recovery_duration_s}s · {rec_summary.get('suppressed_ticks')} ticks suppressed (seq #{rec_row['seq']})",
                mark_completed=True,
            )

            # Step 6: Verify local pump shutdown & timestamped cutoff evidence.
            current_step = "cutoff"
            self._update_step("cutoff", "running", "Verifying local pump shutdown and cutoff timestamp…", mark_started=True)
            locked_ok = rec_row.get("locked") is True and rec_row.get("pump_on") is False and rec_row.get("reason") == "timeout_lock"
            cutoff_at = rec_summary.get("local_cutoff_at")
            cutoff_elapsed = rec_summary.get("local_cutoff_elapsed_seconds")
            decisions = rec_summary.get("decisions") or []
            alerts_ok = any(
                a["alert_type"] == "recovery_summary"
                for a in self._db.fetch_alerts(zone=DEMO_ZONE, limit=30)
            )
            self._set_evidence(
                local_cutoff_at=cutoff_at,
                local_cutoff_reason=rec_summary.get("local_cutoff_reason"),
                local_cutoff_elapsed_seconds=cutoff_elapsed,
                recovery_alert_persisted=alerts_ok,
            )
            if not (locked_ok and cutoff_at and "timeout_lock" in decisions and alerts_ok):
                self._fail(
                    "cutoff",
                    f"locked={locked_ok}, cutoff={cutoff_at}, decisions={decisions}, alert={alerts_ok}",
                    "Recovered telemetry did not prove local timeout shutdown with timestamped evidence.",
                )
                return
            self._update_step(
                "cutoff",
                "pass",
                f"Cutoff {cutoff_at} ({cutoff_elapsed}s elapsed) · timeout_lock latched",
                mark_completed=True,
            )

            # Step 7: Verify lockout blocks manual watering.
            current_step = "lockout"
            self._update_step("lockout", "running", "Sending manual_water to verify lockout protection…", mark_started=True)
            blk_ack = self._send_cmd("manual_water", {"duration_seconds": 5})
            self._set_evidence(
                lockout_command_id=blk_ack["command_id"],
                lockout_command_status=blk_ack["status"],
                lockout_command_reason=blk_ack.get("reason"),
            )
            if blk_ack["status"] != "rejected" or blk_ack.get("reason") != "timeout_lock":
                self._fail(
                    "lockout",
                    f"manual_water -> {blk_ack['status']} ({blk_ack.get('reason')})",
                    "Lockout did not reject manual_water command as expected.",
                )
                return
            self._update_step(
                "lockout",
                "pass",
                f"Rejected: {blk_ack.get('reason')} (pump stayed OFF)",
                mark_completed=True,
            )

            with self._lock:
                if self._state.get("run_id") == run_id and not self._cancel_event.is_set():
                    self._state["status"] = "passed"
                    self._state["summary"] = "PASS"
                    self._state["finished_at"] = _utc_now()
                    self._state["restore_available"] = True
            self._persist_and_broadcast()
        except InterruptedError:
            logger.info("demo run %s cancelled", run_id)
        except Exception as exc:
            logger.warning("demo run %s failed: %s", run_id, exc)
            self._fail(current_step, str(exc), str(exc))

    def _run_restore(self, saved: dict[str, object] | None) -> None:
        restore_start = time.monotonic()
        try:
            # Wait/retry reset until blackout (if any) finishes cleanly.
            deadline = time.monotonic() + 30.0
            reset_ack = None
            while time.monotonic() < deadline:
                if self._cancel_event.is_set():
                    return
                try:
                    ack = self._send_cmd("reset", {"clear_faults": True}, ttl_seconds=4, timeout_s=4.5)
                    if ack["status"] == "applied":
                        reset_ack = ack
                        break
                except Exception:
                    pass
                time.sleep(0.8)
            if reset_ack is None:
                with self._lock:
                    self._state["status"] = "failed"
                    self._state["summary"] = "FAIL"
                    self._state["failure_explanation"] = "Restore timed out waiting for Tomato to acknowledge reset."
                    self._state["finished_at"] = _utc_now()
                self._persist_and_broadcast()
                return

            target = saved or {
                "soil_percent": DEMO_DRY_SOIL,
                "low_threshold": DEMO_LOW,
                "high_threshold": DEMO_HIGH,
                "mode": "auto",
                "rain": False,
                "faults": [],
            }
            low = float(target.get("low_threshold", DEMO_LOW))
            high = float(target.get("high_threshold", DEMO_HIGH))
            rain = bool(target.get("rain", False))
            mode = str(target.get("mode", "auto"))
            faults = [f for f in (target.get("faults") or []) if f in VALID_FAULTS]
            soil = target.get("soil_percent")

            self._send_cmd("set_thresholds", {"low": low, "high": high})
            self._send_cmd("set_rain", {"enabled": rain})
            for f in faults:
                self._send_cmd("set_fault", {"fault": str(f), "enabled": True})
            if isinstance(soil, (int, float)):
                self._send_cmd("set_soil", {"soil_percent": float(soil)})
            self._send_cmd("off" if mode == "off" else "auto", {})

            # Verify live telemetry reflects restored state.
            verify_deadline = time.monotonic() + 10.0
            verified = False
            while time.monotonic() < verify_deadline:
                t = self._zones_map().get(DEMO_ZONE)
                if t:
                    lat = t["latest"]  # type: ignore[index]
                    if (
                        not lat.get("locked")
                        and not bool(t["stale"])
                        and float(lat.get("low_threshold", -1)) == low
                        and float(lat.get("high_threshold", -1)) == high
                        and bool(lat.get("rain", False)) == rain
                        and set(lat.get("faults") or []) == set(faults)
                        and lat.get("mode") == ("off" if mode == "off" else "auto")
                    ):
                        verified = True
                        break
                time.sleep(0.5)

            restore_duration_s = round(time.monotonic() - restore_start, 2)
            with self._lock:
                self._state["status"] = "restored" if verified else "failed"
                self._state["summary"] = "PASS" if verified else "FAIL"
                self._state["finished_at"] = _utc_now()
                self._state["restore_available"] = not verified
                self._state["failure_explanation"] = (
                    None if verified else "Restore commands sent, but telemetry did not confirm original settings."
                )
                ev = dict(self._state.get("evidence") or {})
                ev["restored_at"] = _utc_now()
                ev["restore_duration_seconds"] = restore_duration_s
                self._state["evidence"] = ev
            self._persist_and_broadcast()
        except Exception as exc:
            logger.warning("demo restore failed: %s", exc)
            with self._lock:
                self._state["status"] = "failed"
                self._state["summary"] = "FAIL"
                self._state["finished_at"] = _utc_now()
                self._state["failure_explanation"] = f"Restore failed: {exc}"
            self._persist_and_broadcast()
