import AppKit
import Foundation

// agent_usage/cli.py 가 내보내는 JSON 형식이다.
struct Payload: Decodable {
    let accounts: [Account]
    let selected: [String: String]
    let language: String
    var settings: Settings
    let characters: CharacterList
    let character: CharacterPayload?
}

/// accounts.json 의 settings. 리눅스 위젯과 같은 키다(accounts.DEFAULT_SETTINGS).
struct Settings: Decodable {
    var refresh_minutes: Int
    var display: String
    var agents: [String]
    var indicators: Bool
    var language: String
    var alerts: Bool
    var alert_threshold: Int
    var all_accounts: Bool
    var character: String
    var size: Int
    var opacity: Int
    var always_on_top: Bool
}

struct CharacterList: Decodable {
    let current: String
    let dir: String
    let installed: [CharacterItem]
    let broken: [String: String]
}

/// 설정 창 카드용. thumb 는 평상시 모습을 작게 그린 페이지다.
struct CharacterItem: Decodable, Identifiable {
    let id: String
    let name: String
    let kind: String
    let folder: String
    let thumb: String
}

/// 고른 캐릭터의 상태별 페이지(창 크기)와 미리보기 페이지. loading_mood 는 조회 중일 때 쓸 상태다.
struct CharacterPayload: Decodable {
    let id: String
    let folder: String
    let mood: String
    let loading_mood: String
    let pages: [String: String]
    let previews: [String: String]
}

struct Account: Decodable, Identifiable {
    let provider: String
    let id: String
    let label: String
    let source: String
    let email: String?
    let duplicate_of: String?
    let registered: Bool
    let report: Report
    var key: String { "\(provider)|\(id)" }
}

struct Report: Decodable {
    let status: String
    let error: String?
    let plan: String?
    let windows: [UsageWindow]
    let headline: UsageWindow?
    let image_error: String?
    let image: UsageWindow?
    let reset_credits: Credits?
}

struct UsageWindow: Decodable, Hashable {
    let label: String
    let used: Double
    let reset_at: Date?
    let seconds: Int
    var weekly: Bool { seconds >= 604800 }
}

struct Credits: Decodable {
    let count: Int
    let credits: [Credit]
}

struct Credit: Decodable, Identifiable {
    let id: String
    let expires: Date?
}

let providerOrder = ["codex", "claude", "antigravity"]
let providerNames = ["codex": "Codex", "claude": "Claude", "antigravity": "Antigravity"]
let providerIcons = ["codex": "openai", "claude": "claude-color", "antigravity": "antigravity-color"]

var korean = Locale.preferredLanguages.first?.hasPrefix("ko") ?? false
/// 설정의 표시 방식이 "남은 양"이면 퍼센트와 링을 100 - 사용률로 그린다. 색은 사용률 기준 그대로다.
var showRemaining = false

func displayValue(_ used: Double) -> Double { showRemaining ? 100 - used : used }

func L(_ ko: String, _ en: String) -> String { korean ? ko : en }

func usedColor(_ used: Double) -> NSColor {
    used >= 90 ? NSColor(red: 0.94, green: 0.27, blue: 0.27, alpha: 1)
        : used >= 70 ? NSColor(red: 0.96, green: 0.62, blue: 0.04, alpha: 1)
        : NSColor(red: 0.13, green: 0.77, blue: 0.37, alpha: 1)
}

func countdown(_ moment: Date?, compact: Bool = false) -> String {
    guard let moment else { return "" }
    let seconds = Int(moment.timeIntervalSinceNow)
    if seconds <= 0 { return L("초기화됨", "reset") }
    let days = seconds / 86400, hours = seconds % 86400 / 3600, minutes = seconds % 3600 / 60
    if compact || !korean {
        return days > 0 ? "\(days)d \(hours)h" : hours > 0 ? "\(hours)h \(minutes)m" : "\(minutes)m"
    }
    return days > 0 ? "\(days)일 \(hours)시간" : hours > 0 ? "\(hours)시간 \(minutes)분" : "\(minutes)분"
}

func statusText(_ report: Report) -> String {
    ["expired": L("로그인 만료", "Login expired"), "limited": L("대기", "Waiting")][report.status] ?? L("오류", "Error")
}

