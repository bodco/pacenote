import AVFoundation

// PB-358 rule begin (identical in LiveTipsCore/SystemTapBuffer.swift, recorder/src/audiocap.swift and app/Helpers/audiocap.swift)
/// The tap's audio in one input list of the aggregate. A clock device with inputs of its own (a USB headset) puts its
/// buffers in the same list, before the tap's; AVAudioPCMBuffer returns nil for such a list and the call side was lost.
/// Takes the last buffer with the tap's channel count. A list with only the tap goes through unchanged.
public func withTapBuffer(_ input: UnsafePointer<AudioBufferList>, format: AVAudioFormat, _ body: (AVAudioPCMBuffer) -> Void) {
    let list = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
    if list.count <= 1 || !format.isInterleaved {
        if let buf = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil) { body(buf) }
        return
    }
    guard let tap = list.last(where: { $0.mNumberChannels == format.channelCount }) else { return }
    var one = AudioBufferList(mNumberBuffers: 1, mBuffers: tap)
    withUnsafePointer(to: &one) { p in
        if let buf = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: p, deallocator: nil) { body(buf) }
    }
}
// PB-358 rule end
