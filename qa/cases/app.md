# Cases: Mac and Windows apps

One list for both: the apps promise the same behavior ([docs/parity.md](../../docs/parity.md)). Where: M Mac, W Windows.
A test in Check guards a part of the case in the gate; the UI run is still needed unless the level is auto.

## Sign-in and account

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-AUTH-01 | M W | Sign in with email | Wrong password, then the right one | A clear text on the wrong one; the right one opens onboarding or Home | hand | S | app/Sources/CoreChecks/AccountAuthChecks.swift |
| APP-AUTH-02 | M W | Create an account | Create account, the code from the mail | The code is asked for; a new person lands in onboarding | hand | R |  |
| APP-AUTH-03 | M W | Forgot password | Empty fields, a wrong code, the right code | Each error says what to do; the new password signs in | hand | R |  |
| APP-AUTH-04 | M W | Sign in with Google | Continue with Google | The browser opens, the app comes back signed in | hand | L |  |
| APP-AUTH-05 | M W | Signed-out app | Try every item of the menus (also About and each Try it in Help, What Pacenote can do), a pacenote:// link and a shortcut while signed out | Each one leads to the sign-in window, nothing of the calls is seen | run | R |  |
| APP-AUTH-06 | M W | Sign out and back | Settings, Account, Sign out; sign in again | The sign-in window; afterwards the same projects and calls | hand | S |  |
| APP-AUTH-07 | M W | Devices | Remove another device | It asks first; that device is signed out | run | R |  |

## First run and components

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-ONB-01 | M W | Onboarding from start to Done | Go through every step, use Back once | No step is skipped, no raw text keys, Done offers the practice call | run | S |  |
| APP-ONB-02 | M W | Unfinished onboarding | Quit in the middle, open again | The same step | run | R | app/Sources/CoreChecks/SetupRelaunchChecks.swift |
| APP-ONB-03 | M W | Without permissions and without AI | Skip both | The app stays usable and names what is missing | run | R |  |
| APP-ONB-04 | M | Permissions | Allow the microphone and system audio | Each prompt comes once, the row turns ready, onboarding returns to its step | hand | L |  |
| APP-CMP-01 | M W | Install the components | Install on a clean computer | Progress per part, all parts Installed, also after a restart | hand | L | tools/tests/test_setup_check_pb187.py |
| APP-CMP-02 | M W | No network during the install | Cut the network, reconnect, Retry | The reason is shown; it goes on with what is missing | hand | L |  |
| APP-CMP-03 | M W | Work without the components | With nothing installed: ask in Call memory and in Help, press Make meeting notes, prepare a sheet | Each one says which part is missing and offers to install it; no raw error text (PB-430) | run | R |  |

## Home and calendar

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-HOME-01 | M W | Home with no calls | Open Home in a new account | Says what to do next, no empty frames | run | R |  |
| APP-HOME-02 | M W | Home with calls | Open Home with calls of several days | Recent calls in the right order, titles and durations match the files | run | S |  |
| APP-HOME-03 | M W | Navigation | Open every main tab, go Back | Each page opens once with its title; Back returns to the place left | run | S |  |
| APP-HOME-04 | M W | Smallest window | Make the window as small as it goes, open every tab and the form of a new call | Nothing is cut off or overlaps | run | R |  |
| APP-CAL-01 | M W | Up next | Connect a calendar with meetings today and tomorrow | Meetings are listed; a past one without a recording leaves 2 hours after its end | hand | R | app/Sources/CoreChecks/UpNextWindowChecks.swift |
| APP-CAL-02 | M W | No calendar | Do not connect one | Up next offers to connect; a call can still be started | run | R | app/Sources/CoreChecks/CalendarEmptyChecks.swift |

## Prepare a call and Meeting Sheet

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-PREP-01 | M W | Start call form | Pick a project, audience, type and languages; close and open again | The choice is kept; Start is not possible without what it needs, and it says what | run | S | app/Sources/CoreChecks/CallLanguageDefaultsChecks.swift |
| APP-PREP-02 | M W | Meeting Sheet by hand | Open the sheet, fill the goal and agenda, close, reopen | The text is saved | run | R | app/Sources/CoreChecks/SheetSyncChecks.swift |
| APP-PREP-03 | M W | Prepare with AI | Prepare for a call with files in the project | A sheet with sources; the readiness line matches what is filled | hand | L |  |
| APP-PREP-04 | M W | Prepare without AI | Press Prepare with no AI connected | Names the missing piece and leads to the setting | run | R | app/Sources/CoreChecks/PrepFailureChecks.swift |
| APP-PREP-05 | M W | Export the sheet | Markdown, PDF, Word | Each file opens and has all blocks | run | R | win/app/tests/sheetexport.test.tsx |
| APP-PREP-06 | M W | New project | The wizard: a name, a folder, people | The folder is made, the project is in every list | run | S | app/Sources/CoreChecks/DefaultProjectsFolderChecks.swift |
| APP-PREP-07 | M W | Order of the blocks | Hide a block, move the block next to it up and down, Undo | One press moves it past the hidden block; Undo is in sight | run | R |  |

