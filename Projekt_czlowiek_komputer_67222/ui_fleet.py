# ui_fleet.py — Plan floty (AI) w oparciu o Google DM
import streamlit as st
import pandas as pd
import folium
from folium.features import DivIcon

from geocode import parse_coord_str
from routing import build_cost_matrix, nn_route, two_opt, google_directions_polyline
from storage import save_fleet, save_assignments, reset_progress
from auth import load_users

try:
    from sklearn.cluster import KMeans
    KMEANS_AVAILABLE = True
except Exception:
    KMEANS_AVAILABLE = False

def _topbar(title):
    left, _, right = st.columns([1,6,1])
    with left:
        st.markdown(f"<h1 style='margin:0'>{title}</h1>", unsafe_allow_html=True)
    with right:
        st.button("Ustawienia", help="Prototyp")

def _color_cycle(n):
    base = ["#2563EB","#10B981","#F59E0B","#EF4444","#8B5CF6","#06B6D4","#84CC16","#EC4899","#F97316","#14B8A6"]
    return [base[i % len(base)] for i in range(n)]

def _cluster_map(cluster_routes):
    if not cluster_routes: return None
    first = next((cr["df"] for cr in cluster_routes if not cr["df"].empty), None)
    if first is None: return None
    c0 = parse_coord_str(first.iloc[0]["Coordinates"])
    if not c0: return None
    m = folium.Map(location=c0, zoom_start=12, control_scale=True)
    for cr in cluster_routes:
        color = cr["color"]; df = cr["df"]; tag = cr["tag"]
        for _, r in df.iterrows():
            coord = parse_coord_str(r["Coordinates"])
            if not coord: continue
            folium.CircleMarker(coord, radius=6, fill=True, color=color, fill_color=color, fill_opacity=0.95).add_to(m)
            folium.Marker(coord, popup=f"[{tag}] {r['#']}. {r['Address']}",
                          icon=DivIcon(icon_size=(28,28), icon_anchor=(14,14),
                                       html=f'''<div style="display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:999px;background:#fff;border:1px solid #E5E7EB;font-size:11px;font-weight:700;color:#111;">{r['#']}</div>''')
                          ).add_to(m)
        coords = [parse_coord_str(x) for x in df["Coordinates"].tolist() if isinstance(x, str) and x]
        for i in range(len(coords)-1):
            a, b = coords[i], coords[i+1]
            path = google_directions_polyline(a, b)
            folium.PolyLine(path if path else [a,b], weight=5, opacity=0.85, color=color).add_to(m)
    return m

def _init_assignment_state():
    st.session_state.setdefault("route_assignments", {})  # {"A": "janusz_wak", ...}
    st.session_state.setdefault("fleet_routes", {})
    st.session_state.setdefault("fleet_order", [])

