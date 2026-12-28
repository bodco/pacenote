import json
import sys

ADD = {
    "en": {
        "callpageWin.tasks.from": "The tasks of this call. Mark them done or change them in Tasks.",
        "callpageWin.tasks.mine": "You",
        "callpageWin.tasks.due": "due {due}",
        "callpageWin.side": "About this call",
        "callpageWin.tipsN": "Tips shown ({n})",
        "prepWin.tab": "Preparation",
        "prepWin.open": "Open the Meeting Sheet",
        "prepWin.body": "The Meeting Sheet opens on the call's own page, with your tasks and the earlier calls of this meeting.",
        "prepWin.ready": "A Meeting Sheet is ready for {title}.",
        "prepWin.needsTitle": "Type the call's title above first.",
        "prepWin.earlierLead": "Calls with the same title, newest first.",
    },
    "uk": {
        "callpageWin.tasks.from": "Задачі цього дзвінка. Позначити виконаними чи змінити їх можна в «Задачах».",
        "callpageWin.tasks.mine": "Ви",
        "callpageWin.tasks.due": "до {due}",
        "callpageWin.side": "Про цей дзвінок",
        "callpageWin.tipsN": "Показані підказки ({n})",
        "prepWin.tab": "Підготовка",
        "prepWin.open": "Відкрити Meeting Sheet",
        "prepWin.body": "Meeting Sheet відкривається на сторінці самого дзвінка, разом із вашими задачами і попередніми дзвінками цієї зустрічі.",
        "prepWin.ready": "Meeting Sheet для «{title}» готовий.",
        "prepWin.needsTitle": "Спершу введіть назву дзвінка вище.",
        "prepWin.earlierLead": "Дзвінки з такою самою назвою, найновіші вгорі.",
    },
}

for p in sys.argv[1:]:
    lang = "uk" if p.endswith("uk.json") else "en"
    s = open(p, encoding="utf-8", newline="").read()
    i = s.index('  "callpageWin.m2ReadOnly"')
    j = s.index("\n", i)
    line = s[i:j]
    rows = ["  %s: %s" % (json.dumps(k), json.dumps(v, ensure_ascii=False)) for k, v in ADD[lang].items()]
    if line.endswith(","):
        new = line + "\n" + ",\n".join(rows) + ","
    else:
        new = line + ",\n" + ",\n".join(rows)
    s = s[:i] + new + s[j:]
    json.loads(s)
    open(p, "w", encoding="utf-8", newline="").write(s)
