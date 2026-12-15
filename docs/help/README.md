# Help cards

`cards.yaml` is the built-in help of Settings > Help and Settings > About (Ask about Pacenote). A card is shown as it is
when no AI is connected, and it is the first material the AI reads when one is. So every card is written for a person who
is not technical, and it must be true without the docs.

## Add or change a card

1. New setting in `app/Sources/LiveTipsCore/SettingsSearch.swift`: run `python3 tools/gen_help_cards.py --seed`. It adds a
   stub card at the end of `cards.yaml` with the title from the app, the pane path and up to three candidate docs headings
   as comments. You can also add the setting id to an existing card of the same feature (at most 3 ids per card).
2. Write the text in English and Ukrainian, one or two short sentences per field:
   - `what`: what it does.
   - `toggle`: how to turn it on and off, with the labels exactly as in the app. If it is always on, say so.
   - `where`: the path as in the app, for example `Settings > General > Advanced` (`Налаштування > Загальні > Додатково`).
   - `limits`: what it does not do, what it needs, what it costs. Never empty.
   - `title` and `words`: what people would type to find it, comma separated, in both languages.
3. Pick the `topic` (the list is at the top of `cards.yaml`) and, if the card needs AI, an account or an integration,
   `needs`. Link up to three docs headings in `docs` by their English GitHub slug.
4. Set `status: reviewed` (a stub is never shown), then run `python3 tools/gen_help_cards.py`. It checks everything and
   writes `app/Sources/LiveTipsCore/HelpCatalog.swift`. Commit both files.

Rules the check enforces: at most 320 characters per field, no em dash, no code, file names or markdown in the shown
lines, no field starting with the card title, American example names only (Mike, Emily).

## When the docs change

A renamed or moved heading in `docs/en/live-tips.md` or `docs/uk/live-tips.md` makes the check fail until the card's
slug is fixed and the generator is run again. Both files must keep the same headings in the same order.
