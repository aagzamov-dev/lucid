import QtQuick
import QtTest
import TestBar

TestCase {
    name: "RemoteDesktopMigration"
    Migration { id: migration }
    function test_stock_tile_is_below_both_radios() {
        const root = { systemBigTiles: "wifi,bluetooth", systemTilesRadios: true,
            systemTileKeys: ["wifi","bluetooth","dnd"], systemTiles: "wifi,bluetooth,dnd,awake" };
        const settings = { remoteDesktopIntroduced: false };
        migration.apply(root, settings);
        compare(root.systemTiles, "wifi,bluetooth,remoteDesktop,dnd,awake");
        verify(settings.remoteDesktopIntroduced);
        migration.apply(root, settings);
        compare(root.systemTiles, "wifi,bluetooth,remoteDesktop,dnd,awake");
    }
    function test_custom_layout_keeps_its_tiles() {
        const root = { systemBigTiles: "bluetooth,wifi,profile", systemTilesRadios: true,
            systemTileKeys: ["bluetooth","wifi","profile"], systemTiles: "bluetooth,wifi,profile" };
        migration.apply(root, { remoteDesktopIntroduced: false });
        compare(root.systemTiles, "bluetooth,wifi,profile");
    }
}
