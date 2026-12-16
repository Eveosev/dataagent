// One bounded, mono PCM16 utterance on stdin. No microphone, files, network or asset downloads.
import AVFAudio
import Foundation
import Speech

@available(macOS 26.0, *)
func transcribe(_ locale: Locale, pcm: Data) async throws -> String {
    let module = DictationTranscriber(
        locale: locale, contentHints: [], transcriptionOptions: [],
        reportingOptions: [], attributeOptions: [])
    let analyzer = SpeechAnalyzer(modules: [module])
    let context = AnalysisContext()
    context.contextualStrings[.general] = ["营收", "净增", "渠道", "分组", "区域", "贡献", "增长"]
    try await analyzer.setContext(context)

    let n = AVAudioFrameCount(pcm.count / 2)
    guard let format = AVAudioFormat(
        commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: false),
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: n),
        let channel = buffer.int16ChannelData?[0]
    else { exit(2) }
    buffer.frameLength = n
    pcm.copyBytes(to: UnsafeMutableRawBufferPointer(start: channel, count: pcm.count))
    let results = Task {
        var sentence = ""
        for try await result in module.results {
            sentence += String(result.text.characters)
        }
        return sentence
    }
    let (stream, input) = AsyncStream<AnalyzerInput>.makeStream()
    input.yield(AnalyzerInput(buffer: buffer))
    input.finish()
    try await analyzer.start(inputSequence: stream)
    try await analyzer.finalizeAndFinishThroughEndOfInput()
    return try await results.value
}

if #available(macOS 26.0, *),
    let locale = await DictationTranscriber.installedLocales.first(where: { $0.identifier == "zh_CN" })
{
    if CommandLine.arguments.dropFirst() == ["--check"] {
        print("zh_CN")
    } else {
        let pcm = FileHandle.standardInput.readDataToEndOfFile()
        guard !pcm.isEmpty, pcm.count <= 640000, pcm.count.isMultiple(of: 2) else { exit(2) }
        do {
            print(try await transcribe(locale, pcm: pcm))
        } catch {
            exit(2)
        }
    }
} else {
    exit(1)
}
