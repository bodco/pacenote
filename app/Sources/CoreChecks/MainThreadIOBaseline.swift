import Foundation

/// PB-164 (fix round 7): what the call-graph guard (MainThreadCallGraph) holds the app to.
enum MainThreadIOBaseline {
    /// Roots named by the task (timers, Home's tick, the Transcribe window) and by the review (Show tips, the
    /// Transcribe export): no file access on the main thread through any helper.
    static let cleanRoots: [String] = [
        "AppDelegate.showTips", "AppDelegate.warnIfNoAudio", "AppDelegate.pushTips",
        "PrompterController.tick", "PrompterController.afterTick", "PrompterController.pushAfter",
        "HomeView.tick", "WeekStats.body",
        "TranscribeView.input", "TranscribeModel.saveMarkdown", "TranscribeModel.saveWord", "TranscribeModel.writeExport",
        "UpNext.pruneHeld", "AheadCall.list", "UpNext.isLive", "UpNext.visible", "UpNext.prepState",
        "DayModel.load",
    ]

    /// Review round 8, finding 1: a call start (every start point goes through launchAsync). Its main-thread steps reach no
    /// file access through any helper; the walk stops only at `startLater`.
    static let startRoots: [String] = [
        "AppDelegate.launchAsync", "AppDelegate.launchGate", "AppDelegate.launchReadiness", "AppDelegate.launchCommit",
        "CallEngine.beginOpen", "CallEngine.beginCommit", "MenuBarPanel.start",
    ]
    /// What runs after the start, not in it, each with its own check or entry: the status poll's tick (once a second
    /// while the recorder runs, the status read is off the main thread; the end of the call is handled there) and the
    /// after-call add an ended Continue offer still held (at most once per call).
    /// Round 11 (review finding 5): the poll's once-a-second tick is no longer here; it is a clean root (`periodicRoots`).
    /// Only its two steps that run once per call are: the first recording's steps (`pollStartSteps`, behind its flags) and
    /// the end of the recorder (`pollEnded`, after the timer is invalidated). `IndexService.holdReleased` runs when the
    /// last hold reason ends; a call start adds a reason and never gets there (CoreChecks `indexHoldNeverReleasesOnStart`).
    /// `CallReassignService.afterMove` runs once when a call's files have finished moving to another project (the PM
    /// changed the project; the move itself is on the reassign queue).
    static let startLater: Set<String> = ["CallEngine.pollStartSteps", "CallEngine.pollEnded", "NotionAutoAdd.afterCall",
                                          "IndexService.holdReleased", "CallReassignService.afterMove"]
    /// Round 11 (owner 03.12: "stall: main thread busy 3.3-3.8 s" again and again while the project memory index ran):
    /// what runs on the main thread on its own, on a timer or a poll's answer. None of it may touch a file or wait for
    /// other work (a semaphore, `queue.sync`, a process, `Thread.sleep`): under load each wait is seconds.
    static let periodicRoots: [String] = [
        "AppDelegate.refresh", "AppDelegate.fillPanel", "CallEngine.pollTick", "HomeView.tick",
        "PrompterController.tick", "PrompterController.afterTick", "TranscribeModel.runLines",
        "IndexService.tick", "IndexService.applyHold", "IndexService.configure", "IndexService.pause", "IndexService.resume",
        "UpNext.visible", "AheadCall.list",
    ]
    /// Review round 10: the main thread's config and projects read when nothing is cached yet (once, at launch) or no
    /// refresher runs (CoreChecks, the command line modes). With the app's refresher on, a main-thread load is a memory
    /// read; `mainThreadFileIOPB164` checks that at run time (a warm cache never reaches these).
    static let coldReads: Set<String> = ["AppConfig.mainRead", "ProjectRegistry.mainRead"]
    /// The menu bar panel's fill on its timer: clean with the same cut (an ended Continue offer's held add runs once).
    static let panelRoots: [String] = ["AppDelegate.fillPanel"]

