import AppKit
import SwiftUI

/// 테두리 없는 투명 창. 모든 데스크톱(Space)에 보이고, 눌러도 다른 앱의 포커스를 뺏지 않는다.
final class FloatingPanel: NSPanel {
    init(size: NSSize) {
        super.init(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = .floating
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
    }

    // 로그인 코드 입력칸에 글자를 넣으려면 키 창이 될 수 있어야 한다.
    override var canBecomeKey: Bool { true }
}

/// 오브 창의 마우스 처리. 조금 움직이면 끌기, 아니면 클릭이다. 안에 든 그림(OrbView)은 마우스를 받지 않는다.
final class DragView: NSView {
    var onClick: () -> Void = {}
    var onMove: () -> Void = {}
    var onDrop: () -> Void = {}
    var menu_: NSMenu?
    private var start: NSPoint?
    private var origin = NSPoint.zero
    private var dragging = false

    override func hitTest(_ point: NSPoint) -> NSView? { frame.contains(point) ? self : nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        start = NSEvent.mouseLocation
        origin = window?.frame.origin ?? .zero
        dragging = false
    }

    override func mouseDragged(with event: NSEvent) {
        guard let start, let window else { return }
        let now = NSEvent.mouseLocation
        if !dragging && abs(now.x - start.x) + abs(now.y - start.y) > 6 { dragging = true }
        if dragging {
            window.setFrameOrigin(NSPoint(x: origin.x + now.x - start.x, y: origin.y + now.y - start.y))
            onMove()
        }
    }

    override func mouseUp(with event: NSEvent) {
        if start != nil { dragging ? onDrop() : onClick() }
        start = nil
    }

    override func rightMouseDown(with event: NSEvent) {
        if let menu_ { NSMenu.popUpContextMenu(menu_, with: event, for: self) }
    }
}

/// 포커스 없는 떠 있는 창이라 첫 클릭부터 버튼이 눌려야 한다. 기본값이면 첫 클릭은 창 활성화에만 쓰인다.
final class ClickHostingView<Content: View>: NSHostingView<Content> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class ClickHostingController<Content: View>: NSHostingController<Content> {
    override func loadView() { view = ClickHostingView(rootView: rootView) }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    static let orbSize: CGFloat = 72
    let store = Store()
    let fanModel = FanModel()
    var orb: FloatingPanel!
    var fan: FloatingPanel!
    var panel: FloatingPanel!
    var timer: Timer?
    var openPanelOnLoad = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let size = Self.orbSize
        orb = FloatingPanel(size: NSSize(width: size, height: size))
        let drag = DragView(frame: NSRect(x: 0, y: 0, width: size, height: size))
        drag.addSubview(OrbView(frame: drag.bounds))
        drag.onClick = { [weak self] in self?.toggleFan() }
        drag.onMove = { [weak self] in self?.follow() }
        drag.onDrop = { [weak self] in
            guard let self else { return }
            UserDefaults.standard.set([orb.frame.origin.x, orb.frame.origin.y], forKey: "orbOrigin")
        }
        let menu = NSMenu()
        menu.addItem(withTitle: L("새로고침", "Refresh"), action: #selector(refreshNow), keyEquivalent: "").target = self
        menu.addItem(withTitle: L("종료", "Quit"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        drag.menu_ = menu
        orb.contentView = drag
        if let saved = UserDefaults.standard.array(forKey: "orbOrigin") as? [CGFloat], saved.count == 2 {
            orb.setFrameOrigin(NSPoint(x: saved[0], y: saved[1]))
        } else if let area = NSScreen.main?.visibleFrame {
            orb.setFrameOrigin(NSPoint(x: area.maxX - size - 24, y: area.minY + 24))
        }

        let half = FanModel.half
        fan = FloatingPanel(size: NSSize(width: 2 * half, height: 2 * half))
        fan.contentView = ClickHostingView(rootView: FanView(store: store, model: fanModel) { [weak self] provider in self?.togglePanel(provider) })

        panel = FloatingPanel(size: NSSize(width: 330, height: 200))
        panel.level = .floating
        let controller = ClickHostingController(rootView: PanelHost(store: store, model: fanModel) { [weak self] in self?.closePanel() })
        controller.sizingOptions = [.preferredContentSize]
        panel.contentViewController = controller
        NotificationCenter.default.addObserver(forName: NSWindow.didResizeNotification, object: panel, queue: .main) { [weak self] _ in self?.placePanel() }

        orb.orderFrontRegardless()
        store.onChange = { [weak self] in
            guard let self else { return }
            layoutFan()
            if openPanelOnLoad, let first = store.providers.first {
                openPanelOnLoad = false
                togglePanel(first)
            }
        }
        store.refresh()
        // 계정별 실제 조회 주기는 Python 쪽 캐시가 지킨다. 여기서는 남은 시간 표시와 주기 확인만 한다.
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.store.refresh() }
        if CommandLine.arguments.contains("--open") {
            openPanelOnLoad = true
            toggleFan()
        }
        if let folder = ProcessInfo.processInfo.environment["AGENT_USAGE_SNAPSHOT"] {
            DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in self?.snapshot(folder) }
        }
    }

    /// 화면 기록 권한 없이 렌더링을 확인하려고 각 창을 창 서버가 합성한 그대로 PNG 로 저장한다. 개발용이다.
    func snapshot(_ folder: String) {
        for (name, window) in [("orb", orb!), ("fan", fan!), ("panel", panel!)] where window.isVisible {
            guard let image = CGWindowListCreateImage(.null, .optionIncludingWindow, CGWindowID(window.windowNumber), [.boundsIgnoreFraming, .bestResolution]) else { continue }
            try? NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder).appendingPathComponent("\(name).png"))
        }
    }

    @objc func refreshNow() { store.refresh(force: true) }

    var orbCenter: NSPoint { NSPoint(x: orb.frame.midX, y: orb.frame.midY) }

    func toggleFan() {
        if fanModel.opened {
            closePanel()
            fanModel.close { [weak self] in self?.fan.orderOut(nil) }
        } else {
            layoutFan()
            fan.orderFrontRegardless()
            orb.orderFrontRegardless()
            fanModel.open()
        }
    }

    func layoutFan() {
        let area = orb.screen?.visibleFrame ?? NSScreen.main!.visibleFrame
        fanModel.layout(providers: store.providers, center: orbCenter, area: area)
        follow()
    }

    func follow() {
        let half = FanModel.half
        fan.setFrameOrigin(NSPoint(x: orbCenter.x - half, y: orbCenter.y - half))
        placePanel()
    }

    func togglePanel(_ provider: String) {
        if fanModel.panelProvider == provider && panel.isVisible {
            closePanel()
            return
        }
        fanModel.panelProvider = provider
        placePanel()
        panel.orderFrontRegardless()
    }

    func closePanel() {
        store.closeLogin()
        panel.orderOut(nil)
        fanModel.panelProvider = nil
    }

    /// 화면 가운데 쪽으로, 부채꼴 바깥에 붙인다. 위쪽은 오브 위 부채꼴 높이에 맞추고 화면 안으로 끌어당긴다.
    func placePanel() {
        guard let panel, let area = orb.screen?.visibleFrame else { return }
        let size = panel.frame.size, center = orbCenter, reach = fanModel.reach
        var x = center.x < area.midX ? center.x + reach : center.x - reach - size.width
        var y = center.y + reach - size.height
        x = min(max(x, area.minX), area.maxX - size.width)
        y = min(max(y, area.minY), area.maxY - size.height)
        panel.setFrameOrigin(NSPoint(x: x, y: y))
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
