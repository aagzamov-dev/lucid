import QtQuick
import qs

Canvas {
    id: trend
    property var samples: []
    property color ink: Theme.accent
    property color secondInk: Theme.success
    property bool dual: false
    property real floorPeak: 1
    onSamplesChanged: requestPaint()
    onInkChanged: requestPaint()
    onSecondInkChanged: requestPaint()
    onVisibleChanged: if (visible) requestPaint()
    onPaint: {
        const ctx = getContext("2d");
        ctx.clearRect(0, 0, width, height);
        if (!samples.length || width < 4 || height < 4) return;
        let peak = floorPeak;
        for (const sample of samples)
            peak = Math.max(peak, sample.a, sample.b);
        const first = samples[0].time;
        const span = Math.max(1, samples[samples.length - 1].time - first);
        const pad = Theme.dp(2);
        const bottom = height - pad;
        ctx.lineWidth = Theme.dp(1.7);
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        for (const key of (dual ? ["a", "b"] : ["a"])) {
            const color = key === "a" ? ink : secondInk;
            ctx.strokeStyle = color;
            ctx.beginPath();
            for (let i = 0; i < samples.length; ++i) {
                const x = pad + (width - 2 * pad) * (samples[i].time - first) / span;
                const y = bottom - (height - 2 * pad) * samples[i][key] / peak;
                if (i === 0) ctx.moveTo(x, y);
                else ctx.lineTo(x, y);
                if (samples.length === 1) ctx.lineTo(width - pad, y);
            }
            ctx.stroke();
            if (!dual) {
                ctx.lineTo(width - pad, height);
                ctx.lineTo(pad, height);
                ctx.closePath();
                const fade = ctx.createLinearGradient(0, 0, 0, height);
                fade.addColorStop(0, Theme.alpha(color, 0.6));
                fade.addColorStop(1, Theme.alpha(color, 0.01));
                ctx.fillStyle = fade;
                ctx.fill();
            }
        }
    }
}
