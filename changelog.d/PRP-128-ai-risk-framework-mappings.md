### Added
- EU AI Act control library file `eu_ai_act` (30 rows: 28 articles and Annexes III and IV), read from the EUR-Lex consolidated text of Regulation (EU) 2024/1689 of 27.07.2026, which includes Regulation (EU) 2026/1744 (PRP-128).
- 15 NIST AI RMF subcategory rows in `nist_ai_rmf` for the areas the register, approval, HITL and audit features touch; the 19 category rows are unchanged (PRP-128).
- Tier-to-controls table `compliance/tier_map/tier_obligations.yaml`: controls a customer may review for a system it has recorded at a tier, for the EU AI Act tokens `prohibited` and `high` only (PRP-128).
- Read route `GET /api/v1/risk/domains/{domain}/systems/{system_id}/related-controls` (`risk.read`) (PRP-128).

### Changed
- Control library version 1.2.0; every golden evidence bundle was regenerated (PRP-128).
