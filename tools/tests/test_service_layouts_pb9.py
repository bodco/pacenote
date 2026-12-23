"""PB-9 (layouts R6): the onboarding steps, the sign-in window, What's new, the Components window and the errors of
these windows use the current layout system (ServiceLayout.swift for Roadbook, Classic and Broadsheet, branched at the
leaf to Volya/VolyaService.swift), with the same steps, texts, checks and actions. One test per acceptance line, read
from the Swift sources the app ships (the windows cannot be launched here: never launch apps); the pictures come from
`LT_SHEETSHOTS_ONLY=pb9 LiveTips --render-sheet-shots <out>` in the gate."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
VOLYA = SRC / "Volya"
EN = json.loads((APP / "Resources" / "i18n" / "en.json").read_text(encoding="utf-8"))
UK = json.loads((APP / "Resources" / "i18n" / "uk.json").read_text(encoding="utf-8"))


def read(p):
    return (SRC / p).read_text(encoding="utf-8")


def code(p):
    """The source without line comments."""
    return re.sub(r"//.*", "", read(p))


def keys(src):
    return set(re.findall(r'\bL\("([a-zA-Z0-9_.]+)"', src))


SCREENS = ["Onboarding.swift", "OnboardingTools.swift", "SignInWindow.swift", "WhatsNewWindow.swift", "Setup.swift",
           "ComponentsChecklist.swift", "PermissionsStep.swift", "SystemCheckView.swift"]

# The text keys each screen file uses on main (fa27dec4, merged 15.12; before that main at a616f5b): the same texts,
# nothing added, nothing dropped. PB-207 moved the permissions step into PermissionsStep.swift and PB-205 added
# SystemCheckView.swift to the welcome step; both are drawn inside the onboarding, so they are screens here too.
BEFORE = {
    'Onboarding.swift': [
        'about.components.check', 'app.name', 'common.checking', 'common.continue', 'common.save', 'common.works',
        'keys.openai.hint', 'keys.openai.title', 'onb.ai.body', 'onb.calls.body', 'onb.calls.consent',
        'onb.calls.consent.off', 'onb.calls.consent.on', 'onb.calls.foot', 'onb.calls.rec',
        'onb.calls.rec.needsScreen', 'onb.calls.rec.off', 'onb.calls.rec.off.sub', 'onb.calls.rec.screen',
        'onb.calls.rec.screen.sub', 'onb.calls.rec.sound', 'onb.calls.rec.sound.sub', 'onb.calls.sheet',
        'onb.calls.sheet.expert', 'onb.calls.sheet.quick', 'onb.calls.tips', 'onb.calls.tips.ask',
        'onb.calls.tips.ask.sub', 'onb.calls.tips.useful', 'onb.calls.tips.useful.sub', 'onb.calls.title',
        'onb.chain.always', 'onb.chain.foot', 'onb.chain.local', 'onb.chain.rules', 'onb.chain.sub',
        'onb.chain.title', 'onb.changeLater', 'onb.claude.haveKey', 'onb.claude.keyChoose', 'onb.claude.without',
        'onb.done.body', 'onb.done.home', 'onb.done.keyHelp', 'onb.done.keyTips', 'onb.done.menubar',
        'onb.done.practice', 'onb.done.practiceCta', 'onb.install.body', 'onb.install.title', 'onb.later',
        'onb.stepOf', 'onb.tools.body', 'onb.tools.skip', 'onb.tools.title', 'onb.tree.create', 'onb.tree.hint',
        'onb.welcome.audio', 'onb.welcome.body', 'onb.welcome.cta', 'onb.welcome.title', 'onboarding.back',
        'onboarding.changeLater', 'onboarding.claude.continueNoKey', 'onboarding.claude.getKey',
        'onboarding.claude.saved', 'onboarding.claude.title', 'onboarding.done.title', 'onboarding.folder.body',
        'onboarding.folder.change', 'onboarding.folder.choose', 'onboarding.folder.chooseMessage',
        'onboarding.folder.empty', 'onboarding.folder.error', 'onboarding.folder.none',
        'onboarding.folder.projectFolders', 'onboarding.folder.title', 'onboarding.folder.why',
        'onboarding.folder.workspaces', 'onboarding.install.details', 'onboarding.install.progress',
        'onboarding.install.ready', 'onboarding.keySaved', 'onboarding.permissions.body',
        'onboarding.permissions.screenButton', 'onboarding.permissions.screenRelaunch',
        'onboarding.permissions.title', 'onboarding.pic.a11y', 'onboarding.pic.general', 'onboarding.pic.pane',
        'onboarding.pic.privacy', 'onboarding.pic.sound', 'onboarding.projects.title', 'onboarding.unsigned.body',
        'onboarding.unsigned.title', 'onboarding.window.title', 'setup.python.missing', 'sheet.ui.expert',
        'sheet.ui.quick', 'telemetry.onb.sub', 'telemetry.toggle',
    ],
    'OnboardingTools.swift': [
        'common.cancel', 'google.addAnother', 'google.err.noClient', 'int.hubspot.key', 'int.hubspot.keyHint',
        'keys.connected', 'nlc.body', 'nlc.later', 'nlc.no', 'nlc.on', 'nlc.title', 'ntauth.choice.create',
        'ntauth.choice.pick', 'ntauth.waiting', 'onb.tools.addKey', 'onb.tools.connect', 'onb.tools.foot',
        'onb.tools.google.sub', 'onb.tools.hubspot.how', 'onb.tools.hubspot.sub', 'onb.tools.notion.signIn',
        'onb.tools.notion.sub', 'onb.tools.signIn', 'set.workFirst',
    ],
    'SignInWindow.swift': [
        'account.2fa.required', 'account.privacy', 'account.signIn', 'account.signIn.email', 'account.signOut',
        'account.terms', 'app.name', 'auth.2fa.gate.title', 'auth.2fa.lost', 'auth.2fa.submit', 'auth.2fa.title',
        'auth.cancel', 'auth.code.back', 'auth.code.exists', 'auth.code.field', 'auth.code.other',
        'auth.code.resend', 'auth.code.resendIn', 'auth.code.resent', 'auth.code.sent', 'auth.code.title',
        'auth.create.legal', 'auth.email', 'auth.err.locked', 'auth.forgot', 'auth.google.sub', 'auth.link.body',
        'auth.link.submit', 'auth.link.title', 'auth.lock.sub', 'auth.lock.unlock', 'auth.name', 'auth.name.hint',
        'auth.password', 'auth.password.rule', 'auth.reset.intro', 'auth.reset.new', 'auth.reset.send',
        'auth.reset.submit', 'auth.reset.title', 'auth.tab.create', 'auth.tab.signIn', 'gate.intro', 'gate.offline',
        'gate.quit', 'gate.retry', 'gate.title', 'google.err.noClient', 'google.waiting',
    ],
    'WhatsNewWindow.swift': [
        'feat.try', 'wn.choose', 'wn.done', 'wn.foot', 'wn.hide', 'wn.history', 'wn.later', 'wn.open',
        'wn.stepDone', 'wn.sub', 'wn.sub.setup', 'wn.title', 'wn.updated', 'wn.window',
    ],
    'Setup.swift': [
        'about.components.check', 'download.cancelled', 'download.localSetup', 'home.week.details',
        'setup.allInstalled', 'setup.blocked', 'setup.installAll', 'setup.installing', 'setup.interrupted',
        'setup.loader.a11y', 'setup.loader.eta', 'setup.loader.mb', 'setup.loader.now', 'setup.log.allSet',
        'setup.log.someFailed', 'setup.python.own', 'setup.retry', 'setup.subtitle', 'setup.title',
        'setup.window.title', 'sign.developer', 'sign.notarized', 'sign.unsigned',
    ],
    'ComponentsChecklist.swift': [
        'cl.later', 'cl.note.agent', 'cl.note.agentClaudeOnly', 'cl.note.link', 'cl.note.model',
        'cl.note.model.ollama', 'cl.opt.head', 'cl.req.a11y', 'cl.req.head2', 'cl.req.locked', 'cl.state.checking',
        'cl.state.failed', 'cl.state.installed', 'cl.state.installing', 'cl.state.mismatch', 'cl.state.waiting',
        'cl.sum', 'cl.sum.none', 'cl.time.note', 'comp.installed', 'download.continue', 'download.installSelected',
        'download.localOllama', 'onboarding.install.details',
    ],
    'PermissionsStep.swift': [
        'app.name', 'onboarding.permissions.calendars', 'onboarding.permissions.calendarsButton',
        'onboarding.permissions.calendarsNote', 'onboarding.permissions.mic', 'onboarding.permissions.micButton',
        'onboarding.permissions.reopened', 'onboarding.permissions.screen', 'onboarding.permissions.screenButton',
        'onboarding.permissions.screenNote', 'onboarding.permissions.screenOptional',
        'onboarding.permissions.screenRelaunch', 'onboarding.permissions.system',
        'onboarding.permissions.systemButton', 'onboarding.permissions.systemNote', 'onboarding.teamcal',
        'perm.openSettings', 'perm.pane',
    ],
    'SystemCheckView.swift': [
        'sys.check.running',
    ],
}

PIECES = ["ServiceHead", "ServiceCard", "ServiceProblem", "ServiceProgress", "ServiceFieldLabel", "ServiceFooter"]


# --- acceptance 1: every listed screen uses the current layout system, in all four styles ---

def test_every_screen_is_built_from_the_service_pieces():
    want = {
        "Onboarding.swift": ["ServiceProgress(value: m.progress)", "ServiceHead(meta:", "ServiceFooter {", "ServiceCard(",
                             "ServiceProblem {"],
        "OnboardingTools.swift": ["ServiceCard(section: false)"],
        "SignInWindow.swift": ["ServiceHead(title: L(\"gate.title\")", "ServiceFieldLabel(text: label)", ".serviceField(height:",
                               "ServiceProblem {"],
        "WhatsNewWindow.swift": ["ServiceHead(meta: L(\"wn.updated\"", "ServiceCard(section: false)", "ServiceFooter {"],
        "Setup.swift": ["ServiceHead(title: L(\"setup.title\")", "ServiceCard(", "ServiceFooter {", "ServiceProblem {"],
        "ComponentsChecklist.swift": ["ServiceCard(padding: 0)", "if chip && theme.style == .volya { volyaBody }",
                                      "ComponentStatePill(status: g.status(setup), chip: true)"],
        "PermissionsStep.swift": ["return ServiceCard(section: false) {", "PermissionStatePill(state: s)",
                                  "if theme.style == .volya { volyaBody } else { standardBody }"],
    }
    for f, pieces in want.items():
        src = code(f)
        for p in pieces:
            assert p in src, (f, p)


def test_the_old_chrome_is_gone():
    old = ["background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.Radius.m))", "PacenoteSymbol(", "WindowHeader(",
           ".ltCard(", "LTPrimaryButton(", ".textFieldStyle(.roundedBorder)", "PN.sys(.title.weight(.semibold), 22, .bold)",
           "background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.r(14)))"]
    for f in SCREENS:
        src = code(f)
        if f == "WhatsNewWindow.swift":      # Settings > Help > What's new stays with Settings (below)
            src = src[:src.index("struct WhatsNewHistory")]
        for o in old:
            assert o not in src, (f, o)
    assert ".pnTitle()" not in code("SignInWindow.swift")


def test_each_piece_branches_to_its_volya_half():
    layout = code("ServiceLayout.swift")
    volya = (VOLYA / "VolyaService.swift").read_text(encoding="utf-8")
    for p in PIECES:
        m = re.search(r"^struct " + p + r"\b.*?(?=^struct |^extension |\Z)", layout, re.S | re.M)
        assert m and "if t.style == .volya { volyaBody }" in m.group(0), p
        assert re.search(r"^extension " + p + r" \{", volya, re.M), p
    assert "if t.style == .volya {\n                volyaBody(" in layout                    # the field frame
    assert re.search(r"^extension ServiceFieldFrame \{", volya, re.M)
    assert re.search(r"^extension ComponentStatePill \{", volya, re.M)
    assert re.search(r"^extension PermissionStatePill \{", volya, re.M)      # merge 15.12: PB-207's permission states


def test_the_board_halves_reuse_the_r3_pieces():
    layout = code("ServiceLayout.swift")
    for piece in ("t.homeDisplay(24, t.titleWeight)", "PrepFieldLabel(text:", ".prepField(height: height",
                  "PN.C.ruleStrong", "t.ruleHeavy"):
        assert piece in layout, piece
    # the V components stay in the Volya folder (test_volya_components.py checks the whole tree)
    assert not re.search(r"\bV(Card|Title|Chip|Progress|Button)\(|\bVM\.", layout)


def test_the_volya_half_is_built_from_the_volya_components_and_tokens():
    v = re.sub(r"//.*", "", (VOLYA / "VolyaService.swift").read_text(encoding="utf-8"))
    for c in ("VCard {", "VTitle(text: title, size: .s)", "VProgress(value: value)", "VChip(text: label, kind: .state("):
        assert c in v, c
    assert not re.search(r"\.padding\(\d|spacing: [1-9]|\.frame\([^)]*\b\d{2,}\b|size: \d|height: \d|width: \d", v)
    for banned in ("URLSession", "FileManager", "Process(", "UserDefaults", "@State", "@ObservedObject", "PN.C.danger",
                   "PN.C.rec", ".red", "0x"):
        assert banned not in v, banned


def test_four_styles_light_and_dark():
    theme = (ROOT / "Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme.swift").read_text(encoding="utf-8")
    assert "case classic, roadbook, broadsheet, volya, daybook" in theme
    # the board half serves every style but Volya, Classic included (one layout per style family, as R2 and R3)
    layout = code("ServiceLayout.swift")
    assert ".classic" not in layout.replace("PrepFieldLabel", "")
    # no fixed colours: the light and dark values come from the tokens
    for f in ["ServiceLayout.swift"] + SCREENS:
        assert not re.search(r"Color\((red|blue|white|black)|\.black\b|0x[0-9A-Fa-f]{6}", code(f)), f


def test_settings_keeps_its_own_layout_until_its_step():
    """Settings > Components and Settings > Help > What's new belong to Settings (R5; Volya Settings is its own step)."""
    assert "ComponentStatePill(status: g.status(setup, checking: true)).frame(width: 100" in read("SettingsComponents.swift")
    hist = read("WhatsNewWindow.swift")
    hist = hist[hist.index("struct WhatsNewHistory"):]
    assert "Service" not in hist and ".background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.Radius.m))" in hist


