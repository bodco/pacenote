# UI runs

Everything here works on made-up data on this computer. Nothing connects to Dev, Prod or a real account.

## Once

- PostgreSQL 17 or 16 with pgvector (`PN_PG_BIN` if it is not Homebrew's 17).
- Google Chrome, or the path of another Chrome in `PN_QA_CHROME`. Set it where the installed Chrome is a person's own.
- A checkout of pacenote-server with `uv sync --frozen`; its path in `PN_SERVER_REPO`.
- A Python with Playwright for the browser runs: `uv venv ~/.cache/pacenote-ui/venv && uv pip install -p ~/.cache/pacenote-ui/venv/bin/python playwright`.

Data, screenshots and results go to `PN_QA_DIR` (default `~/.cache/pacenote-ui`), never into git.

## Every time

1. `$PN_SERVER_REPO/.venv/bin/python qa/ui/server.py` and leave it running (http://localhost:8791).
2. `$PN_SERVER_REPO/.venv/bin/python qa/ui/seed.py`
3. `~/.cache/pacenote-ui/venv/bin/python qa/ui/console.py` and the same with `phone.py`. They print PASS or FAIL per case id
   and end with exit code 1 when a case failed. They can run at the same time.

The server allows 10 sign-ins a minute from one address. The scripts wait a minute and try again when they meet the limit.
It also sends at most 5 codes a day to one address, so after about 10 console runs in a day start with a new `PN_QA_DIR`.

A failure that is a known bug stays a failure until the bug is fixed.

## On Windows

The server and `seed.py` run in WSL, the browser scripts on Windows or in WSL. Checked with Ubuntu 24.04 and
`PN_PG_BIN=/usr/lib/postgresql/16/bin`. PostgreSQL installed on Windows itself is not checked.

`PN_QA_DIR` must be one folder that both sides see, for example `/mnt/c/qa/pacenote-ui` in WSL and `C:\qa\pacenote-ui` on
Windows: the browser scripts read the made-up accounts and the captured mail from it. With two folders CON-INV-01 fails.
If Postgres cannot keep its files there, try making `pg` in that folder a link to a folder inside WSL (not checked).

## Mac app

No script clicks the Mac app: an agent does it with a computer-use tool that works in the background, by the cases in
[cases/app.md](../cases/app.md). The build must not touch an installed Pacenote:

1. Work in a separate clone. Add a local variant `app/variants/qa.json` (not committed): `id` qa, its own bundle id,
   `ownDataFolder` true, an address that does not exist in `urls.api` and `urls.console`, an empty `appcast`.
2. In that clone take `CFBundleDocumentTypes` and `CFBundleURLTypes` out of the Info.plist part of `app/buildtools/bundle.sh`,
   so macOS does not send recordings and `pacenote://` links to the test build.
3. `PACENOTE_SPARKLE_OFF=1 LIVETIPS_SCRATCH=<own cache> LIVETIPS_APP_OUT=<own folder> nice -n 15 bash app/buildtools/bundle.sh <version> 9001 - qa`
4. Start it with a home folder of its own, or its child processes use the real one:
   `open -g -n --env HOME=<folder> --env CFFIXED_USER_HOME=<folder> <own folder>/LiveTips.app`
5. Before the first start: `$PN_SERVER_REPO/.venv/bin/python qa/ui/mac_seed.py <folder> LiveTips-qa` puts three projects, four past calls
   and one prepared call there.
6. Point it at the local server, check in the server log that its requests arrive there, then start the cases.

A person types the password of the test account once: tools do not type into password fields.
