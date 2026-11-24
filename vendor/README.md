# Vendored code

## paperanchor/

The checker package of PaperAnchor (https://github.com/thanh-huy-nguyen/paperanchor), MIT License, copied without
changes from commit c9e3105161ab (version 0.1.0). Its license is `paperanchor/LICENSE`.

gated-scientist uses it as hook gate G5 (`gs/hooks/g5_paper.py`): every number added to a paper's .tex files must
recompute from the repository's data through a recipe in `paper/sources.py`. The gate is active only where
`paper/sources.py` exists; `gs paper anchor --init` creates it.
