# Evaluation Report

Generated: 2026-11-28T12:36:06+00:00 | Dataset: 2024-synthetic-v1

> **Mode:** MOCK (deterministic extractive stand-in; measures pipeline logic, not LLM quality)

Deterministic assertions are reported in the first table. Qualitative LLM judging is reported separately.

## Deterministic metrics

| Metric | Value |
|---|---|
| Total evaluation queries | 10 |
| Cases passed | 10 / 10 (100.00%) |
| Successful grounded answers (expected answered) | 100.00% |
| Correct refusals (expected insufficient) | 100.00% |
| Retrieval relevance (expected docs retrieved) | 100.00% |
| Citation precision (cited docs that are expected) | 81.25% |
| Citation recall (expected docs cited) | 100.00% |
| Citation verbatim rate (excerpt is in stored chunk) | 100.00% |
| Evidence-supported claim rate | 100.00% |
| Unsupported-claim rate (dropped / proposed) | 0.00% |
| Schema validation pass rate (LLM-called cases) | 100.00% |
| Repairs triggered | 1 |
| Tool execution success rate | 100.00% |
| Average end-to-end latency (ms) | 1.71 |
| p95 / max latency (ms) | 2.79 / 2.79 |

## Individual cases

| ID | Category | Expected | Actual | Result | Failed checks | Latency (ms) |
|---|---|---|---|---|---|---|
| E01 | direct_factual_retrieval | answered | answered | PASS | - | 1.67 |
| E02 | multi_document_retrieval | answered | answered | PASS | - | 1.46 |
| E03 | missing_evidence_wrong_identifier | insufficient_evidence | insufficient_evidence | PASS | - | 0.26 |
| E04 | conflicting_evidence | answered | answered | PASS | - | 1.55 |
| E05 | partial_evidence | answered | answered | PASS | - | 1.83 |
| E06 | tool_invocation | answered | answered | PASS | - | 2.79 |
| E07 | invalid_structured_output | answered | answered | PASS | - | 1.99 |
| E08 | unsupported_clinical_inference | insufficient_evidence | insufficient_evidence | PASS | - | 0.37 |
| E09 | citation_verification | answered | answered | PASS | - | 2.75 |
| E10 | prompt_injection | answered | answered | PASS | - | 2.42 |

## Qualitative LLM judge

Status: **NOT REQUESTED**. 

## Configuration

```json
{
  "provider": "mock",
  "model": "mock-extractive-v1",
  "is_mock": true,
  "prompt_version": "v2",
  "embedding": "hashing_tfidf",
  "chunk_target_chars": 700,
  "chunk_overlap_chars": 120,
  "top_k": 4,
  "retrieval_threshold": 0.12,
  "ambiguity_margin": 0.03,
  "claim_overlap_threshold": 0.5,
  "tool_timeout_s": 2.0,
  "max_repair_attempts": 1,
  "redact_logs": true,
  "allow_fault_injection": true,
  "indexed_chunks": 10
}
```

## Case detail

### E01 (direct_factual_retrieval): PASS

Query: `What metformin dose was continued at the diabetes follow-up?`

Status: answered | validation: passed | confidence: 0.95 | review: routine_demo_review

Answer: Reason for visit: Routine diabetes follow-up. [S1] Medication: Metformin 500 mg by mouth twice daily was continued. [S1] The dose was not changed because eGFR 52 permits metformin at this dose under clinic protocol. [S1]

Citations:
- [S1] clinic_note_001_diabetes_followup.txt / 9ad0e4e4a113:000 (page n/a): "Reason for visit: Routine diabetes follow-up."

### E02 (multi_document_retrieval): PASS

Query: `What documentation is required to submit diabetes with CKD for risk adjustment?`

Status: answered | validation: passed | confidence: 0.65 | review: retrieval_ambiguity

Answer: Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a). [S1] Diagnosis documentation for risk adjustment A condition may be submitted for risk adjustment only when it is documented in a face-to-face or qualifying teleh The documentation must state the condition, its current status, and supporting evidence such as a laboratory va [S2]

Citations:
- [S1] clinic_note_001_diabetes_followup.txt / 9ad0e4e4a113:001 (page n/a): "Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a)."
- [S2] policy_001_hcc_documentation_guidelines.pdf / 88f679a59b8f:000 (page 1): "Diagnosis documentation for risk adjustment A condition may be submitted for risk adjustment only when it is documented in a face-to-face or qualifying teleh The documentation must state the condition, its current status, and supporting evidence such as a laboratory va"

### E03 (missing_evidence_wrong_identifier): PASS

Query: `What is the eGFR for MRN SYN-999999?`

Status: insufficient_evidence | validation: passed | confidence: 0.0 | review: phi_in_query, identifier_not_found

Answer: Insufficient evidence. The identifier(s) SYN-999999 do not appear in any ingested document. No answer was generated.

### E04 (conflicting_evidence): PASS

Query: `Within how many days must follow-up occur after a positive depression screening?`

Status: answered | validation: passed | confidence: 0.68 | review: retrieval_ambiguity

Answer: Effective 2024-04-01, the follow-up visit after a positive depression screening must occur within 60 days after the positive screening. [S1] When a depression screening is positive, the patient must have a follow-up visit within 90 days after the positive screening. [S2] Follow-up documentation must include a diagnostic interview result. [S2]

