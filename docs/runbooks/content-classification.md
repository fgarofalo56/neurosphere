# Content classification and typed redaction

`neurosphere_core.classification` (PRP-101) is a pure core library that finds structured
sensitive identifiers and credentials in text and replaces each one with a typed placeholder
`[[ns-redacted:<detected_category>]]` (the PRP-99 grammar), so the opt-in interaction capture
path can redact content at the ingest edge before anything is encrypted or stored. It makes no
I/O and reads no settings; findings carry a category, counts and placeholder offsets, never the
matched text, and any detector or engine error fails the whole part closed (`RedactionFailed`
with a reason code and no text). Credentials and secrets are always redacted; payment card
numbers are redacted by default; other detected types are redacted or kept per capture policy,
default redact.

Coverage: structured identifiers only: names, postal addresses and free-text health or legal
content are not detected.

## Detectors

`default_detector_set()` returns detector set `ns-detectors-1.0.0`. The set version is what a
capture policy names, and a policy that names another version captures nothing, so a fix to one
detector changes that detector's version and the digest, not the set version. `password_assignment`
and `vendor_api_key` are `1.0.2`; `bearer_token`, `connection_string`, `url_with_credentials`,
`opaque_secret`, `iban` and `ip_address` are `1.0.1`; the others are `1.0.0`. The set's `digest` (SHA-256) covers each detector's id, version, categories and
`always_redact` flag, plus the customer configuration: dictionary ids with a hash of their terms,
and pattern ids with their patterns. It never covers content.

| Detector | Category | Confidence | Always redacted | What it finds |
| --- | --- | --- | --- | --- |
| `private_key` | `private_key` | high | yes | PEM private-key blocks, through the END line or to the end of the text |
| `jwt` | `jwt` | high | yes | `eyJ…` header.payload[.signature], also glued to a preceding word |
| `bearer_token` | `bearer_token` | high | yes | the token after `bearer` (any case), after blanks, JSON-escaped whitespace, `:` or `=`; on the next line only when it does not look like a word |
| `cloud_access_key` | `cloud_access_key` | high | yes | `AKIA` / `ASIA` access key ids |
| `vendor_api_key` | `vendor_api_key` | high (low for bare `sk-` slugs) | yes | GitHub `ghp_` `gho_` `ghu_` `ghs_` `ghr_` `github_pat_` (stateless `ghs_` too), `sk-` / `sk_` / `pk_`, `xoxb-` `xoxa-` `xoxp-`, `api-key` / `Ocp-Apim-Subscription-Key` header values and `subscription-key` query values |
| `connection_string` | `connection_string` | high | yes | Azure Storage, Event Hubs and Service Bus connection strings, `AccountKey=` / `SharedAccessKey=`, Event Hubs SAS tokens, storage SAS `sig=` values and SAS URLs, with a plain or a URL-encoded `=` (`sig%3D`) |
| `url_with_credentials` | `url_with_credentials` | high | yes | `scheme://user:password@host`, including usernames that contain `@`, and `scheme://token@host` at medium confidence. Not `abfss://container@account` or `ssh://git@host` |
| `password_assignment` | `password_assignment` | medium | yes | the value after a credential label (`password`, `client_secret`, `api_key`, `secret`, `token`, …) with `=` `:` `:=` `=>` `->` `<-` `==` `===` `!=` or `is`, chained labels, CLI flags (`--password`, `--client-secret`, `-Password`, …), quoted and JSON-escaped values; token-accounting labels (`max_tokens`, `prompt_tokens`, `token_count`) and metadata suffixes are excluded |
| `opaque_secret` | `other` | low | yes | runs of 40 or more key-material characters with mixed case and digits and high entropy (unknown key formats), except integrity hashes, labelled digests and inline images |
| `payment_card` | `payment_card` | high | no (default redact) | 13 to 19 digits, grouped or not, Luhn-valid only |
| `iban` | `iban` | high | no | ISO 13616 IBANs, mod 97 and country length checked |
| `us_ssn` | `us_ssn` | medium | no | `AAA-GG-SSSS` with `-` or space separators, area / group / serial exclusions applied |
| `email_address` | `email_address` | high | no | email addresses |
| `phone_number` | `phone_number` | low | no | E.164 and separated national formats; dates, versions, SSNs, times and card numbers are excluded |
| `ip_address` | `ip_address` | medium | no | IPv4 and IPv6, validated with the standard library |
| `mac_address` | `mac_address` | high | no | colon, hyphen and Cisco dotted MAC addresses |
| `guid` | `guid` | high | no | 8-4-4-4-12 GUIDs |

