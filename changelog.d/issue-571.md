### Fixed
- The Cosmos notification outbox keeps each row at least as long as the event's dedup window plus one day, so a window longer than 30 days no longer re-announces once the row expires (#571).
