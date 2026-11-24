# Review of @@NAME@@, round @@ROUND@@ (persona: @@PERSONA@@)

Focus of this persona: @@FOCUS@@

Rules: read the rendered pages, not the source. Every weakness is one bullet with an id, an anchor in parentheses
(page, section, figure, table or line), a class tag and a severity tag, for example:
`- W1: The gain on the second benchmark is within seed noise (p.6, Table 1) [needs-experiment] [major]`.
Keep what the paper claims apart from what its evidence shows. Rate on the ICLR scale from 1 to 10 (the rubric
below); the loop's threshold is @@THRESHOLD@@, and a rating is never rounded toward it.

Rubric: 10 seminal; 8 accept, a good paper; 6 marginally above the acceptance threshold; 5 marginally below;
3 reject, not good enough; 1 strong reject.

## Summary
<Three to five sentences: what the paper does, what it claims, what the evidence shows, your overall judgement.>

## Strengths
- <anchored>

## Weaknesses
- W1: <text> (<anchor>) [needs-experiment|needs-writing|needs-clarification] [major|minor]

## Questions
- Q1: <a question the authors can answer with an experiment or in the text>

## Experiments a rebuttal would need
- <for each needs-experiment weakness: the experiment, the arms, the metric, and a rough compute cost>

## Rating
<N>/10

## Confidence
<N>/5
