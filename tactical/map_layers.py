from __future__ import annotations

from dataclasses import dataclass

import folium
import numpy as np
import pandas as pd


DEFAULT_MAP_CENTER = (44.05, 29.05)
DEFAULT_MAP_ZOOM = 7
ULS_CROSSING_ORDER = ["ULS-CHARLIE", "ULS-ALPHA", "ULS-DELTA", "ULS-BRAVO"]


@dataclass(frozen=True)
class SarDetection:
    track_id: str
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    confidence: float


@dataclass(frozen=True)
class RfEllipse:
    emitter_id: str
    center_lat: float
    center_lon: float
    radius_lat: float
    radius_lon: float
    confidence: float


@dataclass(frozen=True)
class SpatialSnapshot:
    uls_nodes: pd.DataFrame
    sar_detections: list[SarDetection]
    rf_ellipses: list[RfEllipse]
    cloud_polygons: list[list[tuple[float, float]]]
    target_lat: float
    target_lon: float
    route_progress: float
    crossed_nodes: list[str]
    crossed_path: list[tuple[float, float]]
    planned_route: list[tuple[float, float]]


def build_spatial_snapshot(sequence: int) -> SpatialSnapshot:
    """Create tactical spatial context where target crosses ULS nodes in fixed order."""
    base_nodes = pd.DataFrame(
        {
            "node": ["ULS-ALPHA", "ULS-BRAVO", "ULS-CHARLIE", "ULS-DELTA", "ULS-ECHO"],
            "lat": [44.20, 43.82, 44.38, 43.95, 44.28],
            "lon": [29.35, 28.78, 29.82, 29.14, 28.53],
        }
    )

    route_nodes = (
        base_nodes.set_index("node")
        .loc[ULS_CROSSING_ORDER][["lat", "lon"]]
        .reset_index()
    )
    planned_route = list(route_nodes[["lat", "lon"]].itertuples(index=False, name=None))

    target_lat, target_lon, route_progress, crossed_nodes, crossed_path = _route_state(sequence, planned_route)

    sar_detections = [
        SarDetection(
            track_id="SAR-TK-2041",
            lat_min=target_lat - 0.08,
            lat_max=target_lat + 0.07,
            lon_min=target_lon - 0.10,
            lon_max=target_lon + 0.10,
            confidence=0.93,
        ),
        SarDetection(
            track_id="SAR-TK-2088",
            lat_min=43.72,
            lat_max=43.84,
            lon_min=28.65,
            lon_max=28.78,
            confidence=0.63,
        ),
    ]

    rf_ellipses = [
        RfEllipse(
            emitter_id="RF-EM-778",
            center_lat=target_lat + 0.01,
            center_lon=target_lon - 0.01,
            radius_lat=0.095,
            radius_lon=0.18,
            confidence=0.90,
        ),
        RfEllipse(
            emitter_id="RF-EM-801",
            center_lat=43.74,
            center_lon=28.70,
            radius_lat=0.08,
            radius_lon=0.14,
            confidence=0.58,
        ),
    ]

    cloud_polygons = [
        [(44.42, 28.62), (44.34, 28.99), (44.12, 28.87), (44.18, 28.55)],
        [(43.98, 29.18), (43.90, 29.54), (43.72, 29.43), (43.79, 29.12)],
    ]

    status = []
    order_idx = []
    for _, row in base_nodes.iterrows():
        node_name = str(row["node"])
        if node_name in crossed_nodes:
            status.append("DETECTED")
            order_idx.append(ULS_CROSSING_ORDER.index(node_name) + 1)
        elif node_name in ULS_CROSSING_ORDER:
            status.append("TRACKING")
            order_idx.append(ULS_CROSSING_ORDER.index(node_name) + 1)
        else:
            status.append("IDLE")
            order_idx.append(None)
    base_nodes["status"] = status
    base_nodes["cross_order"] = order_idx

    return SpatialSnapshot(
        uls_nodes=base_nodes,
        sar_detections=sar_detections,
        rf_ellipses=rf_ellipses,
        cloud_polygons=cloud_polygons,
        target_lat=target_lat,
        target_lon=target_lon,
        route_progress=route_progress,
        crossed_nodes=crossed_nodes,
        crossed_path=crossed_path,
        planned_route=planned_route,
    )