    /// Reads and writes moved off the main thread in this task; reached from no main-thread code of the six surfaces.
    static let goneSinks: [String] = [
        // the call page's Drive copy of the transcript (review round 7, finding 1)
        "DriveRecordings.syncTranscript", "DriveTranscript.source", "DriveTranscriptMeta.load",
        // the call page's server sync (finding 1)
        "CallSyncService.push", "CallSyncService.projectID", "CallSyncService.forgetProject", "CallConsent.read",
        // Show tips and the Transcribe export (finding 2)
        "TranscribeModel.saveMarkdown", "TranscribeModel.saveWord", "StartCallModel.agenda",
        // timers and Home
        "CallHistory.persist", "UpNext.persist", "AIRoute.readFromDisk", "LocalLLM.downloaded", "SpendDays.load",
        "AfterCall.peopleOffMain",
        // reached from the tips window's and Home's ticks through a server call (a renewed sign-in, a Notion refresh)
        "NotionTasks.saveCache", "EntitlementsStore.loadCache", "EntitlementsStore.save", "EntitlementsStore.signedOut",
        "CompanyPlaybookSync.signedOut",
        // review round 8: the Drive upload's state and pieces, the call start's people, series memory, meeting launches
        "DriveRecordings.send", "DriveRecordings.upload", "CallSeriesStore.people", "StartCallModel.previousPeople",
        "SeriesMemory.remember", "SeriesMemory.setTarget", "SeriesMemory.forgetAll", "MeetingLauncher.save",
    ]

    /// Still on the main thread: actions behind a click (start a call, save, edit a list), one-off transitions and
    /// helpers on those paths. AC 1 is not closed while this list is not empty; it may only shrink.
    /// Recorded 2026-12-02 with `swift run CoreChecks --pb164-list` (186 functions under 271 roots); round 8: 180 under 265 (RecordingMeta.updateExisting is the renamed reassign write).
    static let remainingSinks: Set<String> = [
        "AIRoute.noteSwitch", "AIRoute.switchedTo", "AIRoute.write", "AIUsageProbe.tick", "AnswerCards.add",
        "AppConfig.save", "AppDelegate.takePendingCallLink", "AppDelegate.unmuteMic",
        "AppDelegate.updateCoreIfNeeded", "AppFolderMover.move", "CRMCallLogger.log", "CRMLink.save",
        "CRMLinkCarry.carry", "CRMLinkCarry.stored", "CRMSyncLog.read", "CRMSyncLog.save", "CRMTaskFlow.saveCache",
        "CRMTasks.callLink", "CallBriefSignal.sheet", "CallEngine.adoptLatePrep", "CallEngine.adoptPrep",
        "CallEngine.callMoved", "CallEngine.continueAtLaunch", "CallEngine.continueCall",
        "CallEngine.ensureAudioHelper", "CallEngine.makeMeetingNotes", "CallEngine.offerEnds",
        "CallEngine.prepareStart", "CallEngine.pumpJudge", "CallEngine.recorderEnded", "CallEngine.rememberLastCall",
        "CallEngine.restoreLastCall", "CallEngine.retryNotionFills", "CallEngine.rewriteCallNotes",
        "CallEngine.runSteps", "CallEngine.saveResumable", "CallEngine.sheetPreset", "CallEngine.startSidecar",
        "CallEngine.verifyCore", "CallEngine.writeCallNotes", "CallEngine.writeQuality",
        "CallEngine.writeToNotionNow", "CallEngine.writeTranslateConfig", "CallHistory.init",
        "CallHistory.renamedTitle", "CallHistory.scanDisk", "CallLanguage.loadMeta", "CallLanguage.readSidecar",
        "CallLanguage.writeSidecar", "CallLayout.files", "CallLists.read", "CallLists.situations",
        "CallMigration.liveFolders", "CallNotes.meeting", "CallOutcome.readSituation", "CallPageEdit.appendLine",
        "CallPageEdit.lastSituation", "CallPageEdit.tipsFile", "CallQualityEvents.recentFiles",
        "CallQualityEvents.sendOnce", "CallRecorder.open", "CallRecorder.record", "CommitmentRegister.append",
        "CommitmentRegister.readEvents",
        "CustomBlockLibrary.load", "CustomBlockLibrary.save", "DayModel.init", "DeckReader.exportWithKeynote",
        "DeckReader.read", "DeckReader.readPDF", "DiskSpace.free", "Economy.isOn", "EditLog.add", "EditLog.all",
        "EngineStatus.load", "EvidenceService.callEnded",
        "EvidenceService.callStarted", "EvidenceService.cleanCallActive", "EvidenceService.loadRequests",
        "EvidenceService.preview", "EvidenceService.refreshStatus",
        "EvidenceService.resendPending", "EvidenceService.saveRequests", "EvidenceService.sheetFinished",
        "EvidenceService.writeTrackerSnapshot", "FileHandle.forAppending",
        "FollowUpModel.revise", "FollowUpModel.write", "FollowUpWindow.language", "Freshness.writeSnapshot",
        "GoogleClientConfig.load", "GoogleDriveCopy.existing", "GoogleDriveCopy.sweep", "GooglePickerConfig.load",
        "GoogleService.readLinks", "LivePrep.prepFinished",
        "LocalAIService.apply", "LocalAIService.start", "LocalAIService.writeCoreConfig",
        "LocalAIService.writeLauncher", "LogFile.append", "MeetingLauncher.readEnvironment",
        "MeetingSheetIO.save", "NotionCallLinks.all", "NotionTargets.configText", "NotionTargets.projectArgs",
        "PrepBench.tick", "PrepRunner.claudeVersionProblem", "PrepRunner.contextManifest", "PrepRunner.keepRun",
        "PrepRunner.ledger", "PrepRunner.salesPrompt", "PrepRunner.skillDir", "PrepRunner.start",
        "PrepRunner.verifySummary", "ProjectRegistry.save", "PromptAdditions.load",
        "PromptAdditions.readStamps", "PromptAdditions.writeStamps", "PrompterController.attachDeckLive",
        "PrompterController.handle", "PrompterController.handleAction", "PrompterController.pushThumbs",
        "PrompterController.startClicked", "PrompterController.updatePreparedCard", "Queue.seal", "RecordingMeta.load",
        "RecordingMeta.update", "RecordingMeta.updateExisting", "RehearsalWindow.save", "ResumableCall.isContinued", "ResumableCall.load",
        "ResumableCall.recordedPageID", "ResumableCall.save", "ResumedRebuild.load", "ResumedRebuild.save",
        "SalesFile.save", "SeriesMemory.init", "SetupModel.run", "SheetCLI.writeRequest", "SheetDraft.addResearched",
        "SheetExportView.run", "SheetJob.control", "SheetJob.sync", "SheetOpen.source", "SheetRunner.run",
        "SheetRunner.start", "SheetSeriesMemory.readDisk", "SiteResearchSession.loadPlan",
        "StartCallModel.findExistingPrepOnDisk", "StartCallModel.isDir", "StartCallModel.prepFitsOnDisk",
        "TalkFiles.load", "TalkFiles.save", "TalkModel.load", "TalkWindow.available", "Telemetry.batch",
        "TelemetrySender.load", "TelemetrySender.save", "TranscribeModel.decode", "UpNext.load", "UpNext.writeFile",
        "Zip.stored", "appendLine", "prompterArgs",
    ]

