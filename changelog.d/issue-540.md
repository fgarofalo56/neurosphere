### Fixed
- A stale link or bookmark that names a domain the signed-in user cannot read no longer leaves every panel saying "You do not have access to this data" with no way out: once the API refuses that domain, the header says so and offers a button that switches to a readable domain (#540).
- The admin browser specs no longer fail at random on `aria-hidden-focus`: the accessibility check waits for the app root to be exposed again after a confirm dialog closes, reports the failing element, and the two specs that write to the mock server can pass on a retry (#472).
