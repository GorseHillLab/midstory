import Foundation

/// "Install the `midstory` command" (design, section 1): `~/.local/bin/midstory` becomes a link to a small launcher in the
/// bundle (`Contents/Resources/midstory`). `~/.local/bin/midstory` is also where uv puts its own shim, so the app refuses to
/// overwrite a `midstory` it didn't make.
public enum CommandLinkState: Equatable, Sendable {
    case absent
    /// A symbolic link; `target` is what the link says (not resolved).
    case symlink(target: String)
    case regularFile
    case directory
}

public enum CommandLinkDecision: Equatable, Sendable {
    case create
    /// Already points at this app's launcher; nothing to do.
    case alreadyInstalled
    /// A link some Midstory app made earlier, to another copy of the app (moved or updated): safe to point at this one.
    case replaceOurOwn
    /// Not ours; the sentence says what is there. Nothing is changed.
    case refuse(String)
}

public enum CommandLink {
    public static let launcherName = "midstory"

    /// True for an absolute path ending `<Something>.app/Contents/Resources/midstory`: a link into a Midstory app's launcher.
    /// A dangling one (the app was moved) still counts; the app made it.
    public static func pointsIntoMidstoryApp(_ target: String) -> Bool {
        guard target.hasPrefix("/") else { return false }
        let parts = target.split(separator: "/").map(String.init)
        guard parts.count >= 4, Array(parts.suffix(3)) == ["Contents", "Resources", launcherName] else { return false }
        return parts[parts.count - 4].lowercased().hasSuffix(".app")
    }

    public static func decide(existing: CommandLinkState, launcher: String, linkPath: String) -> CommandLinkDecision {
        switch existing {
        case .absent:
            return .create
        case .symlink(let target):
            if target == launcher { return .alreadyInstalled }
            if pointsIntoMidstoryApp(target) { return .replaceOurOwn }
            return .refuse("\(linkPath) already exists and points to \(target), which isn't a Midstory app. It may be the one `uv tool install` made. Midstory left it alone. Remove it yourself if you want the app's command instead.")
        case .regularFile:
            return .refuse("\(linkPath) already exists and Midstory didn't make it (it isn't a link into a Midstory app). It may be a file you or another tool put there. Midstory left it alone.")
        case .directory:
            return .refuse("\(linkPath) is a folder, not a command. Midstory left it alone.")
        }
    }

    /// The launcher script that `build-mac.sh` puts at `Contents/Resources/midstory` (see that script). Kept here so a test can
    /// check that it is an argument list with `-I -B` and quotes `"$@"`.
    public static let launcherScript = """
    #!/bin/sh
    # Runs the Midstory inside this app. Installed as ~/.local/bin/midstory by the app's "Install the midstory command".
    self="$0"
    while [ -L "$self" ]; do
      dir="$(cd "$(dirname "$self")" && pwd -P)"
      self="$(readlink "$self")"
      case "$self" in /*) ;; *) self="$dir/$self" ;; esac
    done
    here="$(cd "$(dirname "$self")" && pwd -P)"
    exec "$here/runtime/bin/python3" -I -B -m midstory "$@"

    """
}
