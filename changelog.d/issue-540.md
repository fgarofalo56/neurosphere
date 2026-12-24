### Added

- Billing export: `export_folder` setting that reads the newest closed month from a Cost Management export folder, as an alternative to `manifest_blob`. Only files written at least five full days after the month ends are used, so late charges are included.
- Billing export: optional `meter_categories` setting that stores only the listed meter categories and counts the rest.
