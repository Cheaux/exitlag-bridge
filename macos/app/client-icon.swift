// Set the generated launcher's Finder/Dock image without changing its code.
// SPDX-License-Identifier: GPL-3.0-only
import AppKit

let arguments = CommandLine.arguments
// A fresh 5.25 install has only a full-bleed 75px Windows icon. Give it
// the same transparent margins as the earlier locally extracted SVG.
if arguments.count == 3 && arguments[1] == "render" {
    let source = URL(fileURLWithPath: arguments[2])
    guard source.lastPathComponent == "client.ico",
          let image = NSImage(contentsOf: source), image.isValid,
          image.size.width > 0, image.size.height > 0 else { exit(1) }
    let icons = source.deletingLastPathComponent().appendingPathComponent("ClientIcon.iconset")
    try FileManager.default.createDirectory(at: icons, withIntermediateDirectories: false)
    for size in [16, 32, 128, 256, 512] {
        for scale in [1, 2] {
            let pixels = size * scale
            guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels,
                pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
                  let context = NSGraphicsContext(bitmapImageRep: bitmap) else { exit(1) }
            let side = CGFloat(pixels)
            let factor = side * 0.75 / max(image.size.width, image.size.height)
            let w = factor * image.size.width, h = factor * image.size.height
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = context
            context.cgContext.clear(CGRect(x: 0, y: 0, width: side, height: side))
            context.imageInterpolation = .high
            image.draw(in: NSRect(x: (side-w)/2, y: (side-h)/2, width: w, height: h),
                       from: .zero, operation: .sourceOver, fraction: 1)
            NSGraphicsContext.restoreGraphicsState()
            let suffix = scale == 2 ? "@2x" : ""
            let name = "icon_\(size)x\(size)\(suffix).png"
            guard let png = bitmap.representation(using: .png, properties: [:]) else { exit(1) }
            try png.write(to: icons.appendingPathComponent(name), options: .withoutOverwriting)
        }
    }
    exit(0)
}
guard arguments.count == 3, ["clear", "apply"].contains(arguments[1]) else { exit(2) }
let app = URL(fileURLWithPath: arguments[2], isDirectory: true)
let marker = app.appendingPathComponent("Contents/Resources/.exitlag-bridge-client")
guard app.lastPathComponent == "ExitLag.app",
      (try? String(contentsOf: marker, encoding: .utf8)) == "exitlag-bridge\n" else { exit(2) }
var image: NSImage?
if arguments[1] == "apply" {
    image = NSImage(contentsOf: app.appendingPathComponent("Contents/Resources/ClientIcon.icns"))
    guard image != nil else { exit(1) }
}
guard NSWorkspace.shared.setIcon(image, forFile: app.path, options: []) else { exit(1) }
