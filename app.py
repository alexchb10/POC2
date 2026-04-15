from __future__ import annotations

import time
from typing import Any

import streamlit as st
from streamlit_folium import st_folium

from tactical.fusion import (
    append_fusion_alert_log,
    build_telemetry_line,
    fuse_sources_to_json_event,
)
from tactical.map_layers import (
    DEFAULT_MAP_CENTER,
    DEFAULT_MAP_ZOOM,
    SpatialSnapshot,
    ULS_CROSSING_ORDER,
    build_spatial_snapshot,
    render_tactical_map,
)
from tactical.sonar import (
    SonarContact,
    advance_sonar_waterfall,
    build_sonar_figure,
    estimate_sonar_contact,
    init_sonar_waterfall,
    init_track_history,
)


st.set_page_config(
    page_title="Tactical Maritime Dashboard",
    page_icon=":satellite_antenna:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

BASE_INTERVAL_SECONDS = 2.0
FRAME_HISTORY_LIMIT = 180
SPEED_OPTIONS = [0.5, 1.0, 2.0, 4.0]


def inject_tactical_css(red_alert: bool) -> None:
    accent = "#ff3b30" if red_alert else "#00ff88"
    secondary = "#ffb347"
    st.markdown(
        f"""
        <style>
            .stApp {{
                background: radial-gradient(circle at top, #0f1715 0%, #080b0a 55%, #050706 100%);
                color: #d3f7df;
            }}
            div[data-testid="stMetric"] {{
                border: 1px solid #1f3832;
                border-radius: 8px;
                background-color: rgba(5, 18, 12, 0.65);
                padding: 8px;
            }}
            .panel {{
                border: 1px solid #214138;
                background: rgba(0, 0, 0, 0.45);
                border-radius: 8px;
                padding: 10px 14px;
                margin-bottom: 8px;
            }}
            .status-pill {{
                font-family: Consolas, monospace;
                font-size: 0.95rem;
                border: 1px solid {accent};
                color: {accent};
                border-radius: 999px;
                padding: 3px 10px;
                display: inline-block;
                margin-bottom: 6px;
            }}
            .subtle {{
                color: {secondary};
                font-family: Consolas, monospace;
                letter-spacing: 0.04em;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def initialize_state() -> None:
    defaults: dict[str, Any] = {
        "red_alert": False,
        "playback_speed": 1.0,
        "follow_live": True,
        "timeline_index": 0,
        "simulation_sequence": 0,
        "last_sim_update_epoch": 0.0,
        "last_crossed_stage": 0,
        "fusion_alert_log": [],
        "maritime_alert_log": [],
        "latest_frame": None,
        "frame_history": [],
        "map_center": list(DEFAULT_MAP_CENTER),
        "map_zoom": DEFAULT_MAP_ZOOM,
        "sonar_heatmap": init_sonar_waterfall(),
        "sonar_track_history": init_track_history(),
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def playback_interval_seconds() -> float:
    speed = float(st.session_state.playback_speed)
    return max(0.35, BASE_INTERVAL_SECONDS / speed)


def append_frame_history(frame: dict[str, Any]) -> None:
    history = [*st.session_state.frame_history, frame]
    overflow = max(0, len(history) - FRAME_HISTORY_LIMIT)
    if overflow:
        history = history[overflow:]
    st.session_state.frame_history = history

    if st.session_state.follow_live:
        st.session_state.timeline_index = len(history) - 1
    else:
        st.session_state.timeline_index = max(0, int(st.session_state.timeline_index) - overflow)
        st.session_state.timeline_index = min(st.session_state.timeline_index, len(history) - 1)


def get_display_frame() -> dict[str, Any] | None:
    history = st.session_state.frame_history
    if not history:
        return st.session_state.latest_frame

    max_idx = len(history) - 1
    if st.session_state.follow_live:
        idx = max_idx
    else:
        idx = min(max(0, int(st.session_state.timeline_index)), max_idx)
    st.session_state.timeline_index = idx
    return history[idx]


def advance_simulation_state(red_alert: bool, force: bool = False) -> None:
    now = time.time()
    if not force and now - float(st.session_state.last_sim_update_epoch) < playback_interval_seconds() * 0.92:
        return

    sequence = int(st.session_state.simulation_sequence)
    snapshot = build_spatial_snapshot(sequence)

    heatmap, track_history, target_bin, active_node = advance_sonar_waterfall(
        heatmap=st.session_state.sonar_heatmap,
        track_history=st.session_state.sonar_track_history,
        route_progress=snapshot.route_progress,
        red_alert=red_alert,
        sequence=sequence,
    )
    sonar_contact = estimate_sonar_contact(
        heatmap=heatmap,
        target_bin=target_bin,
        sequence=sequence,
        red_alert=red_alert,
        contact_lat=snapshot.target_lat,
        contact_lon=snapshot.target_lon,
        crossed_nodes=snapshot.crossed_nodes,
        active_node=active_node,
    )
    fused_event = fuse_sources_to_json_event(
        snapshot=snapshot,
        sonar_contact=sonar_contact,
        sequence=sequence,
        red_alert=red_alert,
    )

    frame_record: dict[str, Any] = {
        "sequence": sequence,
        "snapshot": snapshot,
        "sonar_contact": sonar_contact,
        "fused_event": fused_event,
        "heatmap": heatmap.astype("float32", copy=True),
        "track_history": [*track_history],
    }

    st.session_state.sonar_heatmap = heatmap
    st.session_state.sonar_track_history = track_history
    st.session_state.latest_frame = frame_record
    append_frame_history(frame_record)

    st.session_state.fusion_alert_log = append_fusion_alert_log(
        st.session_state.fusion_alert_log,
        fused_event,
        max_size=60,
    )
    st.session_state.maritime_alert_log = [
        *st.session_state.maritime_alert_log,
        build_telemetry_line(sequence, fused_event),
    ][-50:]
    st.session_state.simulation_sequence = sequence + 1
    st.session_state.last_sim_update_epoch = now


def sync_map_viewport(map_state: dict[str, Any] | None) -> None:
    if not map_state:
        return

    center = map_state.get("center")
    lat: float | None = None
    lon: float | None = None
    if isinstance(center, dict):
        lat_val = center.get("lat")
        lon_val = center.get("lng")
        if isinstance(lat_val, (int, float)) and isinstance(lon_val, (int, float)):
            lat = float(lat_val)
            lon = float(lon_val)
    elif isinstance(center, (list, tuple)) and len(center) >= 2:
        if isinstance(center[0], (int, float)) and isinstance(center[1], (int, float)):
            lat = float(center[0])
            lon = float(center[1])

    if lat is not None and lon is not None:
        st.session_state.map_center = [lat, lon]

    zoom = map_state.get("zoom")
    if isinstance(zoom, (int, float)):
        st.session_state.map_zoom = int(zoom)


def run_simulation_clock(red_alert: bool) -> None:
    interval = playback_interval_seconds()

    @st.fragment(run_every=f"{interval:.2f}s")
    def _clock_fragment() -> None:
        advance_simulation_state(red_alert=red_alert)
        if not st.session_state.follow_live:
            return
        frame = st.session_state.latest_frame
        if frame is None:
            return
        stage = len(frame["snapshot"].crossed_nodes)
        if stage != int(st.session_state.last_crossed_stage):
            st.session_state.last_crossed_stage = stage
            st.rerun()

    _clock_fragment()


def render_sidebar_telemetry(red_alert: bool) -> None:
    interval = playback_interval_seconds()

    @st.fragment(run_every=f"{interval:.2f}s")
    def _sidebar_log_fragment() -> None:
        accent = "#ff3b30" if red_alert else "#00ff88"
        log_lines = "<br>".join(reversed(st.session_state.maritime_alert_log))
        crossing = (
            " -> ".join(st.session_state.latest_frame["snapshot"].crossed_nodes)
            if st.session_state.latest_frame
            else "N/A"
        )

        st.markdown("### Maritime Alerts")
        st.caption(f"ULS crossing progress: `{crossing}`")
        st.markdown(
            f"""
            <div style="
                height: 360px;
                overflow-y: auto;
                border: 1px solid #214138;
                background: rgba(0, 0, 0, 0.65);
                border-left: 3px solid {accent};
                border-radius: 8px;
                padding: 10px;
                font-family: Consolas, monospace;
                font-size: 0.80rem;
                line-height: 1.35;
                color: #d3f7df;">
                {log_lines}
            </div>
            """,
            unsafe_allow_html=True,
        )

    with st.sidebar:
        _sidebar_log_fragment()


def render_playback_controls() -> None:
    history = st.session_state.frame_history
    max_idx = max(0, len(history) - 1)

    c1, c2, c3 = st.columns([1.1, 1, 0.9])
    with c1:
        speed = st.select_slider(
            "Playback Speed",
            options=SPEED_OPTIONS,
            value=float(st.session_state.playback_speed),
            format_func=lambda v: f"{v:.1f}x",
        )
        st.session_state.playback_speed = float(speed)
    with c2:
        st.session_state.follow_live = st.toggle("Follow Live", value=bool(st.session_state.follow_live))
    with c3:
        if st.button("Go Live", use_container_width=True):
            st.session_state.follow_live = True
            st.session_state.timeline_index = max_idx
            st.rerun()

    default_idx = max_idx if st.session_state.follow_live else min(max_idx, int(st.session_state.timeline_index))
    if max_idx > 0:
        selected_idx = st.slider(
            "Timeline",
            min_value=0,
            max_value=max_idx,
            value=default_idx,
            help="Scrub recorded tactical frames (YouTube-style timeline).",
        )
    else:
        selected_idx = 0
        st.caption("Timeline: waiting for more recorded frames...")
    if selected_idx != default_idx:
        st.session_state.follow_live = False
    st.session_state.timeline_index = selected_idx
    if st.session_state.follow_live:
        st.session_state.timeline_index = max_idx

    if history:
        selected_frame = history[st.session_state.timeline_index]
        st.caption(
            (
                f"Frame {st.session_state.timeline_index + 1}/{len(history)} | "
                f"Seq {selected_frame['sequence']} | "
                f"{selected_frame['fused_event']['timestamp_utc']}"
            )
        )


def render_sonar_panel(red_alert: bool) -> None:
    interval = playback_interval_seconds()

    @st.fragment(run_every=f"{interval:.2f}s")
    def _sonar_fragment() -> None:
        frame = get_display_frame()
        if frame is None:
            return
        sonar_contact: SonarContact = frame["sonar_contact"]
        fig = build_sonar_figure(
            heatmap=frame["heatmap"],
            track_history=frame["track_history"],
            red_alert=red_alert,
            active_node=sonar_contact.detection_node,
        )
        st.plotly_chart(fig, use_container_width=True)
        st.caption(
            (
                f"Active source `{sonar_contact.detection_node}` | "
                f"Sonar `{sonar_contact.contact_id}` | "
                f"SNR `{sonar_contact.snr_db:.1f} dB` | depth `{sonar_contact.depth_m:.1f} m`"
            )
        )

    _sonar_fragment()


def render_fusion_panel() -> None:
    interval = playback_interval_seconds()

    @st.fragment(run_every=f"{interval:.2f}s")
    def _fusion_fragment() -> None:
        frame = get_display_frame()
        if frame is None:
            return
        st.json(frame["fused_event"], expanded=True)
        with st.expander("Fusion Alert JSON Log (last 8 events)", expanded=False):
            st.json(st.session_state.fusion_alert_log[-8:], expanded=False)

    _fusion_fragment()


def main() -> None:
    initialize_state()
    inject_tactical_css(st.session_state.red_alert)

    if st.session_state.latest_frame is None:
        advance_simulation_state(red_alert=st.session_state.red_alert, force=True)
        st.session_state.last_crossed_stage = len(st.session_state.latest_frame["snapshot"].crossed_nodes)

    st.markdown("## Tactical Maritime Dashboard")
    status_text = "RED ALERT" if st.session_state.red_alert else "SURVEILLANCE ACTIVE"
    st.markdown(f'<div class="status-pill">{status_text}</div>', unsafe_allow_html=True)

    render_playback_controls()
    run_simulation_clock(st.session_state.red_alert)
    render_sidebar_telemetry(st.session_state.red_alert)

    frame = get_display_frame()
    if frame is None:
        st.warning("No tactical frame available yet.")
        return

    snapshot: SpatialSnapshot = frame["snapshot"]
    sonar_contact: SonarContact = frame["sonar_contact"]
    fused_event: dict[str, Any] = frame["fused_event"]

    confidence_pct = int(float(fused_event["fused_assessment"]["confidence"]) * 100)
    crossing_state = " -> ".join(snapshot.crossed_nodes)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("AOI", "BLACK SEA WEST")
    c2.metric("ULS Nodes", str(len(snapshot.uls_nodes)), "Online")
    c3.metric("Contact Confidence", f"{confidence_pct}%")
    c4.metric("Crossing", crossing_state if crossing_state else "N/A")

    st.caption(f"Expected crossing order: `{ ' -> '.join(ULS_CROSSING_ORDER) }`")

    left_col, right_col = st.columns([1.45, 1], gap="medium")

    with left_col:
        st.markdown('<div class="panel"><span class="subtle">SPACE/SAR/RF TACTICAL MAP</span></div>', unsafe_allow_html=True)
        folium_state = st_folium(
            render_tactical_map(
                snapshot=snapshot,
                red_alert=st.session_state.red_alert,
                center=(float(st.session_state.map_center[0]), float(st.session_state.map_center[1])),
                zoom=int(st.session_state.map_zoom),
            ),
            key="tactical_leaflet_map",
            use_container_width=True,
            height=430,
        )
        sync_map_viewport(folium_state)

        table = snapshot.uls_nodes[["node", "status", "cross_order", "lat", "lon"]]
        st.dataframe(table, use_container_width=True, hide_index=True, height=170)

    with right_col:
        render_sonar_panel(st.session_state.red_alert)

    st.markdown("---")
    st.markdown("### AI Fusion Engine")
    fusion_col, action_col = st.columns([4.2, 1.2], gap="large")

    with fusion_col:
        render_fusion_panel()

    with action_col:
        st.markdown('<div class="panel"><span class="subtle">ALERT CONTROLS</span></div>', unsafe_allow_html=True)
        if st.button("Trigger Alert", type="primary", use_container_width=True):
            st.session_state.red_alert = True
            advance_simulation_state(red_alert=True, force=True)
            st.rerun()
        if st.button("Reset Monitor", use_container_width=True):
            st.session_state.red_alert = False
            advance_simulation_state(red_alert=False, force=True)
            st.rerun()
        if st.button("Recenter Map", use_container_width=True):
            st.session_state.map_center = list(DEFAULT_MAP_CENTER)
            st.session_state.map_zoom = DEFAULT_MAP_ZOOM
            st.rerun()
        st.caption(f"Current sonar node: `{sonar_contact.detection_node}`")


if __name__ == "__main__":
    main()
