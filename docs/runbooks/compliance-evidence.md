# Compliance evidence

NeuroSphere maps the metadata it already observes about a customer's AI estate to the controls of
seven frameworks and exports that mapping as an evidence bundle per domain and framework. It maps
and collects. It does not determine compliance, give a score or reach a finding about the estate.

Status: NeuroSphere is not FedRAMP authorized; the authorizing official decides. Nothing in a
bundle, the page or this runbook is an assessment, an attestation or a legal opinion.

## What is mapped

| Framework | Library id | What the library names |
|---|---|---|
| NIST AI Risk Management Framework 1.0 | `nist_ai_rmf` | Core categories (GOVERN, MAP, MEASURE, MANAGE) and 15 subcategories the register, approval, HITL and audit features touch |
| SR 11-7 model risk management guidance | `sr_11_7` | Guidance sections IV to VI (development, validation, governance) |
| HIPAA Security Rule technical safeguards | `hipaa_technical_safeguards` | 45 CFR 164.312 and the information system activity review specification of 164.308(a)(1)(ii)(D) |
| OMB M-25-21 | `omb_m_25_21` | Governance roles and the minimum practices for high-impact AI |
| GDPR, Regulation (EU) 2016/679 | `gdpr` | 20 articles NeuroSphere can speak to: principles, data-subject rights, by-design, security, breach notification and transfers |
| NIST SP 800-53 Rev 5 | `nist_800_53_r5` | The 64 controls of the SSP mapping (`docs/compliance/ssp/control-mapping.yaml`) |
| EU AI Act, Regulation (EU) 2024/1689 as amended by Regulation (EU) 2026/1744 | `eu_ai_act` | 28 articles and Annexes III and IV, read from the EUR-Lex consolidated text of 27.07.2026 |

Control ids and titles were read from the official sources on the date recorded on every control
(`source_retrieved`) and are short paraphrases with a link, never copied text. The library is YAML
package data under `packages/core/neurosphere_core/compliance/library/`. Control ids are stable;
other features cite them.

### Licence rule and what is not mapped yet

The library stores control identifiers and NeuroSphere-written labels of at most 100 characters,
never the text of a standard. Every new library file starts with a header comment that names the
source, the retrieval date and a `Licence:` line; a test fails on a file without one. SOC 2 Trust
Services Criteria (`soc2_tsc`) and ISO/IEC 27001 Annex A (`iso_27001_annex_a`) are not in the
library: the AICPA publication is behind a free account login and the ISO catalogue refuses
automated reads, so no identifier list could be read without working around the access terms. A
licensed copy path from the operator, or a decision to leave them out, closes that.

ISO/IEC 42001 (`iso_42001`) is not in the library either. On 2026-12-19 the ISO catalogue, the ISO
Online Browsing Platform and the IEC preview all refused automated reads, so no clause or Annex A
identifier could be read from an official source, and none is written from memory. A licensed copy
supplied by the owner closes that; the framework then loads from one new file with no code change.

`nist_800_53_r5.yaml` is generated from the SSP mapping. Edit the SSP file, then run
`python scripts/compliance_library_sync.py --write`; `--check` and a test fail on drift. Two NIST
titles (CA-6, PE-2) carry a short own label because the official word is refused by the no-claim
scan; the ids stay official. GDPR rows that name PRP-83 are `planned` until that PRP's tests exist.

### Adding a control

1. Read the identifier from the official source and note the URL and date in the file header.
2. Add a row with an id (`<prefix>.<official id, lowercase>`), a label of at most 100 characters in
   your own words, a support status, `evidence_sources` limited to sources whose observation bears
   on the control, and repository paths that exist (required for `designed` and
   `implemented_tested`).
3. Run the compliance library tests; regenerate the golden bundle with `NS_UPDATE_GOLDEN=1` only
   when the change is intended.

A mapping is not an assessment: a row says what NeuroSphere can observe or provide, nothing more.

### Tier-to-controls table

