import AVFoundation
import LiveTipsCore

/// PB-358: the call side is read from the tap's buffers, also when the clock device adds inputs of its own to the
/// aggregate's input list, in either order. Synthetic lists: no audio device and no permission needed.
func systemTapBufferPB358() {
    // Where the tap sits: decided from the layouts, never from position alone.
    let tap2 = tapBufferLayout(channels: 2, interleaved: true)
    expect(tap2 == [2], "PB-358: an interleaved stereo tap is one buffer of 2 channels")
    expect(tapBufferLayout(channels: 2, interleaved: false) == [1, 1], "PB-358: a non-interleaved tap is one buffer per channel")
    let ranges: [(String, [UInt32], [UInt32], [UInt32], Range<Int>?)] = [
        ("the tap alone", [2], [], tap2, 0..<1),
        ("a mono mic, then the tap", [1, 2], [1], tap2, 1..<2),
        ("the tap, then a mono mic", [2, 1], [1], tap2, 0..<1),
        ("a stereo and a mono stream, then the tap", [2, 1, 2], [2, 1], tap2, 2..<3),
        ("the tap, then a stereo and a mono stream", [2, 2, 1], [2, 1], tap2, 0..<1),
        ("a non-interleaved tap after a 4-channel mic", [4, 1, 1], [4], [1, 1], 1..<3),
        ("a stereo mic and a stereo tap: either order fits", [2, 2], [2], tap2, nil),
        ("a list that matches neither order", [1, 1], [1], tap2, nil),
        ("a list without the tap yet", [1], [1], tap2, nil),
        ("a stereo mic shows one stream: it could be the mic", [2], [2], tap2, nil),
        ("a mono mic and only one stereo stream", [2], [1], tap2, nil),
    ]
    for (name, agg, dev, tap, want) in ranges {
        let got = tapBufferRange(aggregate: agg, device: dev, tap: tap)
        expect(got == want, "PB-358: \(name): want \(String(describing: want)), got \(String(describing: got))")
    }

    var asbd = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM,
                                           mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
                                           mBytesPerPacket: 8, mFramesPerPacket: 1, mBytesPerFrame: 8,
                                           mChannelsPerFrame: 2, mBitsPerChannel: 32, mReserved: 0)
    guard let format = AVAudioFormat(streamDescription: &asbd) else { expect(false, "PB-358: tap format"); return }
    let frames = 512
    /// (channels, sample value) per buffer -> frames and first sample handed to the converter; nil = nothing.
    func read(_ buffers: [(Int, Float)], _ range: Range<Int>?) -> (AVAudioFrameCount, Float)? {
        let list = AudioBufferList.allocate(maximumBuffers: buffers.count)
        defer { for b in list { b.mData?.deallocate() }; free(list.unsafeMutablePointer) }
        for (i, b) in buffers.enumerated() {
            let p = UnsafeMutablePointer<Float>.allocate(capacity: frames * b.0)
            p.initialize(repeating: b.1, count: frames * b.0)
            list[i] = AudioBuffer(mNumberChannels: UInt32(b.0), mDataByteSize: UInt32(frames * b.0 * 4), mData: p)
        }
        var got: (AVAudioFrameCount, Float)?
        withTapBuffer(UnsafePointer(list.unsafeMutablePointer), format: format, range: range) { buf in
            let data = buf.audioBufferList.pointee.mBuffers.mData!.assumingMemoryBound(to: Float.self)
            got = (buf.frameLength, data[0])
        }
        return got
    }
    func layout(_ b: [(Int, Float)]) -> [UInt32] { b.map { UInt32($0.0) } }
    // The tap's samples are 0.5, a microphone's 0.1: a read of 0.1 would write the user's voice as the other side.
    let lists: [(String, [(Int, Float)], [(Int, Float)])] = [
        ("the tap alone", [(2, 0.5)], []),
        ("a mono mic, then the tap", [(1, 0.1), (2, 0.5)], [(1, 0.1)]),
        ("the tap, then a mono mic", [(2, 0.5), (1, 0.1)], [(1, 0.1)]),
        ("a stereo and a mono stream, then the tap", [(2, 0.1), (1, 0.1), (2, 0.5)], [(2, 0.1), (1, 0.1)]),
        ("the tap, then a stereo and a mono stream", [(2, 0.5), (2, 0.1), (1, 0.1)], [(2, 0.1), (1, 0.1)]),
    ]
    for (name, buffers, device) in lists {
        let range = tapBufferRange(aggregate: layout(buffers), device: layout(device), tap: tap2)
        let got = read(buffers, range)
        expect(got?.0 == 512 && got?.1 == 0.5, "PB-358: \(name): the call side is read, got \(String(describing: got))")
    }
    for (name, buffers) in [("a stereo mic before the tap", [(2, 0.1), (2, 0.5)]),
                            ("a stereo mic after the tap", [(2, 0.5), (2, 0.1)])] as [(String, [(Int, Float)])] {
        let range = tapBufferRange(aggregate: layout(buffers), device: [2], tap: tap2)
        expect(read(buffers, range) == nil, "PB-358: \(name): the order is not clear, nothing is read, never the mic")
    }
    expect(read([(1, 0.1), (2, 0.5)], 1..<3) == nil, "PB-358: a range past the list reads nothing")
}