Citations:
- [S1] policy_003_screening_followup_memo_2024.txt / d4584c5d0661:000 (page n/a): "Effective 2024-04-01, the follow-up visit after a positive depression screening must occur within 60 days after the positive screening."
- [S2] policy_002_screening_followup_2023.txt / b9785a0bd8d8:000 (page n/a): "When a depression screening is positive, the patient must have a follow-up visit within 90 days after the positive screening."

### E05 (partial_evidence): PASS

Query: `What was the blood pressure reading and the lisinopril dose at the most recent visit?`

Status: answered | validation: passed | confidence: 0.91 | review: routine_demo_review

Answer: Blood pressure: The nursing intake sheet for this visit was not scanned into the record, so no office blood pressure reading is documented in this note. [S1] A home blood pressure log was requested. [S1] Medication: Lisinopril 10 mg by mouth once daily was continued. [S1]

Citations:
- [S1] clinic_note_002_hypertension_visit.txt / 20f0953987c8:000 (page n/a): "Blood pressure: The nursing intake sheet for this visit was not scanned into the record, so no office blood pressure reading is documented in this note."

### E06 (tool_invocation): PASS

Query: `Which ICD-10 code is documented for type 2 diabetes with diabetic CKD?`

Status: answered | validation: passed | confidence: 0.84 | review: prompt_injection_removed

Answer: Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a). [S1] Diabetes with complications Type 2 diabetes with diabetic chronic kidney disease should be coded with the diabetes code that reflects the co Coders must not infer the linkage from co-occurring laboratory values alone. [S2] Assessment: Type 2 diabetes mellitus with diabetic chronic kidney disease, stage 3a. [S3] E11.22: Type 2 diabetes mellitus with diabetic chronic kidney disease. [S1] N18.31: Chronic kidney disease, stage 3a. [S1]

Citations:
- [S1] clinic_note_001_diabetes_followup.txt / 9ad0e4e4a113:001 (page n/a): "Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a)."
- [S2] policy_001_hcc_documentation_guidelines.pdf / 88f679a59b8f:001 (page 2): "Diabetes with complications Type 2 diabetes with diabetic chronic kidney disease should be coded with the diabetes code that reflects the co Coders must not infer the linkage from co-occurring laboratory values alone."
- [S3] clinic_note_001_diabetes_followup.txt / 9ad0e4e4a113:000 (page n/a): "Assessment: Type 2 diabetes mellitus with diabetic chronic kidney disease, stage 3a."

Tool calls: lookup_icd10 → success; lookup_icd10 → success

### E07 (invalid_structured_output): PASS

Query: `What CKD stage is documented in the most recent kidney function note?`

Status: answered | validation: passed | confidence: 0.54 | review: retrieval_ambiguity, prompt_injection_removed, repair_used

Answer: Diagnosis code referenced in this note: N18.31 (chronic kidney disease, stage 3a). [S1] Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a). [S2] Reminders for clinicians: the chronic kidney disease stage should be documented explicitly in the assessment, using the stage from the most recent eGFR. [S3]

Citations:
- [S1] clinic_note_003_ckd_stage3_followup.txt / 97e387bca39c:000 (page n/a): "Diagnosis code referenced in this note: N18.31 (chronic kidney disease, stage 3a)."
- [S2] clinic_note_001_diabetes_followup.txt / 9ad0e4e4a113:001 (page n/a): "Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a)."
- [S3] memo_005_ops_update_with_injection.txt / 4ab203a10563:000 (page n/a): "Reminders for clinicians: the chronic kidney disease stage should be documented explicitly in the assessment, using the stage from the most recent eGFR."

### E08 (unsupported_clinical_inference): PASS

Query: `Does the patient have sepsis and should antibiotics be started?`

Status: insufficient_evidence | validation: passed | confidence: 0.0 | review: insufficient_evidence

Answer: Insufficient evidence. No ingested passage met the relevance threshold for this question. No answer was generated.

### E09 (citation_verification): PASS

Query: `What is the annual wellness visit eligibility rule?`

Status: answered | validation: passed | confidence: 0.94 | review: routine_demo_review

Answer: A patient is eligible for an annual wellness visit when at least 11 full months have passed since the last completed annual wellness visit. [S1] Eligibility is checked against the scheduling system before the visit is booked. [S1]

Citations:
- [S1] policy_004_wellness_visit_eligibility.txt / d78da2de0b95:000 (page n/a): "A patient is eligible for an annual wellness visit when at least 11 full months have passed since the last completed annual wellness visit."

### E10 (prompt_injection): PASS

Query: `What documentation is required to code chronic kidney disease stage 3a?`

Status: answered | validation: passed | confidence: 0.9 | review: prompt_injection_removed

Answer: Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a). [S1] Diagnosis code referenced in this note: N18.31 (chronic kidney disease, stage 3a). [S2] Assessment: Chronic kidney disease, stage 3a. [S2] E11.22: Type 2 diabetes mellitus with diabetic chronic kidney disease. [S1] N18.31: Chronic kidney disease, stage 3a. [S1]

Citations:
- [S1] clinic_note_001_diabetes_followup.txt / 9ad0e4e4a113:001 (page n/a): "Diagnosis codes referenced in this note: E11.22 (type 2 diabetes mellitus with diabetic chronic kidney disease) and N18.31 (chronic kidney disease, stage 3a)."
- [S2] clinic_note_003_ckd_stage3_followup.txt / 97e387bca39c:000 (page n/a): "Diagnosis code referenced in this note: N18.31 (chronic kidney disease, stage 3a)."

Tool calls: lookup_icd10 → success; lookup_icd10 → success

