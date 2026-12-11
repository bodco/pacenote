# Pacenote for teams (in progress)

[Українською](README.uk.md)

**Status:** Stage 0 works today. Stage 1 is being built: the server part has run since 2026-11-15, the app part
comes next (see Stage 1). The diagram below is the original idea from 2026-10-28; for a project kept on the Pacenote
server, transcripts go to the server, encrypted, and preparation runs on the Mac with the person's own AI account.
A project kept on this Mac only stays as before.

**The question:** project knowledge lives in one place, several people (PMs, sales) use the app, each
prepares for their own calls, and all summaries land in one place. How should that be organized?

## The one principle

**Speech recognition, live tips during the call and voice prints stay on each person's Mac. Recordings and the text
of the tips after the call go to the server, encrypted. Knowledge, preparation and summaries become shared.**

- Audio never goes to an AI. That is the privacy promise, and it keeps working in a team. Recordings go to the team's
  server encrypted, by policy (the organization decides who may open them); without a recording no audio leaves the Mac.
- A tip must arrive within 1-2 seconds of the question. A round trip to a team server adds a delay
  and a point of failure in the middle of a call, so live tips keep calling Claude directly.
- Preparation and summaries are not time-critical. They are where shared knowledge pays off, so they
  are the jobs that move to a shared place.

```
 Each person's Mac (Pacenote)              Shared place
 ────────────────────────────              ─────────────────────────────────────
 recording + Whisper (local)               project knowledge: folders, Notion copy,
 live tips (Claude, fast)                  CRM context, search index
 "prepare my 15:00 call"  ───────────────> preparation (Claude Code or the API)
 <─────────────── brief, cards, facts
 transcript after the call ──────────────> summary -> Notion / CRM / archive
```

Stage 0 does this with Google Drive and Notion, no server. Stage 1 adds a team server with users,
roles and CRM connectors. Stage 2 is what a larger organization would need later.

---

## Stage 0: Google Drive and Notion, no server (works today)

### How it works

1. **One shared place for project folders in Google Drive.** A shared drive (Google Workspace) or a
   folder in someone's My Drive shared with the team. Inside, the same layout Pacenote already uses:

   ```
   Pacenote Team/                      (shared drive)
     Northwind Studio/                 (a workspace: a client or a group of projects)
       Orbit SaaS Launch/              (a project)
         docs, specs, proposals        (anything the team keeps for this project)
         live/                         (preparations and transcripts, written by the app)
         _notion/                      (the local copy of Notion, if the project uses it)
       Internal Delivery Playbook/
   ```

2. **Access is given in Google Drive, per person.** Whoever should prepare for calls of a project gets
   access to its folder. Nobody else sees it. Pacenote itself has no users or permissions in Stage 0:
   it sees exactly what Drive gives the person.

   - The simplest clean split: **one shared drive per access group** (for example "Sales EU",
     "Delivery", "Leadership"), because membership of a shared drive is the most predictable unit
     of access. Restricting single folders inside one shared drive is limited and depends on your
     Workspace settings; check with your Workspace admin before relying on it.
   - Removing a person from the drive removes their access to new files. Files already synced to
     their Mac stay there until Drive removes them, so offboarding also means signing them out of
     Drive on that Mac.

3. **Each Mac runs Google Drive for desktop** with the team folders **available offline** (mirror
   mode, or "Available offline" on the folders in stream mode). This is the Stage 0 setup, and it still applies to
   projects kept on this Mac only. Drive is no longer the team's store of calls: for a project kept on the Pacenote
   server, project files and transcripts are on the server and open from there. Claude Code reads real files during
   the preparation and the local search builds its index from them; files that exist only in the
   cloud would be skipped or slow.

4. **Each person adds the projects in Pacenote** (Settings > Projects), pointing at their own Drive
   path, for example `~/Library/CloudStorage/GoogleDrive-<account>/Shared drives/Pacenote Team/...`.
   The path differs per person, which is fine: the app stores it per Mac.

5. **Summaries go to one Notion database.** Everyone's Pacenote writes the meeting page into the same
   Meetings database (each person uses their own Notion token with access to it). Transcripts are on the
   Pacenote server (the Drive copy in the project's `live/` folder is optional, and the only copy for a project kept on
   this Mac only), so the team has both: the readable page in Notion and the full text with the call.

6. **Claude access per person.** Either each person's own Claude plan (Settings > AI > Claude account,
   good for preparation and summaries) or an API key from the organization's Anthropic Console.
   Prefer one key per person in a shared Console workspace: spend is visible per key, and revoking one
   person does not break the others.

### Why there is no VPN or Tailscale here

Nothing needs to reach a server. Google Drive moves the files and handles access; Notion holds the
summaries; Claude is reached directly. A private network only becomes useful in Stage 1, and even
there it is optional (see "Network").