def test_the_failed_parts_block_only_in_the_service_windows():
    """The shared SetupLoader draws the service error block only when asked (Components window, onboarding install step,
    the What to install list); Settings > Components, the call banner and the Claude or ChatGPT account connection
    (AccountLogin) keep the plain rows and Retry."""
    setup = code("Setup.swift")
    assert "var problemBlock = false" in setup
    assert "if problemBlock { ServiceProblem { failedRows } } else { failedRows }" in setup
    assert "SetupLoader(model: model, showButton: false, problemBlock: true)" in setup
    assert "SetupLoader(model: setup, problemBlock: true)" in code("ComponentsChecklist.swift")
    assert "SetupLoader(model: setup, showButton: false, compact: true, problemBlock: true)" in code("Onboarding.swift")
    for f in ("SettingsComponents.swift", "CallReadyBanner.swift", "AccountLogin.swift"):
        src = code(f)
        assert "SetupLoader(" in src and "problemBlock" not in src, f


# --- acceptance 2: no behaviour change (the same steps, texts and checks) ---

# Fix round 7 (owner 04.12), merged with PB-207 on 15.12: the required heading takes the existing Settings > Components
# heading once every part is installed (PB-207's size and minutes heading before that); no new text, an existing key
# reused.
# Daybook (23.12): the small print of the tools step also stands behind the "?" of the title; the text itself is the
# existing key of OnboardingTools.swift.
REUSED = {"ComponentsChecklist.swift": {"cmp.required"}, "Onboarding.swift": {"onb.tools.foot"}}


