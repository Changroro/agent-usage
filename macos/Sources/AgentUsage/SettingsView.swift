import AppKit
import ServiceManagement
import SwiftUI
import UniformTypeIdentifiers

/// 설정 창이 앱(AppDelegate)에 부탁하는 일. 창·대화상자·로그인은 앱 쪽에서 한다.
struct SettingsActions {
    let chooseCharacter: (String) -> Void
    let importZips: ([URL]) -> Void
    let pickZip: () -> Void
    let removeCharacter: (String) -> Void
    let openFolder: () -> Void
}

private enum Palette {
    static let window = Color(red: 0.122, green: 0.122, blue: 0.137)
    static let sidebar = Color(red: 0.102, green: 0.102, blue: 0.118)
    static let row = Color(red: 0.149, green: 0.149, blue: 0.169)
    static let preview = Color(red: 0.078, green: 0.078, blue: 0.09)
    static let thumb = Color(red: 0.102, green: 0.102, blue: 0.118)
    static let accent = Color(red: 0.294, green: 0.549, blue: 0.961)
    static let badge = Color(red: 0.184, green: 0.227, blue: 0.322)
    static let badgeText = Color(red: 0.62, green: 0.757, blue: 1)
    static let border = Color(red: 0.227, green: 0.227, blue: 0.259)
}

enum SettingsTab: String, CaseIterable {
    case general, character, usage, agents

    var title: String {
        switch self {
        case .general: L("일반", "General")
        case .character: L("캐릭터", "Character")
        case .usage: L("사용량·알림", "Usage & alerts")
        case .agents: L("에이전트와 계정", "Agents & accounts")
        }
    }

    var symbol: String {
        switch self {
        case .general: "gearshape"
        case .character: "face.smiling"
        case .usage: "chart.bar"
        case .agents: "person"
        }
    }
}

struct SettingsView: View {
    @ObservedObject var store: Store
    @ObservedObject var model: SettingsModel
    let actions: SettingsActions

    var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(SettingsTab.allCases, id: \.self) { tab in
                    Button { model.tab = tab } label: {
                        Label(tab.title, systemImage: tab.symbol).font(.system(size: 13, weight: model.tab == tab ? .semibold : .regular))
                            .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 12).padding(.vertical, 8)
                            .background(RoundedRectangle(cornerRadius: 8).fill(model.tab == tab ? Palette.row : .clear))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
                Spacer()
            }
            .padding(10)
            .frame(width: 170)
            .background(Palette.sidebar)
            ScrollView {
                Group {
                    if let settings = store.payload?.settings {
                        switch model.tab {
                        case .general: GeneralTab(store: store, settings: settings)
                        case .character: CharacterTab(store: store, model: model, settings: settings, actions: actions)
                        case .usage: UsageTab(store: store, settings: settings)
                        case .agents: AgentsTab(store: store, settings: settings)
                        }
                    } else {
                        ProgressView().frame(maxWidth: .infinity)
                    }
                }
                .padding(.horizontal, 22).padding(.vertical, 18)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(width: 720, height: 520)
        .background(Palette.window)
        .foregroundStyle(Color(white: 0.91))
        .font(.system(size: 13))
        .environment(\.colorScheme, .dark)
    }
}

/// 탭과 미리보기 상태처럼 창이 닫혀도 남길 값.
final class SettingsModel: ObservableObject {
    @Published var tab: SettingsTab = .character
    @Published var previewMood: String?
}

struct SettingRow<Control: View>: View {
    let title: String
    var hint: String?
    var sideHint: String?
    @ViewBuilder let control: Control

    var body: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).fixedSize()
                if let hint { Text(hint).font(.system(size: 11)).foregroundStyle(.secondary) }
            }
            Spacer()
            if let sideHint { Text(sideHint).font(.system(size: 11)).foregroundStyle(.secondary) }
            control
        }
        .padding(.horizontal, 12).padding(.vertical, 10)
        .frame(minHeight: 46)
        .background(RoundedRectangle(cornerRadius: 8).fill(Palette.row))
    }
}

func heading(_ text: String) -> some View {
    Text(text).font(.system(size: 16, weight: .bold)).padding(.bottom, 4)
}

