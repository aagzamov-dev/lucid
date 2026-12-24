"""Run the real gallery in an offscreen shell with an isolated, offline CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]

FIXTURE = """
import json, sys
from pathlib import Path
liked = Path(__file__ + '.liked')
saved_items = Path(__file__ + '.saved')
waifu_id = "vehicles/test-bmw-live-wallpaper-2914"
waifu_liked = Path(__file__ + ".liked-waifu")
action = sys.argv[1]
if action == 'list' and saved_items.exists():
    rows = json.loads(saved_items.read_text())
    source = sys.argv[2]
    if source == "Saved":
        rows = [row for row in rows if row["source"] in ("Wallhaven", "Konachan", "WallpaperWaifu")]
    elif source == "LocalPacks":
        rows = [row for row in rows if row["source"] == "OS Wallpapers"]
    else:
        raise AssertionError(source)
    print(json.dumps(dict(items=rows, error="")))
elif action == 'trash':
    request = json.load(sys.stdin)
    path = Path(request["path"])
    assert path != Path(request["protect"]) and request["folder"] == str(Path.home())
    assert request["identity"] == path.name
    rows = json.loads(saved_items.read_text())
    if request["source"] != "Local":
        chosen, = [row for row in rows if row["path"] == str(path)]
        assert request["source"] == chosen["source"] and request["remote"] == chosen["remote"]
    saved_items.write_text(json.dumps([row for row in rows if row["path"] != str(path)]))
    path.unlink()
    with open(__file__ + ".calls", "a") as calls:
        print("trashed " + path.name, file=calls)
    print(json.dumps(dict(count=1, error="")))
elif action == 'excluded-paths':
    import hashlib
    excluded = hashlib.md5(b"/test/excluded.jpg").hexdigest()
    print(json.dumps(dict(pathKeys=[excluded])))
elif action == 'search':
    p = json.loads(sys.argv[2])
    if p.get("provider") == "WallpaperWaifu":
        assert p == dict(provider="WallpaperWaifu", q="bmw", category="vehicles", atleast="2560x1440", page=1), p
        with open(__file__ + ".calls", "a") as calls:
            print("Waifu search", file=calls)
        row = dict(source="WallpaperWaifu", remote=waifu_id, name="test-bmw.mp4", category="Vehicles",
                   video=True, thumb=str(Path.home() / "picture.svg"), path="", width=3840, height=2160)
        print(json.dumps(dict(page=1, lastPage=1, total=1, items=[row], error="")))
        sys.exit()
    assert p["ratios"] == "16x9"
    if p.get("provider") == "Konachan":
        if p["q"] == "slow":
            import time
            with open(__file__ + ".calls", "a") as calls:
                print("slow", file=calls)
            time.sleep(3)
        assert p == dict(provider="Konachan", q="scenic sunset", page=1, atleast="2560x1440",
                         ratios="16x9", sorting="date_added", purity="100"), p
        with open(__file__ + ".calls", "a") as calls:
            print("Konachan", file=calls)
        row = dict(source="Konachan", remote="28", name="konachan-28.jpg", category="Anime",
                   purity="sfw", thumb="data:image/jpeg;base64," + "A"*18000, path="", width=3840, height=2160)
        print(json.dumps(dict(page=1, lastPage=1, total=1, items=[row], error="")))
        sys.exit()
    with open(__file__ + ".calls", "a") as calls:
        print(p["page"], p["sorting"], file=calls)
    if p["q"] == "missing ratings":
        print(json.dumps(dict(page=p["page"], lastPage=10, total=0, items=[], error="")))
        sys.exit()
    assert p['atleast'] == '2560x1440' and p['purity'] == '100'
    page = p['page']
    rows = [dict(source='Wallhaven', remote=str(i), name=str(i), category='General',
                 thumb='', path='', width=3840, height=2160, purity='sfw')
            for i in range((page - 1) * 24, page * 24)]
    rows.append(dict(rows[0], remote="unrated", purity="unknown"))
    print(json.dumps(dict(page=page, lastPage=2, total=48, items=rows, error='')))
elif action == 'preview':
    row = json.load(sys.stdin)
    if row["source"] == "WallpaperWaifu":
        assert row["remote"] == waifu_id and row["video"] and row["category"] == "Vehicles"
        with open(__file__ + ".calls", "a") as calls:
            print("Waifu preview", file=calls)
        print(json.dumps(dict(path=str(Path.home() / "preview.webm"))))
        sys.exit()
    if row["source"] == "Local":
        import time
        time.sleep(0.6)
        print(json.dumps(dict(path=row["path"])))
        sys.exit()
    if row["remote"] == "waiting":
        import time
        with open(__file__ + ".calls", "a") as calls:
            print("preview", file=calls)
        print(json.dumps(dict(received=1, total=4)), flush=True)
        time.sleep(0.45)
        Path(__file__ + ".original").touch()
        print(json.dumps(dict(path=str(Path.home() / "picture.svg"))))
        sys.exit()
    if row["remote"] in ("slow", "next"):
        import time
        with open(__file__ + ".calls", "a") as calls:
            print(row["remote"], file=calls)
        if row["remote"] == "slow":
            print(json.dumps(dict(received=1, total=4)), flush=True)
            time.sleep(4)
            print(json.dumps(dict(path="/stale.jpg")))
        elif "--retry" in sys.argv:
            print(json.dumps(dict(path=str(Path.home() / "picture.svg"))))
        else:
            print(json.dumps(dict(sample=str(Path.home() / "picture.svg"))), flush=True)
            print(json.dumps(dict(received=3, total=4)), flush=True)
            time.sleep(0.4)
            print(json.dumps(dict(error="Transfer failed")))
        sys.exit()
    if row["source"] == "Konachan":
        assert not row["thumb"]
        print(json.dumps(dict(path="/test/original.jpg")))
        sys.exit()
    assert row["remote"] == "28" and row["source"] == "Wallhaven" and row["category"] == "General"
    row["name"] = "28"
    row["historyKey"] = "item28"
    Path(__file__ + '.history').write_text(json.dumps(row))
    print(json.dumps(dict(path='/test/28.jpg')))
elif action == 'export':
    assert sys.argv[2:] == ['--', '/test/28.jpg', str(Path.home() / 'My Pictures'), '28']
    print(json.dumps(dict(path=str(Path.home() / 'My Pictures/28.jpg'), error="")))
elif action == 'export-waifu':
    assert sys.argv[2:] == [waifu_id, str(Path.home() / "My Pictures")], sys.argv
    with open(__file__ + ".calls", "a") as calls:
        print("Waifu export", file=calls)
    print(json.dumps(dict(path=str(Path.home() / "My Pictures/test-bmw.mp4"), error="")))
elif action == 'history':
    saved = Path(__file__ + '.history')
    rows = [json.loads(saved.read_text())] if saved.exists() else []
    if rows and isinstance(rows[0], list):
        print(json.dumps(dict(items=rows[0])))
        sys.exit()
    print(json.dumps(dict(items=rows)))