def test_the_same_texts():
    for f, before in BEFORE.items():
        now = keys(code(f)) | keys(read(f))
        want = set(before) | REUSED.get(f, set())
        assert now == want, (f, sorted(now - want), sorted(want - now))


def test_the_same_steps():
    onb = read("Onboarding.swift")
    assert "enum Step: Int, CaseIterable { case welcome, permissions, folder, ai, install, calls, tools, done }" in onb
    signin = read("SignInWindow.swift")
    assert 'enum Step: String { case choose, email, code, resetAsk = "reset", resetCode = "reset_code", link, twoFactor = "two_factor" }' in signin
    for step in ("case .choose: choose", "case .email: emailForm", "case .code: codeStep", "case .resetAsk: resetAsk",
                 "case .resetCode: resetCode", "case .link: linkStep", "case .twoFactor: twoFactorStep"):
        assert step in signin, step


def test_the_same_actions_and_checks():
    want = {
        "Onboarding.swift": ["Button { m.back() }", "Button(L(\"onb.later\")) { close() }", "Button { primary() }",
                             "finish(); (NSApp.delegate as? AppDelegate)?.openHome()", "PermissionsStep(m: m)",
                             "m.chooseWorkFolder()", "checkComponents()", ".keyboardShortcut(.defaultAction)",
                             "if m.step == .permissions { m.refreshPermissions() }", ".trackScreen(\"onboarding\", sub: \"\\(m.step)\")",
                             "if ![.welcome, .permissions, .done].contains(m.step)", "if m.step == .install {",
                             "ComponentsChecklistList(provider: provider, choice: installChoice, footerAction: true) { m.next() }",
                             "ComponentsChecklistAction(provider: provider, choice: installChoice) { m.next() }"],
        "OnboardingTools.swift": ["g.addAccount()", "auth.connect()", "SignInWindow.show()", "hubspotOpen.toggle()"],
        "SignInWindow.swift": ["Button(action: m.google)", "Button(action: m.chooseEmail)", "action: m.submitEmail",
                               "action: m.forgot", "m.restart()", "m.verify()", "action: m.resend", "action: m.sendReset",
                               "action: m.submitReset", "action: m.submitLink", "action: m.cancelLink",
                               "action: m.submitTwoFactor", "action: m.toggleRecovery", "Button(action: acct.unlock)",
                               "Task { await acct.loadMethods() }", "Button(L(\"gate.quit\"), action: quit)",
                               ".focused($focus, equals: .email)", ".focused($focus, equals: f)", ".focused($focus, equals: .code)",
                               ".focused($focus, equals: .twoFactor)", "if m.errorField == f, let e = m.error { errorLine(e) }",
                               ".disabled(m.busy)", ".disabled(m.locked)", "SecureField(\"\", text: text)"],
        "WhatsNewWindow.swift": ["close(false)", "close(true)", "FeatureRegistry.tryIt(f)", ".trackScreen(\"whats_new\")",
                                 "doneSteps.insert(\"addons\"); open = nil"],
        "Setup.swift": ["Task { await model.installMissing() }", "Task { await model.checkAll() }",
                        ".disabled(model.busy || model.allRequiredOK)", ".keyboardShortcut(.defaultAction)",
                        "Button(L(\"setup.retry\")) { Task { await model.installMissing() } }",
                        "if !model.failureShown { CopyDiagnosticsButton() }"],
        # merge with main 15.12: PB-207's permissions step, PB-206's relaunch safety net, PB-205's system check
        "PermissionsStep.swift": ["case .microphone: m.askMic()", "case .systemAudio: m.askSystemAudio()",
                                  "case .calendars: cal.connect()", "ScreenGrantFlow.request()", "ScreenGrantFlow.arm()",
                                  "Button(askLabel(k)) { ask(k) }", "Button(L(\"perm.openSettings\")) { open(k) }"],
        "SystemCheckView.swift": ["if !r.allOK { CopyDiagnosticsButton() }"],
        "ComponentsChecklist.swift": ["Button { install() }", "done()", ".disabled(choice.installingSelection || hasDownloads",
                                      "ComponentsChecklistAction(provider: provider, compact: compact, choice: choice, done: done)",
                                      ".disabled(installed || !allowed || submitted || (!compact && !setup.allRequiredOK))"],
    }
    for f, items in want.items():
        src = read(f)
        for a in items:
            assert a in src, (f, a)
        empties = re.findall(r"Button\([^)]*\)\s*\{\s*\}", code(f))
        assert not empties, (f, empties)