Each category maps to a PRP-70 `sensitivity_category`:

- `credentials`: the eight credential categories, and `opaque_secret` matches.
- `pci`: `payment_card`.
- `financial`: `iban`.
- `pii`: SSN, email, phone, IP and MAC addresses.
- The configured value: customer terms and patterns.
- None: `guid`.

## Configuration

Call `redact(text, *, part, config, detector_set, budget)`. The result is either
`Redacted(text, findings, set_version)` or `RedactionFailed(reason)`.

- **Modes.** `RedactionConfig(default_mode="redact", modes={...})` sets `redact` or `keep` per
  category.
  - The eight credential categories cannot be configured to `keep`: the model refuses the
    configuration, and `mode_for` returns `redact` for them anyway.
  - Detectors marked "always redacted" are replaced whatever the mode, including
    `opaque_secret`, whose category is `other`.
  - `payment_card` is redacted by default, but a capture policy can set it to `keep`.
- **Findings.** There is one finding per category, detector and action, with:
  - `count`.
  - `offsets`: up to 64 placeholder (or kept) spans in the redacted text; the count stays exact.
  - Confidence, detector version and `sensitivity_category`.
  - Never the matched text.
- **Normalisation.** Input is NFKC-normalised. Every Unicode Default_Ignorable_Code_Point is
  removed, along with U+2800. The redacted output is the normalised text. Accent marks stay in
  the output, but the built-in detectors also read the text without them, so a mark inserted into
  a key does not hide it. Text with accented Latin letters is scanned twice for this.
- **Overlaps.** Overlapping matches form one cluster, and the whole cluster is replaced by one
  placeholder, so a credential is never partly kept. The placeholder category is chosen in this
  order: a credential category first, then other always-redacted detectors, then categories the
  configuration redacts, with the longer span winning within a tier.
- **Budget.** `RedactionBudget` sets the limits:
  - `max_input_chars` (default 1,000,000).
  - `max_seconds` (default 2.0).
  - `chunk_chars` (default 8192) and `chunk_overlap` (default 512).

  Built-in detectors run on the whole text; customer detectors run on overlapping chunks. A set
  whose largest customer match width `W` does not satisfy `chunk_overlap >= 2*W + 2` is refused
  with `pattern_unsafe`. With the defaults, that allows dictionary terms up to 255 case-folded
  characters. The deadline is checked between detector calls. A 1 MB part of prose takes about
  1 s on the reference machine, or 2 s with accented letters. The capture path sends at most
  131,072 characters per part (`RAW_PART_CHARS`), which takes about 0.25 s at worst.
- **Fail closed.** Every exception, malformed detector output, deadline overrun or oversize
  input returns `RedactionFailed` with one of four reasons: `detector_error`,
  `budget_exhausted`, `pattern_unsafe` or `input_too_large`. It never returns the input or a
  partial output. Before returning, the output is re-scanned with every always-redacted
  detector, and any hit fails the part. Categories that are only configured to redact are not
  re-scanned.
- **No logging.** The library logs nothing. No exception, `repr` or finding contains matched
  text. `tests/security/content_redaction` enforces this, along with the absence of hashes,
  encodings and length hints.

## Measured precision and recall

Measured on a labelled synthetic corpus (`packages/core/tests/content_detectors/corpus.py`):
every value is generated at runtime from the seed, no real data and no generated corpus file is
committed. Positives are every credential kind in `synth.py`, Luhn-valid cards (13 to 19 digits,
grouped and ungrouped, major-brand prefixes), IBANs (several countries, mod 97 valid), US SSNs,
emails, phones (E.164 and national), IPv4 and IPv6, MACs and GUIDs (also inside Azure resource
IDs). Hard negatives label nothing: credential lookalikes, Luhn-invalid card runs, invalid IBAN
checksums, excluded-area SSNs, dates, times, versions, order numbers, git SHAs, sha256 digests,
base64 ids and blobs, data URIs, SRI hashes, file paths, Python slices and `max_tokens` /
`prompt_tokens` / `token_count` lines. Each kind is placed in prose, JSON, YAML, env files, HTTP
headers, log lines, code, markdown tables and mixed rows, at text start and end and next to
punctuation.