/// 끄는 동안은 화면 값만 바꾸고, 손을 떼면 저장한다. 끌 때마다 저장하면 Python 이 여러 번 돈다.
struct SettingSlider: View {
    let value: Int
    let range: ClosedRange<Double>
    let step: Double
    let text: (Int) -> String
    let commit: (Int) -> Void
    @State private var live: Double?

    var body: some View {
        HStack(spacing: 8) {
            // step 을 Slider 에 주면 맥에서 눈금이 촘촘히 그려져서, 값만 step 단위로 반올림한다.
            Slider(value: Binding(get: { live ?? Double(value) }, set: { live = range.lowerBound + (($0 - range.lowerBound) / step).rounded() * step }), in: range) { editing in
                if !editing, let live {
                    commit(Int(live))
                    self.live = nil
                }
            }
            .frame(width: 120)
            Text(text(Int(live ?? Double(value)))).font(.system(size: 12)).foregroundStyle(.secondary).frame(minWidth: 44, alignment: .trailing)
        }
    }
}

struct GeneralTab: View {
    @ObservedObject var store: Store
    let settings: Settings
    @State private var autostart = SMAppService.mainApp.status == .enabled
    @State private var autostartError: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading(L("일반", "General"))
            SettingRow(title: L("언어", "Language")) {
                Picker("", selection: Binding(get: { settings.language }, set: { store.setting("language", $0) })) {
                    Text(L("시스템 설정", "System")).tag("system")
                    Text("한국어").tag("ko")
                    Text("English").tag("en")
                }
                .labelsHidden().frame(width: 130)
            }
            SettingRow(title: L("로그인 시 자동 실행", "Start on login"), hint: autostartError ?? L("컴퓨터를 켜면 위젯이 함께 뜹니다", "The widget starts when you log in")) {
                Toggle("", isOn: Binding(get: { autostart }, set: setAutostart)).labelsHidden().toggleStyle(.switch)
            }
            SettingRow(title: L("상단바 아이콘", "Menu bar icons"), hint: L("리눅스에서만 됩니다", "Linux only")) {
                Toggle("", isOn: .constant(false)).labelsHidden().toggleStyle(.switch).disabled(true)
            }
            SettingRow(title: L("갱신 주기", "Refresh every")) {
                Picker("", selection: Binding(get: { settings.refresh_minutes }, set: { store.setting("refresh_minutes", $0) })) {
                    ForEach([2, 5, 10, 15, 30], id: \.self) { Text(L("\($0)분", "\($0) min")).tag($0) }
                }
                .labelsHidden().frame(width: 130)
            }
        }
    }

    /// 맥 로그인 항목(SMAppService)에 이 앱을 등록한다.
    func setAutostart(_ on: Bool) {
        do {
            if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
            autostartError = nil
        } catch {
            autostartError = error.localizedDescription
        }
        autostart = SMAppService.mainApp.status == .enabled
    }
}

struct UsageTab: View {
    @ObservedObject var store: Store
    let settings: Settings

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading(L("사용량·알림", "Usage & alerts"))
            SettingRow(title: L("표시 방식", "Show")) {
                Picker("", selection: Binding(get: { settings.display }, set: { store.setting("display", $0) })) {
                    Text(L("사용한 양", "Used")).tag("used")
                    Text(L("남은 양", "Remaining")).tag("remaining")
                }
                .labelsHidden().frame(width: 130)
            }
            SettingRow(title: L("모든 계정 표시", "Show all accounts"), hint: L("부채꼴에 에이전트별 모든 계정을 펼칩니다", "Spread every account of each agent in the fan")) {
                Toggle("", isOn: Binding(get: { settings.all_accounts }, set: { store.setting("all_accounts", $0) })).labelsHidden().toggleStyle(.switch)
            }
            SettingRow(title: L("알림", "Notifications"), hint: L("맥에서는 아직 지원하지 않습니다", "Not available on macOS yet")) {
                Toggle("", isOn: .constant(false)).labelsHidden().toggleStyle(.switch).disabled(true)
            }
            SettingRow(title: L("기준선", "Threshold"), hint: L("캐릭터의 '한도 임박' 모습도 이 값을 씁니다", "The character's 'near limit' look uses this too")) {
                SettingSlider(value: settings.alert_threshold, range: 50...100, step: 5,
                              text: { showRemaining ? L("남은 양 \(100 - $0)% 이하", "\(100 - $0)% left or less") : "\($0)%" }) { store.setting("alert_threshold", $0) }
            }
        }
    }
}