### Known gaps of Stage 0 (to fix in the app)

| Gap | Effect | Planned fix |
|---|---|---|
| Two people preparing the same meeting write the same file name in `live/` | Drive keeps both as "conflicted copies" | One owner per meeting for now; the app gets a per-person `live/<person>/` option |
| The local search index (`.livetips-index/`) is built inside the project folder | It syncs to everyone and is rebuilt on each Mac | Done in PB-168: the index lives in Application Support on each Mac; old `.livetips-index/` folders can be removed |
| Everyone with access sees all transcripts in the folder | Fine for small teams, not for sensitive calls | Stage 1: transcripts private to the owner by default |
| No CRM context | Sales preparation relies on files and Notion only | Stage 1: CRM connectors |
| The Notion copy is per Mac | Each person syncs it, or one Mac syncs it into Drive | Stage 1: the server keeps one copy |

Stage 0 is the right way to try the team idea with 2-5 people before building anything.

---

## Stage 1: the Pacenote server

**Status (2026-11-15):** the first part is built and running (sign-in, organizations and roles in the database,
isolation tests). The app does not use it yet: signing in from the app comes next, then sending calls.

### Goal

Every person keeps working on their Mac as today. For a project kept on the server, the server holds the original of
the call and its files, so the calls are not lost with the Mac, can be opened on another Mac and later on the phone,
and a team lead can see the calls of the people they manage (their transcripts and recordings by the
organization's policy, on by default for Team and Enterprise, never a private call). A project kept on this Mac only stays there as today: the server holds no copy of its
transcripts and recordings; the call summaries go to the server only when that project's Sync is on
(off by default), and then a lead sees those summaries. The server is optional: without signing in, nothing changes.

### What goes to the server, and what never does

The table is for a project kept on the Pacenote server. A project kept on this Mac only sends nothing new (with
its Sync on, off by default, a lead still sees its summaries, never its transcripts or recordings).

| Data | Mac | The person's Google Drive | Pacenote server |
|---|---|---|---|
| Audio of the call | yes (during recognition; the recording until the server confirms it) | only if a recording is uploaded by the person | the recording, encrypted; audio is never sent to an AI |
| Screen recording (video) | yes, until the server confirms it | optional, in the chosen folder | yes, encrypted |
| Transcript | yes, until the server confirms it | optional, a `.md` file next to the recording | yes, encrypted |
| Voice prints, settings, keys | yes | no | never |
| Live tips | yes, during the call | no | the text in the owner-only `.work` archive, encrypted (and counts: shown, rated useful) |
| Meeting Sheet | yes, until the server confirms it | no | yes |
| Summary, decisions, tasks | yes, until the server confirms it | no | yes |
| Call details (title, time, length, type, project, participants, consent) | yes | no | yes |
| Shared calendar events (PB-115: title, start, end, number of other people, call link; in a team, only the calendars the person ticked) | yes | no | yes, only the latest set |

For a project kept on the Pacenote server, the server is the single source of truth: the Mac holds a temporary
workspace, plus a read-only copy if the person chose that mode. For a project kept on this Mac only, the Mac stays the
source of truth for its own calls and nothing new goes to the server.

### Components

One server in the EU (Hetzner), Docker Compose with four parts:

| Component | What it does |
|---|---|
| **Caddy** | HTTPS in front of the API; reachable only through Cloudflare |
| **API** (Python, FastAPI) | Sign-in, sessions, organizations, calls, permissions, plans, audit log |
| **PostgreSQL** (with pgvector for later search) | All data, with row-level security |
| **Backup** | A nightly encrypted dump to separate storage, with a monthly restore test |

The server makes no AI calls in this stage: preparation, tips and notes keep running on the Mac through the
person's own key or Claude account.

### Sign-in

- Google only (OpenID Connect, scopes `openid email profile`). The app signs in through the browser with a local
  redirect and PKCE, the same way it connects Google today, but as a separate sign-in: the account used for Pacenote
  and the Google accounts connected for Drive and Calendar stay independent.
- The server checks the Google ID token (signature, audience, issuer, expiry, verified email) and keys the person
  by Google's stable id, not the email.
- The app gets a short access token (15 minutes) and a refresh token that changes on every use; both live in the
  Keychain. A refresh token used twice ends that device's session. Devices are listed in the profile, with
  "Sign out everywhere".
- The server never gets access to the person's Drive, Calendar or Docs.

### Organizations, teams and roles

The first sign-in creates a personal organization with the person as its owner. The same tables serve teams later,
so moving to a team needs no data migration.

| Level | Role | In short |
|---|---|---|
| Organization | **Owner** | Everything, including plan, policy and deleting the organization |
| Organization | **Admin** | People, departments, teams, policy; does **not** read the content of other people's calls |
| Organization | **Member** | Their own calls; more through a team or department role |
| Department | **Head** | Calls of everyone in the department's teams |
| Team | **Lead** | Calls of the people in their team |

### Who sees what

| What | The person | Team lead, department head | Admin | Others |
|---|---|---|---|---|
| Call details | yes | yes | totals only, no titles | no |
| Summary, decisions, tasks | yes | yes | no | no |
| Meeting Sheet | yes | yes, unless the organization turns it off | no | no |
| Links to the recording and transcript in Drive | yes | yes (Drive decides who can open them) | no | no |
| The transcript and the recording on the server (a project kept on the server) | yes | yes, by the organization's policy (on by default for Team and Enterprise; every opening is logged); never for a private call | no | no |
| A call marked private | yes | only that it happened and its length | no | no |

When a person leaves an organization, their calls stay with the organization. Recordings and transcripts in Google
Drive are seen by whoever has access to that Drive folder; for teams a shared drive per team or department works
best.

### How it is protected

- Row-level security in Postgres on every table: the database itself refuses rows of another person or another
  organization, even if the API had a bug. Isolation tests run on every change.
- The content of calls (titles, participants, summaries, decisions, tasks, Meeting Sheets) is encrypted with a key
  of each person, kept wrapped by a server key that is not in the database or its backups. Deleting a person
  destroys their key, so their content is unreadable in old backups too.
- HTTPS only, the server reachable only through Cloudflare, administrative access only from known addresses, logs without any
  call content, an audit log of sign-ins, exports, deletions and a manager opening someone's call.
- Delete a call or all server data at any time (removed at once, from backups within 30 days); export everything.

### API (version 1)

| Method and path | Purpose | Status |
|---|---|---|
| `GET /healthz` | Uptime check | built |
| `POST /v1/auth/google`, `/v1/auth/refresh`, `/v1/auth/logout` | Sign-in, token refresh, sign-out (this device or all) | built |
| `GET /v1/me`, `DELETE /v1/me` | The person, organizations, roles, plan, policy; delete all server data | built |
| `GET /v1/devices`, `DELETE /v1/devices/{id}` | Signed-in devices | built |
| `PUT /v1/calls/{client_call_id}` and its parts (`/summary`, `/decisions`, `/tasks`, `/sheet`, `/assets`) | Send a call, each part on its own | next |
| `GET /v1/calls`, `GET /v1/calls/{id}`, `DELETE /v1/calls/{id}`, `GET /v1/sync` | Read and sync across devices | next |
| `GET /v1/export` | Export everything | next |
| `/v1/orgs/{id}/members`, `/departments`, `/teams`, `/invites`, `/policy` | Team structure and policy | later |
| `GET /v1/team/calls`, `GET /v1/team/analysis` | The manager's overview | later |
| `PUT /v1/calendar/shared` | PB-115: replace my shared calendar events in this organization with this set (`{"org_id", "events": [{"title", "start", "end", "attendees", "link"}]}`, an empty list removes all; `link` is a Meet, Zoom or Teams https link without query or fragment, or null; the app sends an empty set on sign-out); the caller must be a member of `org_id`; the server keeps exactly these five fields per event and nothing else (no privacy flag is sent and the server does not filter by one: a private or confidential event of a ticked calendar comes like any other), and drops a person's set when they leave the organization or delete their data (the app cannot). The app sends only with exactly one team organization where someone sees the person's calls, and first empties the previous organization's set when that changes | app ready, server next |
| `GET /v1/team/calendar?org_id&from&to` | PB-115: the shared events of the people the caller sees by B9 and D36/D37 rights (`{"items": [{"owner_id", "owner_name", "title", "start", "end", "attendees", "link"}]}`) | app ready, server next |

### What changes in the Mac app

- Settings > Account: **Sign in to Pacenote**, devices, sign out, delete server data.
- After the notes, the call goes into a send queue that survives restarts and being offline. Sending can be turned
  off for a project or a single call (only for a project kept on this Mac only; a project kept on the server always
  syncs).
- Settings > Call recording > Google Drive: choose the folder for recordings (a shared drive works too) and,
  optionally, a transcript `.md` next to each recording.
- Live tips during the call: unchanged. Recording and preparation: unchanged for a project kept on this Mac only; for a
  project kept on the server the recording is uploaded and preparation runs on the material the server selects.

### Build plan

| Step | Scope | Status |
|---|---|---|
| B5 | Server: sign-in, organizations, teams, roles, visibility, row-level security with tests, audit, plans, deploy | built 2026-11-15 (backups pending) |
| B7 | App: Settings > Account, sign-in, Keychain, devices; Drive folder picker and transcript in Drive | next |
| B8 | Sending calls, queue, export, deletion | after B7 |
| B6 | Team structure and policy through the API, a minimal admin page, quotas | before the first team |
| B9 | The manager's overview, search | after B8 |

### Open questions

- Microsoft sign-in: only when a real team asks for it.
- Moving personal calls into a team organization: per project is the proposal.
- Preparation on the server (B11) would send text to AI providers from the server: a separate decision, with an
  update to the privacy notice.

---

## Stage 2: later

SCIM provisioning, several organizations on one server, Salesforce and Pipedrive adapters, analytics
across calls (talk time, open commitments per account), approval flows for summaries, and an on-premise
package for clients who require it.

### CRM integration (design from 2026-10-28, for later)

Not part of Stage 1: the Pacenote server does not talk to a CRM yet. Kept as the design for when it does.

The server talks to every CRM through one **adapter interface** and turns what it gets into one
normalized context that the preparation reads. The CRM is the source of truth for sales facts (deal
stage, amount, contacts, last touches); Drive and Notion are the source for project documents.

**The adapter interface**

| Operation | In | Out |
|---|---|---|
| `match_call(attendee_emails, title, start)` | A call | Account and deal ids, contacts found |
| `get_context(account_id, deal_id)` | Ids | Normalized context (below) |
| `list_meetings(user, from, to)` | A user | Meetings known to the CRM, optional |
| `write_activity(ids, summary, action_items)` | The approved summary | Activity id, task ids |
| `map_user(email)` | A Pacenote user | The CRM owner id |

**Normalized context (what the preparation sees)**

```json
{
  "account": {"name": "Northwind Studio", "domain": "northwind.example", "industry": "Software", "owner": "Mike Johnson"},
  "contacts": [{"name": "Emily Clark", "title": "Product owner", "email": "emily@northwind.example", "last_touch": "2026-10-21"}],
  "deals": [{"name": "Orbit SaaS Launch", "stage": "Proposal", "amount": 48000, "currency": "USD", "close_date": "2026-12-15", "next_step": "Pilot plan"}],
  "activities": [{"type": "meeting", "date": "2026-10-21", "summary": "Pilot scope agreed, test accounts open"}],
  "open_tasks": [{"text": "Send the pilot user list", "owner": "Emily Clark", "due": "2026-10-30"}]
}
```

**HubSpot** (checked against HubSpot's developer docs on 2026-10-28; HubSpot changes this area often,
so check again before building)

- **Auth.** For one company's own portal: a **Service Key** (HubSpot's replacement for private apps,
  which can no longer be created since late October 2026), or a developer-platform app with static auth
  and private distribution if webhooks are needed. For many companies: a developer-platform app with
  **OAuth**.
