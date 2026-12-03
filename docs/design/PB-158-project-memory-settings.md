# PB-158: Project memory in Settings, free by default

Owner 30.11: the Settings > AI > Project memory block was too big, "index" meant nothing to a PM, there were too
many technical choices, and the "% of the 5-hour limit" fields fit no plan without such limits. Pacenote decides for
the PM, words everything simply, covers everything it can with bge-m3 on this Mac, and calls an AI only when needed.

## What the PM sees

```
Project memory
[x] Remember my projects
    On. 3 of 4 projects up to date, today 1% of your limit.
    Documents for a meeting go to Anthropic.       (while AI reading is on; review round 1: visible, not in Advanced)
    Updating Northpoint: 40%                       (only while an update runs)
    > Projects (4)                                 (collapsed)
        Northpoint      Up to date, Nov 30, 10:12       [...]  Update now / Delete memory
        Globex          Changes waiting, updates soon   [...]
    > Advanced                                     (collapsed)
        [x] Let AI read the documents for a meeting before its preparation
        AI that reads documents   [Same as after the call]
        [Pause updates]
        2 memory files of projects that are no longer in Pacenote. [Delete them]
```

Delete memory and Delete them ask inline, under the row: the question, then [Delete memory] (or [Delete them]) and
[Cancel]. No alert-style dialog and no red action text (design review round 1).

Gone: the three ceiling fields per unit, Topic summaries, the long consent line with a cost range, "Index now",
"Indexing now", every per-pass token count. The words index and indexing are not used anywhere in the block (a
CoreChecks check enforces it for every `mem.*` string in both languages).

## How it works (the decisions behind the words)

1. The background update never asks an AI: vectors (bge-m3 on this Mac) and the links Pacenote finds itself (calls,
   tasks, the Tracker, people, dates). Free, no setting.
2. Facts from calls come from the after-call notes (decisions, risks) and the commitments register (tasks,
   agreements). No extra AI request for a call.
3. Before a preparation, the AI reads the few documents bge-m3 finds for that meeting (at most 4 documents, 12 parts),
   once: a read document is cached and never sent again. Never the text of a transcript or notes (only names memory already knows, such as people, clients,
   tasks and decisions, some taken from call notes, go with a part), never the whole project.
4. One fixed daily allowance set by Pacenote (`rules/evidence.yaml` `daily_allowance`), for all projects and all AIs
   together. Over it, memory keeps working without AI until the next day. No fields for the PM. The numbers are
   provisional until the measuring task (Project memory > Measure what it costs) reports.
5. "Up to date": the project has been updated at least once, no update runs now, and no folder change waits.

## Copy

| Key | EN | UK |
|---|---|---|
| mem.switch | Remember my projects | Запам'ятовувати мої проєкти |
| mem.help | Pacenote remembers who and what your calls, notes and files mention, on this Mac. It is free: an AI reads only the few documents for a meeting, before you prepare it. | Pacenote пам'ятає, про кого і про що йдеться у ваших дзвінках, нотатках і файлах, на цьому Mac. Це безкоштовно: ШІ читає лише кілька документів зустрічі перед її підготовкою. |
| mem.line.off | Off. Pacenote does not keep a memory of your projects. | Вимкнено. Pacenote не зберігає пам'ять ваших проєктів. |
| mem.line.on | On. {done} of {total} projects up to date, {today}. | Увімкнено. Актуальних проєктів: {done} з {total}, {today}. |
| mem.today.none | no AI used today | сьогодні без ШІ |
| mem.today.pct | today {v} of your limit | сьогодні {v} вашого ліміту |
| mem.today.usd | today {v} | сьогодні {v} |
| mem.today.local | today only the model on this Mac | сьогодні лише модель на цьому Mac |
| mem.today.full | today's AI allowance is used, memory works without AI until tomorrow | денну норму ШІ вичерпано, до завтра пам'ять працює без ШІ |
| mem.updating | Updating {project}: {pct} | Оновлюю {project}: {pct} |
| mem.projects | Projects ({count}) | Проєкти ({count}) |
| mem.p.ready | Up to date, {when} | Актуально, {when} |
| mem.p.waiting | Changes waiting, updates soon | Є зміни, скоро оновлю |
| mem.p.none | Not ready yet, it builds by itself | Ще не готово, створиться саме |
| mem.p.updating | Updating: {pct} | Оновлюю: {pct} |
| mem.more | More | Більше |
| mem.updateNow | Update now | Оновити зараз |
| mem.delete | Delete memory | Видалити пам'ять |
| mem.err.update | Could not update. Pacenote tries again later. | Не вдалося оновити. Pacenote спробує ще раз пізніше. |
| mem.err.read | The AI could not read the documents last time. Pacenote tries again before the next preparation. | ШІ не зміг прочитати документи минулого разу. Pacenote спробує ще раз перед наступною підготовкою. |
| mem.err.noAI | No AI is connected, so documents were not read. Memory works without it. | ШІ не підключено, тож документи не прочитано. Пам'ять працює і без нього. |
| mem.err.allowance | Today's AI allowance is used. Documents are read again tomorrow. | Денну норму ШІ вичерпано. Документи читатимуться знову завтра. |
| mem.err.call | Paused for a call. It goes on after the call. | Призупинено на час дзвінка. Продовжиться після нього. |
| mem.err.local | The model on this Mac is not installed or not running. | Модель на цьому Mac не встановлено або не запущено. |
| mem.advanced | Advanced | Додатково |
| mem.useAI | Let AI read the documents for a meeting before its preparation | Дозволити ШІ читати документи зустрічі перед підготовкою |
| mem.useAI.off | Off: memory uses only what Pacenote finds without AI (calls, tasks, the Tracker, people, dates). No AI requests. | Вимкнено: пам'ять бере лише те, що Pacenote знаходить без ШІ (дзвінки, задачі, Tracker, люди, дати). Жодних запитів до ШІ. |
| mem.ai.who | Documents for a meeting go to {provider}. | Документи зустрічі надсилаються до {provider}. |
| mem.ai.local | Documents for a meeting stay on this Mac: the model on this Mac reads them. | Документи зустрічі залишаються на цьому Mac: їх читає модель на цьому Mac. |
| mem.route | AI that reads documents | ШІ, що читає документи |
| mem.pause / mem.resume | Pause updates / Resume updates | Призупинити оновлення / Продовжити оновлення |
| mem.orphans.confirm | ... A project added again is built from the start. | ... Проєкт, доданий знову, створюється з початку. |

Percent: "1%" from 1 up, "0.4%" under 1. USD: "$0.02".

## Open for the owner

- Decided (owner 01.12, option b): project memory is on by default for everyone, also after an update for people who
  never turned it on; this replaces the 0.28.0 rule "turning it on is the consent". The switch stays in Settings >
  AI > Project memory and only turns it off; a PM who turned it off before stays off. Off still means nothing is
  updated and nothing is sent (Delete memory removes what was kept). The privacy policy and the terms say what goes to the PM's own AI and how to turn it off.
- The allowance numbers are provisional (see 4).
