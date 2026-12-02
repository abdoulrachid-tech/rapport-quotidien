.PHONY: install test demo run app hist progres selftest exe clean
PY ?= python
MODE ?= auto

install:            ## environnement conda (recommandé) : conda env create -f environment.yml
	$(PY) -m pip install -r requirements.txt

test:
	$(PY) -m pytest -q tests

# Démo < 2 min, hors-ligne (données synthétiques reproductibles), enregistrée dans l'historique
demo:
	$(PY) -m src.run_daily --sample --days 7 --mode $(MODE) --seed 42

# Exécution réelle sur GitHub : make run DATE=2026-11-13 DAYS=7
run:
	$(PY) -m src.run_daily --days $(or $(DAYS),7) $(if $(DATE),--end $(DATE),) --mode $(MODE)

app:
	$(PY) -m streamlit run app.py

hist:
	$(PY) -m src.history runs

progres:
	$(PY) -m src.history progres

selftest:
	$(PY) launcher.py --selftest

exe:
	$(PY) -m pip install -r requirements-build.txt && $(PY) build_exe.py

# Ne supprime PAS l'historique (data/historique.db) ni les références ROUGE
clean:
	rm -rf reports/* data/processed/* .pytest_cache
