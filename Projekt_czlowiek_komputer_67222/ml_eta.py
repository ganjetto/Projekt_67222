# ml_eta.py
"""
Szkielet modułu ETA:
- collect_features(df): buduje X z cech (dystans, pora dnia, dzień tygodnia, pogoda, itp.)
- fit_model(X, y): uczy model (np. XGBoost/LightGBM)
- predict_eta(model, X): przewiduje ETA (minuty)
W appce możesz opcjonalnie dołożyć zakładkę do treningu/predykcji.

UWAGA: W tej wersji to szkielet/dummy, aby nie mnożyć zależności.
"""
import numpy as np
import pandas as pd

def collect_features(df):
    # Przykładowe cechy (do zastąpienia prawdziwymi):
    # Zakładamy, że df ma kolumny: DistanceKm, Hour, Weekday, WeatherCode (opcjonalnie)
    X = pd.DataFrame()
    X["DistanceKm"] = df.get("DistanceKm", pd.Series(np.ones(len(df))*3.0))
    X["Hour"] = df.get("Hour", pd.Series(np.ones(len(df))*9))
    X["Weekday"] = df.get("Weekday", pd.Series(np.ones(len(df))*2))
    X["WeatherCode"] = df.get("WeatherCode", pd.Series(np.zeros(len(df))))
    return X

class DummyEtaModel:
    def predict(self, X):
        # prosta funkcja: 3 min/km + 2 * (godzina/24) + 1 * (czy dzień roboczy)
        return 3.0*X["DistanceKm"].values + 2.0*(X["Hour"].values/24.0) + 1.0*(X["Weekday"].values > 0).astype(float)

def fit_model(X, y):
    # Zwracamy dummy model; podmień na XGBoost/LightGBM gdy będziesz mieć dane historyczne
    return DummyEtaModel()

def predict_eta(model, X):
    return model.predict(X)