The precision and recall below apply to that corpus only, within the
[coverage statement](#content-classification-and-typed-redaction) above (structured
identifiers only); they are not a claim about real traffic.

Gate (GD-19, Clarification 6): every credential category and Luhn-valid payment cards must
reach recall 1.0 end to end through `redact` (CI runs
`packages/core/tests/content_detectors/test_corpus_quality.py`). All other detectors are
measured and reported without a threshold. `opaque_secret` (category `other`) is not gated
(Clarification 9).

Regenerate the table after any detector change (the test fails when the table names another
detector-set version):

```bash
uv run python packages/core/tests/content_detectors/report_quality.py
```

<!-- quality-table:start -->
Detector set `ns-detectors-1.0.0`, digest `7cd5cdeb7ed4cbe8ecb8f739e2f91402cdebfe2ca9aff613f7d92dc720e01623`; corpus seed `20261124`, 1456 samples; measured 2026-12-28 with `report_quality.py`.

Per detector (each detector run alone on every sample):

| detector_id | category | support | precision | recall | gated | notes |
| --- | --- | ---: | ---: | ---: | --- | --- |
| `private_key` | `private_key` | 52 | 1.000 | 1.000 | yes | PEM blocks, truncated blocks spanned to end of text |
| `jwt` | `jwt` | 26 | 1.000 | 1.000 | yes |  |
| `bearer_token` | `bearer_token` | 26 | 1.000 | 1.000 | yes |  |
| `cloud_access_key` | `cloud_access_key` | 26 | 1.000 | 1.000 | yes |  |
| `vendor_api_key` | `vendor_api_key` | 260 | 1.000 | 1.000 | yes | includes api-key / subscription-key header and query values |
| `connection_string` | `connection_string` | 182 | 1.000 | 1.000 | yes | includes AccountKey=, SharedAccessKey=, SAS sig= and SAS URLs |
| `url_with_credentials` | `url_with_credentials` | 52 | 1.000 | 1.000 | yes |  |
| `password_assignment` | `password_assignment` | 52 | 1.000 | 1.000 | yes | chained labels, `:=`/`=>`/`->`/`==` operators, CLI flags, escaped JSON |
| `opaque_secret` | `other` | 26 | 0.953 | 0.962 | no | category other; not gated (Clarification 9); over-redacts base64 |
| `payment_card` | `payment_card` | 70 | 1.000 | 1.000 | yes | Luhn-valid only |
| `iban` | `iban` | 79 | 1.000 | 1.000 | no | mod 97 checked |
| `us_ssn` | `us_ssn` | 57 | 1.000 | 1.000 | no | separated forms only |
| `email_address` | `email_address` | 57 | 0.528 | 1.000 | no | also matches `user:pw@host` inside credential URLs (the URL placeholder wins) |
| `phone_number` | `phone_number` | 52 | 1.000 | 1.000 | no | confidence low: real prompts carry more digit groups than this corpus |
| `ip_address` | `ip_address` | 82 | 0.612 | 1.000 | no | 4-part versions read as IPv4 |
| `mac_address` | `mac_address` | 26 | 1.000 | 1.000 | no |  |
| `guid` | `guid` | 85 | 1.000 | 1.000 | no | includes GUIDs inside Azure resource IDs |

End to end through `redact` with the default configuration (a span counts as redacted when no 6-character fragment of its secret survives; the gate covers every context, and the `chained_label` context is also shown on its own):

| category | support | redacted | recall | gated | chained-label support | chained-label recall |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| `bearer_token` | 26 | 26 | 1.000 | yes | 0 | n/a |
| `cloud_access_key` | 26 | 26 | 1.000 | yes | 0 | n/a |
| `connection_string` | 182 | 182 | 1.000 | yes | 0 | n/a |
| `jwt` | 26 | 26 | 1.000 | yes | 0 | n/a |
| `other` | 26 | 25 | 0.962 | no | 0 | n/a |
| `password_assignment` | 52 | 52 | 1.000 | yes | 12 | 1.000 |
| `payment_card` | 70 | 70 | 1.000 | yes | 0 | n/a |
| `private_key` | 52 | 52 | 1.000 | yes | 0 | n/a |
| `url_with_credentials` | 52 | 52 | 1.000 | yes | 0 | n/a |
| `vendor_api_key` | 260 | 260 | 1.000 | yes | 0 | n/a |

`opaque_secret` matches on hard-negative samples: 42 (`base64_blob` 25, `data_uri` 11, `sha256_hex` 2, `sri_hash` 4).
<!-- quality-table:end -->

