### Added
- The Azure Monitor connector can read model calls from the Foundry request log (model, tokens, duration, HTTP status) with `read_foundry_requests=true`. It is off by default because an application that also sends GenAI spans would be counted twice (issue 540).
