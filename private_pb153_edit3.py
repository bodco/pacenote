root = '/Users/knubisoft/PacenoteTeam/wt/PB-153-agreement-structured-fields/'


def edit(path, old, new):
    s = open(root + path).read()
    assert old in s, (path, old[:50])
    open(root + path, 'w').write(s.replace(old, new, 1))


edit('CHANGELOG.md', '## Unreleased\n\n', '''## Unreleased

- **The agreement card reads only what the call notes recorded (PB-153).** With Agreement check on, the after-call
  notes now record for each action item its kind (decision, assumption, target or proposal), the condition as said,
  the due date and the transcript quote they rest on, and keep them in the commitments register. During a call the
  check only compares these fields with what the other side says: no card from a misread word ("ask Mike if the
  budget is approved", "середовищі", "четвертого", "by 3 decisions"). Items recorded before this version give no card.
  The setting and its default stay as they were.

''')
edit('docs/en/live-tips.md', '''  runs in a call, and the call picture is not asked for an agreement's kind or condition, so those calls add none to
  the register (the check later reads only the items' own words for them).''', '''  runs in a call. Since PB-153 the kind, the condition and the due date come only from the after-call notes: with the
  check on, the notes record for each action item its kind (decision, assumption, target or proposal), the condition
  as said, the due date and the transcript quote, and the register keeps them. An item recorded without them (before
  this version, or with the check off) gives no card.''')
s = open(root + 'docs/uk/live-tips.md').read()
i = s.index('увімкніть її в Налаштування > AI > Підказки > Перевірка домовленостей (читається на початку дзвінка).')
j = s.find('\n\n', i)
para_end = j if j > 0 else len(s)
add = ('\n  З PB-153 вид, умова і строк беруться лише з нотаток після дзвінка: коли перевірку увімкнено, нотатки записують'
       '\n  для кожної дії її вид (рішення, припущення, ціль або пропозиція), умову, як її сказали, строк і цитату з'
       '\n  транскрипту, і реєстр їх зберігає. Пункт без них (записаний раніше або з вимкненою перевіркою) картки не дає.')
s = s[:para_end] + add + s[para_end:]
open(root + 'docs/uk/live-tips.md', 'w').write(s)
print("ok")
