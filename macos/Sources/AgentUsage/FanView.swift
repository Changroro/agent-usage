import AppKit
import SwiftUI

/// 부채꼴 항목 배치. widget.py 의 fan_angles 를 옮겼다. 좌표는 수학 좌표(위가 +)다.
final class FanModel: ObservableObject {
    static let half: CGFloat = 200
    static let radius: CGFloat = 80
    static let disc: CGFloat = 22
    static let pill = CGSize(width: 64, height: 34)

    @Published var items: [(provider: String, angle: Double)] = []
    @Published var radius = FanModel.radius
    @Published var opened = false
    @Published var panelProvider: String?
    private var generation = 0

    static var above: CGFloat { disc + pill.height + 6 }
    /// 오브 중심에서 부채꼴 가장 바깥까지. 상세 패널을 이만큼 떨어뜨린다.
    var reach: CGFloat { radius + Self.disc + 20 }

    func layout(providers: [String], center: NSPoint, area: NSRect) {
        let (radius, angles) = Self.layout(center: center, area: area, count: providers.count)
        self.radius = radius
        items = Array(zip(providers, angles)).map { (provider: $0.0, angle: $0.1) }
    }

    func open() {
        generation += 1
        withAnimation(.easeOut(duration: 0.28)) { opened = true }
    }

    func close(then hide: @escaping () -> Void) {
        generation += 1
        let mine = generation
        withAnimation(.easeIn(duration: 0.2)) { opened = false }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.22) { [weak self] in
            if self?.generation == mine { hide() }
        }
    }

    /// widget.py 의 fan_layout. 겹치거나 화면을 벗어나면 먼저 반지름을 키워 보고, 그래도 안 되면 간격을 좁힌다.
    static func layout(center: NSPoint, area: NSRect, count: Int) -> (CGFloat, [Double]) {
        let limit = half - above
        let preferred = min(54, 360 / Double(max(count, 1)))
        let sizes = Array(stride(from: radius, through: limit, by: 4))
        let candidates = sizes.map { ($0, preferred) } + sizes.flatMap { size in stride(from: Int(preferred) - 2, through: 10, by: -2).map { (size, Double($0)) } }
        for (size, spread) in candidates {
            if let found = angles(center: center, area: area, radius: size, count: count, spread: spread, fallback: false) { return (size, found) }
        }
        return (limit, angles(center: center, area: area, radius: limit, count: count, spread: preferred, fallback: true)!)
    }

    /// 위(위쪽이 좁으면 아래)로 펼치고, 항목이 화면 밖으로 나가면 화면 가운데 쪽으로 필요한 만큼만 돌린다.
    static func angles(center: NSPoint, area: NSRect, radius: CGFloat, count: Int, spread: Double, fallback: Bool) -> [Double]? {
        let halfWidth = pill.width / 2
        let vertical = area.maxY - center.y > radius + above ? Double.pi / 2 : -Double.pi / 2
        let toward = atan2(area.midY - center.y, area.midX - center.x)
        let turn = atan2(sin(toward - vertical), cos(toward - vertical))

        func spreadFrom(_ base: Double) -> [Double] {
            (0..<count).map { base + (Double(count - 1) / 2 - Double($0)) * spread * .pi / 180 }
        }

        func fits(_ angles: [Double]) -> Bool {
            let points = angles.map { NSPoint(x: center.x + radius * cos($0), y: center.y + radius * sin($0)) }
            let inside = points.allSatisfy { $0.x - halfWidth >= area.minX && $0.x + halfWidth <= area.maxX && $0.y + above <= area.maxY && $0.y - disc >= area.minY }
            return inside && clear(points)
        }

        for step in 0...20 {
            let angles = spreadFrom(vertical + turn * Double(step) / 20)
            if fits(angles) { return angles }
        }
        return fallback ? spreadFrom(toward) : nil
    }

    /// 항목끼리 겹치지 않는가. 항목은 위쪽 이름표(사각형)와 아래 동그라미(반지름 disc)다. 좌표는 위가 + 다.
    static func clear(_ points: [NSPoint]) -> Bool {
        func pill(_ point: NSPoint) -> NSRect {
            NSRect(x: point.x - Self.pill.width / 2, y: point.y + disc + 6, width: Self.pill.width, height: above - disc - 6)
        }
        for (index, first) in points.enumerated() {
            for second in points[(index + 1)...] {
                if hypot(first.x - second.x, first.y - second.y) < 2 * disc { return false }
                if pill(first).intersects(pill(second)) { return false }
                for (box, circle) in [(pill(first), second), (pill(second), first)] {
                    let nearest = NSPoint(x: min(max(circle.x, box.minX), box.maxX), y: min(max(circle.y, box.minY), box.maxY))
                    if hypot(circle.x - nearest.x, circle.y - nearest.y) < disc { return false }
                }
            }
        }
        return true
    }
}

