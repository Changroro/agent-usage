import AppKit
import SwiftUI

/// 테두리 없는 투명 창. 모든 데스크톱(Space)에 보이고, 눌러도 다른 앱의 포커스를 뺏지 않는다.
class FloatingPanel: NSPanel {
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

// 투명한 600pt 캔버스는 화면 밖까지 뻗어야 가장자리에서도 아이콘과 오브 중심이 일치한다.
final class FanPanel: FloatingPanel {
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
}

/// 오브 창의 마우스 처리. 조금 움직이면 끌기, 아니면 클릭이다. 안에 든 그림(OrbView, CharacterView)은 마우스를 받지 않는다.
final class DragView: NSView {
    var onClick: () -> Void = {}
    var onMove: () -> Void = {}
    var onDrop: () -> Void = {}
    var makeMenu: () -> NSMenu = { NSMenu() }
    private var start: NSPoint?
    private var origin = NSPoint.zero
    private var dragging = false

    override func hitTest(_ point: NSPoint) -> NSView? { frame.contains(point) ? self : nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        guard let window else { return }
        start = window.convertPoint(toScreen: event.locationInWindow)
        origin = window.frame.origin
        dragging = false
    }

    override func mouseDragged(with event: NSEvent) {
        guard let start, let window else { return }
        let now = window.convertPoint(toScreen: event.locationInWindow)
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
        NSMenu.popUpContextMenu(makeMenu(), with: event, for: self)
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
    let store = Store()
    let fanModel = FanModel()
    let settingsModel = SettingsModel()
    var settingsWindow: NSWindow?
    var signals: DispatchSourceSignal?
    var shots = 0
    var orb: FloatingPanel!
    var fan: FloatingPanel!
    var panel: FloatingPanel!
    var timer: Timer?
    var openPanelOnLoad = false
    var drag: DragView!
    var figure: NSView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let size: CGFloat = 72
        orb = FloatingPanel(size: NSSize(width: size, height: size))
        drag = DragView(frame: NSRect(x: 0, y: 0, width: size, height: size))
        figure = OrbView(frame: drag.bounds)
        drag.addSubview(figure)
        drag.onClick = { [weak self] in self?.toggleFan() }
        drag.onMove = { [weak self] in
            guard let self else { return }
            if fanModel.opened { layoutFan() } else if panel.isVisible { placePanel() }
        }
        drag.onDrop = { [weak self] in
            guard let self else { return }
            UserDefaults.standard.set([orb.frame.midX, orb.frame.midY], forKey: "orbCenter")
        }
        drag.makeMenu = { [unowned self] in makeMenu() }
        orb.contentView = drag
        // 크기가 설정마다 달라서 중심을 저장한다. 왼쪽 아래를 저장하면 켤 때 72pt 에서 설정 크기로 키우며 밀린다.
        if let saved = UserDefaults.standard.array(forKey: "orbCenter") as? [CGFloat], saved.count == 2 {
            orb.setFrameOrigin(NSPoint(x: saved[0] - size / 2, y: saved[1] - size / 2))
        } else if let area = NSScreen.main?.visibleFrame {
            orb.setFrameOrigin(NSPoint(x: area.maxX - size - 24, y: area.minY + 24))
        }

        let half = FanModel.half
        fan = FanPanel(size: NSSize(width: 2 * half, height: 2 * half))
        fan.contentView = ClickHostingView(rootView: FanView(store: store, model: fanModel) { [weak self] provider, account in self?.pick(provider, account) })

        panel = FloatingPanel(size: NSSize(width: 440, height: 200))
        panel.level = .floating
        let controller = ClickHostingController(rootView: PanelHost(store: store, model: fanModel,
                                                                    openSettings: { [weak self] in self?.openSettings() }))
        controller.sizingOptions = [.preferredContentSize]
        panel.contentViewController = controller
        NotificationCenter.default.addObserver(forName: NSWindow.didResizeNotification, object: panel, queue: .main) { [weak self] _ in self?.placePanel() }

        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            if let self, panel.isVisible, event.window === panel, event.keyCode == 53 {
                closePanel()
                return nil
            }
            return event
        }
        orb.orderFrontRegardless()
        store.onChange = { [weak self] in
            guard let self else { return }
            applyLook()
            layoutFan()
            updateFigure()
            if openPanelOnLoad, let first = store.providers.first {
                openPanelOnLoad = false
                openPanel(first)
            }
        }
        store.refresh()
        // 계정별 실제 조회 주기는 Python 쪽 캐시가 지킨다. 여기서는 남은 시간 표시와 주기 확인만 한다.
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.store.refresh() }
        if CommandLine.arguments.contains("--open") {
            openPanelOnLoad = true
            toggleFan()
        }
        if CommandLine.arguments.contains("--settings") { openSettings() }
        if let folder = ProcessInfo.processInfo.environment["AGENT_USAGE_SNAPSHOT"] {
            // 두 번 떠서 비교하면 애니메이션이 도는지 알 수 있다.
            for (delay, tag) in [(10.0, "1"), (10.6, "2")] {
                DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in self?.snapshot(folder, tag: tag) }
            }
            // kill -USR1 을 보내면 설정을 다시 읽고 3초 뒤 한 번 더 뜬다(바깥에서 바꾼 설정 확인용).
            signal(SIGUSR1, SIG_IGN)
            signals = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
            signals?.setEventHandler { [weak self] in
                guard let self else { return }
                shots += 1
                let tag = "s\(shots)"
                store.refresh()
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) { self.snapshot(folder, tag: tag) }
            }
            signals?.resume()
        }
    }

    /// 화면 기록 권한 없이 렌더링을 확인하려고 각 창을 창 서버가 합성한 그대로 PNG 로 저장한다. 개발용이다.
    func snapshot(_ folder: String, tag: String) {
        (figure as? CharacterView)?.snapshot(to: URL(fileURLWithPath: folder).appendingPathComponent("character-\(tag).png"))
        let windows: [(String, NSWindow)] = [("orb", orb), ("fan", fan), ("panel", panel)] + (settingsWindow.map { [("settings", $0)] } ?? [])
        for (name, window) in windows where window.isVisible {
            guard let image = CGWindowListCreateImage(.null, .optionIncludingWindow, CGWindowID(window.windowNumber), [.boundsIgnoreFraming, .bestResolution]) else { continue }
            try? NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder).appendingPathComponent("\(name)-\(tag).png"))
        }
    }

    @objc func refreshNow() { store.refresh(force: true) }

    /// 캐릭터를 골랐으면 지금 상태의 페이지를, 아니면 오브를 그린다.
    func updateFigure() {
        guard let character = store.payload?.character else {
            if !(figure is OrbView) { swapFigure(OrbView(frame: drag.bounds)) }
            return
        }
        if !(figure is CharacterView) { swapFigure(CharacterView(frame: drag.bounds, name: "orb")) }
        let mood = store.loading ? character.loading_mood : character.mood
        guard let page = character.pages[mood] ?? character.pages["normal"] else { return }
        (figure as! CharacterView).show(page, folder: URL(fileURLWithPath: character.folder, isDirectory: true))
    }

    func swapFigure(_ view: NSView) {
        figure.removeFromSuperview()
        figure = view
        drag.addSubview(view)
    }

    // 오른쪽 클릭 메뉴. 캐릭터 목록이 바뀌므로 열 때마다 새로 만든다.
    func makeMenu() -> NSMenu {
        let menu = NSMenu()
        menu.addItem(withTitle: L("새로고침", "Refresh"), action: #selector(refreshNow), keyEquivalent: "").target = self
        menu.addItem(withTitle: L("전체 보기", "Show all"), action: #selector(showAllAgents), keyEquivalent: "").target = self
        let list = NSMenu()
        let current = store.payload?.characters.current ?? "orb"
        let choices = [("orb", L("오브", "Orb"))] + (store.payload?.characters.installed.map { ($0.id, $0.name) } ?? [])
        for (id, name) in choices {
            let item = list.addItem(withTitle: name, action: #selector(chooseCharacter(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = id
            item.state = id == current ? .on : .off
        }
        for (id, reason) in (store.payload?.characters.broken ?? [:]).sorted(by: { $0.key < $1.key }) {
            list.addItem(withTitle: "\(id): \(reason)", action: nil, keyEquivalent: "").isEnabled = false
        }
        list.addItem(.separator())
        list.addItem(withTitle: L("zip 가져오기…", "Import zip…"), action: #selector(importCharacter), keyEquivalent: "").target = self
        menu.addItem(withTitle: L("캐릭터", "Character"), action: nil, keyEquivalent: "").submenu = list
        menu.addItem(withTitle: L("설정…", "Settings…"), action: #selector(openSettings), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: L("종료", "Quit"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        return menu
    }

    @objc func chooseCharacter(_ item: NSMenuItem) {
        characterCommand(["character", "set", item.representedObject as! String])
    }

    @objc func importCharacter() {
        let open = NSOpenPanel()
        open.allowedContentTypes = [.zip]
        open.allowsMultipleSelection = true
        NSApp.activate(ignoringOtherApps: true)
        guard open.runModal() == .OK else { return }
        importZips(open.urls)
    }

    /// 하나씩 차례로 가져온다. 마지막으로 가져온 캐릭터가 선택된다.
    func importZips(_ urls: [URL]) {
        guard let first = urls.first else { return }
        characterCommand(["character", "import", first.path]) { [weak self] in self?.importZips(Array(urls.dropFirst())) }
    }

    func removeCharacter(_ id: String) {
        let alert = NSAlert()
        alert.messageText = L("이 캐릭터를 지울까요?", "Remove this character?")
        alert.informativeText = id
        alert.addButton(withTitle: L("취소", "Cancel"))
        alert.addButton(withTitle: L("삭제", "Delete")).hasDestructiveAction = true
        if alert.runModal() == .alertSecondButtonReturn { characterCommand(["character", "remove", id]) }
    }

    func openCharacterFolder() {
        guard let dir = store.payload?.characters.dir else { return }
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(URL(fileURLWithPath: dir, isDirectory: true))
    }

    @objc func openSettings() {
        if settingsWindow == nil {
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 520), styleMask: [.titled, .closable], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.appearance = NSAppearance(named: .darkAqua)
            let actions = SettingsActions(
                chooseCharacter: { [weak self] id in self?.characterCommand(["character", "set", id]) },
                importZips: { [weak self] urls in self?.importZips(urls) },
                pickZip: { [weak self] in self?.importCharacter() },
                removeCharacter: { [weak self] id in self?.removeCharacter(id) },
                openFolder: { [weak self] in self?.openCharacterFolder() })
            window.contentView = NSHostingView(rootView: SettingsView(store: store, model: settingsModel, actions: actions))
            window.center()
            settingsWindow = window
        }
        settingsWindow?.title = L("agent-usage 설정", "agent-usage settings")
        NSApp.activate(ignoringOtherApps: true)
        settingsWindow?.makeKeyAndOrderFront(nil)
    }

    /// 설정의 크기·투명도·항상 위를 오브 창에 반영한다. 크기는 가운데를 기준으로 바꾸고 화면 안에 둔다.
    func applyLook() {
        guard let settings = store.payload?.settings else { return }
        orb.alphaValue = CGFloat(settings.opacity) / 100
        orb.level = settings.always_on_top ? .floating : .normal
        let size = CGFloat(settings.size)
        guard orb.frame.width != size else { return }
        let center = orbCenter, area = orb.screen?.visibleFrame ?? NSScreen.main!.visibleFrame
        let origin = NSPoint(x: min(max(center.x - size / 2, area.minX), area.maxX - size), y: min(max(center.y - size / 2, area.minY), area.maxY - size))
        orb.setFrame(NSRect(origin: origin, size: NSSize(width: size, height: size)), display: true)
        drag.frame = NSRect(x: 0, y: 0, width: size, height: size)
        if figure is OrbView { swapFigure(OrbView(frame: drag.bounds)) } else { figure.frame = drag.bounds }
        UserDefaults.standard.set([orb.frame.midX, orb.frame.midY], forKey: "orbCenter")
    }

    func characterCommand(_ arguments: [String], then next: @escaping () -> Void = {}) {
        Backend.run(arguments) { [weak self] result in
            defer { next() }
            if case .failure(let error) = result {
                let alert = NSAlert()
                alert.messageText = L("캐릭터를 바꾸지 못했습니다", "Could not change the character")
                alert.informativeText = error.localizedDescription
                NSApp.activate(ignoringOtherApps: true)
                alert.runModal()
            }
            self?.store.refresh()
        }
    }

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

    var workArea: NSRect {
        (NSScreen.screens.first { $0.frame.contains(orbCenter) } ?? orb.screen ?? NSScreen.main!).visibleFrame
    }

    func layoutFan() {
        let area = workArea
        if fanModel.panelHeightLimit != area.height - 16 { fanModel.panelHeightLimit = area.height - 16 }
        fanModel.layout(items: store.fanItems, center: orbCenter, area: area, orbSize: orb.frame.width)
        let half = FanModel.half
        fan.setFrameOrigin(NSPoint(x: orbCenter.x - half, y: orbCenter.y - half))
        placePanel()
    }

    /// 부채꼴 항목을 눌렀을 때. 모든 계정 표시에서 다른 계정을 누르면 그 계정을 고르고 패널은 열어 둔다.
    func pick(_ provider: String, _ account: Account?) {
        if let account, account.id != store.selected(provider)?.id {
            store.select(account)
        } else if panel.isVisible && fanModel.expanded == [provider] {
            closePanel()
            return
        }
        openPanel(provider)
    }

    func openPanel(_ provider: String) {
        fanModel.expanded = [provider]
        presentPanel()
    }

    @objc func showAllAgents() {
        fanModel.expanded = Set(store.payload?.settings.agents ?? [])
        presentPanel()
    }

    func presentPanel() {
        placePanel()
        panel.orderFrontRegardless()
    }

    func closePanel() {
        store.closeLogin()
        panel.orderOut(nil)
        fanModel.expanded = []
    }

    func placePanel() {
        guard let panel else { return }
        panel.setFrameOrigin(FanModel.panelOrigin(anchor: fanModel.anchor(orb: orb.frame), size: panel.frame.size, area: workArea))
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
