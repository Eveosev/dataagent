import AppKit

private let background = ProcessInfo.processInfo.environment["ORCA_BACKGROUND_LAUNCH"] == "1"

// The FDE picker is a one-shot request from the running service. It never opens a workspace.
private func chooseFDEDirectory() -> String? {
    guard !background else { return nil }
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    app.finishLaunching()
    app.activate(ignoringOtherApps: true)
    let panel = NSOpenPanel()
    panel.title = "选择本机 FDE 项目"
    panel.prompt = "选择"
    panel.canChooseFiles = false
    panel.canChooseDirectories = true
    panel.canCreateDirectories = false
    panel.allowsMultipleSelection = false
    while panel.runModal() == .OK, let url = panel.url {
        let directory = url.resolvingSymlinksInPath()
        if directory.isFileURL,
            let info = try? directory.resourceValues(forKeys: [.isDirectoryKey, .volumeIsLocalKey]),
            info.isDirectory == true, info.volumeIsLocal == true
        {
            return directory.path
        }
        panel.message = "请选择本机已有的文件夹。"
    }
    return nil
}

if CommandLine.arguments.dropFirst().first == "--choose-fde" {
    let result = try JSONEncoder().encode(chooseFDEDirectory())
    print(String(decoding: result, as: UTF8.self))
    exit(EXIT_SUCCESS)
}

#if DATAAGENT_DEVELOPMENT
private let service = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent()
private let python = service.appendingPathComponent(".venv/bin/python")
#else
private let service = Bundle.main.resourceURL!.appendingPathComponent("service")
private let python = service.appendingPathComponent("runtime/python/bin/python3.12")
#endif
private let host =
    "import sys;sys.path[:0]=['.','runtime/site'];from workbench.server.orca_host import main;main()"

private func arguments(for directory: URL) -> [String] {
    ["-IB", "-c", host, "--project", directory.path]
}

// The host rechecks project identity before writing and owns the per-project lock.
private func accepts(_ directory: URL) -> Bool {
    guard let entries = try? FileManager.default.contentsOfDirectory(atPath: directory.path) else {
        return false
    }
    return entries.contains(".dataagent-project") || entries.allSatisfy { $0 == ".DS_Store" }
}

private let mintHost = service.appendingPathComponent("bin/mint-host").path

// A headless run has no AppKit session or child process. Signals go straight to the host.
if background {
    guard let path = ProcessInfo.processInfo.environment["DATAAGENT_TEST_PROJECT"],
        path.hasPrefix("/"), accepts(URL(fileURLWithPath: path)), chdir(service.path) == 0
    else {
        exit(EX_USAGE)
    }
    if FileManager.default.isExecutableFile(atPath: mintHost) {
        setenv("DATAAGENT_MINT_HOST", mintHost, 1)
    }
    let argv =
        ([python.path] + arguments(for: URL(fileURLWithPath: path))).map { strdup($0) } + [nil]
    execv(python.path, argv)
    exit(EX_UNAVAILABLE)
}

private final class Launcher: NSObject, NSApplicationDelegate {
    private var services = [Process]()
    private var selecting = false
    private var stopping = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let application = NSMenu()
        application.addItem(
            withTitle: "退出 DataAgent", action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q")
        menu.addItem(withTitle: "DataAgent", action: nil, keyEquivalent: "").submenu = application
        let file = NSMenu(title: "文件")
        let open = file.addItem(
            withTitle: "打开项目…", action: #selector(selectProject), keyEquivalent: "o")
        open.target = self
        menu.addItem(withTitle: file.title, action: nil, keyEquivalent: "").submenu = file
        NSApp.mainMenu = menu
        selectProject()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        selectProject()
        return false
    }

    @objc private func selectProject() {
        guard !selecting, !stopping else { return }
        selecting = true
        defer {
            selecting = false
            quitIfIdle()
        }
        NSApp.activate(ignoringOtherApps: true)
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.title = "打开 DataAgent 项目"
        panel.message = "新建空文件夹，或选择已有的 DataAgent 项目。"
        panel.prompt = "在 Orca 中打开"
        let files = FileManager.default
        let home = files.homeDirectoryForCurrentUser.appendingPathComponent(
            "Documents/DataAgent Projects")
        if (try? files.createDirectory(at: home, withIntermediateDirectories: true)) != nil {
            panel.directoryURL = home
        }
        while panel.runModal() == .OK, let directory = panel.url {
            guard accepts(directory) else {
                showError("请选择空文件夹或已有的 DataAgent 项目，并确认有访问权限。")
                continue
            }
            do {
                try launch(directory)
                return
            } catch {
                showError("无法启动本地服务，请检查 DataAgent 是否安装完整。")
            }
        }
    }

    private func launch(_ project: URL) throws {
        let process = Process()
        process.currentDirectoryURL = service
        process.executableURL = python
        process.arguments = arguments(for: project)
        var environment = ProcessInfo.processInfo.environment
        if FileManager.default.isExecutableFile(atPath: mintHost) {
            environment["DATAAGENT_MINT_HOST"] = mintHost
        }
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.terminationHandler = { [weak self] child in
            DispatchQueue.main.async {
                guard let self, !self.stopping else { return }
                self.services.removeAll { $0 === child }
                if child.terminationStatus != 0 {
                    self.showError("请检查 Orca 是否已安装，项目文件夹是否可读写。")
                }
                self.quitIfIdle()
            }
        }
        try process.run()
        services.append(process)
    }

    private func showError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "无法打开项目"
        alert.informativeText = message
        alert.addButton(withTitle: "好")
        alert.runModal()
    }

    private func quitIfIdle() {
        if !selecting && services.isEmpty { NSApp.terminate(nil) }
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
        for process in services where process.isRunning {
            // Send only to our own child PID, never to Orca or a process group.
            kill(process.processIdentifier, SIGTERM)
        }
    }
}

private let delegate = Launcher()
let app = NSApplication.shared
app.setActivationPolicy(.regular)
app.delegate = delegate
signal(SIGTERM, { _ in })
private let termination = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
termination.setEventHandler { NSApp.terminate(nil) }
termination.resume()
app.run()
