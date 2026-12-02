import AppKit
import WebKit

/// 오브 대신 캐릭터를 그린다. 페이지는 Python(characters.page)이 만들고, JS 를 끈 투명 웹뷰에 띄운다.
/// 끌기·클릭은 바깥 DragView 가 모두 가져가서 웹뷰에는 마우스가 가지 않는다.
final class CharacterView: NSView {
    private let web: WKWebView
    private var shown: String?

    override init(frame: NSRect) {
        let configuration = WKWebViewConfiguration()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        web = WKWebView(frame: NSRect(origin: .zero, size: frame.size), configuration: configuration)
        // 공개 API 로는 웹뷰 배경을 투명하게 할 수 없어서 AppKit 이 읽는 키를 직접 끈다.
        web.setValue(false, forKey: "drawsBackground")
        super.init(frame: frame)
        addSubview(web)
    }

    required init?(coder: NSCoder) { fatalError() }

    /// 개발용 스냅숏: 웹뷰가 실제로 그린 내용을 PNG 로 저장한다.
    func snapshot(to url: URL) {
        web.takeSnapshot(with: nil) { image, _ in
            guard let image, let data = image.tiffRepresentation, let rep = NSBitmapImageRep(data: data) else { return }
            try? rep.representation(using: .png, properties: [:])?.write(to: url)
        }
    }

    /// loadHTMLString 은 로컬 그림을 읽지 못한다. 페이지를 설정 폴더(characters 의 부모)에 파일로 쓰고
    /// 그 폴더만 읽게 허용한 뒤, <base> 로 그림 경로를 캐릭터 폴더에 맞춘다.
    func show(_ html: String, folder: URL) {
        let key = folder.path + html
        guard key != shown else { return }
        shown = key
        let config = folder.deletingLastPathComponent().deletingLastPathComponent()
        let page = config.appendingPathComponent("character-page.html")
        let based = html.replacingOccurrences(of: "<head>", with: "<head><base href=\"\(folder.absoluteString)\">")
        do {
            try based.write(to: page, atomically: true, encoding: .utf8)
            web.loadFileURL(page, allowingReadAccessTo: config)
        } catch {
            NSLog("agent-usage: character page write failed: \(error)")
        }
    }
}