struct AgentsTab: View {
    @ObservedObject var store: Store
    let settings: Settings
    @State private var removing: Account?
    @State private var error: String?
    @State private var code = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading(L("에이전트와 계정", "Agents & accounts"))
            ForEach(providerOrder, id: \.self) { provider in
                HStack(spacing: 10) {
                    if let icon = asset("\(providerIcons[provider]!).svg") { Image(nsImage: icon).resizable().frame(width: 20, height: 20) }
                    Text(providerNames[provider]!)
                    Spacer()
                    Toggle("", isOn: Binding(get: { settings.agents.contains(provider) }, set: { on in
                        store.setting("agents", providerOrder.filter { $0 == provider ? on : settings.agents.contains($0) })
                    }))
                    .labelsHidden().toggleStyle(.switch)
                }
                .padding(.horizontal, 12).padding(.vertical, 10)
                .background(RoundedRectangle(cornerRadius: 8).fill(Palette.row))
                let rows = store.payload?.accounts.filter { $0.provider == provider } ?? []
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text(L("등록 계정 \(store.accounts(provider).count)개", "Registered accounts: \(store.accounts(provider).count)"))
                            .foregroundStyle(.secondary)
                        Spacer()
                        if !rows.contains(where: { $0.source == "system" && $0.registered }) {
                            Button(L("시스템 계정 연결", "Connect system account")) { start(provider, "system") }
                        }
                        if provider != "antigravity" {
                            Button(L("계정 추가", "Add account")) { start(provider) }
                        }
                    }
                    ForEach(rows.filter { $0.registered || $0.source == "own" }) { account in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(account.label).lineLimit(1).truncationMode(.middle)
                                if let email = account.email, email != account.label {
                                    Text(email).lineLimit(1).truncationMode(.middle)
                                }
                                Text(detail(account)).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button(L("다시 로그인", "Sign in again")) { start(provider, account.id) }
                            Button(L("삭제", "Delete")) { removing = account }
                        }
                    }
                    if let login = store.login, login.provider == provider {
                        LoginBlock(store: store, login: login, code: $code)
                    }
                }
                .font(.system(size: 12)).controlSize(.small)
                .padding(.leading, 12).padding(.trailing, 12).padding(.bottom, 6)
            }
            if let error { Text(error).foregroundStyle(.orange) }
        }
        .alert(L("이 계정을 삭제할까요?", "Remove this account?"),
               isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), presenting: removing) { account in
            Button(L("취소", "Cancel"), role: .cancel) {}
            Button(L("삭제", "Delete"), role: .destructive) {
                error = nil
                Backend.run(["remove-account", account.provider, account.id]) { result in
                    if case .failure(let failure) = result { error = failure.localizedDescription }
                    store.refresh()
                }
            }
        } message: { account in
            Text(account.label + "\n" + (account.source == "system"
                ? L("이 앱에서 연결을 해제합니다. 터미널 로그인은 유지됩니다.", "Disconnects this app and keeps your terminal signed in.")
                : L("앱에 저장한 이 계정의 로그인 정보를 삭제합니다.", "Deletes this account’s app-managed login data.")))
        }
    }

    func start(_ provider: String, _ id: String? = nil) {
        code = ""
        store.startLogin(provider, accountID: id)
    }

    func detail(_ account: Account) -> String {
        let source = account.source == "system" ? L("시스템 계정", "System account") : L("추가 계정", "Added account")
        if account.duplicate_of != nil { return source + " · " + L("동일 계정", "Duplicate account") }
        let status = account.registered
            ? (account.report.status == "ok" ? L("연결됨", "Connected") : statusText(account.report))
            : L("인증 미확인", "Sign-in unconfirmed")
        return source + " · " + status
    }
}

struct CharacterTab: View {
    @ObservedObject var store: Store
    @ObservedObject var model: SettingsModel
    let settings: Settings
    let actions: SettingsActions
    @State private var dropping = false

    static let moods = [("normal", L("평상시", "Normal")), ("refreshing", L("새로고침 중", "Refreshing")), ("low", L("한도 임박", "Near limit")),
                        ("exhausted", L("한도 소진", "Used up")), ("login", L("로그인 필요", "Login needed")), ("error", L("오류", "Error"))]

