import AppKit
import SwiftUI

struct PanelHost: View {
    @ObservedObject var store: Store
    @ObservedObject var model: FanModel
    let openSettings: () -> Void
    @State private var sortByUsage = true
    @State private var openTickets: Set<String> = []
    @State private var code = ""

    var providers: [String] {
        let enabled = providerOrder.filter { store.payload?.settings.agents.contains($0) == true }
        return enabled.sorted { left, right in
            if sortByUsage {
                let lhs = store.selected(left)?.report.headline?.used ?? -1
                let rhs = store.selected(right)?.report.headline?.used ?? -1
                return lhs > rhs
            }
            return providerNames[left]! < providerNames[right]!
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            ViewThatFits(in: .vertical) {
                sections.fixedSize(horizontal: false, vertical: true)
                ScrollView { sections }
                    .frame(height: max(1, model.panelHeightLimit - 64))
            }
            .frame(maxHeight: max(1, model.panelHeightLimit - 64))
        }
        .padding(.bottom, 8)
        .frame(width: 440)
        .fixedSize()
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(white: 0.12)))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Color(white: 0.23)))
        .font(.system(size: 13))
        .foregroundStyle(Color(white: 0.91))
        .buttonStyle(.plain)
        .environment(\.colorScheme, .dark)
    }

    var sections: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let message = store.message { Text(message).foregroundStyle(.orange).padding(.horizontal, 14) }
            if let login = store.login { LoginBlock(store: store, login: login, code: $code) }
            ForEach(providers, id: \.self) { provider in
                section(provider)
            }
        }
        .padding(.horizontal, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    var header: some View {
        let allOpen = model.expanded.isSuperset(of: providers)
        return HStack(spacing: 8) {
            Text(L("사용량", "Usage")).font(.system(size: 14, weight: .bold))
            Text(L("· 모든 에이전트", "· All agents")).foregroundStyle(.secondary)
            Button { store.refresh(force: true) } label: { Image(systemName: "arrow.clockwise") }
                .disabled(store.loading).help(L("새로고침", "Refresh"))
            Button(action: openSettings) { Image(systemName: "gearshape") }.help(L("설정", "Settings"))
            Spacer()
            Button { model.expanded = allOpen ? [] : Set(providers) } label: {
                Image(systemName: allOpen ? "chevron.up" : "chevron.down")
            }.help(allOpen ? L("모두 접기", "Collapse all") : L("모두 펼치기", "Expand all"))
            Button { sortByUsage.toggle() } label: {
                Text((sortByUsage ? L("사용량", "Usage") : L("이름", "Name")) + "  ⇅")
            }
        }
        .padding(14)
    }

    @ViewBuilder func section(_ provider: String) -> some View {
        let account = store.selected(provider)
        let report = account?.report
        let expanded = model.expanded.contains(provider)
        Button {
            withAnimation(.easeOut(duration: 0.22)) {
                if expanded { model.expanded.remove(provider) } else { model.expanded.insert(provider) }
            }
        } label: {
            HStack(spacing: 10) {
                if let icon = asset("\(providerIcons[provider]!).svg") {
                    Image(nsImage: icon).resizable().frame(width: 22, height: 22)
                }
                VStack(alignment: .leading, spacing: 1) {
                    Text(providerNames[provider]!)
                    if let plan = planLabel(report?.plan) { Text(plan).font(.caption).foregroundStyle(.secondary) }
                }
                Spacer()
                if let report {
                    if report.status == "ok", let top = report.headline {
                        Text((top.weekly ? L("주간 · ", "Weekly · ") : "") + countdown(top.reset_at)).foregroundStyle(.secondary)
                        smallMeter(top, gray: true)
                    } else if report.status != "ok" { Text(statusText(report)).foregroundStyle(.secondary) }
                } else { Text("···") }
                Image(systemName: expanded ? "chevron.down" : "chevron.right").font(.caption)
            }
            .padding(.horizontal, 10).padding(.vertical, 8)
            .background(RoundedRectangle(cornerRadius: 8).fill(expanded ? Color(white: 0.17) : .clear))
            .contentShape(Rectangle())
        }
        if expanded, let account {
            VStack(alignment: .leading, spacing: 8) {
                usage(account)
                HStack { Text(L("계정", "Account")); Spacer(); Text(L("사용량", "Usage")) }
                    .font(.caption).foregroundStyle(.secondary)
                ForEach(store.accounts(provider)) { item in
                    accountRow(item, selected: account.id == item.id)
                }
            }
            .padding(.horizontal, 14).padding(.top, 6).padding(.bottom, 8)
        }
    }

    func smallMeter(_ window: UsageWindow, gray: Bool = false) -> some View {
        HStack(spacing: 6) {
            UsageBar(used: window.used, gray: gray).frame(width: 46, height: 5)
            Text("\(Int(displayValue(window.used).rounded()))%").monospacedDigit()
        }
    }

    func accountRow(_ account: Account, selected: Bool) -> some View {
        Button { if !selected { store.select(account) } } label: {
            HStack(spacing: 10) {
                Image(systemName: "checkmark").opacity(selected ? 1 : 0)
                Text(account.label).lineLimit(1)
                Spacer()
                if account.report.status == "ok", let top = account.report.headline { smallMeter(top) }
                else if account.report.status != "ok" { Text(statusText(account.report)).foregroundStyle(.secondary) }
            }
            .padding(8)
            .background(RoundedRectangle(cornerRadius: 8).fill(selected ? Color(white: 0.17) : .clear))
            .contentShape(Rectangle())
        }
    }

    func usage(_ account: Account) -> some View {
        let report = account.report
        return VStack(alignment: .leading, spacing: 8) {
            Text(account.label).font(.system(size: 14, weight: .bold))
            if report.status != "ok" {
                Text(report.error ?? statusText(report)).foregroundStyle(.orange)
                Button(L("다시 로그인", "Log in again")) { store.startLogin(account.provider, accountID: account.id) }
                    .buttonStyle(.bordered)
            } else {
                ForEach(report.windows, id: \.self) { WindowRow(window: $0) }
                if let image = report.image { WindowRow(window: image) }
                if let error = report.image_error {
                    Text(L("이미지 한도: ", "Image limit: ") + error).font(.caption).foregroundStyle(.secondary)
                }
                if let credits = report.reset_credits {
                    let opened = openTickets.contains(account.key)
                    Button {
                        if opened { openTickets.remove(account.key) } else { openTickets.insert(account.key) }
                    } label: {
                        HStack {
                            Image(systemName: "ticket")
                            Text("×\(credits.count)")
                            if !credits.credits.isEmpty { Image(systemName: opened ? "chevron.up" : "chevron.down") }
                        }
                    }.disabled(credits.credits.isEmpty)
                    if opened {
                        ForEach(Array(credits.credits.enumerated()), id: \.element.id) { index, credit in
                            HStack {
                                Text("\(index + 1)").foregroundStyle(.secondary)
                                Text(credit.expires.map { $0.formatted(date: .abbreviated, time: .shortened) } ?? L("만료 없음", "No expiry"))
                                Spacer()
                                if let expiry = credit.expires { Text(countdown(expiry, compact: true)).foregroundStyle(.secondary) }
                                Button(L("사용", "Use")) { confirmConsume(account, credit) }.buttonStyle(.bordered)
                            }.font(.caption)
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(white: 0.086)))
    }

    /// 리셋권은 실제로 소모된다. 엔터로 바로 통과되지 않게 기본 버튼은 취소다.
    func confirmConsume(_ account: Account, _ credit: Credit) {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = L("리셋권 1회를 사용해 Codex 사용량을 초기화할까요?", "Use one reset credit to reset Codex usage?")
        let expiry = credit.expires.map { $0.formatted(date: .numeric, time: .shortened) } ?? L("만료 없음", "No expiry")
        alert.informativeText = "\(account.label) · \(expiry) · " + L("되돌릴 수 없습니다.", "This cannot be undone.")
        alert.addButton(withTitle: L("취소", "Cancel"))
        let use = alert.addButton(withTitle: L("리셋권 사용", "Use reset credit"))
        use.hasDestructiveAction = true
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertSecondButtonReturn { store.consume(account, credit) }
    }
}

struct UsageBar: View {
    let used: Double
    var gray = false

    var body: some View {
        GeometryReader { geometry in
            Capsule().fill(Color.white.opacity(0.1))
                .overlay(alignment: .leading) {
                    Capsule().fill(gray ? Color.secondary : Color(usedColor(used)))
                        .frame(width: geometry.size.width * displayValue(used) / 100)
                }
        }
    }
}

struct WindowRow: View {
    let window: UsageWindow

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Text(window.label).fontWeight(.semibold)
                if let date = window.reset_at {
                    let reset = countdown(date)
                    Text("· " + (date <= Date() ? reset : L("\(reset) 후 초기화", "Resets in \(reset)")))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Text("\(Int(displayValue(window.used).rounded()))%").fontWeight(.semibold)
            }
            UsageBar(used: window.used).frame(height: 6)
        }
    }
}

struct LoginBlock: View {
    @ObservedObject var store: Store
    @ObservedObject var login: LoginState
    @Binding var code: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let finished = login.finished {
                Text(finished).font(.system(size: 12))
            } else {
                Text(L("브라우저에서 로그인하세요.", "Log in in your browser.")).font(.system(size: 12))
                if let url = login.url {
                    Link(L("로그인 페이지 다시 열기", "Open the login page again"), destination: url).font(.system(size: 12))
                }
                HStack {
                    TextField(L("코드를 붙여 넣으라고 하면 여기에", "Paste a code here if asked"), text: $code).textFieldStyle(.roundedBorder)
                    Button(L("보내기", "Send")) {
                        store.sendCode(code.trimmingCharacters(in: .whitespaces))
                        code = ""
                    }
                    .disabled(code.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
            Button(login.finished == nil ? L("취소", "Cancel") : L("닫기", "Close")) { store.closeLogin() }.controlSize(.small)
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color(white: 0.09)))
    }
}
