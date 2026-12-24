.pragma library

function ipv4(value) {
    const parts = value.split(".");
    if (parts.length !== 4 || !parts.every(part => /^(0|[1-9][0-9]{0,2})$/.test(part) && Number(part) <= 255))
        return "";
    return value;
}

function ipv6(value) {
    if (value.includes(".")) {
        const separator = value.lastIndexOf(":");
        const tail = ipv4(value.slice(separator + 1));
        if (!tail)
            return "";
        const bytes = tail.split(".").map(Number);
        value = value.slice(0, separator + 1) + [
            (bytes[0] * 256 + bytes[1]).toString(16),
            (bytes[2] * 256 + bytes[3]).toString(16)
        ].join(":");
    }

    const halves = value.split("::");
    if (halves.length > 2)
        return "";

    const left = halves[0] ? halves[0].split(":") : [];
    const right = halves.length === 2 && halves[1] ? halves[1].split(":") : [];
    const missing = 8 - left.length - right.length;
    const compressed = halves.length === 2;
    if ((compressed ? missing < 1 : missing !== 0)
            || !left.concat(right).every(part => /^[a-f0-9]{1,4}$/.test(part)))
        return "";

    const parts = left.concat(Array(missing).fill("0"), right)
        .map(part => parseInt(part, 16).toString(16));
    let start = 0;
    let length = 1;
    let run = 0;
    for (let i = 0; i < parts.length; i++) {
        run = parts[i] === "0" ? run + 1 : 0;
        if (run > length) {
            length = run;
            start = i - run + 1;
        }
    }
    if (length > 1)
        return parts.slice(0, start).join(":") + "::" + parts.slice(start + length).join(":");
    return parts.join(":");
}

function normalize(input) {
    const value = input.trim().toLowerCase();
    if (value.includes(":"))
        return ipv6(value);
    if (/^[0-9.]+$/.test(value))
        return ipv4(value);
    const hostname = value.replace(/\.$/, "");
    if (hostname.length > 253 || !hostname.split(".").every(
            label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label)))
        return "";
    return hostname;
}

function fromJson(text) {
    try {
        const values = JSON.parse(text);
        if (Array.isArray(values))
            return Array.from(new Set(values.filter(value => typeof value === "string").map(normalize).filter(Boolean)));
    } catch (_) {
        // A malformed preferences value behaves like an empty list.
    }
    return [];
}