func planLabel(_ plan: String?) -> String? {
    // Codex 는 "self_serve_business_prolite" 같은 소문자 식별자를, Claude 는 이미 표시용 이름을 준다.
    guard let plan, plan == plan.lowercased() else { return plan }
    return plan.replacingOccurrences(of: "self_serve_", with: "").replacingOccurrences(of: "_", with: " ").capitalized
}

/// Python 코어(agent_usage.cli)를 uv 로 실행한다. 코어는 앱 번들 Resources 안에 들어 있다.
enum Backend {
    static let resources = Bundle.main.resourceURL!
    static let home = FileManager.default.homeDirectoryForCurrentUser.path

    static var uv: String? {
        ["/opt/homebrew/bin/uv", "\(home)/.local/bin/uv", "/usr/local/bin/uv"].first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    static func process(_ arguments: [String]) throws -> Process {
        guard let uv else { throw BackendError(message: L("uv 를 찾지 못했습니다. brew install uv 로 설치하세요.", "uv not found. Install it with brew install uv.")) }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: uv)
        process.arguments = ["run", "--no-project", "--python", ">=3.10", "python", "-m", "agent_usage.cli"] + arguments
        process.currentDirectoryURL = resources
        var env = ProcessInfo.processInfo.environment
        // Finder 에서 연 앱은 PATH 가 짧아서 codex·agy·claude 를 못 찾는다.
        env["PATH"] = "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        // Python 의 "system" 언어는 LANGUAGE 를 먼저 본다. 맥 GUI 앱에는 없어서 시스템 선호 언어를 넘긴다.
        if env["LANGUAGE"] == nil, let language = Locale.preferredLanguages.first { env["LANGUAGE"] = language }
        process.environment = env
        return process
    }

    /// 한 줄 JSON 을 돌려주는 명령을 백그라운드에서 실행한다.
    static func run(_ arguments: [String], completion: @escaping (Result<Data, Error>) -> Void) {
        DispatchQueue.global().async {
            do {
                let process = try process(arguments)
                let out = Pipe()
                process.standardOutput = out
                process.standardError = FileHandle.nullDevice
                try process.run()
                let data = out.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                if let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let message = object["error"] as? String {
                    throw BackendError(message: message)
                }
                if process.terminationStatus != 0 || data.isEmpty {
                    throw BackendError(message: L("사용량 조회 실패 (종료 코드 \(process.terminationStatus))", "Usage fetch failed (exit \(process.terminationStatus))"))
                }
                DispatchQueue.main.async { completion(.success(data)) }
            } catch {
                DispatchQueue.main.async { completion(.failure(error)) }
            }
        }
    }
}

struct BackendError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

final class LoginState: ObservableObject {
    let provider: String
    @Published var url: URL?
    @Published var finished: String?
    var process: Process?
    var input: Pipe?
    init(provider: String) { self.provider = provider }
}

final class Store: ObservableObject {
    @Published var payload: Payload?
    @Published var loading = false
    @Published var message: String?
    @Published var login: LoginState?
    var onChange: () -> Void = {}