Precision counts a match as correct when it overlaps a labelled span of a compatible category
(credential categories and `other` are compatible with each other). Recall is the share of
labelled spans of the detector's category that one of its matches overlaps.

Known limits (declared, not bugs):

- US SSNs are found only with `-` or single-space separators; bare 9-digit runs are not.
- Phone numbers are low precision: separated digit groups such as reference numbers can match.
- A 4-part version string is a valid IPv4 address and is reported as `ip_address`.
- An IPv6 address of one or two groups with `::` and no digit (`dead::beef`) is not reported,
  because it looks like a slice or a scope name. Neither is one that looks like slice bounds
  (`10:30::`).
- An IBAN of a country outside the length table is reported only in upper case.
- A card number directly followed by a separated digit group can be missed (the groups merge
  into one candidate that fails Luhn).
- An IPv6 address directly after a colon (no space) is not found.
- Only ASCII digits are recognised (input is NFKC-normalised first).
- An email detector match inside a URL with credentials counts against email precision (the
  engine still replaces the whole URL span as `url_with_credentials`).
- Letters without a Unicode decomposition that look like Latin ones (Cyrillic `А`, `ø`) still hide
  a value.
- Inside an escaped-JSON string, a credential value of 512 characters or fewer that contains an
  escaped quote and is cut off before its closing quote ends at the inner quote.
- A quoted credential value longer than 512 characters with no closing quote is replaced to the
  end of its line, so other text on that line is lost. A shorter unclosed one is not found.
- In minified code, a quote that closes a string can be read as an opening one, so a long line
  can lose its remainder to redaction.
- Some labels are not recognised, so the value after them is not found by `password_assignment`:
  - more than four blanks between the operator and the value;
  - a prefixed string such as `u"..."`;
  - quotes nested deeper than eight backslashes.
- Some values after a recognised label are not found by the labelled detectors, as in 1.0.0
  (`opaque_secret` can still catch a long, high-entropy run inside them):
  - an unquoted value that starts with `{` or `[` directly after the label and operator
    (`password_assignment`);
  - a command-line flag value that starts with `{` or `[` (`password_assignment`). The flag
    pattern does not take a value that starts with `=` either; `--password =value` is found by
    the assignment pattern instead;
  - an `api-key`, `Ocp-Apim-Subscription-Key` or `subscription-key` value whose first
    character is outside the key characters (letters, digits, `%`, `+`, `/`, `=`, `_`, `-`)
    (`vendor_api_key`).
- An `sk_` / `pk_` key glued directly after a letter or digit is matched only when it holds 16
  characters in a row with both cases and a digit, because names such as `task_...` end the same way.
- A finding counts at most 100,000 matches, the PRP-99 contract's limit. Everything is still
  redacted; the reported number is then a lower bound.

`opaque_secret` false-positive classes (over-redaction, accepted): long base64 payloads, data
URIs that are not PNG, JPEG, GIF or WebP images, an integrity hash glued to a label, and a hex
digest glued to a label that does not name a digest (`NOTE=<sha256>`: `=` is a key-material
character, so the label joins the run, and 64 hex digits can be a key). `IMAGE_SHA256=<sha256>` is
kept. Base64 ids under 40 characters, git SHAs,
standalone sha256 digests, paths and slugs are not matched.

## Other redactors that share these rules

`neurosphere_core.classification.text_rules` holds the value rules of the redactors that are not
part of capture. Each keeps its own markers and its own list of field names.

| Redactor | Rules | Marker |
| --- | --- | --- |
| Copilot model requests and stored turns | broad rules, then the credential detectors | `[credential]`, `[token]`, `[email]`, ... |
| Logs | named fields, then the credential detectors except `password_assignment` | `[REDACTED]` |
| SIEM export | as logs, plus JWT, email and GUID | `[REDACTED]` |
| Audit content guard | JWT, bearer, email, connection-string label, private key, GUID | refuses the record |

The broad rules match more than the detectors: a card run without a Luhn check, a bearer token of
any length, any run of 40 key characters. They stay because dropping them would show text that is
masked today. The audit guard does not run the wider detectors, because a match there refuses the
audited change.

Two shapes are exempt from the copilot rule for runs of 40 characters, and from no other rule: an
aggregate point id (`agg-` and 40 hex digits), and, in a tool result only, the address of a page
under `NS_COPILOT_DOCS_BASE_URL` whose path and anchor are made of words, up to 512 characters. An
address with a query, a `%` escape, userinfo or a part that looks like a key is not exempt.

