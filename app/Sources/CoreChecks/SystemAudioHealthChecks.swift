import Foundation
import LiveTipsCore

/// PB-357: the system audio warning fires only on lost frames. The first partial window after a pause or a tap
/// build is not a warning (research PB-351: all six warnings were partial first windows).
func systemAudioHealthPB357() {
    for frames: Int64 in [63824, 41978, 94544, 12282, 62800, 71504] {
        expect(systemAudioWindow(frames: frames, previousFrames: 0, builtInWindow: false) == .started,
               "PB-357: \(frames) frames after a window with no frames is a start, not a warning")
        expect(systemAudioWindow(frames: frames, previousFrames: 160000, builtInWindow: true) == .rebuilt,
               "PB-357: \(frames) frames in a window with a tap build is not a warning")
    }
    expect(systemAudioWindow(frames: 63824, previousFrames: 0, builtInWindow: true) == .started,
           "PB-357: the first window of a run (a pause and a build together) is a start")
    expect(systemAudioWindow(frames: 80000, previousFrames: 80000, builtInWindow: false) == .lost,
           "PB-357: two windows in a row at 50% warn")
    expect(systemAudioWindow(frames: 80000, previousFrames: 160000, builtInWindow: false) == .lost,
           "PB-357: a partial window after a full one warns")
    expect(systemAudioWindow(frames: 160000, previousFrames: 0, builtInWindow: false) == .full, "PB-357: a full window is quiet")
    expect(systemAudioWindow(frames: 129999, previousFrames: 160000, builtInWindow: false) == .lost, "PB-357: just under 130000 warns")
    expect(systemAudioWindow(frames: 130000, previousFrames: 160000, builtInWindow: false) == .full, "PB-357: 130000 is full")
    expect(systemAudioWindow(frames: 0, previousFrames: 160000, builtInWindow: false) == .silent, "PB-357: no frames is silence, not a warning")
}
