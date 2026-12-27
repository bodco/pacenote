# Cases: phone (PWA)

Script: `qa/ui/phone.py`, a 390 by 844 page in Chrome. The cases marked hand need a real phone or an online Mac.

| ID | Case | Steps | Expected | Level | Suite | Check |
|---|---|---|---|---|---|---|
| PWA-AUTH-01 | Sign-in page | Open `/m/` signed out | Only the form and its texts | run | S | ui/phone.py |
| PWA-AUTH-02 | Sign in | Wrong password, then the right one | "Wrong email or password", then Next with the calendar | run | S | ui/phone.py |
| PWA-AUTH-03 | Sign out | Sign out, open Notes by its address | Nothing of the calls is shown | run | S | ui/phone.py |
| PWA-AUTH-04 | Sign in with Google | Continue with Google on a phone | Next opens; an unknown account is told to use the app | hand | L | |
| PWA-VIEW-01 | Every screen | Open every screen and an unknown address | One heading, no missing values, nothing cut off | run | S | ui/phone.py |
| PWA-CALL-01 | Call page | Open a call whose notes have bold text and HTML | Notes, decisions, risks and tasks; HTML as text, no raw `**` | run | S | ui/phone.py |
| PWA-CALL-02 | Private call | Make a call private on the Mac | It is not in Notes; the count of private calls is right | run | R | |
| PWA-NOTE-01 | Note after a call | Add a note, reload | The note is there; the Mac picks it up when it is online | run | R | ui/phone.py |
| PWA-TASK-01 | Mark done and reopen | Mark done, reload, Done, Reopen | The state is kept both ways | run | R | ui/phone.py |
| PWA-REG-01 | Edit a decision | Edit, save, reload | The new text | run | R | ui/phone.py |
| PWA-SRCH-01 | Search | A word from the notes, then nonsense | The call is found; "Nothing found" | run | R | ui/phone.py |
| PWA-PREP-01 | Prepare with no Mac | Prepare my call while no Mac is online | Says the Mac did not answer and what to do | run | R | ui/phone.py |
| PWA-PREP-02 | Prepare with a Mac | The same with Pacenote open on the Mac | The Meeting Sheet appears on the phone | hand | L | |
| PWA-ASK-01 | Ask your Mac | Pair with the token, ask about a call | The answer comes; the server never sees the text | hand | L | |
| PWA-OFF-01 | Offline | Lose the network, open Notes, get it back | "You are offline"; then the app works again | run | R | ui/phone.py |
| PWA-LANG-01 | Ukrainian | Switch the language, open every screen | No English words left | run | R | ui/phone.py |
| PWA-DEV-01 | Remove a device | Remove, confirm | Asks first; the device is gone | run | R | ui/phone.py |
| PWA-INST-01 | Install and notifications | Add to the home screen on iPhone and Android, allow notifications | The icon opens the app; a reminder arrives | hand | L | |
