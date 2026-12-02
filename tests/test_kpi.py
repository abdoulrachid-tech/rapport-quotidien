from datetime import date

import pandas as pd

from src.kpi.compute import compute_table, detect_anomalies, kmap, to_records


def _frames():
    c = pd.DataFrame({"sha": list("abcd"), "ts": pd.to_datetime(["2026-01-01 10:00"] * 3 + ["2026-01-02 09:00"]), "author": list("aabc")})
    i = pd.DataFrame({"number": [1, 2, 3], "created": pd.to_datetime(["2026-01-01", "2026-01-01", "2026-01-01"]),
                      "closed": pd.to_datetime(["2026-01-03", None, None]), "pr": [False, True, True],
                      "merged": pd.to_datetime([None, "2026-01-02", None])})
    return c, i


def test_daily_kpis():
    c, i = _frames()
    t = compute_table(c, i, date(2026, 1, 1), date(2026, 1, 3), "D")
    v = t.values
    assert list(v.commits) == [3, 1, 0] and v.auteurs_actifs.iloc[0] == 2
    assert v.issues_fermees.iloc[2] == 1 and v.pr_fusionnees.iloc[1] == 1 and v.delai_moyen_fermeture.iloc[2] == 2
    assert list(v.pr_en_attente) == [2, 1, 1]
    assert t.var.commits.iloc[1] == -66.7


def test_monthly_and_records():
    c, i = _frames()
    t = compute_table(c, i, date(2026, 1, 1), date(2026, 1, 31), "M")
    rec = to_records(t, date(2026, 1, 1), date(2026, 1, 31))
    assert len(rec) == 1 and kmap(rec[0])["commits"]["valeur"] == 4


def test_mad_detects_spike_and_iqr():
    s = pd.Series([10, 11, 9, 10, 12, 10, 11, 60.0])
    assert detect_anomalies(s).iloc[-1] and not detect_anomalies(s).iloc[:-1].any()
    assert detect_anomalies(s, method="iqr").iloc[-1]


def test_anomaly_needs_min_points():
    assert not detect_anomalies(pd.Series([1, 1, 50.0])).any()
