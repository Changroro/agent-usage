import AppKit
import XCTest
@testable import AgentUsage

final class PopupPlacementTests: XCTestCase {
    func testPanelFollowsLinuxFanBoundsAcrossTheScreen() {
        let model = FanModel()
        model.opened = true
        let area = NSRect(x: -1200, y: 80, width: 1200, height: 800)
        let items = providerOrder.map { (provider: $0, account: nil as Account?, number: nil as Int?) }
        // widget.py의 Fan.anchor와 panel_origin이 같은 세 위치에서 돌려준 좌표다. GTK는 픽셀 단위로 버린다.
        let cases = [(600, 400, 55, 182), (75, 735, 214, 425), (1130, 65, 556, 22)]
        for (x, y, panelX, panelY) in cases {
            let center = NSPoint(x: area.minX + CGFloat(x), y: area.minY + CGFloat(y))
            let orb = NSRect(x: center.x - 36, y: center.y - 36, width: 72, height: 72)
            model.layout(items: items, center: center, area: area, orbSize: orb.width)
            let anchor = model.anchor(orb: orb)
            let origin = FanModel.panelOrigin(anchor: anchor, size: NSSize(width: 440, height: 360), area: area)
            XCTAssertEqual(origin.x - area.minX, CGFloat(panelX), accuracy: 1)
            XCTAssertEqual(origin.y - area.minY, CGFloat(panelY), accuracy: 1)
            XCTAssertTrue(anchor.contains(orb))
        }
    }
}
