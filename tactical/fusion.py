from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any

from tactical.map_layers import RfEllipse, SarDetection, SpatialSnapshot, ULS_CROSSING_ORDER
from tactical.sonar import SonarContact


def fuse_sources_to_json_event(
    snapshot: SpatialSnapshot,
    sonar_contact: SonarContact,
    sequence: int,
    red_alert: bool,
) -> dict[str, Any]:
    """Fuse SAR, RF and Sonar evidence into one tactical JSON event."""
    contact_lat = sonar_contact.lat
    contact_lon = sonar_contact.lon

    matching_sar = [
        sar.track_id
        for sar in snapshot.sar_detections
        if _point_in_sar_box(contact_lat, contact_lon, sar)
    ]
    matching_rf = [
        rf.emitter_id
        for rf in snapshot.rf_ellipses
        if _point_in_rf_ellipse(contact_lat, contact_lon, rf)
    ]

    sar_confirmed = bool(matching_sar)
    rf_confirmed = bool(matching_rf)
    sonar_confirmed = sonar_contact.confidence >= 0.70
    triad_confirmed = sar_confirmed and rf_confirmed and sonar_confirmed

    confidence = (
        0.42
        + (0.22 if sar_confirmed else 0.0)
        + (0.21 if rf_confirmed else 0.0)
        + 0.15 * sonar_contact.confidence
        + (0.06 if triad_confirmed else 0.0)
    )
    confidence = min(confidence, 0.99)
    if red_alert:
        confidence = max(confidence, 0.95 if triad_confirmed else 0.90)

    classification = "Non-cooperative target" if triad_confirmed else "Unresolved maritime contact"
    if red_alert and triad_confirmed:
        threat = "Critical"
    elif confidence >= 0.75:
        threat = "Elevated"
    else:
        threat = "Monitor"

    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "sequence": sequence,
        "alert_state": "RED ALERT" if red_alert else "MONITOR",
        "fused_assessment": {
            "classification": classification,
            "confidence": round(confidence, 3),
            "threat_level": threat,
            "triad_confirmed": triad_confirmed,
            "rule": "SAR + RF + Sonar spatial convergence",
        },
        "contact": {
            "contact_id": sonar_contact.contact_id,
            "lat": contact_lat,
            "lon": contact_lon,
            "depth_m_est": sonar_contact.depth_m,
        },
        "uls_progression": {
            "expected_order": ULS_CROSSING_ORDER,
            "crossed_nodes": snapshot.crossed_nodes,
            "active_detection_node": sonar_contact.detection_node,
            "route_progress": round(snapshot.route_progress, 3),
        },
        "sources": {
            "SpaceOptical": {
                "platform": "Sentinel-2",
                "status": "Partial cloud obstruction",
                "cloud_cells": len(snapshot.cloud_polygons),
            },
            "SAR": {
                "matching_tracks": matching_sar,
                "detections_total": len(snapshot.sar_detections),
            },
            "RF": {
                "matching_emitters": matching_rf,
                "detections_total": len(snapshot.rf_ellipses),
            },
            "Sonar": {
                "signature": sonar_contact.signature,
                "snr_db": sonar_contact.snr_db,
                "confidence": sonar_contact.confidence,
            },
        },
    }


def append_fusion_alert_log(
    existing_log: list[dict[str, Any]],
    fused_event: dict[str, Any],
    max_size: int = 60,
) -> list[dict[str, Any]]:
    """Append one fused JSON event to the rolling alert log."""
    new_log = [*existing_log, fused_event]
    return new_log[-max_size:]


def build_telemetry_line(sequence: int, fused_event: dict[str, Any]) -> str:
    """Return alternating NMEA and compact JSON snippets for side telemetry."""
    timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
    lat = fused_event["contact"]["lat"]
    lon = fused_event["contact"]["lon"]
    confidence = fused_event["fused_assessment"]["confidence"]
    classification = fused_event["fused_assessment"]["classification"]
    alert_state = fused_event["alert_state"]
    contact_id = fused_event["contact"]["contact_id"]

    if sequence % 2 == 0:
        payload = (
            f"$TACAL,{timestamp},{lat:.4f},N,{lon:.4f},E,{confidence:.2f},"
            f"{alert_state.replace(' ', '_')},{contact_id}*5C"
        )
    else:
        payload = json.dumps(
            {
                "event": "fusion_alert",
                "contact_id": contact_id,
                "classification": classification,
                "confidence": confidence,
                "state": alert_state,
            },
            separators=(",", ":"),
        )

    return f"[{timestamp}Z] {html.escape(payload)}"


def _point_in_sar_box(lat: float, lon: float, sar: SarDetection) -> bool:
    return sar.lat_min <= lat <= sar.lat_max and sar.lon_min <= lon <= sar.lon_max


def _point_in_rf_ellipse(lat: float, lon: float, rf: RfEllipse) -> bool:
    lat_norm = (lat - rf.center_lat) / rf.radius_lat
    lon_norm = (lon - rf.center_lon) / rf.radius_lon
    return (lat_norm * lat_norm + lon_norm * lon_norm) <= 1.0
