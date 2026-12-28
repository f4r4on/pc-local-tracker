// Dibuja el icono de la app (el mismo que en Windows). Uso: icono <carpeta.iconset>
import AppKit
let carpeta = CommandLine.arguments[1]
for (n, archivo) in [(16, "16x16"), (32, "16x16@2x"), (32, "32x32"), (64, "32x32@2x"), (128, "128x128"), (256, "128x128@2x"),
                     (256, "256x256"), (512, "256x256@2x"), (512, "512x512"), (1024, "512x512@2x")] {
    let b = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8, samplesPerPixel: 4,
                             hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: b)
    let e = CGFloat(n) / 32
    NSColor(red: 24 / 255, green: 95 / 255, blue: 165 / 255, alpha: 1).setFill()
    NSBezierPath(roundedRect: NSRect(x: 3 * e, y: 3 * e, width: 26 * e, height: 26 * e), xRadius: 6 * e, yRadius: 6 * e).fill()
    let l = NSBezierPath()
    let puntos: [(CGFloat, CGFloat)] = [(5, 18), (10, 18), (14, 8), (19, 24), (22, 16), (27, 16)]
    for (i, p) in puntos.enumerated() {
        let q = NSPoint(x: (16 + (p.0 - 16) * 0.8) * e, y: (16 - (p.1 - 16) * 0.8) * e)
        if i == 0 { l.move(to: q) } else { l.line(to: q) }
    }
    l.lineWidth = 2.4 * e; l.lineJoinStyle = .round; l.lineCapStyle = .round
    NSColor.white.setStroke(); l.stroke()
    try! b.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(carpeta)/icon_\(archivo).png"))
}