def ai_cluster_plan():
    _topbar("Plan floty (AI) — grupowanie zamówień"); st.write("")
    _init_assignment_state()

    if not KMEANS_AVAILABLE:
        st.error("Brak scikit-learn. Zainstaluj: pip install scikit-learn"); return
    df = st.session_state.orders_df
    if df is None or df.empty:
        st.info("Najpierw wczytaj plik na Dashboardzie."); return
    if "Coordinates" not in df.columns or df["Coordinates"].replace("", pd.NA).dropna().empty:
        st.warning("Brak współrzędnych — geokoduj adresy na Dashboardzie."); return

    with st.expander("Ustawienia klastrowania", expanded=True):
        k = st.slider("Liczba kierowców (K)", 2, min(10, max(2, len(df))), 3)
        seed = st.number_input("Random seed", value=42, step=1)

    coords = df["Coordinates"].apply(parse_coord_str)
    XY = pd.DataFrame(coords.tolist(), columns=["lat","lon"]).dropna()
    if XY.empty or len(XY) < k:
        st.error("Za mało punktów z poprawnymi współrzędnymi."); return

    km = KMeans(n_clusters=k, random_state=int(seed), n_init="auto")
    labels = km.fit_predict(XY[["lat","lon"]])

    df_work = df.copy().reset_index(drop=True)
    df_work = df_work.loc[XY.index].copy()
    df_work["Cluster"] = labels

    clusters = sorted(df_work["Cluster"].unique())
    colors = _color_cycle(len(clusters))
    tag_map = {c: chr(ord('A')+i) for i,c in enumerate(clusters)}

    cluster_routes = []
    fleet_routes = {}
    export_rows = []
    total_all = 0.0

    for i, c in enumerate(clusters):
        sub = df_work[df_work["Cluster"]==c].reset_index(drop=True)
        if sub.empty: continue
        try:
            costM, _ = build_cost_matrix(sub, use_traffic=st.session_state.get("use_traffic", False))
            base_order = nn_route(costM)
            order2, total = two_opt(base_order, costM, closed=False)
            rows = [[i+1, sub.iloc[idx]["Address"], sub.iloc[idx]["Coordinates"]] for i, idx in enumerate(order2)]
            route_df = pd.DataFrame(rows, columns=["#", "Address", "Coordinates"])
            route_df.insert(0, "Trasa", tag_map[c])
            cluster_routes.append({"tag": tag_map[c], "df": route_df, "color": colors[i]})
            fleet_routes[tag_map[c]] = route_df[["#", "Address", "Coordinates"]]
            total_all += total
            for _, r in route_df.iterrows():
                export_rows.append({"Trasa": tag_map[c], "#": r["#"], "Address": r["Address"], "Coordinates": r["Coordinates"]})
        except Exception as e:
            st.error(f"Błąd liczenia trasy dla klastra {tag_map[c]}: {e}")

    # Zapis nowego planu tras (podbija wersję planu) + reset postępu
    st.session_state.fleet_routes = fleet_routes
    st.session_state.fleet_order = sorted(list(fleet_routes.keys()))
    save_fleet(st.session_state.fleet_routes, st.session_state.route_assignments)

    reset_progress()
    st.session_state.driver_done = {tag: set() for tag in st.session_state.fleet_routes.keys()}
    st.session_state.driver_current_idx = {tag: 1 for tag in st.session_state.fleet_routes.keys()}

    st.success("Plan floty zapisany. Postęp kierowców wyzerowany.")
    st.caption(f"Łączny dystans (heurystyka): ~{total_all:.2f} km")

    tabs = st.tabs(["🗺️ Mapa flotowa", "📋 Tabele", "👤 Przypisz trasy → loginy kierowców", "📦 Eksport"])

    with tabs[0]:
        st.subheader("Mapa flotowa (kolor = trasa)")
        m = _cluster_map(cluster_routes)
        if m: st.components.v1.html(m._repr_html_(), height=600, scrolling=False)

    with tabs[1]:
        for cr in cluster_routes:
            st.subheader(f"Trasa {cr['tag']}")
            st.dataframe(cr["df"], use_container_width=True)

    with tabs[2]:
        st.subheader("Przypisz trasy do loginów kierowców (bez resetu postępu)")
        users = load_users()
        driver_usernames = sorted(users.loc[users["role"].str.lower()=="kierowca","username"].astype(str).str.strip().unique())
        if not driver_usernames:
            st.warning("Brak kierowców w users.csv (role == 'Kierowca'). Dodaj ich i odśwież stronę.")

        for tag in st.session_state.fleet_order:
            col1, col2 = st.columns([1,3])
            with col1:
                st.markdown(f"**Trasa {tag}**")
            with col2:
                current = st.session_state.route_assignments.get(tag, "")
                chosen = st.selectbox(
                    f"Login kierowcy dla trasy {tag} (format: imie_3ostatnieliterynazwiska)",
                    ["—"] + driver_usernames,
                    index=(["—"] + driver_usernames).index(current) if current in driver_usernames else 0,
                    key=f"assign_{tag}"
                )
                st.session_state.route_assignments[tag] = "" if chosen == "—" else chosen

        if st.button("Zapisz przypisania (bez resetu)"):
            save_assignments(st.session_state.route_assignments)
            st.success("Przypisania zapisane (route_assignments.json).")

    with tabs[3]:
        if export_rows:
            exp = pd.DataFrame(export_rows)
            st.download_button("Pobierz wszystkie trasy (CSV)", data=exp.to_csv(index=False).encode("utf-8"),
                               file_name="flota_trasy.csv", mime="text/csv")
