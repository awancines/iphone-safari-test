// Reads the text on a screenshot (Apple Vision) and prints it as JSON with
// each line's centre, as fractions of the image (0..1, from the top left).
import AppKit
import Vision

let url = URL(fileURLWithPath: CommandLine.arguments[1])
guard let img = NSImage(contentsOf: url) else { print("[]"); exit(0) }
var rect = CGRect(origin: .zero, size: img.size)
guard let cg = img.cgImage(forProposedRect: &rect, context: nil, hints: nil) else { print("[]"); exit(0) }
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = false
try VNImageRequestHandler(cgImage: cg).perform([req])
var out: [[String: Any]] = []
for o in req.results ?? [] {
  if let c = o.topCandidates(1).first {
    let b = o.boundingBox
    out.append(["t": c.string, "x": b.midX, "y": 1 - b.midY, "w": b.width, "h": b.height])
  }
}
let data = try JSONSerialization.data(withJSONObject: out)
print(String(data: data, encoding: .utf8)!)
