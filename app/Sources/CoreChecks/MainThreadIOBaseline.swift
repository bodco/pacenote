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
    ]

    /// Reads and writes moved off the main thread in this task; reached from no main-thread code of the six surfaces.
    static let goneSinks: [String] = [
        // the call page's Drive copy of the transcript (review round 7, finding 1)
        "DriveRecordings.syncTranscript", "DriveTranscript.source", "DriveTranscriptMeta.load",
        // the call page's server sync (finding 1)
        "CallSyncService.push", "CallSyncService.projectID", "CallSyncService.forgetProject", "CallConsent.read",
        // Show tips and the Transcribe export (finding 2)
        "TranscribeModel.saveMarkdown", "TranscribeModel.saveWord",
        // timers and Home
        "CallHistory.persist", "UpNext.persist", "AIRoute.readFromDisk", "LocalLLM.downloaded", "SpendDays.load",
        "AfterCall.peopleOffMain",
        // reached from the tips window's and Home's ticks through a server call (a renewed sign-in, a Notion refresh)
        "NotionTasks.saveCache", "EntitlementsStore.loadCache", "EntitlementsStore.save", "EntitlementsStore.signedOut",
        "CompanyPlaybookSync.signedOut",
    ]

    /// Still on the main thread: actions behind a click (start a call, save, edit a list), one-off transitions and
    /// helpers on those paths. AC 1 is not closed while this list is not empty; it may only shrink.
    /// Recorded 2026-12-02 with `swift run CoreChecks --pb164-list` (186 functions under 271 roots).
    static let remainingSinks: Set<String> = [
        "AIRoute.noteSwitch", "AIRoute.switchedTo", "AIRoute.write", "AIUsageProbe.tick", "AnswerCards.add",
        "AppConfig.load", "AppConfig.save", "AppDelegate.takePendingCallLink", "AppDelegate.unmuteMic",
        "AppDelegate.updateCoreIfNeeded", "AppFolderMover.move", "CRMCallLogger.log", "CRMLink.save",
        "CRMLinkCarry.carry", "CRMLinkCarry.stored", "CRMSyncLog.read", "CRMSyncLog.save",
        "CRMTaskFlow.saveCache", "CRMTasks.callLink", "CallBriefSignal.sheet", "CallEngine.adoptLatePrep",
        "CallEngine.adoptPrep", "CallEngine.begin", "CallEngine.callMoved", "CallEngine.continueAtLaunch",
        "CallEngine.continueCall", "CallEngine.ensureAudioHelper", "CallEngine.makeMeetingNotes",
        "CallEngine.offerEnds", "CallEngine.pumpJudge", "CallEngine.recorderEnded",
        "CallEngine.rememberLastCall", "CallEngine.restoreLastCall", "CallEngine.retryNotionFills",
        "CallEngine.rewriteCallNotes", "CallEngine.runSteps", "CallEngine.saveResumable",
        "CallEngine.sheetPreset", "CallEngine.startSidecar", "CallEngine.stop", "CallEngine.verifyCore",
        "CallEngine.writeCallNotes", "CallEngine.writeQuality", "CallEngine.writeToNotionNow",
        "CallEngine.writeTranslateConfig", "CallHistory.init", "CallHistory.renamedTitle",
        "CallHistory.scanDisk", "CallLanguage.loadMeta", "CallLanguage.readSidecar",
        "CallLanguage.writeSidecar", "CallLayout.files", "CallLists.read", "CallLists.situations",
        "CallMigration.liveFolders", "CallNotes.meeting", "CallOutcome.readSituation",
        "CallPageEdit.appendLine", "CallPageEdit.lastSituation", "CallPageEdit.tipsFile",
        "CallQualityEvents.recentFiles", "CallQualityEvents.sendOnce", "CallRecorder.open",
        "CallRecorder.record", "CallSeriesStore.people", "CommitmentRegister.append",
        "CommitmentRegister.readEvents", "CompanyPlaybook.manifest", "CompanyPlaybook.prune",
        "CompanyPlaybook.save", "CompanyPlaybook.sync", "CustomBlockLibrary.load", "CustomBlockLibrary.save",
        "DeckReader.exportWithKeynote", "DeckReader.read", "DeckReader.readPDF", "DiskSpace.free",
        "DriveRecordings.send", "DriveRecordings.upload", "Economy.isOn", "EditLog.add", "EditLog.all",
        "EngineStatus.load", "EvidenceLists.mirrorIDs", "EvidenceLists.pageID", "EvidenceService.callEnded",
        "EvidenceService.callStarted", "EvidenceService.cleanCallActive", "EvidenceService.loadRequests",
        "EvidenceService.preview", "EvidenceService.refreshNotionRevoked", "EvidenceService.refreshStatus",
        "EvidenceService.resendPending", "EvidenceService.saveRequests", "EvidenceService.sheetFinished",
        "EvidenceService.webDirs", "EvidenceService.writeTrackerSnapshot", "FileHandle.forAppending",
        "FollowUpModel.revise", "FollowUpModel.write", "FollowUpWindow.language", "Freshness.writeSnapshot",
        "GoogleClientConfig.load", "GoogleDriveCopy.existing", "GoogleDriveCopy.sweep",
        "GooglePickerConfig.load", "GoogleService.readLinks", "IndexService.tick", "LivePrep.prepFinished",
        "LivePrep.start", "LocalAIService.apply", "LocalAIService.start", "LocalAIService.writeCoreConfig",
        "LocalAIService.writeLauncher", "LogFile.append", "MeetAfterCall.apply", "MeetingLauncher.environment",
        "MeetingLauncher.save", "MeetingSheetIO.save", "NotionCallLinks.all", "NotionTargets.configText",
        "NotionTargets.projectArgs", "PrepBench.tick", "PrepRunner.claudeVersionProblem",
        "PrepRunner.contextManifest", "PrepRunner.keepRun", "PrepRunner.ledger", "PrepRunner.salesPrompt",
        "PrepRunner.skillDir", "PrepRunner.start", "PrepRunner.verifySummary", "ProjectRegistry.load",
        "ProjectRegistry.save", "PromptAdditions.load", "PromptAdditions.readStamps",
        "PromptAdditions.writeStamps", "PrompterController.attachDeckLive", "PrompterController.handle",
        "PrompterController.handleAction", "PrompterController.pushThumbs", "PrompterController.startClicked",
        "PrompterController.updatePreparedCard", "Queue.seal", "RecordingMeta.load", "RecordingMeta.update",
        "RehearsalWindow.save", "ResumableCall.isContinued", "ResumableCall.load",
        "ResumableCall.recordedPageID", "ResumableCall.save", "ResumedRebuild.load", "ResumedRebuild.save",
        "SalesFile.save", "SeriesMemory.forgetAll", "SeriesMemory.init", "SeriesMemory.remember",
        "SeriesMemory.setTarget", "SetupModel.run", "SheetCLI.writeRequest", "SheetDraft.addResearched",
        "SheetExportView.run", "SheetJob.control", "SheetJob.sync", "SheetOpen.source", "SheetRunner.run",
        "SheetRunner.start", "SheetSeriesMemory.readDisk", "SiteResearchSession.loadPlan",
        "StartCallModel.agenda", "StartCallModel.findExistingPrepOnDisk", "StartCallModel.isDir",
        "StartCallModel.participantsWithPrevious", "StartCallModel.prepFitsOnDisk", "TalkFiles.load",
        "TalkFiles.save", "TalkModel.load", "TalkWindow.available", "Telemetry.batch", "TelemetrySender.load",
        "TelemetrySender.save", "TranscribeModel.decode", "UpNext.load", "UpNext.writeFile", "Zip.stored",
        "appendLine", "prompterArgs",
    ]

    /// Main-thread functions of the six surfaces that still reach one of `remainingSinks`.
    static let maxRoots = 271
}
