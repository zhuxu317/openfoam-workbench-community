# FireFOAM v2306 tutorial harness

This harness turns FM's `burningBoxesSuppression` tutorial into a repeatable
capability regression for prepFOAM. It records the model bundle that must stay
coherent, audits a real Case, and keeps tutorial-specific inputs out of product
defaults.

It does **not** migrate an existing v2206 Case, generate material kinetics, or
claim that the tutorial validates lateral flame spread or suppression design.

Run the complete audit against a finished tutorial copy:

```bash
python3 harness/firefoam_v2306/audit_burning_boxes.py \
  --case /path/to/burningBoxesSuppression
```

Run only the input/model contract before spending solver time:

```bash
python3 harness/firefoam_v2306/audit_burning_boxes.py \
  --case /path/to/burningBoxesSuppression --static-only
```

The command prints JSON and exits nonzero when a required contract item fails.
`burning_boxes_contract.json` is deliberately specific to the upstream
tutorial regression. General prepFOAM design rules and non-transferable
parameters are separated in `KNOWLEDGE.md`.
