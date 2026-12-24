import QtQuick
import QtTest
import "../../../luciddocks/Gallery.js" as Gallery

TestCase {
    name: "Gallery"
    property var rows: [
        {name:"moon", source:"OS Wallpapers", category:"space", path:"/a", width:3840, height:2160},
        {name:"lake", source:"Joao Wallpapers", category:"Landscapes", path:"/b", width:1920, height:1080},
        {name:"car", source:"OS Wallpapers", category:"cars", path:"", width:0,height:0}
    ]
    function test_filters() {
        compare(Gallery.filterRows(rows, "", "", 2560,1440, null).length,2)
        compare(Gallery.filterRows(rows, "Landscapes", "LA", 0,0, null)[0].path,"/b")
        compare(Gallery.filterRows(rows, "", "", 0,0, ["/b"]).length,1)
        compare(Gallery.filterRows(rows, "space", "", 1920,2160, null).length,1)
        compare(Gallery.filterRows(rows, "", "", 0,0, null).length,3)
    }
    function test_fractional_scale() {
        const monitors = [{name:"DP-1",width:2560,height:1440}]
        compare(Gallery.screenSize(monitors,"DP-1",2133,1200,2),[2560,1440])
        compare(Gallery.screenSize([],"DP-1",1920,1080,1),[1920,1080])
    }
    function test_anime_group() {
        const items = ["anime","Animes","anime_girls","Landscapes","Anime"].map(category => ({category:category,name:"test"}))
        compare(Gallery.localTabs(Gallery.packs(items)).length,2)
        compare(Gallery.filterRows(items,"@anime","",0,0,null).length,4)
        compare(Gallery.filterRows(items,"Anime","",0,0,null).length,1)
        compare(Gallery.filterRows(items,"anime","",0,0,null).length,1)
        compare(Gallery.filterRows(items,"Animes","",0,0,null).length,1)
    }
    function test_wallhaven_options() {
        compare(Gallery.toggleBit("111", 1), "101")
        compare(Gallery.toggleBit("100", 0), "100")
        compare(Gallery.toggleBit("100", 1), "110")
        const query = Gallery.wallQuery("  mountains -city  ", [2560,1440], "111")
        compare(query.q, "mountains -city")
        compare(query.atleast, "2560x1440")
        compare(query.purity, "100")
        compare(Gallery.wallQuery("collection:demo/23",[0,0],"111").collection,"demo/23")
    }
    function test_categories() {
        compare(Gallery.label("Landscapes"),"Nature")
        compare(Gallery.label("anime_girls"),"Anime Girls")
        compare(Gallery.packs(rows).length,3)
        compare(Gallery.packs(rows.concat(rows))[0].count,2)
    }
}
