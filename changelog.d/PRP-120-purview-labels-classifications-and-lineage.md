### Added
- Customer labels: a cloud-neutral label model, a steward-edited label mapping, one precedence rule (steward value, then customer label, then NeuroSphere inference) and routes under `/api/v1/catalog/labels` for status, mappings and unmapped labels (PRP-120).
- A thin, read-only Microsoft Purview connector for existing accounts (classifications and lineage; labels not supported in Government). Purview data governance retires on 2027-11-12 (issue 585) and every screen says so (PRP-120).
- A "Customer labels" admin page, a connected, partial or not connected banner on the data access page, the policy editor and the entity page, and sensitivity and label rows on grounding source entities (PRP-120).

### Changed
- Data access answers carry `sensitivity_source` per row and `label_coverage`; a PII asset labelled only in the customer catalog is now found (PRP-120).

### Security
- The generic catalog routes cannot write connector labels; a failed, truncated or empty read never removes labels or lowers a value (PRP-120).
