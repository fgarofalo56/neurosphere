### Added

- Billing export: `export_folder` setting that reads the newest closed month from a Cost Management export folder, as an alternative to `manifest_blob`. Only files written at least five full days after the month ends are used, so late charges are included.
- Billing export: optional `meter_categories` setting that stores only the listed meter categories and counts the rest.

### Fixed

- Billing export: nothing is stored from an incomplete export. Before, a day could keep a partial amount because the first amount stored for a day is never replaced.
- Workers: a connector config store that cannot be read at start is retried instead of being treated as empty. A connector with no environment settings now restarts until the store answers, where it used to stay `not_configured` until someone restarted the process.
