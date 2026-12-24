import QtQuick
import QtTest
import "../../../lucidbar/Namaz.js" as Namaz

TestCase {
    name: "Namaz"

    readonly property var times: ({bomdod:"06:12", quyosh:"07:45", peshin:"12:22", asr:"15:17", shom:"17:02", xufton:"18:24"})

    function test_month() {
        const result = { meta: { region: {slug:"toshkent-shahri"}, ym:"2026-12" },
                         period_table: [{date:"23.12.2026", times:times}] };
        const days = Namaz.parse(result, "toshkent-shahri", "2026-12");
        compare(days["2026-12-23"][3], 55020);
        verify(!Namaz.parse(result, "nukus-shahri", "2026-12"));
        verify(!Namaz.parse(result, "toshkent-shahri", "2027-01"));
        result.period_table[0].times = Object.assign({}, times, {asr:"25:12"});
        verify(!Namaz.parse(result, "toshkent-shahri", "2026-12"));
    }

    function test_tashkentMidnight() {
        const day = Namaz.localDay(Date.UTC(2026,11,31,19));
        compare(Namaz.dateKey(day), "2027-01-01");
        compare(Namaz.dateKey(day-1), "2026-12-31");
    }

    function test_countdown() {
        const row = [21600,27000,43200,54000,61200,66600];
        compare(Namaz.next(row, 21599).left, 1);
        compare(Namaz.next(row, 21600).index, 2); // sunrise is not a prayer
        compare(Namaz.next(row, 43200).index, 3);
        compare(Namaz.next(row, 66600, 21720).left, 41520);
        compare(Namaz.next(row, 0).left, 21600);
        verify(!Namaz.next(row, 66600));
    }
}
