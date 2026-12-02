# notion-mirror

A read-only copy of your PM Control Tower in Notion as Markdown files on your Mac, laid out like
Notion: workspace, project, database. Skills and the Live Tips app read it for facts and local
search during a call; anything newer than the last run still comes from the Notion API. Notion
stays the only place where things are edited.

Python 3.9+, standard library only. Українська версія: [README.uk.md](README.uk.md).

## Layout

```
<work>/
  <Workspace>/
    _notion/workspace.md       the workspace page
    _notion/<db>/...           workspace rows without a project or with several projects
    <Project>/_notion/
      project.md               the Projects row
      current-state.md         the Current State page
      meetings/ threads/ tasks/ reports/ risks/ decisions/ topics/ knowledge/ inbox/
  _notion/
    INDEX.md                   where each project lives
    MIRROR_STATUS.md           result of the last run (OK / PARTIAL / FAILED)
```

- A row file is `YYYY-MM-DD title [<32 hex id>].md` with a YAML header (`notion_id`, `url`,
  `db`, `last_edited` and all properties; relations by name, people by name).
- Page and people mentions become names and links, dates become plain text.
- Pages removed from Notion move to `_notion/_archived/` on a full run; files older than 30 days
  there move to `<work>/_to_delete/`. The script never deletes anything.
- `state/state.json` `lost` lists the pages the mirror can no longer read: those of a database that
  answers 403 or 404 (their files stay), a page whose own read answers 403 or 404, and the pages a
  full run archived. A page read again leaves the list; 401, 429 and 5xx never add one. The app
  passes these pages to project memory as revoked (PB-88).
- A project goes to `project_folders` from the config, else `local_paths.project_root` from its
  Control Tower config, else an existing folder with its name, else `<work>/<Workspace>/<Project>/`.
  Never into a git repository (each `_notion/` also gets a `.gitignore` with `*`).

## Pacenote mode (no Control Tower)

When the token sees no Projects database but the config has a `pacenote` section, `--discover`
switches the config to `"mode": "pacenote"`. The section names Pacenote's own databases and its root page:

```json
"pacenote": {"root_page_id": "<page id>", "databases": {"meetings": "<data source id>", "tasks": "...", "decisions": "...", "risks": "..."}}
```

A run then copies the rows of those databases and every plain page the token sees (pages at the top of
the workspace or under another page; database rows come only from their database) into:

```
<work>/_notion/
  meetings/ tasks/ decisions/ risks/   rows, the same file names and headers as above
  pages/                               the pages shared with Pacenote, the Pacenote page included
  INDEX.md  MIRROR_STATUS.md
```

The run reads the `pacenote` section every time, so a database chosen later is mirrored without a new
`--discover`. A full run archives pages that are gone, but never after a failed page listing.

## Set up with the Pacenote app (easiest)

Settings > Integrations > Notion > Local copy of Notion > **Set up sync…**, or **Turn on** in the offer
that follows **Connect with Notion**. The mirror is built into the app (PB-167): the app runs the `mirror.py`
inside its bundle, with the config, `state/` and `logs/` in its own folder
(`~/Library/Application Support/<app folder>/notion-mirror/`), so nothing is copied to a tools folder and no
launchd job is needed. It writes the config with the `pacenote` section, finds your shared project databases if
the token sees them (else Pacenote mode) and runs the mirror every 2 hours from 7:00 to 22:00 at background
priority. A call, a preparation or a Meeting Sheet build pauses a running mirror and holds one that has not
started. The token stays in the Keychain and is passed to the script only for the run; with Connect with Notion
the app checks it first and renews it if Notion no longer takes it.

The row shows the built-in run's own result (when, pages, problems in plain words) with **Run now** and
**Check**. Check reads every database of the config once with the app's Notion connection and names the ones it
cannot see. A run that does not start (Notion not connected, the app's Python not found) shows as a failed run
with the reason, and the schedule tries again 2 hours later. A copy that an older app version made in `<work>/Tools/notion-mirror` moves in by itself at launch
(its config and state); the old folder stays as it was.

### Moving your own mirror into the app

If you run this folder with your own launchd job, **Move into Pacenote** (for `<work>/Tools/notion-mirror`) or
**Move my mirror in…** (pick the `mirror.config.json` of a mirror kept anywhere else) makes the app run it:

1. The app checks that its Notion connection sees every database of your config. If one is hidden, nothing
   moves and the row names the databases to share with Pacenote (••• > Connections in Notion).
2. Your config must write to the same work folder as the app (Settings > General); otherwise nothing moves.
3. The app keeps your databases, folders and options (`project_folders`, `workspace_folders`, `configs_dir`,
   `date_property`, `transcript_dbs` and the rest) and copies `state/state.json`, so the first run is a short
   incremental one. `secrets_file` and `token_env` are cleared: the app's Notion connection is used.
4. Your folder, its config and its launchd job are not changed. Once the row shows a successful run, switch the
   old job off so the two do not both run (the label is the one in your plist, for example the one `install.sh`
   writes):

   ```bash
   launchctl bootout gui/$(id -u)/io.github.example.notion-mirror
   ```

   To keep it from starting at the next login too, move its plist out of `~/Library/LaunchAgents/`.

## Set up by hand

1. Create an internal integration at [notion.so/my-integrations](https://www.notion.so/my-integrations)
   and share your Control Tower page with it (Connections).
2. `cp mirror.config.example.json mirror.config.json` and set `work_root`, `configs_dir` (your
   `projects/` configs) and either `NOTION_TOKEN` in the environment or `secrets_file` + `token_env`
   (the variable name in your secrets file; the value is never printed).
3. `./run.sh --discover` finds the databases by name and writes their ids into the config.
4. `./run.sh --full` for the first run, then `./install.sh` for a launchd job every 2 hours.

## Commands

| Command | What it does |
|---|---|
| `./run.sh` | Incremental run: pages edited since the last run (a full run every 7 days) |
| `./run.sh --full` | Full run: re-reads everything, archives removed pages |
| `./run.sh --status` | Prints the last status |
| `./run.sh --discover` | Finds the Control Tower databases and writes them to the config (none, with a `pacenote` section: Pacenote mode) |
| `python3 mirror.py --selftest` | Offline checks, no Notion calls |

`NOTION_MIRROR_CONFIG=/path/mirror.config.json` uses another config; state and logs then live next
to it.
