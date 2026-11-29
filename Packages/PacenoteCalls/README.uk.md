# PacenoteCalls

Частини дзвінка Pacenote, якими інша програма для Mac користується з тією самою реалізацією, щоб підготовка до
дзвінка і живі підказки існували в одному місці й покращувалися всюди одночасно. [English](README.md).

Версія 0.2.0 (PB-145, етап 2) додає календар дня, правила свіжості брифу, подію кінця дзвінка з синхронізацією
дзвінка і маршрути AI (див. "Нове в 0.2.0" нижче). Версія 0.1.0 була першим шматком (PB-145, етап 1):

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

### Нове в 0.2.0

У `CallHost` ще три члени, кожен зі значенням за замовчуванням, тож хост, написаний для 0.1.0, збирається без змін:

- `calendar` (`CallCalendarSource`, типово nil): календар, який читає хост. `events(from:to:)` дає
  `CallCalendarEvent` (id, назва, початок, кінець, посилання на зустріч, учасники); `CallCalendarDay.events(on:from:)`
  дає події дня по порядку (лише ті, що перетинають день, без повторного id, без подій без id). Id мають бути тими,
  які Pacenote дає тій самій зустрічі, щоб обидві програми замикали одну зустріч:
  `CallCalendarEventID.mac(eventIdentifier:start:)` для події календаря Mac, `CallCalendarEventID.google(eventID:start:)`
  ("g:" + id події Google + "@" + початок у секундах) для події, прочитаної прямо з Google.
- `aiRoutes` (`[CallAIRoute]`, типово порожньо): шляхи до AI, які хост має зараз, кожен зі своїм видом: модель на цьому
  Mac (`.localModel`), акаунт, у який людина ввійшла в хості (`.signedInAccount`: Claude або ChatGPT; вхід лишається
  в хості, пакет бачить лише маршрут), ключ API (`.apiKey`). Пакет ніколи не входить в акаунт, не тримає ключа і не
  викликає AI сам.
- `callEnded(_:)` (типово нічого): те, що хост робить після дзвінка. `CallSession.start(host:calendarEventID:)` бере
  замок зустрічі (відмова з назвою власника, як у `MeetingCallLock`); `session.end(transcript:)` звільняє його і дає
  хосту одну подію `CallEndedEvent` (id дзвінка, id зустрічі, початок, кінець, тривалість, транскрипт); другий `end`
  нічого нового не дає.

І ці частини:

- `CallServerSync`: синхронізація дзвінка з сервером Pacenote, лише через клієнт хоста `server`. `request` і `send`
  беруть шлях під базовою адресою клієнта ("v1/calls/ID"); повну адресу, "//", "..", "." чи частину із запитом
  відхилено, а без клієнта нічого не надсилається (`.noServer`). Пакет ніколи не складає адресу сервера.
- `CallAIRoutePlan.order(job:available:)`: порядок, у якому задача пробує маршрути хоста: спершу модель на цьому Mac
  (коли задача може на ній працювати; живі підказки не можуть, `CallAIJob.tips`), далі акаунти, у які ввійшли, далі
  ключі API, кожен вид у порядку хоста. Pacenote передає власний порядок (`origin: .pacenote(order:)`: спершу AI,
  обраний у Settings > AI, модель на цьому Mac остання), і пакет лишає його як є, тож для користувачів Pacenote нічого
  не змінюється.
- `CallAIRouteReport`: який маршрут відповів на задачу і що не вдалося перед ним.
  `CallAIRouteReport.run(job:order:attempt:)` пробує маршрути, поки один не відповість; `line` дає один рядок журналу
  лише з назвами маршрутів і короткими причинами ("prep: answered by claude-account (signed-in account); tried
  before: local (error)").
- `CallBriefFreshness`: чи підготовка (бриф) ще свіжа і якому дзвінку вона належить. Правила `rules/freshness.json`
  (`Rules(json:)`; `changes(since:roots:rules:)` дає файли, змінені після підготовки, `isStale` це правило застарілості:
  є зміна, або бриф старший за 24 години, а дзвінок іншого дня) і правила "підготовлено" на Home (`occurrence`,
  `isCurrent`, `belongsToHeld`). Pacenote бере їх звідси; вони не змінилися.

Ще не в пакеті (наступні версії): вікна підготовки до дзвінка (Meeting Sheet, Quick і Expert), саме вікно підказок,
рекордер і рушій підказок. Поки вони не тут, програма-хост не може провести дзвінок сама.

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

З 0.2.0 хост дає свій календар, маршрути й обробник кінця дзвінка і проводить дзвінок через сесію:

```swift
let meeting = CallCalendarDay.events(on: Date(), from: host.calendar).first
switch CallSession.start(host: host, calendarEventID: meeting?.id) {
case .success(let session):
    let order = CallAIRoutePlan.order(job: .prep, available: host.aiRoutes)
    let report = CallAIRouteReport.run(job: .prep, order: order) { route in /* виклик AI */ .answered }
    host.log("AI route: " + report.line)
    session.end()                                  // callEnded(_:) хоста виконується один раз
case .failure(let held): _ = held
}
// у callEnded(_:): CallServerSync.send("v1/calls/" + event.callID, json: body, server: server) { _ in }
```

Зразок програми-хоста `Samples/HostSample` у цьому репозиторії робить саме це і збирається з пакетом за шляхом:
`swift build --package-path Samples/HostSample`. Це програма для командного рядка, тож збірка не відкриває вікон. З
0.2.0 вона читає свій календар дня, впорядковує маршрути AI для підготовки, пише звіт маршруту в журнал і обробляє
подію кінця дзвінка (без сервера, тож нічого не синхронізує).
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
   `.package(url: "<mirror URL>", from: "0.2.0")`.

Так чи так програма-хост ніколи не копіює файлів пакета.