- **Scopes.** `crm.objects.contacts.read`, `crm.objects.companies.read`, `crm.objects.deals.read` to read;
  the matching `.write` scopes to create activities and tasks associated with them; `sales-email-read`
  only if email content is needed. Activities (meetings, notes, tasks) are covered by the object scopes
  of the records they are associated with.
- **Match a call.** Search contacts by each attendee's email (CRM search), then read their associations
  to companies and deals. Several open deals: the one with the nearest close date, and the person can
  change it in the app.
- **Read context.** The company, its contacts, open deals (stage, amount, close date, next step), the last
  meetings and notes on the timeline, open tasks.
- **Write after the call** (only after "Send to CRM"): a **meeting** record (title, start and end, the
  summary as its body) associated with the contacts, the company and the deal; **tasks** for the action
  items, assigned to their owners, with due dates; optionally a suggested "next step" for the deal that
  the person confirms.
- **Webhooks.** A subscription to deal property changes for `dealstage`: the server marks that deal's
  preparations as stale, the same way Pacenote marks a brief that needs a refresh.
- **Limits.** Private apps share a daily limit per portal (hundreds of thousands of requests a day) and
  about 100-190 requests per 10 seconds; CRM search allows about 5 requests a second. A call needs a few
  dozen requests, so the server caches context per account for a few minutes and backs off on 429.

**A custom CRM**

- **It has an API:** write an adapter for the five operations. Configuration instead of code where
  possible: the base URL, the auth (API key or OAuth), and a field mapping:

  ```yaml
  crm: custom
  base_url: https://crm.example.com/api
  auth: {type: bearer, secret: CRM_TOKEN}
  match:
    contact_by_email: GET /contacts?email={email}
    account_of_contact: "{contact.account_id}"
  map:
    account.name: name
    deals[].stage: pipeline_stage
    deals[].amount: value
    deals[].close_date: expected_close
  write:
    activity: POST /accounts/{account_id}/activities   # body: {type: meeting, text: summary}
    task: POST /tasks                                   # body: {title, assignee, due}
  ```

- **It has no API:** a nightly export (CSV or JSON into a Drive folder or a bucket) read as context,
  read-only; the summary goes back as an email to the CRM's inbox address or through a webhook the CRM
  accepts. Less fresh, but it works without touching the CRM.
