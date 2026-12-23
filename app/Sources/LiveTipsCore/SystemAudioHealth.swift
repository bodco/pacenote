import Foundation

// PB-357 rule begin (identical in LiveTipsCore/SystemAudioHealth.swift, recorder/src/audiocap.swift and app/Helpers/audiocap.swift)
/// What one 10 s health window of system audio says. 10 s at 16 kHz is 160000 frames; below 130000 is partial.
/// Only a partial window right after a full one, with no tap build in it, means frames were lost. The first window
/// after a pause or a (re)build is partial by nature (the audio starts in the middle of it). A pause wins over a
/// build: the first window of a run, which has both, is "started".
public enum SystemAudioWindow: Equatable { case silent, full, started, rebuilt, lost }
public func systemAudioWindow(frames: Int64, previousFrames: Int64, builtInWindow: Bool) -> SystemAudioWindow {
    if frames <= 0 { return .silent }
    if frames >= 130000 { return .full }
    if previousFrames <= 0 { return .started }
    if builtInWindow { return .rebuilt }
    return .lost
}
// PB-357 rule end