## Adding customer dictionaries and patterns

Customer detectors are passed to `default_detector_set(dictionaries=..., patterns=...)`. This
release has no settings screen or API for them: PRP-103 (capture policy) and PRP-105 (policy
`content_rule`) will carry them, so for now they are configured in code only.

**Dictionaries (`CustomerDictionary`).**

- Each dictionary has a slug id, exact terms, a `sensitivity_category` and a confidence.
- Limits: up to 10,000 terms, each 1 to 256 characters (255 with the default chunk overlap).
- Matching is case-folded and word-bounded, so a term never matches inside a longer word, and
  offsets map back to the original text.
- Validation errors never echo a term.
- Worst case is about 2 s per 64 KiB for one dictionary, for example a long punctuation-only
  term over a run of the same punctuation. Typical text is much faster.

**Patterns (`CustomerPattern`).**

- Each pattern has a slug id, a Python `re` pattern, a `sensitivity_category` and a confidence.
- Python `re` cannot be interrupted mid-match. A static safety check therefore runs at load and
  refuses any pattern that could backtrack badly.
- A refused pattern raises `PatternRefused(reason_code="pattern_unsafe", detail=...)`. The
  message carries only the codes, never the pattern.
- The check runs in this order, and the first failure wins:
  - `too_long`: more than 256 characters, or empty.
  - `invalid`: does not compile, or contains a construct the check does not know.
  - `flags`: any inline flag except `(?i)`.
  - `backreference`, `conditional`, `lookaround`.
  - `nested_quantifier`, then `quantified_alternation`: a repeated group that contains `|`.
  - `unbounded_repeat_cap`: `*`, `+`, `{n,}`, or any bound above 100.
  - `too_deep`: groups nested more than 2 levels.
  - `empty_match`.
  - `too_complex`: an estimated cost above 160.
- The documented bound for an accepted pattern is 250 ms per 64 KiB on the reference machine
  (1 s allowed on CI). The worst accepted pattern measured about 100 to 160 ms.

Writing patterns that pass:

- Give every repeat an explicit bound: `[0-9]{6}`, `[A-Z]{2}[0-9]{6,8}`, `(?i)case-[0-9]{4,10}`.
- Some ordinary-looking patterns are refused because their cost estimate is too high:
  `[0-9]{1,20}`, `[a-z]{1,30}[0-9]`, `[0-9]{1,3}[.][0-9]{1,3}[.][0-9]{1,3}`.
- Prefer fixed-width IDs with a literal prefix (`EMP-[0-9]{6}`, `PRJ[A-Z]{3}[0-9]{4}`).
- Test a pattern with `check_pattern_safety(pattern)` before configuring it.

A dictionary term or pattern match that falls inside an existing `[[ns-redacted:...]]`
placeholder is ignored, unless it covers the whole placeholder.

## Sources

Only formats listed here are coded. A format that could not be verified against vendor
documentation is not added. External sources were retrieved on 2026-11-24.

### Repo-carried formats (no external source)

- The copilot rules, now in `classification/text_rules.py`: `sk`, `pk`, `ghp`,
  `gho`, `xoxb`, `xoxa` and `xoxp` prefixed keys (prefix, then `-` or `_`, then 16 or more
  characters), and AWS access key ids (`AKIA` plus 16 uppercase letters or digits).
- `tests/contracts/validators.py` `SECRET_TEXT_PATTERNS` (mirrors the PRP-99 `RedactedContent`
  `secret_free_text` rule): private key block (`-----BEGIN ... PRIVATE KEY-----`), JWT
  (`eyJ` header, three dot-separated base64url segments), bearer token (`Bearer` plus 8 or more
  token characters), AWS access key id (`AKIA` or `ASIA` plus 16), GitHub token (`gh[pousr]_`
  plus 20 or more, `github_pat_` plus 20 or more), `sk-` key (20 or more), Azure storage or
  Service Bus key assignment (`AccountKey=` or `SharedAccessKey=` plus 8 or more base64
  characters), SAS signature (`sig=` plus 20 or more), URL with userinfo
  (`scheme://user:password@`).

### Verified external formats

