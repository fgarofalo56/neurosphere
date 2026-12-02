# Hosted profile evidence

This directory holds the operator-attended evidence for the hosted `everything-on` profile (PRP-82). Nothing in this README was produced by a hosted run: real evidence directories are added only by operator runs against an approved environment, and until one exists there are no run directories here.

## Layout

One directory per run, named `<yyyy-mm-dd>-<image-tag>`:

| File | Holds |
|---|---|
| `plan.json` | `plan_hash`, `image_tag`, `date`; the directory name must equal date plus tag |
| `sources.json` | per-source status and counts, copied from the PRP-139 `hosted_real_tenant.py verify` output |
| `nav-walk.json` | one entry per route: `route`, `status`, `rows_seen`, `allowed_reason`; pass count equals route count, zero failures |
| `copilot.json` | the copilot turn (answer length and citation count) or an explicit `copilot: open` with a reason |
| `build.json` | written by the nav walk: `image_tag` (from `NS_HOSTED_IMAGE_TAG`, required) and `served_asset_hash`, the entry asset hash the site serves |
| `image-build.json` | `image_tag` and `asset_hash`, the entry asset hash inside the deployed frontend image; written by `hosted_profile_evidence.py image-build` from the image's `index.html` (the docker command is in its `--help`) |
| `README.md` | what was run, by whom, and which gates stayed open |

## Rules

- A `seed.json` anywhere in a run directory is a failure: a hosted environment is never seeded (D20).
- Counts and names only. A GUID, an `https://` host, a token, a key-shaped value or an Azure resource id in any file fails validation.
- A stale site fails: both image tags must equal the plan tag, and the asset hash the site serves must equal the hash inside the deployed image.

## Validate

```
python scripts/gates/hosted_profile_evidence.py validate docs/evidence/hosted/<yyyy-mm-dd>-<image-tag>
```

Exit 0 means valid, 1 lists each problem, 2 means the path is not a directory. The check is offline and uses only the standard library.
