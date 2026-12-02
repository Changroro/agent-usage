import AppKit

/// 떠 있는 오브 그림만 맡는다. 끌기·클릭은 FloatingWindow 가 처리하므로 캐릭터 같은 다른 NSView 로 바꿔 끼울 수 있다.
final class OrbView: NSView {
    // 원본(파랑 기준)에서 색상을 돌릴 양. 물 → 마법 → 불 → 전기 → 풀 순서. widget.py 의 ELEMENTS 와 같다.
    static let elements: [Double] = [0.0, 0.14, -0.58, -0.47, -0.29]
    static let hold = 3.5
    static let change = 1.2

    private let base = CALayer()
    private let next = CALayer()
    private var variants: [CGImage] = []
    private var timer: Timer?
    private let started = CACurrentMediaTime()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        for item in [base, next] {
            item.frame = bounds
            item.contentsGravity = .resizeAspect
            layer?.addSublayer(item)
        }
        let pixels = Int(frame.width * (NSScreen.main?.backingScaleFactor ?? 2))
        if let image = asset("orb.png")?.cgImage(forProposedRect: nil, context: nil, hints: nil), let scaled = Self.resize(image, pixels) {
            variants = Self.elements.map { Self.shiftHue(scaled, $0) ?? scaled }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 30, repeats: true) { [weak self] _ in self?.tick() }
        tick()
    }

    required init?(coder: NSCoder) { fatalError() }

    // 캐릭터로 바꿔 끼우면 빠지므로 타이머도 같이 멈춘다.
    override func viewWillMove(toSuperview newSuperview: NSView?) {
        if newSuperview == nil { timer?.invalidate() }
    }

    /// (지금 원소, 다음 원소, 다음 원소 비율 0~1). 한 원소에 머문 뒤 부드럽게 넘어간다.
    static func elementMix(_ seconds: Double) -> (Int, Int, Double) {
        let span = hold + change
        let current = Int(seconds / span) % elements.count
        let into = seconds.truncatingRemainder(dividingBy: span) - hold
        let progress = into <= 0 ? 0 : into / change
        return (current, (current + 1) % elements.count, progress * progress * (3 - 2 * progress))
    }

    private func tick() {
        guard !variants.isEmpty else { return }
        let seconds = CACurrentMediaTime() - started
        let (current, following, progress) = Self.elementMix(seconds)
        let breathe = 1 + 0.035 * sin(seconds * 2 * .pi / 4.0)
        // 화면 좌표는 위가 + 라서 반시계로 돈다. GTK 판(시계 방향)과 맞추려고 부호를 뒤집는다.
        let transform = CATransform3DScale(CATransform3DMakeRotation(-seconds * 2 * .pi / 40.0, 0, 0, 1), breathe, breathe, 1)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        base.contents = variants[current]
        next.contents = variants[following]
        next.opacity = Float(progress)
        base.transform = transform
        next.transform = transform
        CATransaction.commit()
    }

    private static func resize(_ image: CGImage, _ pixels: Int) -> CGImage? {
        guard let context = CGContext(data: nil, width: pixels, height: pixels, bitsPerComponent: 8, bytesPerRow: pixels * 4,
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        context.interpolationQuality = .high
        context.draw(image, in: CGRect(x: 0, y: 0, width: pixels, height: pixels))
        return context.makeImage()
    }

    /// 색상만 delta(0~1 한 바퀴)만큼 돌린다. 밝기·채도·투명도는 그대로다. widget.py 의 shift_hue 와 같은 HSV 계산이다.
    static func shiftHue(_ image: CGImage, _ delta: Double) -> CGImage? {
        let width = image.width, height = image.height
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let data = context.data?.assumingMemoryBound(to: UInt8.self) else { return nil }
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        for index in stride(from: 0, to: width * height * 4, by: 4) {
            let alpha = Double(data[index + 3])
            if alpha == 0 { continue }
            let color = NSColor(red: Double(data[index]) / alpha, green: Double(data[index + 1]) / alpha, blue: Double(data[index + 2]) / alpha, alpha: 1)
            var hue: CGFloat = 0, saturation: CGFloat = 0, brightness: CGFloat = 0
            color.getHue(&hue, saturation: &saturation, brightness: &brightness, alpha: nil)
            var shifted = (hue + delta).truncatingRemainder(dividingBy: 1)
            if shifted < 0 { shifted += 1 }
            let out = NSColor(hue: shifted, saturation: saturation, brightness: brightness, alpha: 1)
            data[index] = UInt8((out.redComponent * alpha).rounded())
            data[index + 1] = UInt8((out.greenComponent * alpha).rounded())
            data[index + 2] = UInt8((out.blueComponent * alpha).rounded())
        }
        return context.makeImage()
    }
}
