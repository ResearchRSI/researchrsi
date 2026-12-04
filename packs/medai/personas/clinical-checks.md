# Clinical checks a reviewer runs on every medical-AI paper

Pack data for the `clinical` reviewer persona (`researchrsi review init --personas clinical`). Each row names what to look
for, where, and the weakness to write when it is missing.

| check | what to look for | where | if missing |
|---|---|---|---|
| cohort | patients, scans, age range (pediatric work: age bands), sex, sites, inclusion criteria, label source and how labels were made (radiologist consensus, report mining, pathology) | setup, appendix | major needs-writing if the data exists in the plan; major needs-experiment if it does not |
| split | by patient (never by scan or slice); sites held out when generalization is claimed; the selection split distinct from the test split | setup, `data.csv` in inputs | major: leakage invalidates every number |
| external validation | at least one site or dataset not used for any training or selection decision | results | major for a clinical-use claim; minor for a methods paper that says so |
| calibration | reliability diagram or ECE when probabilities feed a decision; not only AUROC | results, figures | major for screening or triage claims |
| subgroups | performance by age band, sex, site, scanner, disease severity; where the gain is smallest | results, figures | major if the claim is "works across cohorts" |
| metric | the one the decision needs (sensitivity at a fixed specificity for screening; Dice and HD95 for segmentation; AUPRC when positives are rare) | setup | needs-writing if a better metric exists in the records |
| seeds and spread | n per arm, intervals, the test, correction across claims | tables | major if a single run per arm carries the headline |
| baselines | the strongest published method on that data, with its published configuration, tuned with the same budget | setup, tuning table | major if the obvious baseline is absent |
| failure cases | qualitative examples where the method fails, and why | figures, appendix | minor needs-writing |
| cost | parameters, training and inference time against the baseline | method, tables | minor |
| method-code | components in the text exist in the code; nothing in the code that changes the result is absent from the text (test-time augmentation, ensembling, label smoothing, extra data) | code at the best's commit | major needs-writing |
| numbers | every number in the text appears in `inputs/`; exploratory results labelled | `researchrsi paper check` | major |
| claims | abstract and contributions match the verdicts' strength; "generalizes", "robust", "clinically useful" each have a table or figure behind them | abstract, introduction, conclusion | major needs-writing |