    /// Main-thread functions of the six surfaces that still reach one of `remainingSinks` (or `foundRound10`, or
    /// `fromMain70e60c6`). Round 11: 272 after the merge of main 70e60c6 (one more launch root through its new code).
    /// 273 with PB-208: the Prepare brief "Create a project" button makes the default projects folder once, behind a click.
    /// 274 with PB-206 QA F1: Quit (app menu, menu bar panel button) clears the Screen Recording marker first.
    /// 303 with Daybook: the guard now reads the `Daybook/` and `Volya/` folders too (it saw only the top folder before) and
    /// the Day screens are a surface. The older surfaces went from 274 to 271 (the Google client file is read off the main
    /// thread); the 32 of the Day screens are clicks, the same helpers as the older screens use, and `DayModel.init`, which
    /// reads two small files of the PM's choices once. Its load, which runs on its own, is a clean root.
    /// 318 with the rest of Daybook (2026-12-23), read path by path: `DayConsoleMore.body` and `HomeView.dayRailColumn`
    /// (clicks of the side menu), ten of the past call's page (`CallPageView.day*`: nine clicks and a save while the
    /// Sales section is edited), `FollowUpView.dayBody` (Rewrite), and `SettingsView.dayBody` and
    /// `ProjectWizardView.dayBody`, which call the panes of the older bodies (see `daybookSettings`).
    /// 316 with PB-379: the Daybook call page's grouped three-dot menu (`CallPageView.dayMoreItems` and its rows) reads the
    /// same helpers as `barMenu` (the sync state of the call, the CRM link) while it is built, and `barMenu` stays for the
    /// other styles. No new file access: the sinks are the ones `barMenu` already reaches.
    /// 315 with 0.36.1: the Company playbook sync and clean-up run off the main thread (`CompanyPlaybookSync.syncAll`).
    /// 316 with PB-430 (part 2): `SheetDraft.checkAgain`, the preparation form's checks run again after Install components
    /// or when Get ready brings the open form forward. No new file access: it calls `checkSources`, `checkSize` and
    /// `loadCandidates`, which already reach the same sinks (`GoogleDriveCopy.existing` through `SheetDraft.request`).
    static let maxRoots = 316

