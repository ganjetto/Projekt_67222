# geocode.py
import os
import time
import math
import requests
import streamlit as st

from geopy.geocoders import Nominatim

# -------------- Konfiguracja klucza Google --------------
def get_google_key():
    try:
        k = st.secrets.get("GOOGLE_MAPS_API_KEY", None)  # preferuj st.secrets
    except Exception:
        k = None
    return k or os.getenv("GOOGLE_MAPS_API_KEY")


# -------------- Parser współrzędnych --------------
def parse_coord_str(s: str):
    """'lat, lon' -> (lat, lon) | None"""
    try:
        if s is None:
            return None
        lat, lon = str(s).split(",")
        return float(lat.strip()), float(lon.strip())
    except Exception:
        return None


# -------------- Geocoder: Google -> Nominatim fallback --------------
_geolocator = Nominatim(user_agent="logistics_optimizer_streamlit", timeout=20)

def geocode_google(address: str):
    api_key = get_google_key()
    if not api_key:
        return None
    try:
        url = "https://maps.googleapis.com/maps/api/geocode/json"
        params = {"address": address, "key": api_key}
        r = requests.get(url, params=params, timeout=20).json()
        if r.get("status") == "OK" and r.get("results"):
            loc = r["results"][0]["geometry"]["location"]
            return float(loc["lat"]), float(loc["lng"])
    except Exception:
        pass
    return None

def geocode_nominatim(address: str):
    try:
        time.sleep(1.0)  # grzeczne throttlowanie
        loc = _geolocator.geocode(address)
        if loc:
            return float(loc.latitude), float(loc.longitude)
    except Exception:
        pass
    return None

def geocode_address(address: str):
    if not isinstance(address, str) or not address.strip():
        return None
    # najpierw Google (jeśli klucz jest), potem Nominatim
    return geocode_google(address.strip()) or geocode_nominatim(address.strip())


# -------------- Batch geocoding (cache) --------------
@st.cache_data(ttl=24*3600, show_spinner=False)
def geocode_many(addresses: list[str]) -> dict:
    """
    Zwraca dict: {address -> (lat, lon) | None}
    - czyści i normalizuje adresy (strip)
    - cache'owane po liście adresów
    """
    out = {}
    for a in addresses:
        a_clean = (a or "").strip()
        out[a] = geocode_address(a_clean) if a_clean else None
    return out
