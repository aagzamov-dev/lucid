import QtQuick
import QtTest
import "../../../lucidstage/StageState.js" as StageState

TestCase {
    name: "StagePreviewModel"
    ListModel { id: model }
    SignalSpy { id: inserted; target: model; signalName: "rowsInserted" }
    SignalSpy { id: removed; target: model; signalName: "rowsRemoved" }
    SignalSpy { id: moved; target: model; signalName: "rowsMoved" }
    function init() { model.clear(); inserted.clear(); removed.clear(); moved.clear(); }
    function test_metadata_updates_do_not_replace_captures() {
        const rows = [{address:"0xa",class:"Files",title:"One"},{address:"0xb",class:"Editor",title:"Two"}];
        StageState.syncPreviews(model, rows);
        compare(model.count, 2);
        inserted.clear();
        StageState.syncPreviews(model, rows);
        compare(inserted.count, 0);
        compare(removed.count, 0);
        rows[0].title = "Updated";
        StageState.syncPreviews(model, rows);
        compare(model.get(0).appTitle, "Updated");
        compare(inserted.count, 0);
        compare(removed.count, 0);
        compare(moved.count, 0);
    }
    function test_reordering_moves_existing_rows() {
        const a = {address:"0xa",class:"Files",title:"One"};
        const b = {address:"0xb",class:"Editor",title:"Two"};
        StageState.syncPreviews(model, [a,b]);
        inserted.clear();
        StageState.syncPreviews(model, [b,a]);
        compare(model.get(0).appAddress,"0xb");
        compare(moved.count,1);
        compare(inserted.count,0);
        compare(removed.count,0);
        StageState.syncPreviews(model,[a]);
        compare(model.count,1);
        compare(model.get(0).appAddress,"0xa");
        compare(removed.count,1);
    }
    function test_small_previews_keep_window_proportions() {
        const sizes = [[1075,889],[1015,739],[1040,939],[295,656],[644,899],[45,422]];
        for (const size of sizes) {
            const preview = StageState.previewSize(size[0],size[1],140,132);
            verify(preview.width <= 140 && preview.height <= 132);
            verify(preview.width <= size[0] && preview.height <= size[1]);
            fuzzyCompare(preview.width / preview.height,size[0] / size[1],0.00001);
        }
        const thin = StageState.previewSize(45,422,140,132);
        verify(thin.width < 10);
        const small = StageState.previewSize(200,100,140,132);
        compare(small.width,36);
        compare(small.height,18);
    }
    function test_full_picture_fits_without_crop() {
        const wide = StageState.fitPicture(140,132,1600,900);
        compare(wide.width,140);
        compare(wide.height,78.75);
        const portrait = StageState.fitPicture(140,132,295,656);
        compare(portrait.height,132);
        fuzzyCompare(portrait.width,132*295/656,0.00001);
    }
    function test_resize_updates_geometry_without_replacing_row() {
        StageState.syncPreviews(model,[{address:"0xa",class:"Files",title:"One",size:[295,656]}]);
        inserted.clear();
        compare(model.get(0).sourceWidth,295);
        compare(model.get(0).sourceHeight,656);
        StageState.syncPreviews(model,[{address:"0xa",class:"Files",title:"One",size:[644,899]}]);
        compare(model.get(0).sourceWidth,644);
        compare(model.get(0).sourceHeight,899);
        compare(inserted.count,0);
        compare(removed.count,0);
    }
}
