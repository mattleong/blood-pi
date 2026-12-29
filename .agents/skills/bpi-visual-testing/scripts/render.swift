// Snapshot the local, self-contained Rex HTML without opening a browser window.
import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let args = CommandLine.arguments
let path = args[1]
let html = try String(contentsOfFile: path + ".html", encoding: .utf8)
let frame = NSRect(x: 0, y: 0, width: Int(args[2])! * 12 + 48, height: Int(args[3])! * 24 + 40)
let config = WKWebViewConfiguration()
config.websiteDataStore = .nonPersistent()
config.defaultWebpagePreferences.allowsContentJavaScript = false
let web = WKWebView(frame: frame, configuration: config)

class Renderer: NSObject, WKNavigationDelegate {
    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        view.takeSnapshot(with: nil) { image, error in
            guard let raw = image?.tiffRepresentation,
                  let png = NSBitmapImageRep(data: raw)?.representation(using: .png, properties: [:])
            else {
                fputs("Could not snapshot the Rex capture\n", stderr)
                exit(1)
            }
            do {
                try png.write(to: URL(fileURLWithPath: path + ".png"), options: .atomic)
                exit(0)
            } catch {
                fputs("\(error)\n", stderr)
                exit(1)
            }
        }
    }
}

let renderer = Renderer()
web.navigationDelegate = renderer
web.loadHTMLString(html, baseURL: nil)
DispatchQueue.main.asyncAfter(deadline: .now() + 10) {
    fputs("Timed out rendering \(path)\n", stderr)
    exit(2)
}
app.run()
