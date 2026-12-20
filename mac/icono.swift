import AppKit
// Icono de Cuanta: cuadrado negro, cruce del cursor con su etiqueta de precio (mismo trazo que la marca de la barra).
let dir = CommandLine.arguments[1]
for (n, s) in [("16",16),("32",32),("128",128),("256",256),("512",512),("1024",1024)] {
    let S = CGFloat(s)
    let img = NSImage(size: NSSize(width: s, height: s))
    img.lockFocus()
    let fondo = NSRect(x: 0, y: 0, width: S, height: S).insetBy(dx: S * 0.09, dy: S * 0.09)
    NSColor.black.setFill()
    NSBezierPath(roundedRect: fondo, xRadius: S * 0.18, yRadius: S * 0.18).fill()
    NSColor(white: 0.22, alpha: 1).setStroke()
    let borde = NSBezierPath(roundedRect: fondo.insetBy(dx: 0.5, dy: 0.5), xRadius: S * 0.18, yRadius: S * 0.18); borde.lineWidth = max(1, S * 0.004); borde.stroke()
    // marca: 20 unidades centradas en 46 % del lado
    let u = S * 0.50 / 20, o = (S - 20 * u) / 2
    func R(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect { NSRect(x: o + x * u, y: o + (20 - y - h) * u, width: w * u, height: h * u) }
    NSColor.white.setStroke(); NSColor.white.setFill()
    NSBezierPath(rect: R(5.25, 0, 1.5, 20)).fill()
    NSBezierPath(rect: R(0, 11.25, 12, 1.5)).fill()
    NSBezierPath(rect: R(12, 8.5, 8, 7)).fill()
    img.unlockFocus()
    let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
    let png = rep.representation(using: .png, properties: [:])!
    try! png.write(to: URL(fileURLWithPath: "\(dir)/icon_\(n)x\(n).png"))
}