    /// 2026-12-23: old code of Settings and the project wizard that the guard sees for the first time, because their
    /// Daybook bodies are in the `Daybook/` surface. Clicks: the usage preview, Show log, Add sample, Import configs, Scan,
    /// Reindex now, Create project. `SpendLedger.monthSpent` and `AnswerCards.count` run in the background (`DiskValue`),
    /// which the graph cannot see. One is not a click itself: `TelemetrySender.tick` runs once, 1 s after a click on the
    /// usage switch. Same rule as `remainingSinks`: only shrinks.
    static let daybookSettings: Set<String> = [
        "AnswerCards.count", "ProjectConfigImporter.importFolder", "ProjectWizardModel.newFolder", "SampleProjectMaker.make",
        "SettingsView.generalForm", "SpendLedger.monthSpent", "TelemetrySender.preview", "WorkspaceScanner.callFolder",
        "WorkspaceScanner.projectDirs", "WorkspaceScanner.scanFolders",
    ]

    /// Round 11: main-thread file access that came with the merge of main 70e60c6 (PB-165 store size, PB-167 built-in
    /// mirror, the engine version check). Reached at launch, behind a click (End call, Check for updates, Export
    /// diagnostics) and when a project memory pass starts or reports (EvidenceService.drain after a hold ends, its own
    /// 600 s timer); not from the menu bar refresh, the call's poll or the Home and tips window ticks (`periodicRoots`
    /// is clean with `IndexService.holdReleased` cut). Recorded with `--pb164-list`; only shrinks.
    static let fromMain70e60c6: Set<String> = [
        "EvidenceService.checkSize", "NotionMirrorService.hasBuiltin", "NotionMirrorService.readJSON",
        "NotionMirrorService.writeJSON", "SetupModel.checkEngineVersion",
    ]

    /// Review round 10: what the guard sees once it follows computed property reads and counts `stat(`. These were
    /// always there and are all behind a click, at launch or at quit (Check for updates, End call, Continue, quit, the
    /// sign-in route), never on a timer, Home's tick, the menu bar fill or a call start (those roots are clean, checked
    /// above). Recorded 2026-12-02 with `swift run CoreChecks --pb164-list`; same rule as `remainingSinks`: only shrinks.
    /// `AppConfig.load` and `ProjectRegistry.load` left the remaining list in the same round: on the main thread they
    /// are memory reads now (`mainServesCache`). maxRoots went from 265 to 279 for the same reason (click and launch
    /// roots that reach these through a property). `FileStamp.probe` is used only by the config and projects load and
    /// save (2026-12-02 grep); on the main thread it is reached only through a save after a click.
    /// PB-264 took `LocalLLM.appPath`, `.install`, `.onDisk` and `.sizeOnDisk` off this list, but they were not moved off
    /// the main thread: they are still behind the Components Install click. The graph stopped reaching them because
    /// `UpdateService.callIsLive` became a memory read, so `UpdateService.install` no longer touches a file, and a call
    /// `x.install(` on an unknown receiver counts only when every `install` does.
    static let foundRound10: Set<String> = [
        "AppLog.runtimeExtra", "CallEngine.baseMissing", "EvidenceService.callActiveNow", "FileStamp.probe",
        "LocalAIService.modelInstalled",
        "Queue.batches", "WhatsNewStore.items",
    ]

    /// PB-206 (0.32.0 S3): one-off launch work, never on a timer, a tick, the menu bar fill or a call start.
    /// `ScreenGrantFlow.consumeAtLaunch` reads and removes one small marker file once per launch, before the onboarding
    /// opens (it decides the step, so it cannot wait for a background read). `MoveToApplications.move` runs only after
    /// the person clicks Move in the first-start question; the copy itself runs off the main thread, and only fileExists on
    /// the destination, the Trash of an old copy, the final rename and the removal of its own partial copy on failure
    /// are on the main thread. `ScreenGrantFlow.disarm` (QA F1, now also behind Quit; the graph sees the panel's Quit
    /// button closure as `MenuBarPanel.body`) touches the disk only when this run armed the marker (its `armed` guard
    /// returns first otherwise, so the onboarding step change and the permission refresh stay memory-only), and then
    /// removes that one small file; at Quit it must finish before the process exits, so it cannot move to a background
    /// queue. Same rule as `remainingSinks`: only shrinks.
    static let launchPB206: Set<String> = ["MoveToApplications.move", "ScreenGrantFlow.consumeAtLaunch", "ScreenGrantFlow.disarm"]
}
