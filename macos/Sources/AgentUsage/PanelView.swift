import AppKit
import SwiftUI

struct PanelHost: View {
    @ObservedObject var store: Store
    @ObservedObject var model: FanModel
    let close: () -> Void
    let openSettings: () -> Void

    var body: some View {
        Group {
            if let provider = model.panelProvider {
                PanelView(store: store, provider: provider, close: close, openSettings: openSettings)
            }
        }
        .environment(\.colorScheme, .dark)
    }
}

/// 에이전트 한 개의 상세 패널: 요금제, 계정 선택, 모든 한도, Codex 리셋권, 로그인.
struct PanelView: View {
    @ObservedObject var store: Store
    let provider: String
    let close: () -> Void
    let openSettings: () -> Void
    @State private var code = ""

    var body: some View {
        let account = store.selected(provider)
        VStack(alignment: .leading, spacing: 12) {
            header(account)
            if store.accounts(provider).count > 1 { accountMenu(account) }
            if let account { usage(account) }
            if let login = store.login, login.provider == provider { LoginBlock(store: store, login: login, code: $code) }
            actions(account)
            if let message = store.message {
                Text(message).font(.system(size: 11)).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(14)
        .frame(width: 320, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(white: 0.12)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color(white: 0.23)))
        .font(.system(size: 13))
        .foregroundStyle(Color(white: 0.91))
    }

    func header(_ account: Account?) -> some View {
        HStack(spacing: 8) {
            if let icon = asset("\(providerIcons[provider]!).svg") { Image(nsImage: icon).resizable().frame(width: 18, height: 18) }
            Text(providerNames[provider]!).font(.system(size: 14, weight: .bold))
            if let plan = planLabel(account?.report.plan) {
                Text(plan).font(.system(size: 11)).padding(.horizontal, 6).padding(.vertical, 2)
                    .background(Capsule().fill(Color(white: 0.2)))
            }
            Spacer()
            if store.loading {
                ProgressView().controlSize(.small)
            } else {
                Button { store.refresh(force: true) } label: { Image(systemName: "arrow.clockwise") }.buttonStyle(.plain).help(L("새로고침", "Refresh"))
            }
            Button(action: openSettings) { Image(systemName: "gearshape") }.buttonStyle(.plain).help(L("설정", "Settings"))
            Button(action: close) { Image(systemName: "xmark") }.buttonStyle(.plain)
        }
    }

    func accountMenu(_ chosen: Account?) -> some View {
        Menu {
            ForEach(store.accounts(provider)) { account in
                Button {
                    store.select(account)
                } label: {
                    let top = account.report.headline
                    Text(account.label + (top.map { "  \(Int(displayValue($0.used).rounded()))%" } ?? "  " + statusText(account.report)))
                }
            }
        } label: {
            Text(chosen?.label ?? "").lineLimit(1)
        }
        .menuStyle(.borderlessButton)
    }

    @ViewBuilder
    func usage(_ account: Account) -> some View {
        let report = account.report
        if store.accounts(provider).count == 1 {
            Text(account.label).font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(1)
        }
        if report.status != "ok" {
            Text(statusText(report) + (report.error.map { " · \($0)" } ?? "")).font(.system(size: 12)).foregroundStyle(.orange)
                .fixedSize(horizontal: false, vertical: true)
        }
        ForEach(report.windows, id: \.self) { WindowRow(window: $0) }
        if let image = report.image { WindowRow(window: image) }
        if let credits = report.reset_credits, credits.count > 0 {
            Divider()
            Text(L("리셋권 \(credits.count)장", "\(credits.count) reset credits")).font(.system(size: 12, weight: .semibold))
            ForEach(credits.credits) { credit in
                HStack {
                    Text(credit.expires.map { $0.formatted(.dateTime.month(.twoDigits).day(.twoDigits).hour().minute()) } ?? L("만료 없음", "No expiry"))
                        .font(.system(size: 12)).foregroundStyle(.secondary)
                    Spacer()
                    Button(L("사용", "Use")) { confirmConsume(account, credit) }
                }
            }
        }
    }

    func actions(_ account: Account?) -> some View {
        HStack {
            if let account, account.report.status == "expired" || provider != "antigravity" {
                Button(L("다시 로그인", "Log in again")) { store.startLogin(provider, account: account) }
            }
            // 맥 키체인은 HOME 으로 나눌 수 없어서 Antigravity 추가 계정은 리눅스에서만 된다.
            if provider != "antigravity" {
                Button(L("계정 추가", "Add account")) { store.startLogin(provider, account: nil) }
            }
        }
        .controlSize(.small)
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

struct WindowRow: View {
    let window: UsageWindow

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(window.label).font(.system(size: 12))
                Spacer()
                Text("\(Int(displayValue(window.used).rounded()))%").font(.system(size: 12, weight: .semibold))
                Text(countdown(window.reset_at)).font(.system(size: 11)).foregroundStyle(.secondary).frame(minWidth: 64, alignment: .trailing)
            }
            GeometryReader { geometry in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.1))
                    Capsule().fill(Color(usedColor(window.used))).frame(width: geometry.size.width * displayValue(window.used) / 100)
                }
            }
            .frame(height: 6)
            .animation(.easeOut(duration: 0.5), value: window.used)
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
