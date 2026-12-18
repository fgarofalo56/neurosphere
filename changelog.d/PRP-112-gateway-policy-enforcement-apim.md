### Added
- Action kind `gateway_policy_apply` on the APIM write connector: a published `model_allow_list` policy in enforce mode compiles to one `ns-gov-*` policy fragment (403 for a deployment not on the allowed list) included in NeuroSphere-owned `ns-grant-*` product policies, canary first, then all, each its own approved intent; remove restores the product policies (PRP-112).
- Routes under `/api/v1/governance/enforcement/gateway/domains/{domain}/bindings` to list gateway bindings, draft apply and remove, record a verified result and check for drift, and the `/governance/enforcement` page (PRP-112).
- `scripts/gates/g17_apim_enforce_live.py` for the live G17 enforcement step; it has not run and the step stays OPEN (PRP-112).

### Security
- Apply and remove refuse any fragment or product policy NeuroSphere did not create (`resource_not_owned`); the APIM policy parser refuses DTDs, entities and documents over 256 KiB (PRP-112).