# --- acceptance 3: EN and UK fit at the minimum window size (the sizes stay; the pictures show both languages) ---

def test_window_sizes_unchanged():
    assert ".frame(width: 760, height: 680)" in read("Onboarding.swift")
    assert ".frame(width: 760, height: 680)" in read("WhatsNewWindow.swift")
    assert ".frame(width: 640, height: 640)" in read("Setup.swift")
    assert ".frame(width: 420, alignment: .leading)" in read("SignInWindow.swift")
    for f in ("Onboarding.swift", "WhatsNewWindow.swift"):
        assert "w.styleMask.remove(.resizable)" in read(f), f


def test_long_texts_wrap_or_scroll_instead_of_clipping():
    layout = code("ServiceLayout.swift")
    head = layout[layout.index("struct ServiceHead"):layout.index("struct ServiceCard")]
    assert head.count(".fixedSize(horizontal: false, vertical: true)") == 2      # the title and the line wrap
    assert "VStack(alignment: .leading, spacing: 0) { content() }" in (VOLYA / "VolyaService.swift").read_text(encoding="utf-8")   # no extra gaps
    assert ".fixedSize().frame(minWidth: 100, alignment: .trailing)" in read("ComponentsChecklist.swift")      # a long state word grows
    onb = code("Onboarding.swift")
    assert "ScrollView { content.frame(maxWidth: .infinity, alignment: .leading) }" in onb
    assert "ScrollView {\n                VStack(spacing: 10) { ForEach(items, id: \\.id) { card($0) } }" in code("WhatsNewWindow.swift")
    for k in set().union(*BEFORE.values()):
        assert k in EN and k in UK, k


