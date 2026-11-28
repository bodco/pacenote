# PacenoteCalls

Частини дзвінка Pacenote, якими інша програма для Mac користується з тією самою реалізацією, щоб підготовка до
дзвінка і живі підказки існували в одному місці й покращувалися всюди одночасно. [English](README.md).

Версія 0.1.0: перший шматок пакета (PB-145, етап 1):

- `CallHost`: те, що дає програма-хост. Пакет ніколи не читає стан програми, у якій працює (жодних синглтонів,
  `UserDefaults.standard`, `Bundle.main`); усе він отримує від хоста:
  - `storageRoot`: тека, де хост тримає файли дзвінків,
  - `currentUser` (`CallUser`) і `currentOrg` (`CallOrg`): хто працює і де, nil, коли ніхто не ввійшов,
  - `server` (`CallServerClient`): клієнт сервера Pacenote, до якого ввійшов хост, nil без нього; пакет ніколи не
    складає адресу сервера сам,
  - `displayName`: назва, яку показує інша програма, коли дзвінок зустрічі тримає ця,
  - `log(_:)`: один рядок у журнал хоста (ніколи ключ, токен чи рядок транскрипту).
- `MeetingCallLock`: один дзвінок на зустріч на цьому Mac, хоч би яка програма його запустила. Перед стартом дзвінка
  програма бере замок зустрічі і тримає його до кінця дзвінка; другій програмі відмовлено з назвою першої. Ключ: id
  події календаря (`MeetingCallLock.calendarEventID(eventIdentifier:start:)`, ідентифікатор події календаря Mac і
  початок у цілих секундах, id, який Pacenote дає події календаря Mac; подія, яку Pacenote читає прямо з Google, має
  id "g:" + id події Google + "@" + початок у секундах); дзвінок без події календаря замка не бере. Замок: `flock` на
  один файл на зустріч у `~/Library/Application Support/LiveTips/call-locks` у справжній домашній теці, тож система
  звільняє його, коли програма, що тримає замок, закривається чи падає. Хост у пісочниці не може писати туди без
  дозволу на цю теку і тоді лишається без захисту (його старти ніколи не відхиляються).
- `CallStartPlan`: що відкривається на старті дзвінка. Старт з програми-хоста (`.hostApp`) відкриває лише вікно
  живих підказок: жодного посилання на зустріч, жодного вікна Pacenote. Власні старти Pacenote поводяться як раніше
  (`.pacenote(openMeeting:)`).

Ще не в цій версії (наступні версії): вікна підготовки до дзвінка (Meeting Sheet, Quick і Expert), саме вікно
підказок, календар дня, після дзвінка і маршрути AI. Поки вони не тут, програма-хост не може провести дзвінок сама:
рекордер і рушій підказок ще в програмі Pacenote.

## Як підключити в програмі-хості

```swift
import PacenoteCallsCore

final class MyHost: CallHost {
    let storageRoot = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Calls")
    var currentUser: CallUser? { CallUser(id: "user-1", name: "Emily Carter") }
    var currentOrg: CallOrg? { nil }
    var server: CallServerClient? { nil }
    let displayName = "My app"
    func log(_ line: String) { print(line) }
}

let host = MyHost()
let id = MeetingCallLock.calendarEventID(eventIdentifier: event.eventIdentifier, start: event.startDate)
if let key = MeetingCallLock.key(calendarEventID: id) {
    switch MeetingCallLock.acquire(key: key, holder: host.displayName) {
    case .success(let lock): /* старт дзвінка; тримати `lock` до кінця, тоді lock.release() */ _ = lock
    case .failure(let held): /* сказати "вже йде в \(held.holder ?? "іншій програмі")" */ _ = held
    }
}
let plan = CallStartPlan.plan(for: .hostApp)   // opensTipsWindow true, opensMeeting false
```

Зразок програми-хоста `Samples/HostSample` у цьому репозиторії робить саме це і збирається з пакетом за шляхом:
`swift build --package-path Samples/HostSample`. Це програма для командного рядка, тож збірка не відкриває вікон.
`tools/tests/test_calls_package.py` збирає її на кожному прогоні тестів tools.

## Версії і теги

Семантичні версії: MAJOR за видалений чи перейменований публічний API, MINOR за нову частину, PATCH за виправлення.
Версія в `VERSION`, зміни в `CHANGELOG.md` (розділ `## VERSION` на кожну версію). До 1.0.0 MINOR ще може змінити
API; зміна названа в `CHANGELOG.md`. Реліз пакета позначає тег `calls-vMAJOR.MINOR.PATCH` у цьому репозиторії (власні
теги програми `vX.Y.Z`, пакета дизайну `design-v...`), його ставлять разом з підняттям версії, під час релізу.

SwiftPM бере пакет за URL, лише коли його `Package.swift` у корені репозиторію, а теги звичайні версії, тож
програма-хост вибирає одне з двох:

1. **Закріплена копія.** Додайте цей репозиторій у програму-хост як git submodule (або checkout) на тезі і
   залежте від пакетів за шляхом, як `Samples/HostSample/Package.swift`:

   ```swift
   .package(path: "Vendor/pacenote/Packages/PacenoteCalls"),
   // target: .product(name: "PacenoteCallsCore", package: "PacenoteCalls")
   ```

   Нова версія приходить у програму-хост, коли submodule переходить на новіший тег `calls-v`.

2. **Дзеркальний репозиторій.** `git subtree split --prefix Packages/PacenoteCalls` дає історію з пакетом у корені;
   запуште її в окремий репозиторій і поставте тег `MAJOR.MINOR.PATCH`. Тоді програма-хост пише
   `.package(url: "<mirror URL>", from: "0.1.0")`.

Так чи так програма-хост ніколи не копіює файлів пакета.
