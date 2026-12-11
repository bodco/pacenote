# PB-122 Hetzner facts (section 5 of the SX3 breakdown)

Status: **not verified, web access was not available to this step.** On 11.12.2026 `curl` was denied by the sandbox and
`WebSearch` was not granted, so no Hetzner page could be read. Nothing below is recalled from memory: no price, no plan
name, no location list. A row is filled only with a source page (`https://`) and the date it was read (`dd.mm.yyyy`).
Until then the row says "not verified". Re-run this step in a session where a page fetch or `WebSearch` is allowed.

Pages to read are written without the scheme on purpose, so that an unread row cannot pass the check by listing a page.

Check (every table row needs `https://` plus `dd.mm.yyyy`, or the words "not verified"; the template of empty cells fails):

Two counts must be equal (both are 11 today):

```
grep -cE '^\| [0-9]+ \|' docs/specs/PB-122-hetzner-facts.md
grep -cE '^\| [0-9]+ \|.*(not verified|https://[^ |]+.*[0-9]{2}\.[0-9]{2}\.[0-9]{4})' docs/specs/PB-122-hetzner-facts.md
```

| # | Fact | Pages to read | Source and date read | Result | If the answer is "no" the design does this |
|---|---|---|---|---|---|
| 1 | Object Storage locations usable for buckets (spec assumes Falkenstein, Nuremberg, Helsinki) | hetzner.com/storage/object-storage, docs.hetzner.com/storage/object-storage | none | not verified | the second location is whatever differs from Helsinki; if none, question 2 returns to the owner |
| 2 | Base price model, included storage and traffic, extra TB stored, extra TB egress, ingress, traffic between locations, one base price per account or per bucket | same | none | not verified, no figure | spec 9.1 gives both formulas; cost stays parameters |
| 3 | Object lock, and whether it must be chosen at bucket creation | docs.hetzner.com/storage/object-storage | none | not verified | no lock: no-delete copy credential plus versioning plus box snapshots |
| 4 | Bucket versioning and lifecycle for noncurrent versions and delete markers | same | none | not verified | no lifecycle: the deletion sweep deletes versions itself (spec 2.2) |
| 5 | Per-credential permissions (key without delete, read-only keys, bucket-scoped keys) | same | none | not verified | PB-26 decision 2 option B (separate project) or the Mac pulls the copy |
| 6 | Content checksum on upload (`x-amz-checksum-*`, Content-MD5) and ETag meaning for multipart | same | none | not verified | confirm reads the object once and hashes it (spec 3.1) |
| 7 | Presigned PUT and GET, presigned multipart parts, limits (max object, part size, part count) | same | none | not verified | short-lived signed single parts issued one by one; recordings chunked below the limit |
| 8 | Storage Box plans, price, locations, billing term, included traffic | hetzner.com/storage/storage-box, docs.hetzner.com/storage/storage-box | none | not verified, no figure, no plan name | the order step waits; question 1 stays a sizing rule |
| 9 | Storage Box access: SSH and rsync port, sub-accounts, directory limit, read-only option, snapshots (count, plan, deletable by sub-account, counts against quota) | same | none | not verified | PB-26 decision 2 option B or C (the Mac pulls) |
| 10 | Cloud: price of the server in use and the 8 GB step, IPv4 | hetzner.com/cloud | none | not verified, no figure | cost formulas stay parameters |
| 11 | S3 API compatibility with presigned v4, region and endpoint names | docs.hetzner.com/storage/object-storage | none | not verified | `PN_S3_ENDPOINT` and `PN_S3_REGION` settings, a configuration value |
