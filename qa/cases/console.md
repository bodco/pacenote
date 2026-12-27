# Cases: web console

Script: `qa/ui/console.py`. People: Mike is the owner and platform staff, Emily leads a team, Grace is a member.

| ID | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|
| CON-AUTH-01 | Sign in with a password | Wrong password, then the right one | The wrong one is refused with a clear text; the right one opens the organization | run | S | ui/console.py |
| CON-AUTH-02 | Forgot password keeps addresses private | Ask for a reset for a known and an unknown address | The same answer for both | run | R | ui/console.py |
| CON-AUTH-03 | Sign out | Sign out, open the address of a page again | The sign-in page | run | S | ui/console.py |
| CON-AUTH-04 | Sign in with Google | Continue with Google | Opens the organization; no second step asked for Platform | hand | L | |
| CON-2FA-01 | Two-step verification guards Platform | Set it up, enter a wrong code, then the right one | Closed without a code and with a wrong one; the right one opens the page asked for | run | S | ui/console.py |
| CON-2FA-02 | Recovery code | Open Platform with a recovery code, then use the same code again | Works once, refused the second time | run | L | |
| CON-VIEW-01 | Organization pages | Open every page of the organization, My usage, My apps, Security, Plans | One heading, no missing values, nothing cut off, every control has a name, no script errors | run | S | ui/console.py |
| CON-VIEW-02 | Narrow window | Overview, Members and My usage at 768 and 375 px | The page does not scroll sideways; a wide table scrolls inside itself | run | R | ui/console.py |
| CON-VIEW-03 | Styles | Switch the style and Dark in Platform > Style, open three pages | Colors and fonts of the style, text readable | run | L | |
| CON-PLAT-01 | Platform pages | Open every Platform page as staff | As CON-VIEW-01 | run | R | ui/console.py |
| CON-TEAM-01 | Create a team with a lead | Teams, a name, a lead, Create | The team is listed and the lead is kept | run | R | ui/console.py |
| CON-PROJ-01 | Create a project with a member | Projects, a name, one person, Create | The project is listed with the person | run | R | ui/console.py |
| CON-INV-01 | Invite and revoke | Invite an address, look at the mail, revoke | Listed, one mail sent; after Revoke it is not open | run | S | ui/console.py |
| CON-INV-02 | Invite a member again | Invite the address of a member | Says the person is already a member | run | R | ui/console.py |
| CON-ROLE-01 | Owner role is protected | Members, Manage: make a member owner without the tick; make the last owner a member | Both refused | run | R | ui/console.py |
| CON-ROLE-02 | Limits of a member | Open every page as Grace | Teams, Projects, Playbook and Policy open; the rest answers 403, Platform too | run | S | ui/console.py |
| CON-ROLE-03 | Limits of a team lead | Open Members and Usage as Emily | Only the people of the teams Emily leads | run | R | |
| CON-POL-01 | Change a policy | Change a tick, save, reload; change it back | The change is kept | run | R | ui/console.py |
| CON-PB-01 | Playbook links | Add a web link and a `javascript:` link | The first is listed, the second refused | run | R | ui/console.py |
| CON-SET-01 | Rename the organization | Use a name with HTML in it | Shown as text; the old name can be set again | run | R | ui/console.py |
| CON-DEL-01 | Delete the organization | Type a wrong name | Nothing is deleted | run | R | ui/console.py |
| CON-USE-01 | Odd usage periods | From after To, a broken date | The page still opens | run | L | ui/console.py |
| CON-NAV-01 | Unknown addresses | A page that does not exist, another organization's id | 404 and 403 or 404, never its name | run | R | ui/console.py |