# --- acceptance 4: the screenshot QA set (every style, Light and Dark, EN and UK, the windows' own sizes) ---

def test_the_pb9_shot_set():
    shots = read("SheetShotsPB9.swift")
    for piece in ('LT_SHEETSHOTS_ONLY"] == "pb9"', "for lang in [\"en\", \"uk\"]", "for style in PNStyle.allCases",
                  "for t in [\"light\", \"dark\"]", "OnboardingModel.Step.allCases", "OnboardingView(m: m, close: {})",
                  "SignInView(m: m, quit: {})", "WhatsNewView(items: all", "SetupView(model: SetupWindow.model)",
                  "pb9-components-failed", "pb9-onb-install-failed", "pb9-onb-failed","x.state = .failed", "NSSize(width: 760, height: 680)",
                  "NSSize(width: 640, height: 640)", "NSSize(width: 420,"):
        assert piece in shots, piece
    for step in ("choose", "email", "create", "password-error", "form-error", "code", "two-factor"):
        assert '("%s", ' % step in shots, step
    for k in re.findall(r'"(auth\.err\.[a-zA-Z]+)"', shots):
        assert k in EN and k in UK, k
    assert "if Self.pb9 { pb9Queue() }" in read("SheetShots.swift")
    assert "Self.r3 || Self.pb9 ? []" in read("SheetShots.swift")


