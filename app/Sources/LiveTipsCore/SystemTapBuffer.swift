import AVFoundation

// PB-358 rule begin (identical in LiveTipsCore/SystemTapBuffer.swift, recorder/src/audiocap.swift and app/Helpers/audiocap.swift)
/// The tap's buffers in the input list of an aggregate whose clock device has inputs of its own (a USB headset).
/// The list then holds the device's buffers and the tap's. AVAudioPCMBuffer returns nil for such a list, and the call
/// side was lost. The order of sub-device streams and tap streams in that list is not assumed: the buffer layouts
/// (channels per buffer) are compared once per build: the aggregate's and the clock device's input-scope
/// kAudioDevicePropertyStreamConfiguration and the tap's format. The tap's range is used only when exactly one order
/// fits. When both orders fit (a stereo microphone and a stereo tap) or none does, the range is nil and nothing is
/// read: the device's microphone must never be written as the other side.
public func tapBufferLayout(channels: UInt32, interleaved: Bool) -> [UInt32] {
    interleaved ? [channels] : [UInt32](repeating: 1, count: Int(channels))
}

public func tapBufferRange(aggregate: [UInt32], device: [UInt32], tap: [UInt32]) -> Range<Int>? {
    guard !tap.isEmpty else { return nil }
    if device.isEmpty { return aggregate == tap ? 0..<tap.count : nil }
    guard aggregate.count == device.count + tap.count else { return nil }
    let after = aggregate == device + tap
    let before = aggregate == tap + device
    if after && !before { return device.count..<aggregate.count }
    if before && !after { return 0..<tap.count }
    return nil
}

/// Hands the tap's audio to body. A range over the whole list (the tap alone) passes the list through unchanged.
public func withTapBuffer(_ input: UnsafePointer<AudioBufferList>, format: AVAudioFormat, range: Range<Int>?,
                          _ body: (AVAudioPCMBuffer) -> Void) {
    let list = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
    guard let r = range, r.lowerBound >= 0, !r.isEmpty, r.upperBound <= list.count else { return }
    if r.count == list.count {
        if let buf = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil) { body(buf) }
        return
    }
    let part = AudioBufferList.allocate(maximumBuffers: r.count)
    defer { free(part.unsafeMutablePointer) }
    for (i, k) in r.enumerated() { part[i] = list[k] }
    if let buf = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: part.unsafePointer, deallocator: nil) { body(buf) }
}
// PB-358 rule end
