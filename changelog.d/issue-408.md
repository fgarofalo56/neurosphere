### Changed
- The copilot, log, audit and SIEM redactors take their value rules from one module, `neurosphere_core.classification.text_rules` (#408). They mask everything they masked before. Copilot text and stored turns now also lose `ASIA` access key ids and API Management subscription keys.
- The lifecycle cursor of the interaction index is the interaction id and the domain id. A page that ended between two domains with the same interaction id lost the second record (#411).
- An IBAN must have the length its country uses, and a short `::` form with no digit, such as `dead::beef`, is no longer reported as an IPv6 address (#409).

### Fixed
- Long documentation links and aggregate point ids stay readable in the tool results the copilot model sees. A key inside such a link is still masked (#483).
- An expiry sweep reads past held records and records that are not due, so more than 100 of them no longer keep later records from expiring (#411).
- A content part with more than 100,000 findings is redacted and stored. It used to fail (#409).
- Integrity hashes, labelled digests and inline images are no longer redacted as unknown keys (#409).
- A local development key file that could not be written whole is removed, and a key file that other accounts can read is reported (#411).

### Security
- The credential patterns run in linear time. 32,768 characters of one letter took over a second in some of them (#389, #411).
- Capture finds more spellings of a credential: `Bearer:` or a line break before the token, `sig%3D`, a URL with only a token before the `@`, `sk_` keys glued to a word, an escaped quote inside a JSON value, and accent marks inserted into a key (#389, #409).
- Logs mask API keys, AWS access key ids, private keys, JWTs and URLs that hold a password. The SIEM export gains the first three; it masked the others already (#408).
- An interaction id, customer id or domain id that cannot name a blob, and a bad retention period, are counted as refused writes. Customer and domain ids that end in a dot are refused (#411).
