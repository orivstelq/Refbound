# Independent review handoff

The existing [frozen M6 protocol](evaluation.md) is the authority for the labels, split, retrieval policy, and promotion criteria. The candidate's engineering checks and the browser demo do not satisfy the human-review gate.

## Maintainer handoff

1. Select a qualified independent human reviewer familiar with Python APIs, source documentation, and versioned software evidence. Record the reviewer's qualifications and any conflicts privately. Give them the existing source-only packet via private access. Do not email private review files to public lists or place them in a public repository or release.
2. Check the packet manifest digest against `0fb05711c370985f5800a526aa48ac56349423d300c351be834277d94cd6027f`. It must contain 86 calibration, 43 held-out, and 42 structural cases. Share the original decision template and packet instructions. Withhold model predictions and the preliminary AI ledger during independent adjudication.
3. The reviewer returns a complete decision ledger and their own dated attestation identifying the packet digest, reviewer identity, independence, source-only procedure, and any exceptions. Keep the original cases and decisions separately. Ambiguous and rejected cases require a documented disposition before scoring.

## Reviewer checklist

- Inspect the exact requested version and immutable commit. A nearby release is insufficient.
- For retrieval, evaluate whether the excerpt establishes each requested fact. For a partial answer, record supported facets and unsupported facets separately. Prefer a minimal, complete byte span and record source offsets and digests.
- Distinguish explicit negative evidence from missing evidence. For a refuted presupposition, check separately whether the source rules out the requested mechanism and whether it supplies an alternative.
- Separate deprecation from removal. Check release qualifiers, exceptions, contradictory passages, and whether a purported behavioral change is an observed declaration change.
- For structural cases, check both declarations, the reported change and its effect on written call syntax. Record unknown when the source cannot prove the endpoint.
- For every case, preserve the case ID and case digest. Supply a real reviewer ID and timestamp with timezone. A correction needs reasoning, replacement labels, and supporting source references. Record uncertainty rather than stretching the evidence.

From the project checkout, check the returned ledger against the packet:

```sh
uv run --locked --offline python probes/m6_review.py check "$packet" "$decisions_jsonl"
```

The checker validates identities and format; independent attestation and substantive adjudication are manual gates. Freeze the accepted ledger SHA-256, revised calibration and held-out dataset digests, original frozen configuration, and any distinct calibration-only policy revision before any held-out inference. Report the original promotion criteria and results without relabeling the AI proposal agreement as accuracy.
