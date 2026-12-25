import AVFoundation
import LiveTipsCore

/// PB-358: the call side is read from the tap's buffer, also when the clock device adds inputs of its own to the
/// aggregate's input list. Synthetic lists: no audio device and no permission needed.
func systemTapBufferPB358() {
    var asbd = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM,
                                           mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
                                           mBytesPerPacket: 8, mFramesPerPacket: 1, mBytesPerFrame: 8,
                                           mChannelsPerFrame: 2, mBitsPerChannel: 32, mReserved: 0)
    guard let format = AVAudioFormat(streamDescription: &asbd) else { expect(false, "PB-358: tap format"); return }
    let frames = 512
    /// (channels, sample value) per buffer -> frames and first sample handed to the converter; nil = nothing.
    func read(_ buffers: [(Int, Float)]) -> (AVAudioFrameCount, Float)? {
        let list = AudioBufferList.allocate(maximumBuffers: buffers.count)
        defer { for b in list { b.mData?.deallocate() }; free(list.unsafeMutablePointer) }
        for (i, b) in buffers.enumerated() {
            let p = UnsafeMutablePointer<Float>.allocate(capacity: frames * b.0)
            p.initialize(repeating: b.1, count: frames * b.0)
            list[i] = AudioBuffer(mNumberChannels: UInt32(b.0), mDataByteSize: UInt32(frames * b.0 * 4), mData: p)
        }
        var got: (AVAudioFrameCount, Float)?
        withTapBuffer(UnsafePointer(list.unsafeMutablePointer), format: format) { buf in
            let data = buf.audioBufferList.pointee.mBuffers.mData!.assumingMemoryBound(to: Float.self)
            got = (buf.frameLength, data[0])
        }
        return got
    }
    let cases: [(String, [(Int, Float)])] = [
        ("the tap alone", [(2, 0.5)]),
        ("a clock device with a mono input, then the tap", [(1, 0.1), (2, 0.5)]),
        ("a clock device with a stereo input, then the tap", [(2, 0.1), (2, 0.5)]),
    ]
    for (name, buffers) in cases {
        let got = read(buffers)
        expect(got?.0 == 512 && got?.1 == 0.5, "PB-358: \(name): the call side is read, got \(String(describing: got))")
    }
    expect(read([(1, 0.1), (1, 0.1)]) == nil, "PB-358: a list without the tap's channels gives nothing, never the headset's mic")
}