## The call and live tips

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-CALL-01 | M W | A whole call | Start, talk for 3 minutes with sound from the other side, End call | Both sides in the transcript, tips come, notes are written, the call page opens | hand | S |  |
| APP-CALL-02 | M W | End call asks first | End call, Cancel, End call, End | Cancel keeps recording; End ends it at once | hand | S | app/Sources/CoreChecks/DeadCallChecks.swift |
| APP-CALL-03 | M W | Recording without tips | Break the tips engine, start a call | The call is recorded, a notice with Fix is shown | hand | L | tools/tests/test_call_preflight_pb190.py |
| APP-CALL-04 | M W | Continue an ended call | Continue from the call page | The same transcript goes on | hand | R | app/Sources/CoreChecks/ResumableCallChecks.swift |
| APP-CALL-05 | M W | Transcribe a file | Transcribe a WAV with known text | A call page with that text | run | R | app/Sources/CoreChecks/TranscribeLanguagesChecks.swift |
| APP-CALL-06 | M W | Quit during a call | Quit while recording | It asks; the transcript so far is not lost | hand | R | app/Sources/CoreChecks/CallTailChecks.swift |
| APP-CALL-07 | M W | A reply in the words of the question | The other side asks a question, answer within 4 seconds with the same words and a date | The reply is in the transcript and its promise is in the tasks (PB-434) | hand | R |  |
| APP-CALL-08 | M W | Order of the lines | Ask a question, the other side answers within 3 seconds, end the call | The question stands before the answer on the call page, in the file and in named.md | hand | S |  |
| APP-CALL-09 | M W | Speakers instead of headphones | The other side is heard in the microphone; answer within half a second after it | Every reply is kept, and no line of the owner holds the words of the other side | hand | R |  |
| APP-TIPS-01 | M W | Tips window states | The window in each state and at its narrowest width | Header and speakers are not cut off, the question field stays | auto | S | app/WebTests/tips-window.test.js |
| APP-TIPS-02 | M W | Practice call | Start the demo from Help or onboarding | Tips appear, buttons answer, it ends without a call in the history | run | S |  |
| APP-TIPS-03 | M W | Hidden when sharing the screen | Share the whole screen in Meet or Zoom | The other side does not see the tips window | hand | L |  |
| APP-TIPS-04 | M W | HELP NOW | The button and the shortcut during a call | A holding line at once, then the answer | hand | L | app/Sources/CoreChecks/HelpCardsChecks.swift |

## Call page, search, tracker

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-PAGE-01 | M W | Call page | Open a call, go through every tab | Summary, decisions, tasks, risks and transcript belong to this call | run | S |  |
| APP-PAGE-02 | M W | Edit a row | Change a decision, a task and its owner; reopen the call | The new text everywhere it is shown | run | R | app/Sources/CoreChecks/PeopleEditsChecks.swift |
| APP-PAGE-03 | M W | Move to another project | Move a call, look in both projects | In the new one only, files included | run | R |  |
| APP-PAGE-04 | M W | Export and copy | Export notes, Copy | The file has the notes, the clipboard the same text | run | R |  |
| APP-DEL-01 | M W | Delete a call | Open Delete, cancel; then delete | Every place with a copy is listed; Cancel deletes nothing; afterwards the call is in no list and no search | run | S | app/Sources/CoreChecks/CallDeleteChecks.swift |
| APP-DEL-02 | M W | The delete window as it opens | Open Delete on a call and do not resize the window | Every place and its tick are in sight before Delete can be pressed | run | S |  |
| APP-TRK-01 | M W | Tracker | Mark a task done, filter, change a date | The state is kept after a restart and on the call page | run | S | app/Sources/CoreChecks/CommitmentSortPerfChecks.swift |
| APP-TRK-02 | M W | Statistics | Open Statistics with calls and without | Numbers match the calls; no division by nothing | run | R | app/Sources/CoreChecks/CallUsageChecks.swift |
| APP-TRK-03 | M W | A finished task without Notion | Tick a task of a call, choose the filter Done, reopen the call | The task is under Done and can be opened again | run | R |  |
| APP-SRCH-01 | M W | Search | A word only in a summary, a word only in a transcript, nonsense | The right calls; a clear text when nothing is found | run | S |  |
| APP-SRCH-02 | M W | Ask about this call | Ask from a call of one project, close the window, ask from a call of another project | The project of the second call is chosen, the old question is gone | run | R |  |
| APP-SER-01 | M W | Series | Join two calls into a series, open it, take one out | Both are listed, open items carry over | run | R | app/Sources/CoreChecks/CallSeriesChecks.swift |

