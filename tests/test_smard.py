# ruff: noqa: E501  (SMARD headers are long; the fixtures copy them verbatim)
import pandas as pd
import pytest

from bpfe.data import grid, smard

PRICE_DE_QH = """Datum von;Datum bis;Deutschland/Luxemburg [€/MWh] Originalauflösungen;∅ Anrainer DE/LU [€/MWh] Originalauflösungen;Belgien [€/MWh] Originalauflösungen
26.10.2025 01:45;26.10.2025 02:00;80,10;81,00;79,00
26.10.2025 02:00;26.10.2025 02:15;1.234,56;81,00;79,00
26.10.2025 02:15;26.10.2025 02:30;-5,25;81,00;79,00
26.10.2025 02:00;26.10.2025 02:15;70,00;81,00;79,00
26.10.2025 02:15;26.10.2025 02:30;-;81,00;79,00
"""

PRICE_EN_HOURLY = """Start date;End date;Germany/Luxembourg [€/MWh] Original resolutions;Belgium [€/MWh] Original resolutions
Jan 1, 2024 12:00 AM;Jan 1, 2024 1:00 AM;1,012.50;80.00
Jan 1, 2024 1:00 AM;Jan 1, 2024 2:00 AM;-3.10;80.00
"""

FC_GEN = """Datum von;Datum bis;Wind und Photovoltaik [MWh] Originalauflösungen;Sonstige [MWh] Originalauflösungen;Wind Offshore [MWh] Originalauflösungen;Wind Onshore [MWh] Originalauflösungen;Photovoltaik [MWh] Originalauflösungen
01.06.2024 12:00;01.06.2024 12:15;10.000;2.000;500;2.500;7.000
"""

ACT_GEN = """Datum von;Datum bis;Biomasse [MWh] Originalauflösungen;Wasserkraft [MWh] Originalauflösungen;Wind Offshore [MWh] Originalauflösungen;Wind Onshore [MWh] Originalauflösungen;Photovoltaik [MWh] Originalauflösungen
01.06.2024 12:00;01.06.2024 13:00;4.000;1.500;2.000;10.000;28.000
"""

FC_LOAD = """Datum von;Datum bis;Gesamt (Netzlast) [MWh] Originalauflösungen;Residuallast [MWh] Originalauflösungen
01.06.2024 12:00;01.06.2024 12:15;12.500;3.000
"""

ACT_LOAD = """Datum von;Datum bis;Netzlast [MWh] Originalauflösungen;Netzlast inkl. Pumpspeicher [MWh] Originalauflösungen;Pumpspeicher [MWh] Originalauflösungen;Residuallast [MWh] Originalauflösungen
01.06.2024 12:00;01.06.2024 12:15;12.000;12.300;300;2.900
"""


def test_german_price_quarter_hours_across_the_october_clock_change():
    f = smard.read_text(PRICE_DE_QH, "prices.csv")
    assert f.kind == "price" and f.resolution_minutes == 15
    assert list(f.series.columns) == ["price"]              # the zone, not the neighbours' average or Belgium
    assert f.series.index.is_unique and f.series.index.is_monotonic_increasing
    # 02:00 local appears twice: first in summer time (00:00 UTC), then winter time (01:00 UTC)
    assert f.series.loc[pd.Timestamp("2025-10-26 00:00", tz="UTC"), "price"] == pytest.approx(1234.56)
    assert f.series.loc[pd.Timestamp("2025-10-26 01:00", tz="UTC"), "price"] == pytest.approx(70.0)
    assert f.series.loc[pd.Timestamp("2025-10-26 00:15", tz="UTC"), "price"] == pytest.approx(-5.25)
    assert pd.isna(f.series.loc[pd.Timestamp("2025-10-26 01:15", tz="UTC"), "price"])


def test_english_export_with_english_number_format():
    f = smard.read_text(PRICE_EN_HOURLY, "x.csv")
    assert f.kind == "price" and f.resolution_minutes == 60
    assert f.series["price"].tolist() == pytest.approx([1012.5, -3.1])
    assert f.series.index[0] == pd.Timestamp("2023-12-31 23:00", tz="UTC")


def test_file_kinds_are_detected_from_columns_and_energy_becomes_power():
    fg = smard.read_text(FC_GEN, "a.csv")
    assert fg.kind == "forecast_generation"
    assert fg.series.iloc[0]["solar_fc"] == pytest.approx(7000 * 4)      # 7,000 MWh in 15 min = 28 GW
    ag = smard.read_text(ACT_GEN, "b.csv")
    assert ag.kind == "actual_generation" and ag.series.iloc[0]["solar"] == pytest.approx(28000)
    fl = smard.read_text(FC_LOAD, "c.csv")
    assert fl.kind == "forecast_consumption" and fl.series.iloc[0]["load_fc"] == pytest.approx(50000)
    al = smard.read_text(ACT_LOAD, "d.csv")
    assert al.kind == "actual_consumption" and al.series.iloc[0]["load"] == pytest.approx(48000)   # not "inkl. Pumpspeicher"


def test_unknown_export_is_refused():
    with pytest.raises(ValueError):
        smard.read_text("Datum von;Datum bis;Erdgas [MWh]\n01.01.2024 00:00;01.01.2024 01:00;5\n", "gas.csv")


def _series(kind, minutes, cols, start="2024-06-01 00:00", periods=8):
    idx = pd.date_range(pd.Timestamp(start, tz="Europe/Berlin"), periods=periods, freq=f"{minutes}min").tz_convert("UTC")
    return smard.SmardFile("x", kind, minutes, pd.DataFrame({c: range(periods) for c in cols}, index=idx, dtype=float))


def test_grid_repeats_hourly_prices_and_keeps_the_product_length():
    files = [_series("price", 60, ["price"], periods=2),
             _series("forecast_generation", 15, ["wind_on_fc", "wind_off_fc", "solar_fc"]),
             _series("forecast_consumption", 15, ["load_fc"])]
    g = grid.build(files, 15)
    assert g["price"].iloc[:4].tolist() == [0, 0, 0, 0] and g["price"].iloc[4:8].tolist() == [1, 1, 1, 1]
    assert set(g["price_minutes"].dropna()) == {60.0}
    assert g["tod"].iloc[0] == 0 and g["date"].iloc[0] == pd.Timestamp("2024-06-01")


def test_grid_prefers_the_finer_export_where_they_overlap():
    files = [_series("price", 60, ["price"], periods=2), _series("price", 15, ["price"], periods=8),
             _series("forecast_generation", 15, ["wind_on_fc", "wind_off_fc", "solar_fc"]), _series("forecast_consumption", 15, ["load_fc"])]
    g = grid.build(files, 15)
    assert g["price"].iloc[:8].tolist() == list(range(8))
    assert set(g["price_minutes"].dropna()) == {15.0}


def test_missing_series_is_named():
    with pytest.raises(ValueError, match="load_fc"):
        grid.build([_series("price", 15, ["price"]), _series("forecast_generation", 15, ["wind_on_fc", "wind_off_fc", "solar_fc"])], 15)
