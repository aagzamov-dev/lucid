import QtQuick
import QtQuick.Layouts
import Qt.labs.folderlistmodel
import Quickshell
import qs
import qs.lucidui

// Stay inside the launcher so choosing a folder doesn't take focus from the dock.
Rectangle {
    id: picker
    required property string folder
    required property url folderUrl
    required property bool saving
    required property string error
    signal navigate(string path)
    signal cancel()
    signal save()

    color: Theme.surfaceContainer
    radius: Theme.rad(20)
    MouseArea { anchors.fill: parent }
    FolderListModel {
        id: directories
        folder: picker.folderUrl
        showFiles: false
        showHidden: hidden.checked
        sortCaseSensitive: false
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.dp(20)
        spacing: Theme.dp(12)
        LText { role: "titleLarge"; text: I18n.tr("Download to folder") }
        RowLayout {
            Layout.fillWidth: true
            IconButton {
                icon: "home"
                tooltip: I18n.tr("Home")
                disabled: picker.saving
                onClicked: picker.navigate(Quickshell.env("HOME"))
            }
            IconButton {
                icon: "arrow_upward"
                tooltip: I18n.tr("Parent folder")
                disabled: picker.saving || picker.folder === "/"
                onClicked: picker.navigate(picker.folder.slice(0, picker.folder.lastIndexOf("/")) || "/")
            }
            LText {
                Layout.fillWidth: true
                text: picker.folder
                textFormat: Text.PlainText
                elide: Text.ElideMiddle
            }
            IconButton {
                id: hidden
                icon: checked ? "visibility_off" : "visibility"
                tooltip: I18n.tr("Show hidden folders")
                onClicked: checked = !checked
            }
        }
        ListView {
            id: list
            Layout.fillHeight: true
            Layout.fillWidth: true
            clip: true
            model: directories
            boundsBehavior: Flickable.StopAtBounds
            enabled: !picker.saving
            delegate: Rectangle {
                id: entry
                required property string fileName
                required property string filePath
                width: list.width
                height: Theme.dp(42)
                radius: Theme.rad(10)
                color: pointer.containsMouse ? Theme.surfaceHighest : "transparent"
                Icon { id: symbol; anchors.left: parent.left; anchors.leftMargin: Theme.dp(12); anchors.verticalCenter: parent.verticalCenter; name: "folder"; color: Theme.primary; size: Theme.dp(20) }
                LText {
                    anchors { left: symbol.right; leftMargin: Theme.dp(12); right: parent.right; verticalCenter: parent.verticalCenter }
                    text: entry.fileName
                    textFormat: Text.PlainText
                    elide: Text.ElideMiddle
                }
                MouseArea {
                    id: pointer
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    hoverEnabled: true
                    onClicked: picker.navigate(entry.filePath)
                }
            }
            LText {
                anchors.centerIn: parent
                visible: directories.status === FolderListModel.Ready && !list.count
                color: Theme.subtext
                text: I18n.tr("No subfolders")
            }
        }
        LText {
            Layout.fillWidth: true
            visible: !!picker.error
            text: picker.error
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: Theme.error
        }
        RowLayout {
            Layout.fillWidth: true
            Item { Layout.fillWidth: true }
            Button { text: I18n.tr("Cancel"); variant: "text"; disabled: picker.saving; onClicked: picker.cancel() }
            Button {
                icon: "download"
                text: picker.saving ? I18n.tr("Saving…") : I18n.tr("Save here")
                disabled: picker.saving || directories.status !== FolderListModel.Ready
                onClicked: picker.save()
            }
        }
    }
}