    var body: some View {
        let list = store.payload?.characters
        let current = list?.installed.first { $0.id == list?.current }
        VStack(alignment: .leading, spacing: 12) {
            preview(current)
            HStack {
                Text(L("캐릭터", "Characters")).font(.system(size: 14, weight: .bold))
                Spacer()
                Button(L("폴더 열기", "Open folder"), action: actions.openFolder)
                Button(L("zip 가져오기", "Import zip"), action: actions.pickZip).buttonStyle(.borderedProminent)
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 4), spacing: 10) {
                card(id: "orb", item: nil, current: list?.current ?? "orb")
                ForEach(list?.installed ?? []) { card(id: $0.id, item: $0, current: list?.current ?? "orb") }
                dropCard
            }
            ForEach((list?.broken ?? [:]).sorted(by: { $0.key < $1.key }), id: \.key) { id, reason in
                Text(L("캐릭터 \(id) 를 쓸 수 없습니다: \(reason)", "Cannot use character \(id): \(reason)")).font(.system(size: 12)).foregroundStyle(.orange)
            }
            HStack(spacing: 8) {
                SettingRow(title: L("크기", "Size")) {
                    SettingSlider(value: settings.size, range: 48...200, step: 4, text: { "\($0)pt" }) { store.setting("size", $0) }
                }
                SettingRow(title: L("투명도", "Opacity")) {
                    SettingSlider(value: settings.opacity, range: 30...100, step: 5, text: { "\($0)%" }) { store.setting("opacity", $0) }
                }
            }
            SettingRow(title: L("항상 위에 표시", "Always on top"), sideHint: L("끄면 다른 창 뒤로 갈 수 있습니다", "Off lets other windows cover it")) {
                Toggle("", isOn: Binding(get: { settings.always_on_top }, set: { store.setting("always_on_top", $0) })).labelsHidden().toggleStyle(.switch)
            }
        }
        .onDrop(of: [.fileURL], isTargeted: $dropping) { providers in
            loadURLs(providers)
            return true
        }
    }

    /// 선택한 캐릭터를 움직이는 그림으로 보여 주고, 상태 버튼으로 상태별 모습을 바꿔 본다.
    func preview(_ current: CharacterItem?) -> some View {
        let character = store.payload?.character
        let mood = model.previewMood ?? character?.mood ?? "normal"
        return HStack(spacing: 14) {
            ZStack {
                Checker().frame(width: 150, height: 120).clipShape(RoundedRectangle(cornerRadius: 8))
                if let character, let page = character.previews[mood] {
                    CharacterWeb(name: "preview", html: page, folder: character.folder).frame(width: 120, height: 120)
                } else {
                    OrbImage().frame(width: 96, height: 96)
                }
            }
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    Text(current?.name ?? L("오브", "Orb")).font(.system(size: 14, weight: .bold))
                    KindBadge(kind: current?.kind)
                }
                Text(current == nil ? L("오브는 사용량과 상관없이 같은 모습입니다", "The orb looks the same whatever the usage")
                                    : L("상태를 눌러 모습을 미리 봅니다", "Click a state to preview it"))
                    .font(.system(size: 11)).foregroundStyle(.secondary)
                Grid(horizontalSpacing: 6, verticalSpacing: 6) {
                    ForEach(0..<2, id: \.self) { row in
                        GridRow {
                            ForEach(Self.moods[(row * 3)..<(row * 3 + 3)], id: \.0) { key, title in
                                Button { model.previewMood = key } label: {
                                    Text(title).font(.system(size: 12)).frame(width: 74).padding(.vertical, 4)
                                        .background(RoundedRectangle(cornerRadius: 6).fill(key == mood && character != nil ? Color(red: 0.227, green: 0.247, blue: 0.294) : Palette.row))
                                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(key == mood && character != nil ? Palette.accent : Palette.border))
                                }
                                .buttonStyle(.plain).disabled(character == nil)
                            }
                        }
                    }
                }
            }
            Spacer()
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.preview))
    }

    func card(id: String, item: CharacterItem?, current: String) -> some View {
        VStack(spacing: 5) {
            ZStack {
                RoundedRectangle(cornerRadius: 6).fill(Palette.thumb)
                if let item {
                    CharacterWeb(name: "thumb-\(item.id)", html: item.thumb, folder: item.folder).frame(width: 52, height: 52)
                } else {
                    OrbImage().frame(width: 52, height: 52)
                }
            }
            .frame(height: 62)
            Text(item?.name ?? L("오브", "Orb")).font(.system(size: 12, weight: .semibold)).lineLimit(1)
            KindBadge(kind: item?.kind)
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: 10).fill(Palette.row))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(id == current ? Palette.accent : .clear, lineWidth: 2))
        .overlay(alignment: .topLeading) {
            if id == current {
                Text(L("사용 중", "In use")).font(.system(size: 10, weight: .bold)).padding(.horizontal, 6).padding(.vertical, 1)
                    .background(Capsule().fill(Palette.accent)).foregroundStyle(.white).padding(6)
            }
        }
        .overlay(alignment: .topTrailing) {
            if item != nil {
                Button { actions.removeCharacter(id) } label: { Image(systemName: "trash").font(.system(size: 11)) }
                    .buttonStyle(.plain).foregroundStyle(.secondary).padding(7).help(L("삭제", "Delete"))
            }
        }
        .contentShape(Rectangle())
        .onTapGesture { if id != current { actions.chooseCharacter(id) } }
    }

    var dropCard: some View {
        VStack(spacing: 4) {
            Text("+").font(.system(size: 18)).foregroundStyle(Palette.accent)
            Text(L("zip 끌어 놓기", "Drop a zip")).font(.system(size: 12)).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, minHeight: 104)
        .background(RoundedRectangle(cornerRadius: 10).stroke(dropping ? Palette.accent : Palette.border, style: StrokeStyle(lineWidth: 2, dash: [5, 4])))
        .contentShape(Rectangle())
        .onTapGesture(perform: actions.pickZip)
    }

    func loadURLs(_ providers: [NSItemProvider]) {
        let group = DispatchGroup()
        var urls: [URL] = []
        for provider in providers {
            group.enter()
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                if let url { DispatchQueue.main.async { urls.append(url) } }
                group.leave()
            }
        }
        group.notify(queue: .main) { if !urls.isEmpty { actions.importZips(urls) } }
    }
}

