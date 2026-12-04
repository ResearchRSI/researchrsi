# Style gallery

Sample paper figures in the house style, drawn from the results of a real research session (risk-optimal conformal
prediction on a four-class chest X-ray classifier, ten validation seeds). They show what the figure team produces;
every number comes from the session's result files.

| File | Role | What it shows |
|---|---|---|
| fig_teaser | teaser | The problem (the released rule trusts the raw softmax) next to the method and its result, with a plot inset |
| fig_method | method | Inputs, the three numbered stages of the method on a lavender field, the output and the fallback path |
| fig_main | main result | (a) A dumbbell per validation seed, baseline to ours; (b) grouped bars with sd and seed dots by loss matrix |
| tab_ablation | ablation | A booktabs table: gray header, our row shaded, best value bold, mean and sd |
| fig_ablation | ablation | The objective lost when each component is removed, with one dot per seed and a plain reading per row |
| fig_diagnostic | diagnostic | Gain per cell (loss matrix by miscoverage level) on a diverging map, ours next to a simpler variant |
| fig_search | search | Every idea the loop tried, in order, with its verdict and the best so far |
| fig_icon_sheet | kit | The shared TikZ icon set |

Regenerate (matplotlib and numpy for the plots, a TeX engine for the TikZ figures and the table):

```bash
python tools/style_gallery.py --session <project with research/experiments and .gs/>
researchrsi fig tikz examples/style_gallery/src/*.tex --out examples/style_gallery
```
