"""Jeu de données synthétique reproductible (démo hors-ligne et tests)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np

from src.anonymize.pseudonymize import pseudonymize


def make_sample(start: date, end: date, seed: int = 42) -> dict:
    """Génère commits/issues/PR avec deux pics d'activité injectés (anomalies)."""
    rng = np.random.RandomState(seed)
    devs = [pseudonymize(f"dev{i}") for i in range(9)]
    commits, issues, n, sha = [], [], 1, 0
    days = (end - start).days + 1
    spikes = set(rng.choice(range(7, days), size=min(2, max(days - 7, 0)), replace=False)) if days > 7 else set()
    for d in range(days):
        day = datetime.combine(start + timedelta(days=d), datetime.min.time(), tzinfo=timezone.utc)
        weekend = (start + timedelta(days=d)).weekday() >= 5
        lam = (4 if weekend else 12) * (3 if d in spikes else 1)
        for _ in range(rng.poisson(lam)):
            sha += 1
            commits.append({"sha": f"s{sha}", "author": devs[rng.randint(len(devs))],
                            "ts": (day + timedelta(minutes=int(rng.randint(0, 1439)))).isoformat()})
        for _ in range(rng.poisson(3 if weekend else 7)):
            created = day + timedelta(minutes=int(rng.randint(0, 1439)))
            is_pr = rng.rand() < 0.45
            dur = timedelta(hours=float(rng.exponential(60)))
            closed = created + dur if rng.rand() < 0.7 else None
            if closed is not None and closed > datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc):
                closed = None
            merged = closed if (is_pr and closed is not None and rng.rand() < 0.8) else None
            issues.append({"number": n, "created": created.isoformat(), "closed": closed.isoformat() if closed else None,
                           "pr": bool(is_pr), "merged": merged.isoformat() if merged else None})
            n += 1
    return {"repo": "sample/synthetic", "start": str(start), "end": str(end),
            "fetched_at": datetime.now(timezone.utc).isoformat(), "commits": commits, "issues": issues}
