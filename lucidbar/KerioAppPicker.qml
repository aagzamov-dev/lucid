import QtQuick
import qs
import qs.lucidui

Column {
    id: picker

    property var entries: []
    property var apps: []
    signal appPicked(string id)

    spacing: Theme.dp(6)
    onVisibleChanged: {
        if (visible) {
            query.text = "";
            query.input.forceActiveFocus();
        }
    }

    TextField {
        id: query
        width: picker.width
        variant: "search"
        placeholder: I18n.tr("Search installed apps")
    }

    Repeater {
        model: picker.visible ? picker.entries.filter(entry => {
            const term = query.text.trim().toLowerCase();
            return entry.name.toLowerCase().includes(term) || entry.id.toLowerCase().includes(term);
        }) : []

        ListItem {
            id: entryRow
            required property var modelData
            readonly property bool added: picker.apps.some(app => app.id === modelData.id)
            width: picker.width
            headline: modelData.name
            icon: modelData.icon ? "" : "apps"
            clickable: !added
            leading: Image {
                visible: source.toString() !== ""
                anchors.centerIn: parent
                width: Theme.dp(24)
                height: width
                source: entryRow.modelData.icon || ""
            }
            trailing: LText {
                role: "labelMedium"
                color: entryRow.added ? Theme.subtext : Theme.primary
                text: entryRow.added ? I18n.tr("Added") : "+"
            }
            onClicked: picker.appPicked(modelData.id)
        }
    }
}
