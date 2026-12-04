import AppKit
import SwiftUI

/// 부채꼴 항목 배치. widget.py 의 fan_angles 를 옮겼다. 좌표는 수학 좌표(위가 +)다.
final class FanModel: ObservableObject {
    // 오브 크기가 200pt 까지 커져도 항목이 창 안에 들어가게 리눅스 Fan.HALF 와 같게 둔다.
    static let half: CGFloat = 300
    static let gap: CGFloat = 44  // 오브 가장자리에서 부채꼴 동그라미 중심까지
    static let disc: CGFloat = 22
    static let pill = CGSize(width: 64, height: 34)

    struct Entry {
        let key: String
        let provider: String
        let account: Account?
        let number: Int?
        let angle: Double
    }

    @Published var items: [Entry] = []
    @Published var radius: CGFloat = 80
    @Published var opened = false
    @Published var expanded: Set<String> = []
    @Published var panelHeightLimit: CGFloat = 600
    private var generation = 0

    static var above: CGFloat { disc + pill.height + 6 }
    func anchor(orb: NSRect) -> NSRect {
        guard opened else { return orb }
        return items.reduce(orb) { bounds, item in
            let x = orb.midX + radius * cos(item.angle)
            let y = orb.midY + radius * sin(item.angle)
            return bounds.union(NSRect(x: x - Self.pill.width / 2, y: y - Self.disc,
                                       width: Self.pill.width, height: Self.disc + Self.above))
        }
    }

    static func panelOrigin(anchor: NSRect, size: NSSize, area: NSRect) -> NSPoint {
        let left = anchor.minX - size.width - 8
        let x = left >= area.minX ? left : anchor.maxX + 8
        let y = anchor.midY < area.midY ? anchor.minY : anchor.maxY - size.height
        return NSPoint(x: min(max(x, area.minX), area.maxX - size.width),
                       y: min(max(y, area.minY + 8), area.maxY - size.height - 8))
    }

    func layout(items fan: [(provider: String, account: Account?, number: Int?)], center: NSPoint, area: NSRect, orbSize: CGFloat) {
        let (radius, angles) = Self.layout(center: center, area: area, count: fan.count, start: (orbSize / 2 + Self.gap).rounded())
        self.radius = radius
        items = zip(fan, angles).map { item, angle in
            Entry(key: "\(item.provider)|\(item.account?.id ?? "")", provider: item.provider, account: item.account, number: item.number, angle: angle)
        }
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
    static func layout(center: NSPoint, area: NSRect, count: Int, start: CGFloat) -> (CGFloat, [Double]) {
        let limit = half - above
        let radius = min(start, limit)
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
    let onPick: (String, Account?) -> Void

    var body: some View {
        ZStack {
            ForEach(Array(model.items.enumerated()), id: \.element.key) { index, item in
                let distance = model.opened ? model.radius : 0
                // 계정 정보는 매번 새로 받은 값으로 그린다. 배치(item)는 열 때만 다시 계산된다.
                let account = store.payload?.accounts.first { $0.provider == item.provider && $0.id == item.account?.id }
                FanItem(provider: item.provider, account: account, number: item.number,
                        selected: model.expanded.contains(item.provider) && (item.number == nil || store.selected(item.provider)?.id == account?.id))
                    .onTapGesture { onPick(item.provider, account) }
                    .position(x: FanModel.half + distance * cos(item.angle), y: FanModel.half - distance * sin(item.angle) - (FanModel.pill.height + 6) / 2)
                    .opacity(model.opened ? 1 : 0)
                    .animation(.easeOut(duration: 0.28).delay(model.opened ? Double(index) * 0.05 : 0), value: model.opened)
            }
        }
        .frame(width: 2 * FanModel.half, height: 2 * FanModel.half)
    }
}

/// widget.py 의 fan_values: (대표 한도 사용률, 이름표 아랫줄, 이미지 한도 사용률). 사용률이 없으면 아랫줄 자리에 상태를 쓴다.
func fanValues(_ report: Report?) -> (Double?, String, Double?) {
    guard let report else { return (nil, "···", nil) }
    guard report.status == "ok", let top = report.headline else { return (nil, statusText(report), nil) }
    let reset = countdown(top.reset_at, compact: true)
    // 이름표가 64pt 라 영어는 "Weekly" 대신 "W" 로 줄인다.
    return (top.used, top.weekly ? L("주간 \(reset)", "W \(reset)") : reset, report.image?.used)
}

/// 위에는 사용률과 남은 시간, 아래에는 에이전트 아이콘과 사용률 링.
struct FanItem: View {
    let provider: String
    let account: Account?
    let number: Int?
    let selected: Bool

    var body: some View {
        let (used, line, image) = fanValues(account?.report)
        VStack(spacing: 6) {
            // 리눅스 이름표와 같다: 윗줄은 사용률(없으면 상태), 아랫줄은 초기화까지 남은 시간.
            VStack(spacing: 2) {
                Text(used.map { "\(Int(displayValue($0).rounded()))%" } ?? line).font(.system(size: 12.5, weight: .bold)).foregroundStyle(.white)
                if used != nil { Text(line).font(.system(size: 10)).foregroundStyle(Color(white: 0.7)) }
            }
            .lineLimit(1)
            .frame(width: FanModel.pill.width, height: FanModel.pill.height)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color(white: 0.08).opacity(0.85)))
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(selected ? 0.5 : 0)))
            ZStack {
                Circle().fill(Color(white: 0.12))
                Circle().stroke(Color.white.opacity(0.18), lineWidth: 1.2)
                Ring(used: used, radius: FanModel.disc - 3, width: 3)
                if let image {
                    // Codex 이미지 한도. 아이콘에 닿지 않게 안쪽에 얇게 그린다.
                    Ring(used: image, radius: FanModel.disc - 8, width: 2)
                }
                if let icon = asset("\(providerIcons[provider]!).svg") {
                    Image(nsImage: icon).resizable().frame(width: 20, height: 20)
                }
                if let number {
                    // 모든 계정 표시에서 같은 에이전트 계정이 여럿이면 번호를 붙인다.
                    Text("\(number)").font(.system(size: 8, weight: .bold)).frame(width: 15, height: 15)
                        .background(Circle().fill(Color(white: 0.25))).overlay(Circle().stroke(Color.white.opacity(0.35)))
                        .offset(x: FanModel.disc * 0.72, y: FanModel.disc * 0.72)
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
                Circle().trim(from: 0, to: displayValue(used) / 100).stroke(Color(usedColor(used)), style: StrokeStyle(lineWidth: width, lineCap: .butt))
                    .rotationEffect(.degrees(-90))
                    .animation(.easeOut(duration: 0.5), value: used)
            }
        }
        .frame(width: 2 * radius, height: 2 * radius)
    }
}
