import AppKit
import Foundation
import Vision

let args = Array(CommandLine.arguments.dropFirst())
for path in args {
    let url = URL(fileURLWithPath: path)
    guard let image = NSImage(contentsOf: url),
          let cgImage = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        print("\(url.lastPathComponent)\t")
        continue
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.automaticallyDetectsLanguage = false
    request.recognitionLanguages = ["en-US"]
    request.minimumTextHeight = 0.08
    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    do {
        try handler.perform([request])
        let sorted = (request.results ?? []).sorted {
            $0.boundingBox.origin.y > $1.boundingBox.origin.y
        }
        let lines = sorted.compactMap { $0.topCandidates(1).first?.string }
        print("\(url.lastPathComponent)\t\(lines.joined(separator: " | "))")
    } catch {
        print("\(url.lastPathComponent)\t")
    }
}
