from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import plotly.graph_objects as go

SONAR_NODE_BINS = {
    "ULS-ECHO": 112.0,
    "ULS-CHARLIE": 96.0,
    "ULS-ALPHA": 72.0,
    "ULS-DELTA": 58.0,
    "ULS-BRAVO": 82.0,
}
SONAR_TRANSIT_ORDER = ["ULS-CHARLIE", "ULS-ALPHA", "ULS-DELTA", "ULS-BRAVO"]


@dataclass(frozen=True)
class SonarContact:
    contact_id: str
    signature: str
    snr_db: float
    confidence: float
    depth_m: float
    lat: float
    lon: float
    detection_node: str


def init_sonar_waterfall(range_bins: int = 160, time_bins: int = 220, seed: int = 7) -> np.ndarray:
    """Initialize persistent sonar waterfall buffer."""
    rng = np.random.default_rng(seed)
    base = 0.16 + 0.05 * rng.standard_normal((range_bins, time_bins))
    return np.clip(base, 0, None)


def init_track_history(time_bins: int = 220) -> list[float]:
    return [float("nan")] * time_bins


def advance_sonar_waterfall(
    heatmap: np.ndarray,
    track_history: list[float],
    route_progress: float,
    red_alert: bool,
    sequence: int,
) -> tuple[np.ndarray, list[float], float, str]:
    """Roll waterfall forward by one ping and append latest target trace."""
    range_bins, time_bins = heatmap.shape
    rng = np.random.default_rng(1000 + sequence)
    range_axis = np.arange(range_bins)

    stage = min(int(route_progress), len(SONAR_TRANSIT_ORDER) - 1)
    frac = route_progress - stage
    active_node = SONAR_TRANSIT_ORDER[stage]
    target_bin = SONAR_NODE_BINS[active_node]

    background = 0.14 + 0.06 * rng.standard_normal(range_bins)
    sigma = 1.7 if red_alert else 2.1
    node_crossing_boost = 1.30 if frac < 0.14 else 1.0
    amplitude = (1.20 if red_alert else 0.86) * node_crossing_boost
    signal = np.zeros_like(range_axis, dtype=float)
    for node_name, node_bin in SONAR_NODE_BINS.items():
        node_amp = amplitude if node_name == active_node else 0.0
        signal += node_amp * np.exp(-((range_axis - node_bin) ** 2) / (2 * sigma**2))
    clutter = 0.03 * np.sin(0.13 * sequence + 0.35 * range_axis)
    new_scan = np.clip(background + signal + clutter, 0, None)

    updated = np.roll(heatmap, shift=-1, axis=1)
    updated[:, time_bins - 1] = new_scan

    updated_track = [*track_history[1:], float(target_bin)]
    return updated, updated_track, float(target_bin), active_node


def estimate_sonar_contact(
    heatmap: np.ndarray,
    target_bin: float,
    sequence: int,
    red_alert: bool,
    contact_lat: float,
    contact_lon: float,
    crossed_nodes: list[str],
    active_node: str,
) -> SonarContact:
    """Summarize latest sonar contact for fusion."""
    recent_slice = heatmap[:, -8:]
    peak_value = float(np.max(recent_slice))
    snr_db = 8.0 + peak_value * 7.5
    confidence = min(0.99, 0.58 + 0.08 * len(crossed_nodes) + 0.08 * (peak_value - 0.4))
    if red_alert:
        confidence = max(confidence, 0.95)

    return SonarContact(
        contact_id=f"SN-C-{1000 + (sequence % 400):04d}",
        signature="Time-evolving submerged transit trail",
        snr_db=round(snr_db, 2),
        confidence=round(confidence, 3),
        depth_m=round(target_bin * 1.4, 1),
        lat=round(contact_lat, 5),
        lon=round(contact_lon, 5),
        detection_node=active_node,
    )


def build_sonar_figure(
    heatmap: np.ndarray,
    track_history: list[float],
    red_alert: bool,
    active_node: str | None = None,
) -> go.Figure:
    """Render source-focused rolling sonar waterfall for the active detection node."""
    source_name = active_node or "ULS-CHARLIE"
    center_bin = int(SONAR_NODE_BINS.get(source_name, SONAR_NODE_BINS["ULS-CHARLIE"]))
    range_bins = heatmap.shape[0]
    half_window = 18
    y_min = max(0, center_bin - half_window)
    y_max = min(range_bins, center_bin + half_window + 1)

    source_view = heatmap[y_min:y_max, :]
    local_track = np.array(track_history, dtype=float) - y_min
    local_track[(local_track < 0) | (local_track >= (y_max - y_min))] = np.nan

    fig = go.Figure()
    fig.add_trace(
        go.Heatmap(
            z=source_view,
            colorscale=[
                [0.00, "#000000"],
                [0.23, "#001b12"],
                [0.52, "#00aa66"],
                [0.78, "#ffb347"],
                [1.00, "#ff3b30"],
            ],
            showscale=False,
        )
    )

    line_color = "#ff3b30" if red_alert else "#6cd4ff"
    fig.add_trace(
        go.Scatter(
            x=np.arange(len(local_track)),
            y=local_track,
            mode="lines",
            line={"color": line_color, "width": 2.4},
            name="Submerged Track",
        )
    )

    fig.update_layout(
        margin={"l": 6, "r": 6, "t": 36, "b": 6},
        paper_bgcolor="#050706",
        plot_bgcolor="#050706",
        title={
            "text": f"SONAR WATERFALL / SOURCE: {source_name.replace('ULS-', '')}",
            "x": 0.02,
            "font": {"color": "#ffb347", "size": 14},
        },
        font={"color": "#d3f7df", "family": "Consolas, monospace"},
        xaxis={"title": "Ping History (old -> recent)", "showgrid": False, "zeroline": False},
        yaxis={
            "title": "Local Echo Bin (active source window)",
            "showgrid": False,
            "zeroline": False,
        },
    )
    fig.add_annotation(
        x=0.99,
        y=0.95,
        xref="paper",
        yref="paper",
        text=f"Tracking source: {source_name.replace('ULS-', '')}",
        showarrow=False,
        font={"color": "#ffb347", "size": 12},
        align="right",
    )
    return fig
