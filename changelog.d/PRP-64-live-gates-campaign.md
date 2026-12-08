### Added
- Live gate evidence from operator-approved Azure runs (PRP-64): G17 APIM observe (two runs; phases 1-4 passed live, no gateway log row observed), G16 judge (one synthetic live call), G04 Azure Monitor connector read (access and contract, zero records), G12 live ingestion (Event Hubs and Cosmos each pass a read-only check), G03 in-region graph benchmark, copilot first live turns, copilot live groundedness (two runs, throttled and not a valid measurement) and first-token timing (target not met). Items that did not run (G17 manage, SIEM sink, analytics adapters, Foundry and billing connectors, Bedrock) carry OPEN notes with what closes each.

### Changed
- Gate register rows G01, G03, G04, G07, G12, G16 and G17 cite the new evidence and keep every claim as narrow as the evidence (no production, SLA, Government or authorization claim).