def test_the_gate_run_pictures_each_pb9_scene():
    # fix round 5 (design blocker, rounds 1-5): the gate runs plain --render-sheet-shots, so the pb9 set must be in that
    # run, once per scene and rotated over styles, appearances and languages; the full 320 stay behind pb9 (L37)
    sheet = code("SheetShots.swift")
    assert "if !Self.r3 && !Self.pb9 && only.isEmpty { pb9GateQueue() }" in sheet
    # first in the queue: the last appshots-only run stopped at its time limit (RC 124), drawn PNGs stay on disk
    assert sheet.index("pb9GateQueue()") < sheet.index("for (lang, themes) in")
    shots = read("SheetShotsPB9.swift")
    # the gate run applies the demo state (all parts ok) before every scene, so each failed scene sets its own failure
    for name in ("pb9-components-failed", "pb9-onb-install-failed", "pb9-onb-failed"):
        body = shots[shots.index('"%s\\(sx)"' % name):]
        body = body[:body.index("}))")]
        assert "Self.pb9FailOnePart()" in body, name
    assert "func pb9GateQueue()" in shots
    for piece in ("ShotRotation.cover(scenes: pb9Scenes(styles[0]).count, styles: styles.count)",
                  ".prefix(ShotRotation.gateCap)", "L10n.set(lang)", "PNThemeModel.shared.style = style",
                  "pb9Scenes(style)[p.scene]", 'shoot(sc, suffix: "-" + t + (p.uk ? "-uk" : ""))'):
        assert piece in shots, piece
    core = (APP / "Sources" / "LiveTipsCore" / "ShotRotation.swift").read_text(encoding="utf-8")
    assert "public static let gateCap = 24" in core
    assert "shotRotationPB9()" in (APP / "Sources" / "CoreChecks" / "main.swift").read_text(encoding="utf-8")


