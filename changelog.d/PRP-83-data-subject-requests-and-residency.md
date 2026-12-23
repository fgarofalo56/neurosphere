### Fixed
- Deployments without customer-managed keys failed on the storage account with `UnknownEncryptionKeySource`; the storage, Event Hubs and AI Search templates now leave the key property out when no key is set (PRP-83).
