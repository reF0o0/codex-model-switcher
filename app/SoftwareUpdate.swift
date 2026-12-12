import SwiftUI
import AppKit

struct SoftwareRelease: Decodable, Sendable {
    let latest: String
    let newer: Bool
}

enum SoftwareUpdateState {
    case idle
    case checking
    case checked(SoftwareRelease)
    case installing
    case installed
    case failed(String)

    var buttonTitle: String {
        if case .checked(let release) = self, release.newer { return "更新至 \(release.latest)" }
        return "检查更新"
    }

    var working: Bool {
        switch self {
        case .checking, .installing: return true
        default: return false
        }
    }
}

extension AppModel {
    static let appVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "未知"
    static let automaticChecksKey = "check-for-updates-on-launch"

    var canOpenUpdates: Bool {
        !isPreview && !busy && !checkingAccess && !preparingSwitch && !showUpdates &&
        !showKeySheet && !confirmSwitch && UserDefaults.standard.bool(forKey: "terms-accepted-v1")
    }

    func openUpdates() {
        guard canOpenUpdates else { return }
        showUpdates = true
        if case .checked(let release) = updateState, release.newer { return }
        checkForUpdates()
    }

    func checkForUpdatesOnLaunch() {
        let defaults = UserDefaults.standard
        guard defaults.bool(forKey: Self.automaticChecksKey),
              Date().timeIntervalSince1970 - defaults.double(forKey: "last-update-check") >= 86400 else { return }
        checkForUpdates()
    }

    func checkForUpdates() {
        guard !isPreview, !updateState.working else { return }
        updateState = .checking
        let version = Self.appVersion
        DispatchQueue.global(qos: .utility).async {
            do {
                let data = try self.execute("check-update", ["current": version])
                let release = try JSONDecoder().decode(SoftwareRelease.self, from: data)
                DispatchQueue.main.async {
                    self.updateState = .checked(release)
                    UserDefaults.standard.set(Date().timeIntervalSince1970, forKey: "last-update-check")
                }
            } catch {
                DispatchQueue.main.async { self.updateState = .failed(error.localizedDescription) }
            }
        }
    }

    func installUpdate() {
        guard case .checked(let release) = updateState, release.newer, !isPreview,
              !busy, !checkingAccess, !preparingSwitch, showUpdates else { return }
        busy = true
        updateState = .installing
        let version = Self.appVersion
        let installedURL = Bundle.main.bundleURL
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                _ = try self.execute("install-update", ["current": version, "version": release.latest])
                DispatchQueue.main.async {
                    self.updateState = .installed
                    let config = NSWorkspace.OpenConfiguration()
                    config.createsNewApplicationInstance = true
                    NSWorkspace.shared.openApplication(at: installedURL, configuration: config) { running, _ in
                        DispatchQueue.main.async {
                            if running != nil {
                                NSApp.terminate(nil)
                            } else {
                                self.busy = false
                            }
                        }
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    self.busy = false
                    self.updateState = .failed(error.localizedDescription)
                }
            }
        }
    }
}

struct UpdateCommands: Commands {
    @FocusedObject private var app: AppModel?
    var body: some Commands {
        CommandGroup(after: .appInfo) {
            Button("检查更新…") { app?.openUpdates() }
                .disabled(app?.canOpenUpdates != true)
        }
    }
}

struct SoftwareUpdateView: View {
    @ObservedObject var app: AppModel
    @AppStorage(AppModel.automaticChecksKey) private var automaticChecks = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 48, height: 48)
                VStack(alignment: .leading, spacing: 4) {
                    Text("软件更新").font(.title2.bold())
                    Text("Codex 模型切换器  \(AppModel.appVersion)").foregroundStyle(.secondary)
                }
            }
            Divider()
            switch app.updateState {
            case .idle, .checking:
                ProgressView("正在检查 GitHub 正式版…").controlSize(.small)
            case .checked(let release):
                if release.newer {
                    Text("发现新版本 \(release.latest)").font(.headline)
                    Text("安装前会核对下载文件和签名，保留旧版备份。更新完成后切换器将重新启动。")
                } else if release.latest == AppModel.appVersion {
                    Text("已是最新正式版。")
                } else {
                    Text("本机版本较新。GitHub 最新正式版为 \(release.latest)。")
                }
            case .installing:
                ProgressView("正在下载、校验并安装更新…").controlSize(.small)
            case .installed:
                Text(app.busy ? "正在重新启动切换器…" : "已安装。请退出并从“应用程序”重新打开切换器。")
            case .failed(let reason):
                Text(reason).foregroundStyle(.red).textSelection(.enabled)
            }
            Toggle("启动时自动检查更新（每天最多一次）", isOn: $automaticChecks)
                .disabled(app.busy)
            HStack {
                Link("查看发布记录", destination: URL(string:"https://github.com/reF0o0/codex-model-switcher/releases")!)
                Spacer()
                Button("关闭") { app.showUpdates = false }
                    .keyboardShortcut(.cancelAction).disabled(app.busy)
                if case .checked(let release) = app.updateState, release.newer {
                    Button("安装并重新启动") { app.installUpdate() }
                        .buttonStyle(.borderedProminent).disabled(app.busy)
                } else if case .failed = app.updateState {
                    Button("重试") { app.checkForUpdates() }
                }
            }
        }
        .padding(24).frame(width: 440)
        .fixedSize(horizontal: false, vertical: true)
        .interactiveDismissDisabled(app.busy)
    }
}
