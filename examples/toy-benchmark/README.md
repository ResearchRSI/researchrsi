# Toy benchmark for researchrsi

A small, CPU-only problem G in the shape ScientistTwo expects: a state-of-the-art "paper" (`paper/sota.md`), its
code (`src/method.py`, `src/run.py`), a protected metric (`eval/metric.py`) and a benchmark (`benchmark.json`): four
datasets, of which `subset` (two) is used for fast screening and `full` (four) for the final comparison.

    python tools/make_data.py                      # writes data/{train,val,test}/<dataset>.csv
    python src/run.py --split val --datasets subset --out runs/try/metrics.json

The test split (`data/test/`) is sealed by `researchrsi exp seal --test data/test` during framing and is scored only through
`researchrsi exp final`, whose command is:

    {python} src/run.py --split test --test-dir {test} --datasets full --method {experiments}/method.py --out {out}/metrics.json

The evaluation protocol is `src/run.py` and `eval/metric.py`: list both on the task card's line "Evaluation script and
metric (protected)", so that the seal locks them. An idea changes only its own `method.py` (a copy of `src/method.py`
in its experiments folder), which the final command loads with `--method`.

Each full run takes a few seconds, so the whole loop is limited by the agents, not by compute.