# --- fix round 7 (owner session 04.12) ---

def _body(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_install_step_uses_the_shared_footer_slot():
    """Item 2: the install step's primary button ("Install N and continue", "Continue without extras") is in the same
    footer slot as Continue on the other steps, and the footer line is drawn on every step, in every style."""
    onb = code("Onboarding.swift")
    footer = _body(onb, "ServiceFooter {", "installFooter\n")
    assert "if m.step == .install {" in footer
    assert "ComponentsChecklistAction(provider: provider, choice: installChoice) { m.next() }" in footer
    assert "Button { primary() }" in footer
    # the list on the install step draws neither its own action row nor the loader
    assert "ComponentsChecklistList(provider: provider, choice: installChoice, footerAction: true)" in onb
    cl = code("ComponentsChecklist.swift")
    lst = _body(cl, "struct ComponentsChecklistList", "var requiredHead")
    assert "if !footerAction { SetupLoader(model: setup, problemBlock: true) }" in lst
    assert "if !footerAction {\n                ComponentsChecklistAction(" in lst
    # What's new keeps the list with its own action row and its own choice
    assert "@StateObject private var choice = ChecklistChoice()" in cl
    assert "ComponentsChecklist(provider: WhatsNewStore.facts.contains" in read("WhatsNewWindow.swift")
    # the footer line: no step returns an empty footer any more (the install step had EmptyView)
    line = _body(onb, "@ViewBuilder var installFooter", "var logo:")
    assert "EmptyView()" not in line and "m.step == .install" not in line
    assert 'L("onboarding.install.ready")' in line and 'L("onboarding.changeLater")' in line
    # one Spacer in the row: the action's own (the outer one only for the other steps), one summary line
    install_branch = _body(footer, "if m.step == .install {", "} else {")
    assert "Spacer()" not in install_branch
    action = _body(cl, "struct ComponentsChecklistAction", "var chosen:")
    assert action.count("Spacer()") == 1 and ".lineLimit(1)" in action
    # back on the step the choice is fresh, as when the list owned its @State
    assert "if m.step == .install { installChoice.reset() }" in onb
    assert "func reset() { picked = []; submitted = false; installingSelection = false }" in cl
    # one grid: no tighter spacing for the install step
    assert "spacing: m.step == .install ? 8 : 14" not in onb


def test_required_heading_follows_the_state():
    """Item 2, merged with PB-207 (15.12): the size and minutes heading (cl.req.head2) while a part is still ahead
    (installing, waiting, checking or failed), the plain Required heading once all is installed; no heading says
    "already installing"."""
    cl = code("ComponentsChecklist.swift")
    head = _body(cl, "var requiredHead", "var requiredCard")
    assert "anyPending: states.contains { [.installing, .waiting, .checking].contains($0) }" in head
    assert "ServiceLayoutRules.requiredHeadKey(busy: setup.busy, anyFailed: states.contains(.failed)," in head
    assert 'L("cl.req.head2", ["size":' in head and '"min": ComponentCatalog.installMinutes' in head
    assert "Text(daySentence(requiredHead)).pnLabel()" in cl and 'L("cl.req.head")' not in cl
    core = (APP / "Sources" / "LiveTipsCore" / "ServiceLayoutRules.swift").read_text(encoding="utf-8")
    assert 'busy || anyFailed || anyPending ? "cl.req.head2" : "cmp.required"' in core
    for k in ("cl.req.head2", "cmp.required"):
        assert k in EN and k in UK, k
    for t in (EN["cl.req.head2"], UK["cl.req.head2"], EN["cmp.required"], UK["cmp.required"]):
        assert "install" not in t.lower() and "встановлю" not in t.lower(), t
    assert "serviceLayoutRulesPB9()" in (APP / "Sources" / "CoreChecks" / "main.swift").read_text(encoding="utf-8")


def test_onboarding_error_is_a_banner_above_the_footer():
    """Item 3: an install error (or the loader) is a banner above the footer rule in every style, so Continue keeps its
    place; nothing of it is inside the footer."""
    onb = code("Onboarding.swift")
    stack = _body(onb, "Spacer(minLength: 0)", "installFooter\n")
    assert stack.index("footerBanner") < stack.index("ServiceFooter {")
    banner = _body(onb, "@ViewBuilder var footerBanner", "@ViewBuilder var installFooter")
    for piece in ("ServiceProblem {", "SetupLoader(model: setup, showButton: false, compact: true, problemBlock: true)",
                  "SetupLoader(model: setup, problemBlock: true)", 'L("onboarding.install.details")', "PythonInstallHint()"):
        assert piece in banner, piece
    line = _body(onb, "@ViewBuilder var installFooter", "var logo:")
    for piece in ("SetupLoader(", "ServiceProblem", "PythonInstallHint", "ProgressView"):
        assert piece not in line.split("} else if done < total")[0], piece
    # under the banner the line is the neutral one, never a second progress line
    assert "let banner = setup.busy || setup.pythonMissing || setup.steps.contains { $0.state == .failed }" in line
    assert '} else if banner {\n            \n            Text(L("onboarding.changeLater"))' in line
    # the footer itself is the same piece in every style (ServiceLayout.swift branches to Volya at the leaf)
    footer = _body(code("ServiceLayout.swift"), "struct ServiceFooter", "private var standardBody")
    assert "if t.style == .volya { volyaBody } else { standardBody }" in footer


def test_sign_in_footer_row_fits_in_every_language():
    """Item 4: "Quit Pacenote" and the two policy links never clip or squeeze into two lines (Classic, Ukrainian):
    the row falls back to the links on their own row, then one row each."""
    si = code("SignInWindow.swift")
    row = _body(si, "ViewThatFits(in: .horizontal) {", ".font(PN.Font.caption)")
    assert "HStack { legalLinks; Spacer(minLength: 12); quitButton }" in row
    assert "VStack(alignment: .leading, spacing: PN.Space.x2) { HStack(spacing: 16) { legalLinks }; quitButton }" in row
    assert "VStack(alignment: .leading, spacing: PN.Space.x2) { legalLinks; quitButton }" in row
    links = _body(si, "private var legalLinks", "private var quitButton")
    assert links.count(".fixedSize()") == 2
    assert 'Button(L("gate.quit"), action: quit).buttonStyle(.pnTertiary).fixedSize()' in si


def test_folder_step_fixture_is_neutral():
    """Item 5: the shot modes show a neutral example folder on the folder step, never the rendering Mac's path."""
    core = (APP / "Sources" / "LiveTipsCore" / "ServiceLayoutRules.swift").read_text(encoding="utf-8")
    # /Users/example: the neutral home the anonymization lint allows (tools/check_anonymized.py)
    assert 'public static let shotFolder = "/Users/example/Documents/Projects"' in core
    assert "ServiceLayoutRules.shownFolder(settings.config.workRoot, shot: ShotDemo.active)" in code("Onboarding.swift")


def test_no_user_paths_in_pb9_files():
    """Items 1 and 5: no absolute user path except the neutral example in the PB-9 sources, tests and design review."""
    files = [SRC / f for f in SCREENS] + [SRC / "SheetShotsPB9.swift", SRC / "ServiceLayout.swift",
                                          VOLYA / "VolyaService.swift",
                                          APP / "Sources" / "LiveTipsCore" / "ServiceLayoutRules.swift",
                                          ROOT / "docs" / "design" / "PB-9-design-review.md"]
    for p in files:
        for m in re.findall(r"/Users/([A-Za-z0-9._-]+)", p.read_text(encoding="utf-8")):
            assert m in ("example", "Shared"), (p.name, m)


# --- repo rules ---

def test_no_long_dash_and_american_names():
    for p in [SRC / "ServiceLayout.swift", VOLYA / "VolyaService.swift", SRC / "SheetShotsPB9.swift", Path(__file__)] + [SRC / f for f in SCREENS]:
        assert chr(0x2014) not in p.read_text(encoding="utf-8"), p
    shots = read("SheetShotsPB9.swift")
    assert "emily@example.com" in shots
    # every person in the pictured fixtures is an American example name on example.com (owner rule)
    emails = re.findall(r'"([^"\s]+@[^"\s]+)"', shots)
    assert emails
    for e in emails:
        local, domain = e.split("@")
        assert domain == "example.com" and local in ("emily", "mike"), e
