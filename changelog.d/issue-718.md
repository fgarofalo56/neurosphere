### Fixed
- The assistant waits and tries again when its model is rate limited, for up to 30 seconds per question, where it used to fail at once (issue #718).
- The assistant sends much smaller tool definitions to its model, so each question uses fewer tokens (issue #718).
