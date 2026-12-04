The backup copy, step by step:

- **Verify.** After each PUT the copy job reads the object back with HEAD (size, and the S3 checksum if Hetzner
  returns it, to verify) and compares it with `bytes` and `sha256_cipher` of the `objects` row; without a checksum it
  reads the object once and hashes it. Only then does it set `backup_verified_at`. List, head and get are read
  rights plus put; the job never needs delete.
- **Deletions.** The copy job cannot delete. Deletions reach the backup through the server's deletion sweep (the
  same one that clears `pn-prod-content` and `pn-prod-media`, 3.1), which uses a separate delete-only credential for
  `pn-prod-backup` and writes a delete marker for each deleted object. The sweep runs nightly, so a deleted object is
  marked in all three buckets within a day; a lifecycle rule on each bucket then removes noncurrent versions and
  expired delete markers after 28 days, so the bytes are gone everywhere within 30 days (if Hetzner lifecycle rules do
  not support this, to verify, the sweep deletes the versions itself). Never a blanket 30-day expiry of current
  objects: that would delete live backups.
- **Leftovers.** If the sweep misses an object, crypto-delete still makes it unreadable once the last dump with the
  wrapped key expires (3.1); the monthly restore test also lists backup objects without a live `objects` row.

