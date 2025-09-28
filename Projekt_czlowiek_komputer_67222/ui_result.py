# ui_result.py — wynik + mapa po drogach (Google)
import streamlit as st
import pandas as pd
import folium
from folium.features import DivIcon
from geocode import parse_coord_str
from routing import google_directions_polyline

def _topbar(title):
    left, _, right = st.columns([1,6,1])
    with left:  st.markdown(f"<h1 style='margin:0'>{title}</h1>", unsafe_allow_html=True)
    with right: st.button("Ustawienia", help="Prototyp")

def _map_from_route_df(route_df: pd.DataFrame):
    if route_df is None or route_df.empty:
        return None
    first = parse_coord_str(route_df.iloc[0]["Coordinates"])
    if not first:
        return None
    m = folium.Map(location=first, zoom_start=13, control_scale=True)

    # markery numerowane
    for _, r in route_df.iterrows():
        c = parse_coord_str(r["Coordinates"])
        if not c: continue
        folium.CircleMarker(c, radius=6, fill=True, color="#2563EB", fill_color="#2563EB", fill_opacity=0.95).add_to(m)
        folium.Marker(
            c,
            popup=f"#{r['#']} {r['Address']}",
            icon=DivIcon(icon_size=(28,28), icon_anchor=(14,14),
                         html=f'''<div style="display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:999px;background:#fff;border:1px solid #E5E7EB;font-size:11px;font-weight:700;color:#111;">{r['#']}</div>''')
        ).add_to(m)

    # linie po drogach (fallback: proste odcinki)
    coords = [parse_coord_str(x) for x in route_df["Coordinates"].tolist()]
    for i in range(len(coords)-1):
        a, b = coords[i], coords[i+1]
        path = google_directions_polyline(a, b)
        folium.PolyLine(path if path else [a, b], weight=5, opacity=0.9).add_to(m)
    return m

def render_result():
    _topbar("Optymalizacja Tras Dostaw — Wynik")
    st.write("")
    route_df = st.session_state.get("route_df")
    total_km  = st.session_state.get("total_km", 0.0)

    tabs = st.tabs(["🗺️ Mapa trasy", "📋 Szczegóły"])
    with tabs[1]:
        if route_df is None or route_df.empty:
            st.info("Brak trasy — wróć na Dashboard i policz trasę.")
        else:
            st.markdown(f"**Łączna długość trasy:** {total_km:.2f} km")
            st.dataframe(route_df, use_container_width=True)

    with tabs[0]:
        if route_df is None or route_df.empty:
            st.info("Brak trasy — wróć na Dashboard i policz trasę.")
        else:
            m = _map_from_route_df(route_df)
            if m:
                st.components.v1.html(m._repr_html_(), height=560, scrolling=False)
            else:
                st.warning("Nie udało się zbudować mapy (sprawdź Coordinates).")

    st.write("")
    left, right = st.columns([1,1])
    with left:
        st.button("← Dashboard", on_click=lambda: st.session_state.update(screen="dashboard"))
    with right:
        st.button("Widok kierowcy →", on_click=lambda: st.session_state.update(screen="driver"))