    static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }()

    func accounts(_ provider: String) -> [Account] { payload?.accounts.filter { $0.provider == provider && $0.registered && $0.duplicate_of == nil } ?? [] }

    func selected(_ provider: String) -> Account? {
        let items = accounts(provider)
        return items.first { $0.id == payload?.selected[provider] } ?? items.first
    }

    /// 설정에서 켠 에이전트 중 계정이 있는 것.
    var providers: [String] { providerOrder.filter { !accounts($0).isEmpty && (payload?.settings.agents.contains($0) ?? true) } }

    /// 부채꼴 항목 (provider, 계정, 배지 번호). 모든 계정 표시를 켜면 계정마다 하나씩, 번호는 계정이 여럿일 때만 붙는다.
    var fanItems: [(provider: String, account: Account?, number: Int?)] {
        providers.flatMap { provider -> [(provider: String, account: Account?, number: Int?)] in
            let mine = accounts(provider)
            if payload?.settings.all_accounts != true { return [(provider, selected(provider), nil)] }
            return mine.enumerated().map { (provider, $0.element, mine.count > 1 ? $0.offset + 1 : nil) }
        }
    }

    /// 설정 한 개를 바로 화면에 반영하고 accounts.json 에 저장한다.
    func setting(_ name: String, _ value: Any) {
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: .fragmentsAllowed), let text = String(data: data, encoding: .utf8) else { return }
        if var settings = payload?.settings {
            switch name {
            case "size": settings.size = value as! Int
            case "opacity": settings.opacity = value as! Int
            case "always_on_top": settings.always_on_top = value as! Bool
            case "display": settings.display = value as! String
            case "all_accounts": settings.all_accounts = value as! Bool
            case "alert_threshold": settings.alert_threshold = value as! Int
            case "agents": settings.agents = value as! [String]
            case "refresh_minutes": settings.refresh_minutes = value as! Int
            case "language": settings.language = value as! String
            default: break
            }
            payload?.settings = settings
            showRemaining = settings.display == "remaining"
            onChange()
        }
        Backend.run(["setting", name, text]) { result in
            if case .failure(let error) = result { self.message = error.localizedDescription }
            self.refresh()
        }
    }

    /// 조회 중에 설정을 바꾸면 끝난 뒤 한 번 더 읽는다. 아니면 진행 중이던 조회가 옛 설정을 덮어쓴다.
    private var again = false

    func refresh(force: Bool = false) {
        if loading {
            again = true
            return
        }
        loading = true
        onChange()
        Backend.run(["usage"] + (force ? ["--force"] : [])) { result in
            self.loading = false
            switch result {
            case .success(let data):
                do {
                    let payload = try Store.decoder.decode(Payload.self, from: data)
                    korean = payload.language == "ko"
                    showRemaining = payload.settings.display == "remaining"
                    self.payload = payload
                    self.message = nil
                } catch {
                    self.message = "\(error)"
                }
            case .failure(let error):
                self.message = error.localizedDescription
            }
            self.onChange()
            if self.again {
                self.again = false
                self.refresh()
            }
        }
    }

    func select(_ account: Account) {
        Backend.run(["select", account.provider, account.id]) { result in
            if case .failure(let error) = result { self.message = error.localizedDescription }
            self.refresh()
        }
    }

    func consume(_ account: Account, _ credit: Credit) {
        Backend.run(["consume", account.id, credit.id]) { result in
            switch result {
            case .success(let data):
                let code = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["code"].map { "\($0)" } ?? "?"
                self.message = L("재설정 결과: \(code)", "Reset result: \(code)")
            case .failure(let error):
                self.message = error.localizedDescription
            }
            self.refresh(force: true)
        }
    }

    /// 로그인 CLI 를 실행한다. 브라우저는 CLI 가 직접 연다. account 가 없으면 새 계정을 추가한다.
    func startLogin(_ provider: String, accountID: String? = nil) {
        closeLogin()
        let state = LoginState(provider: provider)
        login = state
        do {
            let process = try Backend.process(["login", provider] + (accountID.map { ["--account", $0] } ?? []))
            let out = Pipe(), input = Pipe()
            process.standardOutput = out
            process.standardInput = input
            process.standardError = FileHandle.nullDevice
            state.process = process
            state.input = input
            var buffer = Data()
            out.fileHandleForReading.readabilityHandler = { handle in
                let chunk = handle.availableData
                if chunk.isEmpty { handle.readabilityHandler = nil; return }
                buffer.append(chunk)
                while let newline = buffer.firstIndex(of: 10) {
                    let line = buffer[..<newline]
                    buffer.removeSubrange(...newline)
                    guard let object = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { continue }
                    DispatchQueue.main.async {
                        guard self.login === state else { return }
                        if let url = object["url"] as? String { state.url = URL(string: url) }
                        if let done = object["done"] as? Bool {
                            state.finished = done ? L("로그인 완료", "Logged in") : L("로그인 실패: ", "Login failed: ") + "\(object["message"] ?? "")"
                            self.refresh(force: true)
                        }
                        if let error = object["error"] as? String { state.finished = error }
                    }
                }
            }
            try process.run()
        } catch {
            state.finished = error.localizedDescription
        }
    }

    func sendCode(_ code: String) {
        login?.input?.fileHandleForWriting.write((code + "\n").data(using: .utf8)!)
    }

    func closeLogin() {
        try? login?.input?.fileHandleForWriting.close()
        login = nil
    }
}

/// 이 앱이 쓰는 그림은 앱 번들 Resources/assets 에 있다.
func asset(_ name: String) -> NSImage? {
    NSImage(contentsOf: Backend.resources.appendingPathComponent("assets/\(name)"))
}
