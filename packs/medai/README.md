# MedAI pack

An optional domain pack for medical imaging and clinical prediction. Start a session with it:

```bash
gs init --problem "<the task>" --pack medai
```

The pack appends a clinical task card to the generic one (population, modality, label source, patient-level split
policy, external validation, the clinical decision behind the primary metric, calibration and subgroup metrics, and
clinical leakage risks). `gs check` refuses to leave framing until that section is filled. The pack also asks the
peer-reviewer to read the paper with a clinical persona next to the reproducibility one.

A pack is a folder with a `pack.json`:

```json
{"required_sections": ["Clinical task card"], "reviewer_personas": ["clinical", "reproducibility"]}
```

and an optional `task_card.md` whose sections are appended to the session's task card. Any folder with this layout
works as a pack: `gs init --pack path/to/pack`.

The pack's `venues.json` adds the medical imaging venues and journals (MICCAI, MedIA, TMI and others) that `gs cite`
checks citations against.

`personas/` holds the clinical reviewer persona and the clinical checks it runs, as pack data for
`gs review init --personas clinical` (the session's pack supplies them by default).