elif action == 'forget':
    if sys.argv[2] == "second":
        saved = Path(__file__ + ".history")
        rows = json.loads(saved.read_text())
        saved.write_text(json.dumps([row for row in rows if row["historyKey"] != "second"]))
        with open(__file__ + ".calls", "a") as calls:
            print("forgot second", file=calls)
        print(json.dumps(dict(error="", count=1)))
        sys.exit()
    assert sys.argv[2] == "item28"
    Path(__file__ + '.history').unlink()
    print(json.dumps(dict(error="")))
elif action == 'like':
    if sys.argv[2] == "WallpaperWaifu":
        assert sys.argv[3:] == ["Vehicles", waifu_id], sys.argv
        waifu_liked.touch()
        with open(__file__ + ".calls", "a") as calls:
            print("Waifu like", file=calls)
        print(json.dumps(dict(count=1, path="/test/liked-waifu.mp4", error="")))
        sys.exit()
    if sys.argv[4] == "waiting":
        assert Path(__file__ + ".original").is_file()
        assert sys.argv[5:] == ["--local", str(Path.home() / "picture.svg")]
        with open(__file__ + ".calls", "a") as calls:
            print("liked original", file=calls)
        print(json.dumps(dict(count=1, path='/liked/waiting.jpg')))
        sys.exit()
    assert sys.argv[2:5] == ['Wallhaven','General','28']
    liked.touch()
    print(json.dumps(dict(count=1, path='/liked/28.jpg', likeKey='Wallhaven/28')))
elif action == 'set-shuffle':
    assert sys.argv[2] == '--' and sys.argv[3].startswith('Wallhaven/') and sys.argv[4] in ('on', 'off')
    if Path(__file__ + '.many').exists():
        import time
        time.sleep(0.15)
        if sys.argv[3] == 'Wallhaven/21':
            print(json.dumps(dict(error="Save failed")))
            sys.exit()
    elif sys.argv[4] == 'off':
        import time
        time.sleep(0.25)
    liked.write_text(sys.argv[4])
    print(json.dumps(dict(error='', count=1)))
elif action == 'likes':
    row = dict(path='/liked/28.jpg', likeKey='Wallhaven/28', source='Wallhaven', name='28',
               category='General', remote='28', width=3840, height=2160, thumb='',
               shuffleEnabled=not liked.exists() or liked.read_text() != 'off')
    if waifu_liked.exists():
        print(json.dumps(dict(items=[dict(source="WallpaperWaifu", name="test-bmw.mp4", remote=waifu_id,
            likeKey="WallpaperWaifu/" + waifu_id, path="/test/liked-waifu.mp4", category="Vehicles", video=True)])))
    elif Path(__file__ + '.many').exists():
        print(json.dumps(dict(items=[dict(row, likeKey=f'Wallhaven/{n}', name=str(n), path=f'/liked/{n}.jpg')
                                    for n in range(64)])))
    elif Path(__file__ + '.liked-online').exists():
        print(json.dumps(dict(items=[dict(row, source="Konachan", name="konachan-28.jpg",
            remote="28", likeKey="Konachan/28", path="/liked/kona.jpg", category="Anime")])))
    else:
        print(json.dumps(dict(items=[row] if liked.exists() else [])))
elif action == 'unlike':
    assert sys.argv[2] == 'Wallhaven/28'
    liked.unlink()
    print(json.dumps(dict(count=1)))
elif action == 'download':
    if sys.argv[2] == "WallpaperWaifu":
        assert sys.argv[3:] == ["Vehicles", waifu_id], sys.argv
        import time
        with open(__file__ + ".calls", "a") as calls:
            print("Waifu apply", file=calls)
        print(json.dumps(dict(received=1, total=4)), flush=True)
        time.sleep(0.25)
        print(json.dumps(dict(path="/test/saved-waifu.mp4", count=1, width=3840, height=2160, video=True)))
        sys.exit()
    if sys.argv[4] == "waiting":
        import time
        assert Path(__file__ + ".original").is_file()
        with open(__file__ + ".calls", "a") as calls:
            print("applied original", file=calls)
        time.sleep(0.2)
        print(json.dumps(dict(path='/test/waiting.jpg', width=3840, height=2160, count=1)))
        sys.exit()
    if sys.argv[2:] == ["Konachan", "Anime", "28"]:
        print(json.dumps(dict(path='/test/kona.jpg', width=3840, height=2160, count=1)))
        sys.exit()
    assert sys.argv[2:] == ['Wallhaven', 'General', '28']
    print(json.dumps(dict(path='/test/28.jpg', width=3840, height=2160, count=1)))
else:
    print(json.dumps(dict(items=[])))
