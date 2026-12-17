### Added
- Compliance library frameworks `gdpr` (20 articles of Regulation (EU) 2016/679) and `nist_800_53_r5` (the 64 controls of the SSP mapping), listed in `/compliance` and served by the existing bundle and export routes (PRP-81).
- `scripts/compliance_library_sync.py` generates the 800-53 library file from `docs/compliance/ssp/control-mapping.yaml`; `--check` and a test fail on drift.

### Changed
- Compliance library version is `1.1.0`, so bundles carry a new version and digest. The loader refuses control labels over 100 characters.
- SOC 2 and ISO/IEC 27001 Annex A mappings are not shipped: no identifier list could be read without working around a login or an access block. They stay OPEN in the PRP-81 completion note.
