### Added

- Billing export: `export_folder` setting that reads the newest closed month from a Cost Management export folder, as an alternative to `manifest_blob`. Only files written at least five full days after the month ends are used, so late charges are included.
- Billing export: optional `meter_categories` setting that stores only the listed meter categories and counts the rest.

### Fixed

- Billing export: nothing is stored from an incomplete export. Before, a day could keep a partial amount because the first amount stored for a day is never replaced.
- Dashboards: estimated cost that rests on a synthetic price list now says so on the cost dashboard and the home cards.
- Dashboards: latency headline cards show the newest day's (or hour's) value with its date instead of "No data yet".
- Dashboards: calls without a price are described as such, with a link to Pricing for administrators, instead of a second "No data yet" spend card in currency XXX.
- Workers: a connector config store that cannot be read at start is retried instead of being treated as empty. A connector with no environment settings now restarts until the store answers, where it used to stay `not_configured` until someone restarted the process.
