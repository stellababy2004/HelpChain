# HelpChain École private R2: manual verification and cleanup

This document is a production verification runbook. Do not paste access keys,
secrets, signed URLs, or object names into tickets, chat, or logs.

## Confirm the bucket is private

In Cloudflare Dashboard, open **R2 Object Storage** and select
`helpchain-ecole-files`.

1. Open **Settings** and confirm that no public-development URL, custom domain,
   or public bucket exposure is enabled for this bucket.
2. Open the account's **API Tokens**. The token used by HelpChain must be scoped
   only to this bucket and only to the necessary object permissions: `Read`,
   `Write`, and `Delete` if the cleanup command will be approved. It must not be
   an account-wide administrative token.
3. From an unauthenticated browser session, request a deliberately invented
   R2 object URL under the bucket endpoint. It must return `403` or `404`, never
   object content. Do not use a real object key for this check.
4. In a staging school account, upload a synthetic PDF, obtain the application
   redirect as an authorized parent, and inspect only the URL's expiration
   parameter locally. Confirm `X-Amz-Expires` is no greater than `120`.
5. After 121 seconds, retry that same synthetic signed URL. It must be rejected
   by R2. This verifies real R2 behavior; automated tests use a mock only.
6. Search application logs and rendered HTML for `SCHOOL_OBJECT_`, the R2
   endpoint host, `X-Amz-Signature`, and the synthetic URL query string. None
   of the first three credential/signature forms may be emitted.

The application source is designed to use only environment variables and
short-lived signed `get_object` URLs. Source review cannot prove the Cloudflare
Dashboard setting or token scope, so steps 1–5 are deployment gates.

## Orphan cleanup

`scripts/school_private_files_cleanup.py` is manual and dry-run by default.
It lists only the `schools/` prefix, compares valid generated keys with database
metadata, and skips all objects younger than 24 hours. It never prints keys.

Dry-run review:

```powershell
python scripts/school_private_files_cleanup.py
```

Deletion is deliberately blocked unless an operator supplies all safeguards:

```powershell
python scripts/school_private_files_cleanup.py --apply --confirm-delete-orphans --max-deletes 10 --allow-production
```

Use a small limit, capture only the aggregate count, and re-run dry-run after
the batch. R2 `DeleteObject` is idempotent; an absent object is harmless.

## Prepared migration

`20261203_1300_school_private_file_tenant_fks.py` adds composite foreign keys
so a file's `structure_id` must match both its lesson and its uploading teacher.
It is not executed by this work. Before applying it manually, back up the pilot
database, run the migration's consistency query as a read-only preflight, and
apply it only in the isolated school Neon database at revision `20261203_1200`.
