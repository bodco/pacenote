**`.speakers.json` allowlist.** Top level: `clusters`, `roster`, `overrides`, `merged`, `skipped`, `rev`, `updated`,
`source`, `remember`, `edited_at`; everything else is dropped (`lib_added` today). Per speaker in `clusters`:
`name`, `side`, `seconds`, `first`, `how`, `score`, `named_by`, `sample`, `first_quote`, `last_quote`,
`suggestions`; everything else is dropped (`centroid` and `embs` today). Nested values keep a fixed shape:
`sample` only `start` and `end` (numbers); `first_quote` and `last_quote` only `t` and `text`; each item of
`suggestions` only `name` and `score` (what `VoiceLibrary.suggest` returns, `transcriber.py:3872`). The other
top-level values keep the shapes the code writes (`transcriber.py:4409-4421`, `4745-4746`, `fromfile.py:308-310`):
`roster` items only `name`, `side` and `src` (strings); `overrides` and `merged` maps of strings to strings;
`remember` a map of strings to booleans; `skipped` a list of strings; `rev` a number, `updated`, `source` strings,
`edited_at` a number. A value of another shape drops the whole key. `side` (team or client) is uploaded on purpose, and PRIVACY says so (section 10).
