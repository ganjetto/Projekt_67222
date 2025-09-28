# ui_dashboard.py — Google-only
import pandas as pd
import streamlit as st

from geocode import geocode_many, parse_coord_str
from routing import build_cost_matrix, nn_route, two_opt

def _topbar(title):
    left, _, right = st.columns([1, 6, 1])
    with left:
        st.markdown(f"<h1 style='margin:0'>{title}</h1>", unsafe_allow_html=True)
    with right:
        st.button("Ustawienia", help="Prototyp")

def _badge(text, kind="success"):
    colors = {"success":"#DCFCE7","warning":"#FEF9C3","danger":"#FEE2E2","neutral":"#E5E7EB"}
    return f"""<span style="display:inline-block;padding:4px 10px;font-size:12px;border-radius:999px;background:{colors.get(kind,'#E5E7EB')};color:#111827;border:1px solid rgba(0,0,0,0.06)">{text}</span>"""

def _card_start(title_h2):
    st.markdown(
        f"""
        <div style="border:1px solid #e5e7eb;border-radius:12px;padding:20px;background:#fff;
                    box-shadow:0 1px 2px rgba(0,0,0,0.04)">
            <h2 style="margin:0 0 12px 0;font-size:20px">{title_h2}</h2>
        """,
        unsafe_allow_html=True
    )

def _card_end():
    st.markdown("</div>", unsafe_allow_html=True)

def _small_note(text):
    st.markdown(f'<div style="color:#6b7280;font-size:12px">{text}</div>', unsafe_allow_html=True)

def _normalize_orders_df(df: pd.DataFrame) -> pd.DataFrame:
    if "Address" not in df.columns:
        for cand in ["Adres", "address", "adres", "LOCATION", "location"]:
            if cand in df.columns:
                df = df.rename(columns={cand: "Address"})
                break
    if "Address" in df.columns:
        df["Address"] = df["Address"].astype(str).fillna("").str.strip()

    cols_lower = {c.lower(): c for c in df.columns}
    lat_key = next((cols_lower[k] for k in cols_lower if k in ("latitude", "lat")), None)
    lon_key = next((cols_lower[k] for k in cols_lower if k in ("longitude", "lon", "lng")), None)

    if "Coordinates" in df.columns:
        df["Coordinates"] = df["Coordinates"].astype(str)
    elif lat_key and lon_key:
        try:
            df["Latitude"] = df[lat_key].astype(float)
            df["Longitude"] = df[lon_key].astype(float)
            df["Coordinates"] = df.apply(
                lambda r: f"{r['Latitude']:.6f}, {r['Longitude']:.6f}"
                if pd.notna(r["Latitude"]) and pd.notna(r["Longitude"]) else "",
                axis=1,
            )
        except Exception:
            pass
    return df

def _fill_coordinates_from_latlon(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    cols_lower = {c.lower(): c for c in df.columns}
    lat_key = next((cols_lower[k] for k in cols_lower if k in ("latitude", "lat")), None)
    lon_key = next((cols_lower[k] for k in cols_lower if k in ("longitude", "lon", "lng")), None)
    if "Coordinates" not in df.columns:
        df["Coordinates"] = ""
    if lat_key and lon_key:
        try:
            mask_empty = df["Coordinates"].astype(str).str.strip().isin(["", "nan", "None"])
            has_ll = df[lat_key].notna() & df[lon_key].notna()
            sel = mask_empty & has_ll
            df.loc[sel, "Coordinates"] = df.loc[sel].apply(
                lambda r: f"{float(r[lat_key]):.6f}, {float(r[lon_key]):.6f}", axis=1
            )
        except Exception:
            pass
    return df

def _valid_coords_mask(df: pd.DataFrame):
    if "Coordinates" not in df.columns:
        return df.index == -1
    ser = df["Coordinates"].astype(str).str.strip().replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})
    return ser.notna() & ser.apply(lambda s: parse_coord_str(s) is not None)

def render_dashboard():
    _topbar("Optymalizacja Tras Dostaw")
    st.write("")

    _card_start("Wgraj plik CSV z adresami")
    up_file = st.file_uploader(" ", type=["csv"], label_visibility="collapsed")
    _small_note("Wymagane: **Address**. Opcjonalnie: **Latitude**, **Longitude** lub **Coordinates** (\"lat, lon\").")
    _card_end()

    if up_file:
        try:
            df = pd.read_csv(up_file)
            df = _normalize_orders_df(df)
            st.session_state.orders_df = df
            st.session_state.route_df = None
            st.session_state.total_km = 0.0
            st.success("Plik wczytany.")
        except Exception as e:
            st.error(f"Nie udało się wczytać pliku: {e}")

    st.write("")
    _card_start("Podgląd zamówień")

    df = st.session_state.get("orders_df")
    if df is None or df.empty:
        st.markdown(_badge("Załaduj plik, aby zobaczyć dane.", "neutral"), unsafe_allow_html=True)
        _card_end()
        return

    df = _fill_coordinates_from_latlon(df)
    st.session_state.orders_df = df

    mask_valid = _valid_coords_mask(df)
    num_valid, total = int(mask_valid.sum()), int(len(df))
    st.markdown(_badge(f"Rekordy: {total} • Zgeokodowano: {num_valid}/{total}",
                       "success" if num_valid > 0 else "warning"),
                unsafe_allow_html=True)
    st.dataframe(df.head(200), use_container_width=True)

    c1, c2, _ = st.columns([1, 1, 6])
    with c1:
        if st.button("Geokoduj adresy"):
            if "Address" not in df.columns:
                st.error("Brak kolumny 'Address'.")
            else:
                addrs = df["Address"].astype(str).str.strip().tolist()
                st.info("Geokodowanie…")
                res = geocode_many(addrs)
                df["Latitude"] = [res[a][0] if res.get(a) else None for a in addrs]
                df["Longitude"] = [res[a][1] if res.get(a) else None for a in addrs]
                df["Coordinates"] = df.apply(
                    lambda r: f"{float(r['Latitude']):.6f}, {float(r['Longitude']):.6f}"
                    if pd.notna(r["Latitude"]) and pd.notna(r["Longitude"]) else "",
                    axis=1
                )
                st.session_state.orders_df = df
                st.success("Geokodowanie zakończone — odświeżam.")
                st.rerun()

    with c2:
        if st.button("Optymalizuj trasę", type="primary"):
            df = st.session_state.get("orders_df")
            if df is None or df.empty:
                st.warning("Najpierw wczytaj plik.")
                _card_end(); return

            df = _fill_coordinates_from_latlon(df)
            mask_valid = _valid_coords_mask(df)
            df_valid = df.loc[mask_valid].reset_index(drop=True)

            if df_valid.empty:
                st.warning("Brak poprawnych współrzędnych — najpierw geokoduj adresy.")
                _card_end(); return

            try:
                costM, _ = build_cost_matrix(df_valid, use_traffic=st.session_state.get("use_traffic", False))
                base = nn_route(costM)
                order2, total = two_opt(base, costM, closed=False)
                rows = [[i + 1, df_valid.iloc[idx]["Address"], df_valid.iloc[idx]["Coordinates"]] for i, idx in enumerate(order2)]
                st.session_state.route_df = pd.DataFrame(rows, columns=["#", "Address", "Coordinates"])
                st.session_state.total_km = float(total)
                st.session_state.screen = "wynik"
                st.success("Gotowe — przełączam na wynik.")
                st.rerun()
            except Exception as e:
                st.error(f"Nie udało się policzyć trasy: {e}")

    _card_end()
