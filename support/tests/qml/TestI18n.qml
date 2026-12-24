pragma Singleton
import QtQml

QtObject {
    function tr(text, value) {
        return value === undefined ? text : text.replace("%1", value);
    }
}
