# PB-6: design review after code (Delete call everywhere)

Role: Design, step "after code". Branch `team/PB-6-t10b-strings-docs`, HEAD `71a21120`.

## Evidence

- Gate screenshots: not available. `private/team/shots/` holds no PB-6 gate folder this session (glob found nothing,
  and listing outside the worktree is not allowed). No PNG was read, so nothing below is judged from a render.
- Read instead: `app/Sources/LiveTips/CallDeleteSheetView.swift` and `SheetShotsDelete.swift` (the delete-call scenes:
  `defaults`, `unreachable`, `extras`, `result`). Nothing was run or launched (L33, L38).

## Owner UI rules, checked in code

| Rule | Result |
|---|---|
| No NSAlert | OK: no NSAlert in the Delete call files; the flow is an in-window sheet. |
| US example names only | OK: scenes use Mike Carter, Emily Parker, Mike Brown, Northwind Sales, `example.com`. |
| No em dash | OK in the Delete call UI files. |
| Square buttons | Not verifiable without a render. Secondary uses `.pnSecondary`, but the confirm button uses `.borderedProminent`, which is rounded on macOS unless overridden. |
| No red for actions | **Fails.** `CallDeleteSheetView.swift:96-97`: confirm is `role: .destructive` with `.tint(PN.C.danger)`. |

## Blockers

1. **B1: red action button.** "Delete call" is tinted with the danger color. Owner rule: no red for actions. Use the
   normal ink or amber primary treatment; the weight comes from the confirm step and the list of places, not from color.
   Drop `.tint(PN.C.danger)`. Check that `role: .destructive` does not re-tint on the Mac.
2. **B2: button shape.** `.borderedProminent` is not the square Pacenote style. Use the project square primary style
   (the counterpart of `.pnSecondary`) so Cancel and Delete call match.
3. **B3: no rendered evidence.** The four scenes (`defaults`, `unreachable`, `extras`, `result`) must go through the gate
   and be read by Design: long text (project and call titles), narrow width, light and dark, EN and UK (UK strings are
   longer), the empty and error states of the result view. Until then Design cannot approve baselines.

## Not blocking

- `Cancel` carries the default-action shortcut, which is the safe choice for a destructive sheet. Keep it.
- `.help` tooltip on the confirm button repeats the subtitle; fine.

## Next

Dev fixes B1 and B2, the gate renders the delete-call scenes, Design reads them (B3) and then proposes the baseline
approve for Bohdan in Questions for client.

Verdict: CHANGES
