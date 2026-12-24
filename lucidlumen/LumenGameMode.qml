import Quickshell
import Quickshell.Io

// Lumen is a separate Quickshell instance. Observe the built-in mode without
// starting another controller or acting on another compositor session's marker.
FileView {
    id: marker

    readonly property string runtimeDir: Quickshell.env("XDG_RUNTIME_DIR") ?? ""
    readonly property string session: Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE") ?? ""
    property bool enabled: false

    path: runtimeDir !== "" && session !== "" ? runtimeDir + "/lucid-gamemode" : ""
    preload: path !== ""
    watchChanges: path !== ""
    printErrors: false
    onFileChanged: reload()
    onLoaded: enabled = path !== "" && text().trim() === session
    onLoadFailed: enabled = false
}