| # | Format | Source (retrieved 2026-11-24) | Exact format |
|---|--------|-------------------------------|--------------|
| 1 | Azure Storage connection string | <https://learn.microsoft.com/azure/storage/common/storage-configure-connection-string> | `DefaultEndpointsProtocol=<protocol>;AccountName=<name>;AccountKey=<key>[;EndpointSuffix=<suffix>]` where `<protocol>` is `http` or `https`; explicit-endpoint variants `BlobEndpoint=...;QueueEndpoint=...;FileEndpoint=...;TableEndpoint=...`; the SAS connection string variant ends `SharedAccessSignature=<sas>` |
| 2 | Azure Storage account key | <https://learn.microsoft.com/purview/sit-defn-azure-storage-account-key> | 86 characters of `[A-Za-z0-9/+]` followed by `==` (88 in total), after `AccountKey` with 0 to 2 spaces around `=` |
| 3 | Event Hubs / Service Bus connection string | <https://learn.microsoft.com/azure/event-hubs/event-hubs-get-connection-string> | `Endpoint=sb://<Namespace>.servicebus.windows.net/;SharedAccessKeyName=<KeyName>;SharedAccessKey=<KeyValue>[;EntityPath=<EventHubName>]` |
| 4 | Event Hubs SAS token | <https://learn.microsoft.com/azure/event-hubs/authenticate-shared-access-signature> | `SharedAccessSignature sr=<uri>&sig=<signature>&se=<expiry>&skn=<keyname>`; `sig` is a URL-encoded base64 HMAC-SHA256 |
| 5 | Azure Storage SAS | <https://learn.microsoft.com/rest/api/storageservices/create-account-sas> and <https://learn.microsoft.com/azure/storage/common/storage-sas-overview> | query parameters `sv`, `ss`, `srt`, `sp`, `se`, `st`, `spr`, `sig`; `sig` is a base64 HMAC-SHA256, URL-encoded in the URI |
| 6 | Azure OpenAI / Foundry and Azure AI services keys | <https://learn.microsoft.com/azure/foundry/openai/reference#authentication>, <https://learn.microsoft.com/azure/ai-services/authentication>, <https://learn.microsoft.com/azure/api-management/api-management-subscriptions>, <https://learn.microsoft.com/purview/sit-defn-azure-cognitive-service-key> | key sent in the `api-key` HTTP header; Azure AI services and API Management keys in the `Ocp-Apim-Subscription-Key` header and the `subscription-key` query parameter; key shape 32 hex characters. Detected only with the header or assignment context, never bare |
| 7 | Microsoft Entra client secret | <https://learn.microsoft.com/purview/sit-defn-azure-ad-client-secret> | up to 40 characters of `[A-Za-z0-9-_.~]`; context only (for example `AppSecret=`, `client_secret=`), handled by credential phrasing |
| 8 | GitHub token prefixes | <https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github> | `ghp_` (personal access token, classic), `github_pat_` (fine-grained personal access token), `gho_` (OAuth), `ghu_` (GitHub App user-to-server), `ghs_` (GitHub App installation), `ghr_` (GitHub App refresh). A stateless installation-token format `ghs_APPID_JWT` is rolling out: no fixed 40-character length is assumed |

The IBAN lengths come from the "IBAN formats by country" tables of
<https://en.wikipedia.org/wiki/International_Bank_Account_Number>, retrieved on 2026-12-28.

### Source to category mapping

| Category | Fed by |
|----------|--------|
| `private_key` | private key block (repo-carried) |
| `jwt` | JWT (repo-carried) |
| `bearer_token` | bearer token (repo-carried) |
| `cloud_access_key` | AWS access key ids, `AKIA` and `ASIA` (repo-carried) |
| `vendor_api_key` | GitHub tokens (source 8 and repo-carried); `sk-`, `sk_`, `pk_` and `xox*` keys (repo-carried); `api-key` and `Ocp-Apim-Subscription-Key` header values and `subscription-key` parameter values (source 6) |
| `connection_string` | Azure Storage connection strings and account keys (sources 1 and 2); Event Hubs and Service Bus connection strings (source 3); `AccountKey=` and `SharedAccessKey=` assignments (repo-carried); SAS `sig=` signatures and SAS tokens (sources 4 and 5; Clarification 10) |
| `url_with_credentials` | URL with userinfo (repo-carried) |
| `password_assignment` | credential phrasing such as `password=` and `client_secret:`, including Entra client secrets (source 7) |
| `other` | long opaque runs, detector `opaque_secret`, low confidence, always replaced (Clarification 9) |
