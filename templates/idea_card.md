---
id: h1
title: <one line naming the change>
source: seed
mode: incremental
baseline: <the method of G this idea changes, e.g. src/method.py>
move: fix-weakness
status: developed
novelty: unchecked
evidence: <ids from the ideas folder's evidence.csv (the limitations), e.g. E2; E5>
significance: 3
originality: 3
feasibility: 4
testability: 4
fit: 4
---

## Hypothesis
<one sentence: what changes, and what improves on which metric>

## Hypotheses
- H1: <a falsifiable statement about the mechanism or the effect>
  - prediction: <metric, direction, magnitude, and where (subset, full set, which seeds or slices)>
  - falsifier: <the result that would refute H1>
- H2: <a second, independent statement; at least one hypothesis should test the mechanism, not only the gain>
  - prediction: <metric, direction, magnitude, where>
  - falsifier: <the result that would refute H2>

## Motivation
<the limitation of G this addresses, citing the limitation ids>

## Mechanism
<why the change should help; what it does to the method>

## Closest prior work
<the nearest known method, and how this idea differs>

## Minimal experiment
Reproduce the baseline on <the subset> first, then <the run that would show the effect>.

## Kill criterion
<the result on the subset that would label the idea Bad>

## Strongest objection
<the best reason it may fail>

## What we learn either way
<what a Good or a Bad result teaches the next round>

## Scores
- significance: <reason>
- originality: <reason>
- feasibility: <reason>
- testability: <reason>
- fit: <reason>

## Next step
<what the subset coder implements first>
