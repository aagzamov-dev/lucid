.pragma library

// City slugs from the namoz-vaqti.uz region selector.
var cities = [
    { key: "andijon-shahri", label: "Andijon" },
    { key: "angren", label: "Angren" },
    { key: "asaka-shahri", label: "Asaka" },
    { key: "bekobod-shahri", label: "Bekobod" },
    { key: "buxoro-shahri", label: "Buxoro" },
    { key: "chimboy-shahri", label: "Chimboy" },
    { key: "chirchiq", label: "Chirchiq" },
    { key: "denov-shahri", label: "Denov" },
    { key: "fargona-shahri", label: "Farg‘ona" },
    { key: "guliston-shahri", label: "Guliston" },
    { key: "jizzax-shahri", label: "Jizzax" },
    { key: "kattaqorgon-shahri", label: "Kattaqo‘rg‘on" },
    { key: "kogon-shahri", label: "Kogon" },
    { key: "mangit", label: "Mang‘it" },
    { key: "marghilon-shahri", label: "Marg‘ilon" },
    { key: "namangan-shahri", label: "Namangan" },
    { key: "navoiy-shahri", label: "Navoiy" },
    { key: "nukus-shahri", label: "Nukus" },
    { key: "nurafshon", label: "Nurafshon" },
    { key: "ohangaron-shahri", label: "Ohangaron" },
    { key: "olmaliq", label: "Olmaliq" },
    { key: "qarshi-shahri", label: "Qarshi" },
    { key: "kungirot-shahri", label: "Qo‘ng‘irot" },
    { key: "qoqon-shahri", label: "Qo‘qon" },
    { key: "quvasoy-shahri", label: "Quvasoy" },
    { key: "samarqand-shahri", label: "Samarqand" },
    { key: "shahrisabz-shahri", label: "Shahrisabz" },
    { key: "shirin-shahri", label: "Shirin" },
    { key: "taxiatosh", label: "Taxiatosh" },
    { key: "termiz-shahri", label: "Termiz" },
    { key: "toshkent-shahri", label: "Tashkent" },
    { key: "tortkol-shahri", label: "To‘rtko‘l" },
    { key: "urganch-shahri", label: "Urganch" },
    { key: "xiva-shahri", label: "Xiva" },
    { key: "xonobod-shahri", label: "Xonobod" },
    { key: "xojayli-shahri", label: "Xo‘jayli" },
    { key: "yangiyer-shahri", label: "Yangiyer" },
    { key: "yangiyol-shahri", label: "Yangiyo‘l" },
    { key: "zarafshon-shahri", label: "Zarafshon" },
];

var keys = ["bomdod", "quyosh", "peshin", "asr", "shom", "xufton"];

// All supported cities use UTC+5, independent of the desktop's time zone.
function localDay(ms) {
    return Math.floor((ms + 18000000) / 86400000);
}

function dateKey(day) {
    return new Date(day * 86400000).toISOString().slice(0, 10);
}

function parse(data, city, month) {
    if (data?.meta?.region?.slug !== city || data.meta.ym !== month || !Array.isArray(data.period_table))
        return null;

    const days = {};
    for (const row of data.period_table) {
        const date = String(row.date).split(".").reverse().join("-");
        if (!date.startsWith(month + "-"))
            continue;

        const times = [];
        for (const key of keys) {
            const value = row.times?.[key];
            if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value))
                return null;

            const seconds = Number(value.slice(0, 2)) * 3600 + Number(value.slice(3)) * 60;
            if (seconds <= times[times.length - 1])
                return null;
            times.push(seconds);
        }
        days[date] = times;
    }
    return Object.keys(days).length ? days : null;
}

function next(times, now, tomorrow, yesterday) {
    if (!times)
        return null;

    let start = yesterday === undefined ? 0 : yesterday - 86400;
    for (const index of [0, 2, 3, 4, 5]) {
        if (times[index] > now)
            return {index, left: times[index] - now, span: times[index] - start, time: times[index]};
        start = times[index];
    }
    if (tomorrow === undefined)
        return null;
    return {index: 0, left: 86400 + tomorrow - now, span: 86400 + tomorrow - start, time: tomorrow, tomorrow: true};
}