def render_tactical_map(
    snapshot: SpatialSnapshot,
    red_alert: bool,
    center: tuple[float, float] = DEFAULT_MAP_CENTER,
    zoom: int = DEFAULT_MAP_ZOOM,
) -> folium.Map:
    """Render tactical map with persistent viewport and ULS crossing progression."""
    tactical_map = folium.Map(
        location=[center[0], center[1]],
        zoom_start=int(zoom),
        tiles="CartoDB dark_matter",
        control_scale=True,
    )

    for cloud in snapshot.cloud_polygons:
        folium.Polygon(
            locations=cloud,
            color="#9ea7ad",
            weight=1,
            fill=True,
            fill_opacity=0.12,
            fill_color="#dbe3e9",
            tooltip="Sentinel-2 cloud cover",
        ).add_to(tactical_map)

    # Planned route and traversed path make crossing order explicit.
    folium.PolyLine(
        locations=snapshot.planned_route,
        color="#5f7380",
        weight=2,
        opacity=0.55,
        dash_array="6,8",
        tooltip="Planned submerged transit: CHARLIE -> ALPHA -> DELTA -> BRAVO",
    ).add_to(tactical_map)
    folium.PolyLine(
        locations=snapshot.crossed_path,
        color="#ffb347",
        weight=3,
        opacity=0.95,
        tooltip="Traversed submerged path",
    ).add_to(tactical_map)

    for sar in snapshot.sar_detections:
        folium.Rectangle(
            bounds=[(sar.lat_min, sar.lon_min), (sar.lat_max, sar.lon_max)],
            color="#00ff88",
            weight=2,
            fill=True,
            fill_color="#00ff88",
            fill_opacity=0.09,
            tooltip=f"SAR {sar.track_id} | conf {sar.confidence:.2f}",
        ).add_to(tactical_map)

    for rf in snapshot.rf_ellipses:
        folium.Polygon(
            locations=_ellipse_points(rf.center_lat, rf.center_lon, rf.radius_lat, rf.radius_lon),
            color="#ff3b30",
            weight=2,
            fill=True,
            fill_color="#ff3b30",
            fill_opacity=0.08,
            tooltip=f"RF {rf.emitter_id} | conf {rf.confidence:.2f}",
        ).add_to(tactical_map)

    for _, node in snapshot.uls_nodes.iterrows():
        node_name = str(node["node"])
        is_detected = node_name in snapshot.crossed_nodes
        marker_color = "#ff3b30" if is_detected else "#00b7ff"
        status_label = "DETECTED" if is_detected else "LISTENING"

        folium.CircleMarker(
            location=[node["lat"], node["lon"]],
            radius=7,
            color=marker_color,
            fill=True,
            fill_color=marker_color,
            fill_opacity=0.9,
            tooltip=f"{node_name} | {status_label}",
        ).add_to(tactical_map)

        label_html = (
            f"<div style='color:{marker_color};font-weight:700;font-size:11px;"
            "font-family:Consolas,monospace;'>"
            f"{node_name}"
            "</div>"
        )
        folium.Marker(
            location=[node["lat"] + 0.015, node["lon"] + 0.01],
            icon=folium.DivIcon(html=label_html),
        ).add_to(tactical_map)

    contact_color = "#ff3b30" if red_alert else "#ffb347"
    folium.CircleMarker(
        location=[snapshot.target_lat, snapshot.target_lon],
        radius=8,
        color=contact_color,
        fill=True,
        fill_color=contact_color,
        fill_opacity=0.95,
        tooltip="Submerged target position",
    ).add_to(tactical_map)

    return tactical_map


def _route_state(
    sequence: int,
    route: list[tuple[float, float]],
    steps_per_leg: int = 9,
) -> tuple[float, float, float, list[str], list[tuple[float, float]]]:
    max_leg_index = len(route) - 1
    continuous_stage = sequence / float(steps_per_leg)
    stage_idx = min(int(continuous_stage), max_leg_index)

    if stage_idx >= max_leg_index:
        frac = 0.0
        current = route[max_leg_index]
    else:
        frac = continuous_stage - stage_idx
        current = _lerp(route[stage_idx], route[stage_idx + 1], frac)

    crossed_count = min(stage_idx + 1, len(ULS_CROSSING_ORDER))
    crossed_nodes = ULS_CROSSING_ORDER[:crossed_count]

    crossed_path = route[: stage_idx + 1]
    if stage_idx < max_leg_index:
        crossed_path = [*crossed_path, current]

    return current[0], current[1], stage_idx + frac, crossed_nodes, crossed_path


def _lerp(a: tuple[float, float], b: tuple[float, float], t: float) -> tuple[float, float]:
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _ellipse_points(
    center_lat: float,
    center_lon: float,
    radius_lat: float,
    radius_lon: float,
    points: int = 72,
) -> list[tuple[float, float]]:
    angles = np.linspace(0, 2 * np.pi, points)
    return [
        (
            center_lat + radius_lat * np.sin(angle),
            center_lon + radius_lon * np.cos(angle),
        )
        for angle in angles
    ]