## Settings, look and language

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-SET-01 | M W | Every settings page | Open each page and scroll to the end | Opens at once, nothing cut off, no raw text keys | run | S |  |
| APP-SET-02 | M W | Settings are kept | Change one switch on each page, restart | Every change is there | run | R |  |
| APP-SET-03 | M W | Search in settings | Search for a word of an option | Leads to the page and marks the option | run | R | win/app/tests/settingssearch.test.ts |
| APP-SET-04 | M W | Remove a project whose folder is gone | Delete the folder in Finder, remove the project | No crash, the page says the folder is missing | run | R | app/Sources/CoreChecks/ProjectRemoveChecks.swift |
| APP-SET-05 | M W | Wrong AI key | Enter a made-up key, Check | Says the key was refused, does not say connected | hand | R | app/Sources/CoreChecks/AICreditChecks.swift |
| APP-LOOK-01 | M W | Styles, light and dark | Each style in light and dark, the main tabs | Text readable, buttons look like buttons, no mixed styles | run | R | tools/tests/test_theme_tokens_json.py |
| APP-LOOK-02 | M W | Ukrainian | Switch the language, open every tab and settings page | No English left, nothing cut off by longer words | run | R | tools/tests/test_pb209_i18n_keys.py |
| APP-LOOK-03 | M W | Keyboard and screen reader | Go through sign-in, Home and Start call with Tab; read the names of controls | Every control is reachable and has its own name | run | L |  |
| APP-LOOK-04 | M W | A long notice | Open Home and Settings, cause the longest notice (a wrong pacenote:// link), close it | The text wraps, neither window changes its size | run | R |  |
| APP-MENU-01 | M W | Menu bar or tray | Open every item of the menu bar panel and the app menu | Each one does what it says, also while no window is open | run | R |  |
| APP-HELP-01 | M W | Help menu | Open every item of the Help menu | What's New shows the news at once, the demo call leaves no call in the history | run | R |  |

## Team, storage, integrations, update

| ID | Where | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|---|
| APP-TEAM-01 | M W | Team tab as a lead | Open the calls of a team member | Read only; private calls are not there | run | R | app/Sources/CoreChecks/TeamCallPageChecks.swift |
| APP-TEAM-02 | M W | Invitation | Accept an invitation, leave the organization | The organization and its projects appear, then go; own calls stay | run | R |  |
| APP-TEAM-03 | M W | Team tab without a team | Open it on a personal plan | Says what it is and how to get it | run | R |  |
| APP-TEAM-04 | M W | Set up an organization | Go through the 5 steps, add 6 teams | Every team stays in sight or scrolls; the organization is in the switch | run | R |  |
| APP-STO-01 | M W | Storage of a project | Switch between this computer, both and the server | Says first what moves; files are where it says | run | R | app/Sources/CoreChecks/StorageModeChecks.swift |
| APP-STO-02 | M W | Calls on a second computer | Sign in with the same account | The synced calls are there, private ones are not | hand | L | app/Sources/CoreChecks/CallSharingChecks.swift |
| APP-STO-03 | M W | Move a project whose calls were never sent | Sync to Pacenote server off (the default), one new call and one older than 30 days: move the project to the server, press Continue if it stops | The move ends as done, or names the calls that wait and what to do; never a bare "incomplete" | run | R |  |
| APP-NET-01 | M W | No network | Turn the server off, open every tab, start a call | Local work goes on; a clear notice; it syncs by itself later | run | R |  |
| APP-INT-01 | M W | Integrations not connected | Open Notion, HubSpot, Google and Drive pages | Each says what it gives and how to connect; no errors | run | R |  |
| APP-INT-02 | M W | Notion | Connect a test workspace, send a call with tasks | One page with the right project; a second send updates it | hand | L | app/Sources/CoreChecks/NotionConnectFlowChecks.swift |
| APP-INT-03 | M W | HubSpot in safe mode | Send to a test portal | Only what was ticked is written | hand | L | app/Sources/CoreChecks/HubSpotSafeModeChecks.swift |
| APP-UPD-01 | M W | Update from the last release | Install the last release, take the update | One click; projects, calls and settings are there | hand | L | tools/tests/test_make_appcast.py |
| APP-UPD-02 | M | Clean install from the DMG | Download, drag to Applications, open | No warning from macOS, the sign-in window | hand | L | tools/tests/test_pb244_dmg_layout.py |
| APP-UPD-03 | W | Clean install from the installer | Download, install, open | No blocked installer, the sign-in window | hand | L | win/app/tests/installers.test.ts |