"""

GALLERY_WINDOW = """
import QtQuick
import QtTest
import Quickshell
import qs
import qs.luciddocks
ShellRoot {
    QtObject {
        id: rotation
        property int minutes: 0
        property int picks: 0
        property bool busy: false
        property string message: ""
        function pick() { picks++ }
        function start(n) { minutes = n }
        function stop() { minutes = 0 }
    }
    TestEvent { id: events }
    function control(parent, label) {
        if (parent.visible && parent.fileName === label) return parent
        if (parent.visible && (parent.text === label || parent.tooltip === label) && parent.clicked) return parent
        for (const child of parent.children) {
            const result = control(child, label)
            if (result) return result
        }
        return null
    }
    function action(parent, label) {
        if (parent.visible && parent.text === label && parent.clicked) return parent
        for (const child of parent.children) {
            const result = action(child, label)
            if (result) return result
        }
        return null
    }
    Window {
        id: window
        visible: true
        width: 1456
        height: 846
        WallpaperGallery {
            id: gallery
            anchors.fill: parent
            localModel: ListModel {}
            shuffle: rotation
            live: false
            appliedPath: ""
            onChosen: path => appliedPath = path
            onCloseRequested: Qt.quit()
        }
    }
"""

SHELL = GALLERY_WINDOW + """
    Timer {
        interval: 80
        running: true
        repeat: true
        property int step: 0
        property real position: 0
        onTriggered: {
            const feed = gallery.children.find(child => child.nextPage !== undefined)
            switch (step) {
            case 0:
                gallery.switchMode("wall")
                break
            case 1:
                window.activeFocusItem.text = "winter"
                feed.categories = "010"
                feed.sorting = "views"
                break
            case 2:
                if (feed.loading || feed.page) {
                    console.error("Filters ran a search without submission")
                    Qt.quit()
                    return
                }
                feed.submit()
                gallery.switchMode("liked")
                break
            case 3:
                if (feed.loading) return
                if (feed.page !== 1 || !gallery.liked) {
                    console.error("Lost background search response")
                    Qt.quit()
                    return
                }
                gallery.switchMode("wall")
                if (feed.page < 1) return
                if (feed.page === 1) feed.nextPage()
                break
            case 4:
                if (feed.model.count !== 48) return
                gallery.chooseCard(28, "apply")
                break
            case 5:
                if (gallery.appliedPath !== "/test/28.jpg" || gallery.selected.remote !== "28") return
                const grid = gallery.selectedGrid
                grid.positionViewAtEnd()
                position = grid.contentY - grid.originY
                gallery.visible = false
                window.width = 900
                break
            case 6:
                window.width = 1456
                gallery.visible = true
                break
            case 7:
                if (!gallery.wall || feed.query !== "winter" || feed.categories !== "010"
                    || feed.page !== 2 || gallery.selected?.remote !== "28"
                    || position <= 0 || Math.abs(gallery.selectedGrid.contentY - gallery.selectedGrid.originY - position) > 1) {
                    console.error("Lost gallery session", feed.query, feed.page, position, gallery.selectedGrid.contentY, gallery.selectedGrid.originY, gallery.scrollOffset)
                    Qt.quit()
                    return
                }
                gallery.switchMode("liked")
                // Returning near the end must not request a page that the user
                // had not asked for before switching tabs.
                feed.lastPage = 3
                break
            case 8:
                gallery.switchMode("wall")
                break
            case 9:
                if (feed.loading || feed.page !== 2 || feed.error || gallery.selected?.remote !== "28") {
                    console.error("Returning to Wallhaven requested another page")
                    Qt.quit()
                    return
                }
                feed.lastPage = 2
                feed.sorting = "toplist"
                break
            case 10:
                if (feed.loading || !feed.dirty || feed.page !== 2) {
                    Qt.quit()
                    return
                }
                feed.sorting = "views"
                feed.submit()
                break
            case 11:
                if (feed.page < 1) return
                gallery.chooseCard(28, "select")
                if (feed.model.count < 29) { feed.nextPage(); return }
                gallery.toggleFavorite()
                break
            case 12:
                if (!gallery.saved) return
                gallery.switchMode("liked")
                break
            case 13:
                if (!gallery.liked || gallery.selected?.path !== "/liked/28.jpg") return
                control(gallery, "Shuffle now").clicked()
                control(gallery, "5 min").clicked()
                if (rotation.picks !== 1 || rotation.minutes !== 5) return
                gallery.visible = false
                gallery.visible = true
                if (rotation.minutes !== 5) return
                control(gallery, "Custom").clicked()
                window.activeFocusItem.text = "27"
                control(gallery, "Start").clicked()
                if (rotation.minutes !== 27) return
                control(gallery, "Manual").clicked()
                control(gallery, "Shuffle now").clicked()
                if (rotation.picks !== 2) return
                if (rotation.minutes !== 0) return
                gallery.toggleFavorite()
                if (!gallery.confirming) return
                gallery.removeLike()
                break
            case 14:
                if (gallery.results.length || gallery.busy) return
                gallery.switchMode("wall")
                gallery.chooseCard(28, "preview")
                break
            case 15:
                if (!gallery.preview) return
                const download = control(gallery, "Download…")
                if (!download || !control(gallery, "Like") || !control(gallery, "Apply")) {
                    console.error("Missing preview actions")
                    Qt.quit()
                    return
                }
                if (download.disabled) return
                download.clicked()
                break
            case 16:
                if (!control(gallery, "Save here")) return
                control(gallery, "Cancel").clicked()
                if (!gallery.preview) return
                control(gallery, "Download…").clicked()
                break
            case 17:
                if (!control(gallery, "My Pictures")) return
                events.mouseClick(control(gallery, "My Pictures"), 12, 12, Qt.LeftButton, Qt.NoModifier, 1)
                break
            case 18:
                if (control(gallery, "Save here").disabled) return
                control(gallery, "Save here").clicked()
                break
            case 19:
                if (!gallery.preview || !gallery.message.includes("My Pictures/28.jpg")) return
                control(gallery, "Like").clicked()
                break
            case 20:
                if (!gallery.saved || !gallery.preview) return
                gallery.appliedPath = ""
                control(gallery, "Apply").clicked()
                if (gallery.appliedPath !== "/test/28.jpg" || control(gallery, "Download…")) return
                gallery.switchMode("history")
                break
            case 21:
                if (gallery.selected?.historyKey !== "item28") return
                if (gallery.results.length !== 1) {
                    console.error("Unexpected history entries")
                    Qt.quit()
                    return
                }
                break
            case 22:
                window.activeFocusItem.text = "28"
                gallery.visible = false
                break
            case 23:
                gallery.visible = true
                break
            case 24:
                if (!gallery.history || window.activeFocusItem.text !== "28" || gallery.selected?.historyKey !== "item28") {
                    console.error("History state was lost")
                    Qt.quit()
                    return
                }
                gallery.forgetHistory("item28")
                break
            case 25:
                if (gallery.results.length) return
                gallery.switchMode("wall")
                break
            case 26:
                gallery.resolution = 3
                window.activeFocusItem.text = "winter stars"
                gallery.chooseCard(29, "select")
                gallery.selectedGrid.positionViewAtEnd()
                position = gallery.selectedGrid.contentY - gallery.selectedGrid.originY
                gallery.switchMode("local")
                break
            case 27:
                gallery.switchSource(1)
                gallery.category = "Nature"
                gallery.resolution = 2
                window.activeFocusItem.text = "forest"
                gallery.switchMode("liked")
                break
            case 28:
                window.activeFocusItem.text = "my likes"
                gallery.switchMode("history")
                break
            case 29:
                if (window.activeFocusItem.text !== "28") {
                    console.error("Lost History query on tab switch")
                    Qt.quit()
                    return
                }
                gallery.switchMode("wall")
                break
            case 30:
                if (feed.query !== "winter stars" || !feed.dirty || feed.sorting !== "views"
                    || feed.categories !== "010" || gallery.resolution !== 3 || feed.page !== 2
                    || gallery.selected?.remote !== "29" || position <= 0
                    || Math.abs(gallery.selectedGrid.contentY - gallery.selectedGrid.originY - position) > 1) {
                    console.error("Lost Wallhaven tab state", feed.query, gallery.resolution,
                        gallery.selected?.remote, position, gallery.selectedGrid.contentY - gallery.selectedGrid.originY,
                        gallery.scrollOffset, gallery.selectedGrid.contentHeight, gallery.selectedGrid.height)
                    Qt.quit()
                    return
                }
                gallery.switchMode("liked")
                break
            case 31:
                if (window.activeFocusItem.text !== "my likes") {
                    console.error("Lost Liked query on tab switch")
                    Qt.quit()
                    return
                }
                gallery.switchMode("local")
                break
            case 32:
                if (gallery.resolution !== 2 || gallery.category !== "Nature" || gallery.sourceIndex !== 1
                    || window.activeFocusItem.text !== "forest") {
                    console.error("Lost Local tab state")
                    Qt.quit()
                    return
                }
                window.activeFocusItem.text = ""
                gallery.live = true
                gallery.localModel.append({name: "Ocean", path: "/test/ocean.mp4", thumb: "", trashIdentity: "", pixelWidth: 3840, pixelHeight: 2160})
                break
            case 33:
                if (gallery.results.length !== 1 || gallery.results[0].name !== "Ocean") {
                    console.error("Still-image pack filtered live wallpapers")
                    Qt.quit()
                    return
                }
                gallery.live = false
                break
            default:
                if (gallery.category === "Nature" && !gallery.wall && gallery.visible && feed.model.count === 48)
                    console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 6000; running: true; onTriggered: Qt.quit() }
}
"""


ONLINE_SHELL = GALLERY_WINDOW + """
    property int step: 0
    function fail(reason) { console.error(reason); Qt.quit() }
    Timer {
        interval: 55
        repeat: true
        running: true
        onTriggered: {
            if (gallery.busy || gallery.restoringView) return
            const feed = gallery.feed
            switch (step) {
            case 0:
                if (!control(gallery, "Online")) return fail("Missing Online tab")
                control(gallery, "Online").clicked()
                break
            case 1:
                if (feed.submitted || gallery.provider !== "Wallhaven") return fail("Unexpected initial search")
                control(gallery, "All categories  ▾").clicked()
                break
            case 2:
                events.mouseClick(gallery.testOptions.itemAtIndex(2), 20, 15, Qt.LeftButton, Qt.NoModifier, 1)
                if (feed.parameters.q !== "car" || feed.parameters.categories !== "010")
                    return fail("Anime cars search filters")
                gallery.submitSearch(false)
                break
            case 3:
                if (feed.loading || !feed.page) return
                if (feed.total !== 48 || feed.model.count !== 24) return fail("Wallhaven total")
                control(gallery, "Konachan").clicked()
                break
            case 4:
                if (feed.submitted || feed.model.count || gallery.provider !== "Konachan") return fail("Provider isolation")
                if (feed.parameters.purity !== "100") return fail("Wrong search parameters")
                control(gallery, "All categories  ▾").clicked()
                break
            case 5:
                events.mouseClick(gallery.testOptions.itemAtIndex(1), 20, 15, Qt.LeftButton, Qt.NoModifier, 1)
                window.activeFocusItem.text = "sunset"
                break
            case 6:
                if (feed.loading || feed.submitted) return fail("Search ran while editing")
                gallery.submitSearch(false)
                break
            case 7:
                if (feed.loading || !feed.page) return
                if (feed.total !== 1 || gallery.selected?.source !== "Konachan"
                    || gallery.availablePath !== "/liked/kona.jpg") return fail("Konachan total or liked original")
                gallery.openPreview()
                break
            case 8:
                if (!gallery.previewOriginal) return
                if (gallery.previewOriginal !== "/test/original.jpg") return fail("Wrong preview")
                gallery.applySelection()
                break
            case 9:
                if (gallery.appliedPath !== "/test/kona.jpg" || gallery.selected?.path !== gallery.appliedPath)
                    return fail("Konachan manual download/apply")
                control(gallery, "Wallhaven").clicked()
                break
            case 10:
                if (feed.parameters.purity !== "100" || feed.topic !== "car" || feed.total !== 48 || feed.model.count !== 24 || feed.dirty)
                    return fail("Lost Wallhaven state")
                control(gallery, "Konachan").clicked()
                break
            default:
                if (feed.query !== "sunset" || feed.dirty || gallery.selected?.path !== "/test/kona.jpg")
                    return fail("Lost Konachan state")
                console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 5000; running: true; onTriggered: fail("Online timeout " + step) }
}
"""


WAIFU_SHELL = GALLERY_WINDOW + """
    property int step: 0
    property bool sawProgress: false
    function fail(reason) { console.error(reason); Qt.quit() }
    Timer {
        interval: 35
        repeat: true
        running: true
        onTriggered: {
            if (gallery.restoringView) return
            switch (step) {
            case 0: control(gallery, "Online").clicked(); break
            case 1:
                window.activeFocusItem.text = "winter"
                const tab = control(gallery, "WallpaperWaifu")
                if (!tab) return fail("Missing WallpaperWaifu")
                tab.clicked()
                break
            case 2:
                if (gallery.provider !== "WallpaperWaifu" || gallery.resolution !== 0)
                    return fail("Wrong Waifu defaults")
                control(gallery, "All categories  ▾").clicked()
                break
            case 3:
                const vehicles = gallery.testOptions.itemAtIndex(12)
                if (!vehicles) { gallery.testOptions.positionViewAtIndex(12, ListView.Contain); return }
                events.mouseClick(vehicles, 20, 15, Qt.LeftButton, Qt.NoModifier, 1)
                window.activeFocusItem.text = "bmw"
                control(gallery, "Search").clicked()
                break
            case 4:
                if (gallery.feed.loading || gallery.selected?.source !== "WallpaperWaifu") return
                if (gallery.testVideo.item) return fail("Video player started for a grid thumbnail")
                gallery.openPreview()
                break
            case 5:
                if (!gallery.testVideo.ready) return
                if (gallery.testVideo.item.player.audioOutput || gallery.previewOriginal)
                    return fail("Preview should use muted sample playback")
                gallery.dismiss()
                if (gallery.testVideo.item) return fail("Video preview was retained after close")
                control(gallery, "Wallhaven").clicked()
                break
            case 6:
                if (window.activeFocusItem.text !== "winter") return fail("Wallhaven query was lost")
                control(gallery, "WallpaperWaifu").clicked()
                break
            case 7:
                if (window.activeFocusItem.text !== "bmw" || gallery.feed.topic !== "vehicles" || gallery.feed.model.count !== 1)
                    return fail("Waifu tab state was lost")
                gallery.openPreview()
                control(gallery, "Download…").clicked()
                break
            case 8:
                const folder = control(gallery, "My Pictures")
                if (!folder) return
                events.mouseClick(folder, 12, 12, Qt.LeftButton, Qt.NoModifier, 1)
                break
            case 9:
                const save = control(gallery, "Save here")
                if (!save || save.disabled) return
                save.clicked()
                break
            case 10:
                if (gallery.pickingFolder || !gallery.message.includes("test-bmw.mp4")) return
                control(gallery, "Like").clicked()
                break
            case 11:
                if (gallery.busy || !gallery.saved) return
                control(gallery, "Apply").clicked()
                break
            default:
                if (gallery.progress.includes("25%")) sawProgress = true
                if (gallery.appliedPath !== "/test/saved-waifu.mp4") return
                if (!sawProgress || gallery.preview) return fail("Missing apply progress or preview cleanup")
                console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 5500; running: true; onTriggered: fail("Waifu test timed out at step " + step) }
}
"""


EMPTY_PAGES = GALLERY_WINDOW + """
    Timer {
        interval: 40
        running: true
        repeat: true
        property int ticks: 0
        onTriggered: {
            if (!gallery.wall) {
                gallery.switchMode("wall")
                return
            }
            if (!gallery.feed.submitted) {
                window.activeFocusItem.text = "missing ratings"
                gallery.submitSearch(false)
                return
            }
            if (gallery.feed.page === 3 && !gallery.feed.loading && ++ticks >= 5) {
                console.log("GALLERY PASSED")
                Qt.quit()
            }
        }
    }
    Timer { interval: 1500; running: true; onTriggered: Qt.quit() }
}
"""


SAVED_ONLINE = GALLERY_WINDOW + """
    Timer {
        interval: 40
        running: true
        repeat: true
        property int step: 0
        onTriggered: {
            if (gallery.busy || gallery.restoringView) return
            const base = Quickshell.env("HOME") + "/Pictures/wallpapers/Downloaded/"
            const wall = base + "Wallhaven/General/online.svg"
            const kona = base + "Konachan/Anime/kona.svg"
            const waifu = base + "WallpaperWaifu/Vehicles/waifu.mp4"
            switch (step) {
            case 0:
                gallery.appliedPath = wall
                gallery.localModel.append({name:"Injected online", path:wall, trashIdentity:"", pixelWidth:3840, pixelHeight:2160})
                if (gallery.results.some(row => row.path === wall)) return Qt.quit()
                control(gallery, "Online").clicked()
                break
            case 1:
                if (gallery.provider !== "Wallhaven") return Qt.quit()
                window.activeFocusItem.text = "winter"
                gallery.resolution = 3
                const tab = control(gallery, "Saved")
                if (!tab) return Qt.quit()
                tab.clicked()
                break
            case 2: {
                if (gallery.selectedGrid.count !== 3) return
                if (gallery.results.some(row => ![wall, kona, waifu].includes(row.path))) return Qt.quit()
                const index = gallery.results.findIndex(row => row.path === wall)
                const active = gallery.selectedGrid.itemAtIndex(index)
                const button = active && control(active, "Move to Trash")
                if (!button || !button.disabled) return Qt.quit()
                window.activeFocusItem.text = "kona"
                gallery.resolution = 2
                control(gallery, "From Konachan").clicked()
                control(gallery, "Wallhaven").clicked()
                break
            }
            case 3:
                if (gallery.provider !== "Wallhaven" || window.activeFocusItem.text !== "winter" || gallery.resolution !== 3)
                    return Qt.quit()
                control(gallery, "Saved").clicked()
                break
            case 4:
                if (window.activeFocusItem.text !== "kona" || gallery.resolution !== 2 || gallery.savedProviderFilter !== "Konachan")
                    return Qt.quit()
                if (gallery.selectedGrid.count !== 1 || gallery.selected?.path !== kona) return
                control(gallery.selectedGrid.itemAtIndex(0), "Move to Trash").clicked()
                if (gallery.pendingTrash?.path !== kona || !gallery.confirming) return Qt.quit()
                action(gallery, "Move to Trash").clicked()
                break
            default:
                if (gallery.confirming || gallery.results.length) return
                control(gallery, "All sources").clicked()
                window.activeFocusItem.text = ""
                if (gallery.results.length === 2 && gallery.results.some(row => row.path === wall)
                    && gallery.results.some(row => row.path === waifu && row.video))
                    console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 3000; running: true; onTriggered: Qt.quit() }
}
"""


LOCAL_TRASH = GALLERY_WINDOW + """
    Timer {
        interval: 40
        running: true
        repeat: true
        property int step: 0
        onTriggered: {
            if (gallery.busy || gallery.restoringView) return
            const dir = Quickshell.env("HOME")
            const grid = gallery.selectedGrid
            switch (step) {
            case 0:
                for (const name of ["picture.svg", "keep.svg"])
                    gallery.localModel.append({name, path:dir + "/" + name, trashIdentity:name, pixelWidth:3840, pixelHeight:2160})
                gallery.appliedPath = dir + "/keep.svg"
                break
            case 1: {
                if (grid.count !== 3) return
                const active = grid.itemAtIndex(gallery.results.findIndex(row => row.name === "keep.svg"))
                const button = active && control(active, "Move to Trash")
                if (!button || !button.disabled) return Qt.quit()
                const pack = grid.itemAtIndex(gallery.results.findIndex(row => row.source === "OS Wallpapers"))
                control(pack, "Move to Trash").clicked()
                if (gallery.pendingTrash?.source !== "OS Wallpapers") return Qt.quit()
                action(gallery, "Move to Trash").clicked()
                break
            }
            case 2: {
                if (grid.count !== 2) return
                const local = grid.itemAtIndex(gallery.results.findIndex(row => row.name === "picture.svg"))
                control(local, "Move to Trash").clicked()
                if (gallery.pendingTrash?.path !== dir + "/picture.svg") return Qt.quit()
                action(gallery, "Move to Trash").clicked()
                break
            }
            case 3:
                if (grid.count !== 1 || gallery.localModel.count !== 1) return
                gallery.localModel.clear()
                gallery.live = true
                gallery.localModel.append({name:"Ocean", path:dir + "/ocean.mp4", trashIdentity:"ocean.mp4",
                    pixelWidth:3840, pixelHeight:2160})
                break
            case 4:
                if (grid.count !== 1) return
                control(grid.itemAtIndex(0), "Move to Trash").clicked()
                if (gallery.pendingTrash?.path !== dir + "/ocean.mp4") return Qt.quit()
                action(gallery, "Move to Trash").clicked()
                break
            default:
                if (grid.count || gallery.localModel.count) return
                console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 3500; running: true; onTriggered: Qt.quit() }
}
"""


LOCAL_PREVIEW = GALLERY_WINDOW + """
    Timer {
        interval: 40
        running: true
        repeat: true
        property int step: 0
        onTriggered: {
            if (gallery.busy || gallery.restoringView) return
            if (step === 0) {
                gallery.localModel.append({name:"local", path:Quickshell.env("HOME") + "/picture.svg",
                    thumb:"", trashIdentity:"", pixelWidth:3840, pixelHeight:2160})
                step++
            } else if (step === 1 && gallery.selectedGrid.count) {
                gallery.chooseCard(0, "preview")
                step++
            } else if (step === 2 && gallery.testThumb.visible && gallery.testThumb.status === Image.Ready) {
                gallery.dismiss()
                console.log("GALLERY PASSED")
                Qt.quit()
            }
        }
    }
    Timer { interval: 2000; running: true; onTriggered: Qt.quit() }
}
"""


PROGRESSIVE = GALLERY_WINDOW + """
    Timer {
        interval: 40
        running: true
        repeat: true
        property int step: 0
        onTriggered: {
            if (gallery.restoringView || gallery.busy) return
            const feed = gallery.feed
            const records = gallery.children.find(child => child.previewPath !== undefined)
            switch (step) {
            case 0: gallery.switchMode("wall", "Konachan"); break
            case 1:
                for (const remote of ["slow", "next"])
                    feed.model.append({entry: {source:"Konachan", remote, name:remote, category:"Anime",
                        thumb: Quickshell.env("HOME") + "/picture.svg", path:"", purity:"sfw"}})
                gallery.chooseCard(0, "preview")
                break
            case 2:
                if (records.received !== 1 || records.total !== 4) return
                if (!gallery.testThumb.visible || gallery.testThumb.status !== Image.Ready) return
                if (control(gallery, "Apply").disabled) return Qt.quit()
                control(gallery, "Apply").clicked()
                gallery.chooseCard(1, "preview")
                if (records.received || gallery.previewOriginal) return Qt.quit()
                break
            case 3:
                if (records.received !== 3 || !gallery.testSample.visible || gallery.testSample.status !== Image.Ready) return
                if (gallery.previewOriginal || control(gallery, "Download…").disabled) return Qt.quit()
                control(gallery, "Download…").clicked()
                break
            case 4:
                if (records.previewError !== "Transfer failed" || !control(gallery,"Retry")) return
                if (gallery.appliedPath || gallery.pickingFolder) return Qt.quit()
                control(gallery,"Retry").clicked()
                break
            default:
                if (!gallery.previewOriginal.endsWith("picture.svg") || gallery.testLarge.status !== Image.Ready) return
                if (!control(gallery,"Retry") && !gallery.testSample.visible && !gallery.pickingFolder)
                    console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 3000; running: true; onTriggered: Qt.quit() }
}
"""


WAIT_FOR_PREVIEW = GALLERY_WINDOW + """
    Timer {
        interval: 30
        running: true
        repeat: true
        property int step: 0
        property bool checkedSaving: false
        onTriggered: {
            if (gallery.restoringView) return
            if (gallery.busy) {
                if (step === 3 && "ACTION" === "Apply" && !checkedSaving) {
                    gallery.openPreview()
                    if (gallery.preview) return Qt.quit()
                    checkedSaving = true
                }
                return
            }
            const records = gallery.children.find(child => child.previewPath !== undefined)
            switch (step) {
            case 0: gallery.switchMode("wall", "Konachan"); break
            case 1:
                gallery.feed.model.append({entry: {source:"Konachan", remote:"waiting", name:"waiting",
                    category:"Anime", thumb:"", path:"", purity:"sfw"}})
                gallery.chooseCard(0, "preview")
                break
            case 2: {
                if (records.received !== 1) return
                const button = control(gallery, "ACTION")
                if (!button || button.disabled || gallery.previewOriginal) return Qt.quit()
                button.clicked()
                if (!gallery.preview || gallery.busy || !button.disabled) return Qt.quit()
                break
            }
            default:
                if (!(COMPLETE)) return
                if ("ACTION" === "Apply" && !checkedSaving) return Qt.quit()
                console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 2500; running: true; onTriggered: Qt.quit() }
}
"""


HISTORY_DELETE = GALLERY_WINDOW + """
    Timer {
        interval: 30
        running: true
        repeat: true
        property int step: 0
        onTriggered: {
            if (gallery.restoringView) return
            if (step === 0) {
                gallery.switchMode("history")
                step++
            } else if (step === 1 && gallery.selectedGrid.count === 2) {
                const card = gallery.selectedGrid.itemAtIndex(1)
                const button = card && control(card, "Remove from history")
                if (!button || button.disabled || gallery.selected?.historyKey !== "first") return
                events.mouseClick(button, 10, 10, Qt.LeftButton, Qt.NoModifier, 1)
                step++
            } else if (step === 2 && gallery.selectedGrid.count === 1) {
                if (gallery.selected?.historyKey === "first") console.log("GALLERY PASSED")
                Qt.quit()
            }
        }
    }
    Timer { interval: 2000; running: true; onTriggered: Qt.quit() }
}
"""


CLOSE_KONACHAN = GALLERY_WINDOW + """
    Timer {
        interval: 220
        running: true
        repeat: true
        property int step: 0
        onTriggered: {
            switch (step++) {
            case 0:
                gallery.switchMode("wall", "Konachan")
                break
            case 1:
                window.activeFocusItem.text = "slow"
                gallery.submitSearch(false)
                break
            case 2:
                if (!gallery.feed.loading) return Qt.quit()
                gallery.visible = false
                break
            case 4:
                if (!gallery.feed.loading) console.log("GALLERY PASSED")
                Qt.quit()
            }
        }
    }
}
"""


SHUFFLE_SCROLL_SHELL = GALLERY_WINDOW + """
    property int step: 0
    property real offset: 0
    property var neighbor
    function fail(reason) { console.error(reason); Qt.quit() }
    Timer {
        interval: 40
        repeat: true
        running: true
        onTriggered: {
            const grid = gallery.selectedGrid
            if (gallery.busy || gallery.restoringView) return
            switch (step) {
            case 0:
                gallery.switchMode("liked")
                break
            case 1:
                if (grid.count !== 64) return
                if (gallery.shuffleFilter !== "enabled") return fail("Incorrect default filter")
                gallery.scrollOffset = -1
                grid.positionViewAtIndex(20, GridView.Beginning)
                break
            case 2: {
                const toggle = control(grid.itemAtIndex(20), "Exclude from shuffle")
                if (!toggle || toggle.disabled) return
                offset = grid.contentY - grid.originY
                if (offset < grid.cellHeight) return fail("Not scrolled")
                neighbor = grid.itemAtIndex(19)
                events.mouseClick(toggle, 12, 12, Qt.LeftButton, Qt.NoModifier, 1)
                if (gallery.results.length !== 63) return fail("Toggle waited for disk")
                break
            }
            case 3:
                if (Math.abs(grid.contentY - grid.originY - offset) > 1 || grid.count !== 63)
                    return fail("Shuffle toggle reset grid")
                if (!neighbor || neighbor !== grid.itemAtIndex(19)) return fail("Unchanged card recreated")
                const toggle = control(grid.itemAtIndex(20), "Exclude from shuffle")
                if (!toggle || toggle.disabled) return
                gallery.setShuffle(gallery.results[20], false)
                break
            default:
                // The CLI reply can appear a tick after the process reports idle.
                if (gallery.message !== "Save failed") return
                if (gallery.results[20]?.name !== "21" ||
                    Math.abs(grid.contentY - grid.originY - offset) > 1) return fail("Save failure lost row or position")
                console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 5000; running: true; onTriggered: fail("Scroll test timeout " + step) }
}
"""


SHUFFLE_FILTER_SHELL = GALLERY_WINDOW + """
    property int step: 0
    function fail(reason) {
        console.error(reason)
        Qt.quit()
    }
    Timer {
        interval: 30
        repeat: true
        running: true
        onTriggered: {
            if (gallery.busy || gallery.restoringView) return
            switch (step) {
            case 0:
                if (!gallery.pathsReady) return
                gallery.localModel.append({name: "A older", path: "/test/older.jpg", thumb: "", trashIdentity:"",
                    pixelWidth: 3840, pixelHeight: 2160, modifiedAt: 100})
                gallery.localModel.append({name: "Excluded", path: "/test/excluded.jpg", thumb: "", trashIdentity:"",
                    pixelWidth: 3840, pixelHeight: 2160, modifiedAt: 500})
                gallery.localModel.append({name: "Z newer", path: "/test/newer.jpg", thumb: "", trashIdentity:"",
                    pixelWidth: 3840, pixelHeight: 2160, modifiedAt: 300})
                gallery.library = [{name: "M downloaded", path: "/test/download.jpg", thumb: "",
                    width: 3840, height: 2160, modifiedAt: 200, category: "", source: "Downloaded"}]
                if (gallery.results.map(row => row.name).join() !== "Z newer,M downloaded,A older")
                    return fail("Local files and downloads were not merged newest first")
                gallery.localModel.setProperty(0, "modifiedAt", 400)
                if (gallery.results[0].name !== "A older")
                    return fail("Local sort did not update when a file changed")
                gallery.switchMode("liked")
                break
            case 1: {
                if (!gallery.results.length) return
                const toggle = control(gallery, "Exclude from shuffle")
                if (!toggle || !control(gallery, "Shuffle enabled (1)")) return fail("Missing shuffle controls")
                if (toggle.disabled) return
                events.mouseClick(toggle, 12, 12, Qt.LeftButton, Qt.NoModifier, 1)
                break
            }
            case 2:
                if (!control(gallery, "Excluded (1)")) return
                control(gallery, "Shuffle enabled (0)").clicked()
                if (gallery.results.length) return fail("Excluded wallpaper remained in the enabled filter")
                control(gallery, "Excluded (1)").clicked()
                if (Prefs.wallpaperShuffleFilter !== "excluded") return fail("Shuffle filter not saved")
                if (gallery.results.length !== 1) return fail("Excluded wallpaper disappeared from Liked")
                gallery.switchMode("local")
                break
            case 3:
                gallery.switchMode("liked")
                break
            case 4: {
                const toggle = control(gallery, "Include in shuffle")
                if (!toggle || toggle.disabled) return
                if (gallery.results[0]?.shuffleEnabled !== false) return fail("Lost persisted exclusion")
                events.mouseClick(toggle, 12, 12, Qt.LeftButton, Qt.NoModifier, 1)
                break
            }
            case 5:
                if (!control(gallery, "Shuffle enabled (1)")) return
                if (gallery.results.length) return fail("Enabled wallpaper remained in the excluded filter")
                control(gallery, "All (1)").clicked()
                if (gallery.results.length !== 1 || !gallery.results[0].shuffleEnabled)
                    return fail("The enabled wallpaper is missing from All")
                break
            case 6: {
                const toggle = control(gallery, "Exclude from shuffle")
                if (!toggle || toggle.disabled) return
                events.mouseClick(toggle, 12, 12, Qt.LeftButton, Qt.NoModifier, 1)
                // Reopen before the slow write completes. A stale read must not undo it.
                gallery.visible = false
                gallery.visible = true
                break
            }
            default:
                if (gallery.results.length !== 1 || !control(gallery, "Include in shuffle"))
                    return fail("All should update the toggle without removing the card")
                console.log("GALLERY PASSED")
                Qt.quit()
            }
            ++step
        }
    }
    Timer { interval: 5000; running: true; onTriggered: fail("Shuffle filter test timed out at step " + step) }
}
"""

SCROLL_SHELL = GALLERY_WINDOW + """
    Timer {
        interval: 60
        running: true
        repeat: true
        property int step: 0
        property real offset: 0
        function fail(reason) {
            console.error(reason, gallery.selectedGrid.contentY)
            Qt.quit()
        }
        function wheel(delta) {
            events.mouseWheel(gallery.selectedGrid, 100, 100, Qt.NoButton, Qt.NoModifier, 0, delta, 1)
        }
        onTriggered: {
            const grid = gallery.selectedGrid
            const y = grid.contentY - grid.originY
            const notch = Qt.styleHints.wheelScrollLines * 24 * 2.5
            switch (++step) {
            case 1:
                window.width = 2258
                for (let i = 0; i < 50; ++i)
                    gallery.localModel.append({name:"test"+i, path:"", thumb:"", trashIdentity:"", pixelWidth:3840, pixelHeight:2160})
                break
            case 3:
                if (grid.columns !== 5 || grid.cellWidth !== 451) return fail("Unexpected large card size")
                wheel(-120)
                break
            case 10:
                if (Math.abs(y - notch) > 1) return fail("Wrong single notch distance")
                wheel(-120)
                wheel(-120)
                break
            case 17:
                if (y <= 3 * notch || y > 4 * notch) return fail("Unbounded or missing acceleration")
                offset = y
                wheel(-120)
                wheel(120)
                break
            case 24:
                if (y >= offset) return fail("Direction change retained forward momentum")
                offset = y
                grid.scrollBy(-12, -120)
                break
            case 31:
                if (Math.abs(y - offset - 30) > 1) return fail("Touchpad pixel delta lost")
                grid.positionViewAtEnd()
                wheel(-120)
                break
            case 38:
                if (Math.abs(y - grid.contentHeight + grid.height) > 1) return fail("Overscrolled last row")
                wheel(120)
                gallery.switchMode("liked")
                break
            case 45:
                if (!gallery.liked || Math.abs(y) > 1) return fail("Momentum carried into Liked")
                console.log("GALLERY PASSED")
                Qt.quit()
            }
        }
    }
    Timer { interval: 5000; running: true; onTriggered: Qt.quit() }
}
"""


class WallpaperShortcutTests(unittest.TestCase):
    def test_super_b_closes_the_open_picker_or_opens_at_cursor(self):
        dock = (ROOT / "luciddocks/Dock.qml").read_text()
        handler = dock.split("function wallpaper(): void {", 1)[1].split("\n        }", 1)[0]
        subprocess.run(["node", "-e", """
            const assert = require("node:assert/strict")
            function press(dockWindow) {
        """ + handler + """
            }
            for (const menuOpen of [true, false]) {
                for (const pickerMode of [true, false]) {
                    const current = { menuOpen, pickerMode }
                    const opened = []
                    press({ openDock: () => current, openMenuAtCursor: mode => opened.push(mode) })
                    assert.equal(current.menuOpen, menuOpen && !pickerMode)
                    assert.deepEqual(opened, menuOpen && pickerMode ? [] : ["wallpaper"])
                }
            }
        """], check=True)


@unittest.skipUnless(shutil.which("qs"), "requires QuickShell")
class WallhavenGalleryTests(unittest.TestCase):
    def test_page_apply_search_and_return_to_local(self):
        self.assertEqual(self.run_gallery(SHELL), ["1 views", "2 views"])

    def test_online_switching_and_category_search(self):
        self.assertEqual(self.run_gallery(ONLINE_SHELL), ["1 date_added", "Konachan"])

    def test_waifu_is_a_separate_provider_and_saves_full_videos(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("requires ffmpeg to build a video fixture")
        self.assertEqual(self.run_gallery(WAIFU_SHELL), [
            "Waifu search", "Waifu preview", "Waifu preview", "Waifu export", "Waifu like", "Waifu apply"
        ])

    def test_search_skips_empty_pages_without_unbounded_prefetch(self):
        self.assertEqual(self.run_gallery(EMPTY_PAGES), ["1 date_added", "2 date_added", "3 date_added"])

    def test_saved_keeps_online_files_separate_and_preserves_filters(self):
        self.assertEqual(self.run_gallery(SAVED_ONLINE), ["trashed kona.svg"])

    def test_trash_local_pack_and_live_files(self):
        self.assertEqual(self.run_gallery(LOCAL_TRASH), [
            "trashed pack.svg", "trashed picture.svg", "trashed ocean.mp4"
        ])

    def test_local_preview_reuses_grid_image_without_separate_thumbnail(self):
        self.assertEqual(self.run_gallery(LOCAL_PREVIEW), [])

    def test_preview_progress_cancel_switch_and_retry(self):
        self.assertEqual(self.run_gallery(PROGRESSIVE), ["slow", "next", "next"])

    def test_preview_actions_wait_for_the_same_original(self):
        cases = [
            ("Apply", 'gallery.appliedPath === "/test/waiting.jpg"', ["applied original"]),
            ("Like", 'gallery.message === "Saved to Liked"', ["liked original"]),
            ("Download…", 'gallery.pickingFolder && gallery.previewOriginal.endsWith("picture.svg")', []),
        ]
        for action, complete, calls in cases:
            with self.subTest(action=action):
                scenario = WAIT_FOR_PREVIEW.replace("ACTION", action).replace("COMPLETE", complete)
                self.assertEqual(self.run_gallery(scenario), ["preview", *calls])

    def test_remove_an_unselected_history_card(self):
        self.assertEqual(self.run_gallery(HISTORY_DELETE), ["forgot second"])

    def test_close_stops_konachan_without_restarting_search(self):
        self.assertEqual(self.run_gallery(CLOSE_KONACHAN), ["slow"])

    def test_grid_size_and_scroll(self):
        self.assertEqual(self.run_gallery(SCROLL_SHELL), [])

    def test_shuffle_filters_and_local_sort(self):
        self.assertEqual(self.run_gallery(SHUFFLE_FILTER_SHELL, seed_like=True), [])

    def test_shuffle_toggle_preserves_scroll_and_rolls_back_failure(self):
        self.run_gallery(SHUFFLE_SCROLL_SHELL, seed_like=True)

    def run_gallery(self, scenario, *, seed_like=False):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "My Pictures").mkdir()
            (home / "picture.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="24"><rect width="32" height="24"/></svg>')
            if scenario == WAIFU_SHELL:
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x48:r=8",
                                "-t", "0.5", "-an", "-threads", "1", "-c:v", "libvpx-vp9", home / "preview.webm"], check=True)
            shell = home / "gallery"
            docks = shell / "luciddocks"
            docks.mkdir(parents=True)
            for name in ("WallpaperGallery.qml", "PreviewFolder.qml", "WallpaperHistory.qml", "WallhavenFeed.qml", "Gallery.js"):
                shutil.copy(ROOT / "luciddocks" / name, docks)
            for name in ("Jelly.qml", "Theme.qml"):
                shutil.copy(ROOT / name, shell)
            gallery_file = docks / "WallpaperGallery.qml"
            gallery_file.write_text(gallery_file.read_text().replace("id: root", "id: root\n    readonly property alias selectedGrid: grid\n    property alias testOptions: options", 1))
            if scenario == WAIFU_SHELL:
                gallery_file.write_text(gallery_file.read_text().replace("id: root", "id: root\n    property alias testVideo: videoPreview", 1))
            if scenario in (PROGRESSIVE, LOCAL_PREVIEW):
                gallery_file.write_text(gallery_file.read_text().replace("id: root", """id: root
    property alias testThumb: previewThumb
    property alias testSample: previewSample
    property alias testLarge: large""", 1))
            shutil.copytree(ROOT / "lucidui", shell / "lucidui")
            (docks / "wallpaper-library.py").write_text(FIXTURE)
            if scenario == ONLINE_SHELL:
                (docks / "wallpaper-library.py.liked-online").touch()
            if scenario in (SAVED_ONLINE, LOCAL_TRASH):
                base = home / "Pictures" / "wallpapers" / "Downloaded"
                rows = []
                for source, category, filename in (
                    ("Wallhaven", "General", "online.svg"),
                    ("Konachan", "Anime", "kona.svg"),
                    ("WallpaperWaifu", "Vehicles", "waifu.mp4"),
                    ("OS Wallpapers", "Nature", "pack.svg"),
                ):
                    path = base / source / category / filename
                    path.parent.mkdir(parents=True)
                    shutil.copyfile(home / "picture.svg", path)
                    rows.append({"source": source, "category": category, "name": filename,
                                 "remote": filename, "path": str(path), "trashIdentity": filename,
                                 "width": 3840, "height": 2160, "video": filename.endswith(".mp4")})
                (docks / "wallpaper-library.py.saved").write_text(json.dumps(rows))
                shutil.copyfile(home / "picture.svg", home / "keep.svg")
                (home / "ocean.mp4").touch()
            if scenario == HISTORY_DELETE:
                (docks / "wallpaper-library.py.history").write_text("""[
                    {"source":"Konachan","remote":"1","historyKey":"first","name":"First","path":""},
                    {"source":"Konachan","remote":"2","historyKey":"second","name":"Second","path":""}
                ]""")
            if scenario == SHUFFLE_SCROLL_SHELL:
                (docks / "wallpaper-library.py.many").touch()
            if seed_like:
                (docks / "wallpaper-library.py.liked").write_text("on")
            (shell / "shell.qml").write_text(scenario)
            for name, properties in {
                "Monitors": 'readonly property var outputs: [{name:"",width:2560,height:1440}]',
                "Prefs": 'property string wallpaperFavorites: "[]"; property string wallpaperShuffleFilter: "enabled"; property bool liveWallpapers: true; property string wallpaperDir: ' + repr(folder),
                "I18n": 'function tr(text) { return text }',
            }.items():
                (shell / (name + ".qml")).write_text(
                    "pragma Singleton\nimport QtQuick\nQtObject { " + properties + " }\n")
            env = dict(os.environ, HOME=folder, QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=folder,
                       XDG_CACHE_HOME=folder, XDG_CONFIG_HOME=folder)
            result = subprocess.run(["qs", "-p", shell], env=env, capture_output=True, text=True, timeout=10)
            output = result.stderr + result.stdout
            self.assertEqual(result.returncode, 0, output[-1500:])
            self.assertIn("GALLERY PASSED", output, output[-1500:])
            calls = docks / "wallpaper-library.py.calls"
            return calls.read_text().splitlines() if calls.exists() else []
