import AppKit
// Draw the observatory silhouette at each native Finder icon size.
let destination = URL(fileURLWithPath: CommandLine.arguments[1])
for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = points * scale
        let image = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels,
            pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: image)
        let transform = NSAffineTransform()
        transform.scale(by: CGFloat(pixels) / 100)
        transform.concat()
        let sky = NSBezierPath(roundedRect: NSRect(x: 5, y: 5, width: 90, height: 90),
                               xRadius: 21, yRadius: 21)
        NSGradient(starting: NSColor(red: 0.26, green: 0.018, blue: 0.36, alpha: 1),
                   ending: NSColor(red: 0.56, green: 0.12, blue: 0.62, alpha: 1))!.draw(in: sky, angle: 55)
        NSColor(white: 0.96, alpha: 1).setFill()
        NSBezierPath(rect: NSRect(x: 23, y: 25, width: 54, height: 8)).fill()
        let dome = NSBezierPath()
        dome.appendArc(withCenter: NSPoint(x: 50, y: 37), radius: 27,
                       startAngle: 0, endAngle: 180)
        dome.close()
        dome.fill()
        NSColor(red: 0.40, green: 0.031, blue: 0.455, alpha: 1).setStroke()
        let slit = NSBezierPath()
        slit.move(to: NSPoint(x: 43, y: 63))
        slit.curve(to: NSPoint(x: 32, y: 37), controlPoint1: NSPoint(x: 35, y: 57),
                   controlPoint2: NSPoint(x: 32, y: 46))
        slit.lineWidth = 3
        slit.stroke()
        NSColor(red: 0.97, green: 0.86, blue: 1, alpha: 1).setFill()
        for (x, y, r) in [(69.0, 73.0, 6.0), (29, 72, 1.6), (79, 62, 1.4)] {
            let star = NSBezierPath()
            star.move(to: NSPoint(x: x, y: y+r))
            for (dx, dy) in [(0.25,0.25),(1,0),(0.25,-0.25),(0,-1),(-0.25,-0.25),(-1,0),(-0.25,0.25)] {
                star.line(to: NSPoint(x: x+dx*r, y: y+dy*r))
            }
            star.close()
            star.fill()
        }
        let suffix = scale == 2 ? "@2x" : ""
        try image.representation(using: .png, properties: [:])!.write(
            to: destination.appendingPathComponent("icon_\(points)x\(points)\(suffix).png"))
    }
}