`packages/core/neurosphere_core/compliance/tier_map/tier_obligations.yaml` lists the library
controls a customer may review for a system it has recorded at a tier; it is not an obligation or a
determination. The tier is the one a person recorded in the AI system register. NeuroSphere never
derives or suggests it.

Rows exist only for tier tokens the official source names. The EU AI Act headings name "Prohibited
AI practices" (`prohibited`, Article 5) and "High-risk AI systems" (`high`, 23 controls). The
contract tokens `limited` and `minimal` have no such term in the Regulation, and NIST AI RMF has no
tier vocabulary, so neither has rows. A recorded tier with no row shows an empty list and a reason.
The loader fails on an unknown framework id, an unknown control id, a control of another framework,
or a label or term that reads as a duty or a claim.

The register reads the table for one system's current determination through the `related-controls`
read under `/api/v1/risk/domains/{domain}/systems/{system_id}`. It needs `risk.read` on the domain,
and a system id outside the caller's scope is 404 with a recorded denial. A determination made against the EU AI Act reads that table; one made with the product's own
questionnaire reads every table with a row for the recorded tier. The reason code is
`no_tier_recorded`, `no_row_for_tier` or `no_table_for_framework` when the list is empty.

## Evidence sources

Five read-only sources return counts, timestamps and ids only. No entity body, prompt, response or
principal name is read into a bundle.

| Source id | Reads | Main measures |
|---|---|---|
| `catalog_ownership` | active owner entities of the domain | owners, owners with a recertification date, owners past it, recertified in the window |
| `audit_chain` | the domain's audit hash chain, verified up to a cap | records, whether the chain verified |
| `hitl_decisions` | review items of the domain | decisions taken in the window |
| `evaluation_results` | evaluation results completed in the window | results, completed, partial or failed |
| `cost_attribution` | ledger entries of the domain in the window | entries with and without a cost center |

Every read takes a window (default 30 days) and a cap, and reports when the cap cut it off.

## How to read a bundle

Each mapped control carries two words that are not verdicts.

- NeuroSphere support: `designed`, `implemented_tested`, `inherited`, `customer`, `planned` or
  `not_applicable`. `customer` means the control stays with the customer.
- Evidence summary: `evidence_present` (every mapped source answered with records),
  `evidence_partial` (some did, or a source was capped), `no_evidence` (none did) or
  `customer_responsibility`.

Each observation has a status: `observed`, `partial` (capped), `unavailable` (the store is missing
or down; the reason code says why) or `not_collected` (the source cannot count this). An unknown
count is shown as unknown and is never 0. `evidence_present` means records were observed, not that
a control is met.

## What a bundle does not say

- It does not say any control is met or that the estate meets a framework, and it names no
  authorization decision.
- It holds no score, percentage, pass or fail.
- It does not cover controls that live outside the observed stores. Controls marked
  `customer_responsibility` need the customer's own evidence.
- It is computed per request and stored nowhere. The digest (sha256 over the canonical JSON) lets
  you check a saved copy; attestation and history are not part of this feature.

## Using it

1. Sign in as a Security Auditor. `evidence.read` on the domain is required; Admin does not hold it.
2. Open Compliance evidence, pick a domain and a framework.
3. Open a control for its official source link and the observations behind it.
4. Download the bundle (JSON). The API also serves Markdown:

```text
GET /api/v1/compliance/frameworks
GET /api/v1/compliance/frameworks/{framework_id}
GET /api/v1/compliance/domains/{domain}/bundle?framework_id=...
GET /api/v1/compliance/domains/{domain}/bundle/export?framework_id=...&format=json|md
```

Every allowed bundle read appends one allowed-read audit record naming the domain and the number of
mapped controls. A refused read (403) is recorded as a denial. A missing store degrades that
source to `unavailable`; it does not fail the bundle.

## Environment variables

None. The feature reads the stores the API already has.

## Open items

- A live read of a hosted deployment's bundle is OPEN until the hosted data path runs.
- Visual baselines for the pages are Docker-only and are OPEN until generated in the pinned image.
