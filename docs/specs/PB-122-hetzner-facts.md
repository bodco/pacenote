# PB-122 Hetzner facts (section 5 of the SX3 breakdown)

Status: **not verified, web access was not available.** Four attempts on 11.12.2026 (rounds 0 to 3): the `WebSearch`
permission was not granted and `curl` was denied every time; in round 2 a sub-agent with web tools was denied too. No
Hetzner page was read. Nothing below is recalled from memory: no price, no plan name, no location list.

To unblock: run this step with `WebSearch`, WebFetch or `curl` allowed for www.hetzner.com and docs.hetzner.com. Then
only the 11 rows need filling; the check and the table stay as they are. A row is filled only with a source page
(`https://`) and the date it was read (`dd.mm.yyyy`). Until then the row says "not verified".

Pages to read are written without the scheme on purpose, so that an unread row cannot pass the check by listing a page.
The "If the answer is no" column is copied word for word from section 5 of `docs/specs/PB-122-sx3-breakdown.md`.

## Check

Rules for every row (`| <n> |`, six cells):
- A: there are exactly 11 rows (a deleted or empty table fails);
- B: every row is either not verified (the "Source and date read" cell is exactly `none` and the Result cell starts
  with "not verified") or verified (the "Source and date read" cell has an `https://` URL followed by a `dd.mm.yyyy`
  date, and the Result cell is not empty);
- C: no row has both `https://` and "not verified" (Pages to read carry no scheme, so only a source can match).

Anything else fails: empty cells, a figure with source `none`, a URL without a date, a URL next to "not verified".
Exit code 0 means the table passes:

```
F=docs/specs/PB-122-hetzner-facts.md
test "$(grep -cE '^\| [0-9]+ \|' "$F")" -eq 11 &&
test "$(grep -cE '^\| [0-9]+ \|[^|]*\|[^|]*\|( none \| not verified[^|]*|[^|]*https://[^|]*[0-9]{2}\.[0-9]{2}\.[0-9]{4}[^|]*\| *[^ |][^|]*)\|[^|]*\|[[:space:]]*$' "$F")" -eq 11 &&
! grep -qE '^\| [0-9]+ \|.*https://.*not verified' "$F"
```

## Facts

| # | Fact | Pages to read | Source and date read | Result | If the answer is "no" the design does this |
|---|---|---|---|---|---|
| 1 | Object Storage locations usable for buckets (the spec assumes Falkenstein, Nuremberg, Helsinki) | www.hetzner.com/storage/object-storage/, docs.hetzner.com/storage/object-storage/ | none | not verified | the second location is whatever differs from Helsinki; if none, question 2 returns to the owner |
| 2 | Base price model, included storage and traffic, extra TB stored, extra TB egress, ingress, traffic between locations, one base price per account or per bucket | same | none | not verified, no figure | spec 9.1 already gives both formulas; the cost line stays parameters until read; the owner's cap (question 4) cannot be sized without it |
| 3 | Object lock, and whether it must be chosen at bucket creation | docs.hetzner.com/storage/object-storage/ | none | not verified | no lock: protection is the no-delete copy credential plus versioning plus the box snapshots; the tamper drill decides |
| 4 | Bucket versioning and lifecycle for noncurrent versions and delete markers | docs.hetzner.com/storage/object-storage/ | none | not verified | no lifecycle: the deletion sweep deletes versions itself (spec 2.2) |
| 5 | Per-credential permissions (a key without delete, read-only keys, bucket-scoped keys) | docs.hetzner.com/storage/object-storage/ | none | not verified | no scoping: PB-26 decision 2 option B (backup resources in a separate Hetzner project with its own credentials) or the Mac pulls the copy |
| 6 | Content checksum on upload (`x-amz-checksum-*`, Content-MD5) and ETag meaning for multipart | docs.hetzner.com/storage/object-storage/ | none | not verified | no checksum header: confirm reads the object once in the background and hashes it (spec 3.1), already a coded path in server-T5a |
| 7 | Presigned PUT and GET, presigned multipart parts, limits (max object size, part size, part count) for multi-GB recordings | docs.hetzner.com/storage/object-storage/ | none | not verified | no presigned parts: the Mac uploads through short-lived signed single parts the API issues one by one; recordings are chunked below the limit by the format (contract-T1) |
| 8 | Storage Box plans, price, locations, billing term, included traffic | www.hetzner.com/storage/storage-box/, docs.hetzner.com/storage/storage-box/ | none | not verified, no figure, no plan name | the order step waits for this; question 1 is worded as a sizing rule |
| 9 | Storage Box access: SSH and rsync port, sub-accounts, directory limit, read-only option, snapshots (count, plan, whether a sub-account can delete them, counting against quota) | same | none | not verified | snapshots deletable by the sub-account: PB-26 decision 2 option B or C (the Mac pulls) |
| 10 | Cloud: price of the server in use and the 8 GB step, IPv4 | www.hetzner.com/cloud/ | none | not verified, no figure | cost formulas stay parameters |
| 11 | S3 API compatibility with presigned v4 and the region and endpoint names | docs.hetzner.com/storage/object-storage/ | none | not verified | the settings are `PN_S3_ENDPOINT` and `PN_S3_REGION`, so a wrong guess is a configuration value, not a code change |
