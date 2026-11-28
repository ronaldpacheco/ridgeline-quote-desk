# Evaluation report

Scored 3 RFQs / 19 answer-key lines. needs_review confidence threshold: **0.7**.

| Metric | Value |
|---|---|
| Extraction accuracy (quantity + unit) | 1.0 |
| Match precision | 1.0 |
| Match recall | 1.0 |
| Match F1 | 1.0 |
| Line decision accuracy (part or correctly none) | 1.0 |
| Match method accuracy | 1.0 |
| Customer ID accuracy | 1.0 |
| Review routing precision / recall | 1.0 / 1.0 |
| Review false-alarm rate | 0.0 |
| Unmatchable lines guessed | 0 of 2 |
| Auto-accept rate / precision | 0.895 / 1.0 |
| **Wrong parts auto-accepted** | **0** |
| Brier score (matched lines) | 0.004 |

## Per RFQ

| RFQ | Lines | Extraction OK | Match OK | Customer | Missing | Spurious | Needs review |
|---|---|---|---|---|---|---|---|
| rfq_01_email | 5 | 5 | 5 | ok | 0 | 0 | 1 |
| rfq_02_clearwater | 6 | 6 | 6 | ok | 0 | 0 | 0 |
| rfq_03_tricounty | 8 | 8 | 8 | ok | 0 | 0 | 1 |

## Outcome flags

| Flag | Expected | Caught | Unexpected |
|---|---|---|---|
| discontinued_replaced | 1 | 1 | 0 |
| not_carried | 1 | 1 | 0 |
| needs_human_review | 1 | 1 | 0 |

## Threshold sweep

What-if for `review.confidence_threshold`, reconstructed from the recorded confidences. Lines held for other reasons (pre-review failure, ambiguity, not carried) stay held at every threshold.

| Threshold | Auto-accept rate | Auto-accept precision | Wrong auto-accepted | Review rate |
|---|---|---|---|---|
| 0.5 | 0.895 | 1.0 | 0 | 0.105 |
| 0.55 | 0.895 | 1.0 | 0 | 0.105 |
| 0.6 | 0.895 | 1.0 | 0 | 0.105 |
| 0.65 | 0.895 | 1.0 | 0 | 0.105 |
| 0.7 (current) | 0.895 | 1.0 | 0 | 0.105 |
| 0.75 | 0.895 | 1.0 | 0 | 0.105 |
| 0.8 | 0.895 | 1.0 | 0 | 0.105 |
| 0.85 | 0.895 | 1.0 | 0 | 0.105 |
| 0.9 | 0.842 | 1.0 | 0 | 0.158 |
| 0.95 | 0.789 | 1.0 | 0 | 0.21 |
| 1.0 | 0.053 | 1.0 | 0 | 0.947 |

## Errors

None.

## Outputs without an answer key

Not scored; shown so reviewers can spot-check them.

| RFQ | Lines | Matched | Needs review |
|---|---|---|---|
| rfq_04_handwritten | 5 | 0.8 | 0.4 |
| rfq_05_forwarded_chain | 3 | 1.0 | 0.333 |
| rfq_06_messy | 6 | 0.667 | 0.833 |
