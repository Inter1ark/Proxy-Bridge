import XCTest

/// Long press on a proxy -> two cells -> HTTP. httponly.py on 127.0.0.1:18899 understands only HTTP,
/// so SOCKS5 must fail with a clear text and HTTP must work.
final class ProtocolUITests: XCTestCase {
    private func shot(_ name: String) {
        let a = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        a.name = name
        a.lifetime = .keepAlways
        add(a)
    }

    func testSwitchAndCopy() {
        let json = #"{"proxies":[{"id":1,"url":"socks5://user:pass@127.0.0.1:18899","label":"Egypt"},{"id":2,"url":"http://user:wrong@127.0.0.1:18899","label":"Second"}],"activeProxyId":1,"udpMode":"auto","dnsViaProxy":true,"nextId":3}"#
        let hex = json.utf8.map { String(format: "%02x", $0) }.joined()
        let app = XCUIApplication()
        app.launchArguments = ["-config", "<\(hex)>", "-AppleLanguages", "(ru)", "-AppleLocale", "ru_RU"]
        app.launch()
        app.tabBars.buttons["Прокси"].tap()
        let row = app.staticTexts["Egypt"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        shot("1-list")

        app.buttons["Проверить все"].tap()
        let cut = app.staticTexts.containing(NSPredicate(format: "label CONTAINS 'Соединение оборвалось'")).firstMatch
        XCTAssertTrue(cut.waitForExistence(timeout: 25))
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS 'Неверный логин или пароль'")).firstMatch.waitForExistence(timeout: 10))
        shot("2-errors")

        // a short tap still selects, a long press opens the sheet
        app.staticTexts["Second"].tap()
        XCTAssertFalse(app.staticTexts["Протокол прокси"].waitForExistence(timeout: 1))
        row.tap()
        row.press(forDuration: 0.9)
        XCTAssertTrue(app.staticTexts["Протокол прокси"].waitForExistence(timeout: 5))
        sleep(1)
        shot("3-sheet")
        app.buttons.containing(NSPredicate(format: "label BEGINSWITH 'HTTP'")).firstMatch.tap()

        let ok = app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH 'HTTP · 127.0.0.1:18899' AND label CONTAINS ' ms'")).firstMatch
        XCTAssertTrue(ok.waitForExistence(timeout: 25))
        shot("4-http-works")

        app.buttons["Скопировать прокси"].firstMatch.tap()
        shot("5-copied")
        // the list still scrolls when the finger starts on a row
        row.swipeUp()
        XCTAssertFalse(app.staticTexts["Протокол прокси"].exists)
    }
}