struct FanView: View {
    @ObservedObject var store: Store
    @ObservedObject var model: FanModel
    let onPick: (String) -> Void

    var body: some View {
        ZStack {
            ForEach(Array(model.items.enumerated()), id: \.element.provider) { index, item in
                let distance = model.opened ? model.radius : 0
                FanItem(provider: item.provider, account: store.selected(item.provider), selected: model.panelProvider == item.provider)
                    .onTapGesture { onPick(item.provider) }
                    .position(x: FanModel.half + distance * cos(item.angle), y: FanModel.half - distance * sin(item.angle) - (FanModel.pill.height + 6) / 2)
                    .opacity(model.opened ? 1 : 0)
                    .animation(.easeOut(duration: 0.28).delay(model.opened ? Double(index) * 0.05 : 0), value: model.opened)
            }
        }
        .frame(width: 2 * FanModel.half, height: 2 * FanModel.half)
    }
}

/// 위에는 사용률과 남은 시간, 아래에는 에이전트 아이콘과 사용률 링.
struct FanItem: View {
    let provider: String
    let account: Account?
    let selected: Bool

    var body: some View {
        let report = account?.report
        let top = report?.status == "ok" ? report?.headline : nil
        VStack(spacing: 6) {
            VStack(spacing: 1) {
                if let top {
                    Text("\(Int(top.used.rounded()))%" + (top.weekly ? L(" 주", " W") : ""))
                        .font(.system(size: 13, weight: .semibold)).foregroundStyle(Color(usedColor(top.used)))
                    Text(countdown(top.reset_at, compact: true)).font(.system(size: 10)).foregroundStyle(.secondary)
                } else {
                    Text(report.map(statusText) ?? "…").font(.system(size: 11, weight: .semibold)).foregroundStyle(.orange)
                }
            }
            .frame(width: FanModel.pill.width, height: FanModel.pill.height)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color(white: 0.12).opacity(0.92)))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(selected ? 0.5 : 0.15)))
            ZStack {
                Circle().fill(Color(white: 0.12))
                Circle().stroke(Color.white.opacity(0.18), lineWidth: 1.2)
                Ring(used: top?.used, radius: FanModel.disc - 3, width: 3)
                if let image = report?.image {
                    // Codex 이미지 한도. 아이콘에 닿지 않게 안쪽에 얇게 그린다.
                    Ring(used: image.used, radius: FanModel.disc - 8, width: 2)
                }
                if let icon = asset("\(providerIcons[provider]!).svg") {
                    Image(nsImage: icon).resizable().frame(width: 20, height: 20)
                }
            }
            .frame(width: 2 * FanModel.disc, height: 2 * FanModel.disc)
        }
        .contentShape(Rectangle())
        .environment(\.colorScheme, .dark)
    }
}

struct Ring: View {
    let used: Double?
    let radius: CGFloat
    let width: CGFloat

    var body: some View {
        ZStack {
            Circle().stroke(Color.white.opacity(0.1), lineWidth: width)
            if let used {
                Circle().trim(from: 0, to: used / 100).stroke(Color(usedColor(used)), style: StrokeStyle(lineWidth: width, lineCap: .butt))
                    .rotationEffect(.degrees(-90))
                    .animation(.easeOut(duration: 0.5), value: used)
            }
        }
        .frame(width: 2 * radius, height: 2 * radius)
    }
}