struct KindBadge: View {
    let kind: String?

    var body: some View {
        Text(kind == nil ? L("기본", "Built-in") : kind == "theme" ? L("clawd 테마", "clawd theme") : "Codex Pet")
            .font(.system(size: 10)).padding(.horizontal, 6).padding(.vertical, 1)
            .background(Capsule().fill(Palette.badge)).foregroundStyle(Palette.badgeText)
    }
}

/// 미리보기 바탕. 캐릭터의 투명한 부분이 보이게 체크무늬를 깐다.
struct Checker: View {
    var body: some View {
        Canvas { context, size in
            let cell: CGFloat = 8
            for row in 0..<Int((size.height / cell).rounded(.up)) {
                for column in 0..<Int((size.width / cell).rounded(.up)) where (row + column) % 2 == 0 {
                    context.fill(Path(CGRect(x: CGFloat(column) * cell, y: CGFloat(row) * cell, width: cell, height: cell)), with: .color(Color(white: 0.16)))
                }
            }
        }
        .background(Color(white: 0.12))
    }
}

struct CharacterWeb: NSViewRepresentable {
    let name: String
    let html: String
    let folder: String

    func makeNSView(context: Context) -> CharacterView { CharacterView(frame: .zero, name: name) }

    func updateNSView(_ view: CharacterView, context: Context) {
        view.show(html, folder: URL(fileURLWithPath: folder, isDirectory: true))
    }
}

/// OrbView 는 만들 때 크기로 그림을 준비해서, SwiftUI 가 크기를 정하면 그 크기로 다시 만든다.
final class OrbHolder: NSView {
    override func setFrameSize(_ size: NSSize) {
        super.setFrameSize(size)
        guard size.width > 0, subviews.first?.frame.size != size else { return }
        subviews.forEach { $0.removeFromSuperview() }
        addSubview(OrbView(frame: bounds))
    }

    // 클릭은 카드(SwiftUI)가 받는다.
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

struct OrbImage: NSViewRepresentable {
    func makeNSView(context: Context) -> OrbHolder { OrbHolder() }
    func updateNSView(_ holder: OrbHolder, context: Context) {}
}
