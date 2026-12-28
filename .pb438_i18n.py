import json

T = {
    "en": {
        "storage.migrate.why.calls": "calls Pacenote could not send to the server yet: {n}{calls}; check the connection and that you are signed in",
        "storage.migrate.callsFirst": "First Pacenote sends this project's calls to the server (their details and notes), all of them, oldest first. Then the files go. Calls you chose to keep off the server are not sent.",
        "storage.migrate.registering": "Sending calls to the server: {done} of {n}",
        "storage.migrate.keptCalls": "Calls you keep off the server stay on this computer: {n}{calls}.",
    },
    "uk": {
        "storage.migrate.why.calls": "дзвінків, які Pacenote ще не зміг передати на сервер: {n}{calls}; перевірте з'єднання і чи ви увійшли",
        "storage.migrate.callsFirst": "Спершу Pacenote передасть дзвінки цього проєкту на сервер (їхні дані й нотатки), усі, від найстаріших. Потім підуть файли. Дзвінки, які ви вирішили не надсилати на сервер, не надсилаються.",
        "storage.migrate.registering": "Передаємо дзвінки на сервер: {done} з {n}",
        "storage.migrate.keptCalls": "Дзвінки, які ви не надсилаєте на сервер, лишаються на цьому комп'ютері: {n}{calls}.",
    },
}

for lang, kv in T.items():
    p = "app/Resources/i18n/%s.json" % lang
    lines = open(p, encoding="utf-8", newline="").read().split("\n")
    idx = {}
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith('"'):
            idx[s.split('"')[1]] = i
    anchor = idx["storage.migrate.keptHere"]
    new = []
    for k, v in kv.items():
        line = " " + json.dumps(k, ensure_ascii=False) + ": " + json.dumps(v, ensure_ascii=False) + ","
        if k in idx:
            lines[idx[k]] = line
        else:
            new.append(line)
    lines[anchor + 1:anchor + 1] = new
    open(p, "w", encoding="utf-8", newline="").write("\n".join(lines))
    json.load(open(p, encoding="utf-8"))

p = "win/app/src/i18n/shared.json"
lines = open(p, encoding="utf-8", newline="").read().split("\n")
i = [n for n, l in enumerate(lines) if '"storage.migrate.keptHere"' in l][0]
lines[i + 1:i + 1] = ['  "storage.migrate.keptCalls",', '  "storage.migrate.registering",']
j = [n for n, l in enumerate(lines) if '"storage.migrate.finishing"' in l][0]
lines[j:j] = ['  "storage.migrate.callsFirst",']
open(p, "w", encoding="utf-8", newline="").write("\n".join(lines))
json.load(open(p, encoding="utf-8"))
