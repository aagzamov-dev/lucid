// A short-lived browser for Konachan's public API. The caller owns the profile lock.
// Each stdin line is a JSON URL array or a sample request with "urls" and
// "prefetch" fields. Each response is "ERR <message>\n" or a decimal byte count
// and newline followed by exactly that many bytes. Original transfers can
// precede a reply with "PROGRESS <received bytes>\n".
#include <QApplication>
#include <QElapsedTimer>
#include <QEventLoop>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QPointer>
#include <QRegularExpression>
#include <QTimer>
#include <QWebEngineDownloadRequest>
#include <QWebEngineLoadingInfo>
#include <QWebEngineNavigationRequest>
#include <QWebEnginePage>
#include <QWebEngineProfile>
#include <QWebEngineScript>
#include <QWebEngineSettings>

#include <csignal>
#include <iostream>
#include <sys/prctl.h>
#include <unistd.h>

namespace {
constexpr qsizetype MiB = 1024 * 1024;
constexpr int SearchTimeoutMs = 25'000;
constexpr int MediaTimeoutMs = 60'000;
constexpr int SampleTimeoutMs = 6'000;
constexpr int ConcurrentSampleTimeoutMs = 1'500;

enum class Request { Invalid, Posts, Thumbnail, Sample, Original };

bool konachanOrigin(const QUrl &url)
{
    return url.isValid() && url.scheme() == "https" && url.host() == "konachan.com" &&
           url.port() == -1 && url.userInfo().isEmpty() && !url.hasFragment();
}

Request requestType(const QUrl &url)
{
    static const QRegularExpression thumbnail(R"(^/data/preview/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{32}\.jpg$)");
    static const QRegularExpression image(R"(^/(image|sample)/[0-9a-f]{32}/(?:[A-Za-z0-9._~-]|%[A-Fa-f0-9]{2})+$)");
    static const QRegularExpression sampleName(R"(^Konachan\.com - [1-9][0-9]{0,9} sample(?: .+)?\.jpg$)");
    static const QRegularExpression unsafeName(R"([/\\\x{0}])");
    if (!konachanOrigin(url))
        return Request::Invalid;
    const QString path = url.path(QUrl::FullyEncoded);
    if (path == "/post.xml" && url.hasQuery() && url.query().size() <= 8192)
        return Request::Posts;
    if (url.hasQuery())
        return Request::Invalid;
    if (thumbnail.match(path).hasMatch())
        return Request::Thumbnail;
    if (path.size() <= 4096 + 41 && image.match(path).hasMatch()) {
        const QString name = url.fileName(QUrl::FullyDecoded);
        if (name.contains(unsafeName))
            return Request::Invalid;
        if (path.startsWith("/image/"))
            return Request::Original;
        if (sampleName.match(name).hasMatch())
            return Request::Sample;
    }
    return Request::Invalid;
}

QString errorForStatus(int code)
{
    if (code == 403)
        return "Konachan verification is required. Retry later or use Konachan in a web browser.";
    if (code == 429)
        return "Konachan rate limit reached. Try again in a minute.";
    if (code >= 400)
        return QString("Konachan returned HTTP %1.").arg(code);
    return "Could not connect to Konachan.";
}

void waitForEvents(int interval)
{
    QEventLoop loop;
    QTimer::singleShot(interval, &loop, &QEventLoop::quit);
    loop.exec();
}

QVariant evaluate(QWebEnginePage &page, const QString &script, int timeout = 3000)
{
    QEventLoop loop;
    QVariant result;
    QTimer::singleShot(timeout, &loop, &QEventLoop::quit);
    page.runJavaScript(script, QWebEngineScript::ApplicationWorld,
                       [alive = QPointer(&loop), &result](const QVariant &value) {
        if (alive) {
            result = value;
            alive->quit();
        }
    });
    loop.exec();
    return result;
}

struct Reply {
    QByteArray bytes;
    QString error;
};

Reply search(QWebEnginePage &page, const QUrl &url)
{
    int code = 0;
    bool replyReady = false;
    QEventLoop loop;
    QTimer::singleShot(SearchTimeoutMs, &loop, &QEventLoop::quit);
    const auto loading = QObject::connect(&page, &QWebEnginePage::loadingChanged,
                                         &page, [&](const QWebEngineLoadingInfo &info) {
        if (info.url() == url && (info.status() == QWebEngineLoadingInfo::LoadFailedStatus ||
                                 info.status() == QWebEngineLoadingInfo::LoadSucceededStatus)) {
            code = info.errorCode();
            // Let Cloudflare's own page complete any automatic verification.
            if (code != 403) {
                replyReady = true;
                loop.quit();
            }
        }
    });
    page.load(url);
    if (!replyReady)
        loop.exec();
    QObject::disconnect(loading);
    if (code != 200 || page.url() != url)
        return {{}, errorForStatus(code)};

    Reply reply;
    const QVariant xml = evaluate(page, R"JS(
        (() => {
            if (document.contentType !== "text/xml" && document.contentType !== "application/xml")
                return "";
            const posts = document.querySelector("posts");
            if (!posts) return "";
            const xml = new XMLSerializer().serializeToString(posts);
            return xml.length <= 1048576 ? xml : "";
        })()
    )JS");
    reply.bytes = xml.toString().toUtf8();
    if (reply.bytes.isEmpty() || reply.bytes.size() > MiB) {
        reply.bytes.clear();
        reply.error = "Konachan returned an invalid response.";
    }
    return reply;
}

// Chromium owns the session and carries out ordinary same-origin requests. Pull
// one bounded chunk at a time across the JavaScript boundary.
QList<Reply> fetchMedia(QWebEnginePage &page, const QJsonArray &urls, Request type, const QString &prefetch)
{
    const qsizetype limit = type == Request::Thumbnail ? MiB : type == Request::Sample ? 4 * MiB : 128 * MiB;
    const int timeout = !prefetch.isEmpty() ? ConcurrentSampleTimeoutMs
                        : type == Request::Sample ? SampleTimeoutMs : MediaTimeoutMs;
    const QJsonObject request{{"urls", urls}, {"prefetch", prefetch}};
    const QString json = QString::fromUtf8(QJsonDocument(request).toJson(QJsonDocument::Compact));
    const QString start = QString::fromUtf8(R"JS(
        (() => {
            const {urls, prefetch} = %1;
            const previous = globalThis.lucidOriginal;
            globalThis.lucidOriginal = null;
            if (!prefetch && urls.length === 1 && previous?.url === urls[0]) {
                globalThis.lucidTransfers = [previous.transfer];
                return true;
            }
            previous?.transfer.controller.abort();

            const start = (url, limit) => {
                const controller = new AbortController();
                const transfer = {controller, pending: true};
                transfer.read = async () => {
                    transfer.pending = true;
                    try {
                        const {done, value} = await transfer.reader.read();
                        transfer.done = done;
                        transfer.chunk = value;
                    } catch (_) {
                        transfer.error = -1;
                    } finally {
                        transfer.pending = false;
                    }
                };
                const open = async () => {
                    try {
                        const options = {redirect: "error", cache: "no-store", signal: controller.signal};
                        const response = await fetch(url, options);
                        if (!response.ok) {
                            transfer.error = response.status;
                        } else if (!response.headers.get("content-type")?.startsWith("image/") ||
                                   !response.body || Number(response.headers.get("content-length")) > limit) {
                            transfer.error = -2;
                        } else {
                            transfer.reader = response.body.getReader();
                            await transfer.read();
                        }
                    } catch (_) {
                        transfer.error = -1;
                    } finally {
                        transfer.pending = false;
                    }
                };
                open();
                return transfer;
            };
            globalThis.lucidTransfers = urls.map(url => start(url, %2));
            if (prefetch) globalThis.lucidOriginal = {url: prefetch, transfer: start(prefetch, %3)};
            return true;
        })()
    )JS").arg(json, QString::number(limit), QString::number(128 * MiB));

    QList<Reply> replies(urls.size());
    QElapsedTimer elapsed;
    elapsed.start();
    if (!evaluate(page, start, qMin(timeout, 3000)).toBool()) {
        replies.fill({{}, "Could not read images from the Konachan browser."});
        return replies;
    }
    QList<bool> completed(urls.size(), false);
    int remaining = urls.size();
    qsizetype reported = 0;
    qint64 lastReport = -100;
    while (remaining && elapsed.elapsed() < timeout) {
        const int evaluateTimeout = qBound(1, timeout - static_cast<int>(elapsed.elapsed()), 3000);
        const QVariantList chunks = evaluate(page, R"JS(
            (() => globalThis.lucidTransfers?.map(transfer => {
                if (transfer.reported || transfer.pending) return null;
                if (transfer.error || transfer.done) {
                    transfer.reported = true;
                    return {error: transfer.error, done: transfer.done};
                }
                if (!transfer.chunk) return null;
                const chunk = transfer.chunk.subarray(0, 256 * 1024);
                transfer.chunk = chunk.length === transfer.chunk.length
                    ? null : transfer.chunk.subarray(chunk.length);
                if (!transfer.chunk) transfer.read();
                let binary = "";
                for (let i = 0; i < chunk.length; i += 16384)
                    binary += String.fromCharCode(...chunk.subarray(i, i + 16384));
                return {data: btoa(binary)};
            }))()
        )JS", evaluateTimeout).toList();
        if (chunks.size() != replies.size())
            break;
        bool receivedChunk = false;
        for (qsizetype i = 0; i < chunks.size(); ++i) {
            const QVariantMap chunk = chunks[i].toMap();
            Reply &reply = replies[i];
            if (chunk.isEmpty() || completed[i])
                continue;
            if (chunk.value("done").toBool()) {
                if (reply.bytes.isEmpty())
                    reply.error = "Konachan returned an empty image.";
            } else if (int code = chunk.value("error").toInt()) {
                reply.bytes.clear();
                reply.error = code == -2 ? "Konachan returned an invalid image." : errorForStatus(code);
            } else {
                receivedChunk = true;
                reply.bytes += QByteArray::fromBase64(chunk.value("data").toByteArray());
                if (reply.bytes.size() <= limit)
                    continue;
                reply = {{}, "Konachan image exceeds the size limit."};
                page.runJavaScript(QString("lucidTransfers[%1].controller.abort()").arg(i),
                                   QWebEngineScript::ApplicationWorld);
            }
            completed[i] = true;
            --remaining;
        }
        if (type == Request::Original) {
            const qsizetype received = replies.first().bytes.size();
            if (received > reported && (!remaining || elapsed.elapsed() - lastReport >= 100)) {
                std::cout << "PROGRESS " << received << '\n' << std::flush;
                if (!std::cout)
                    break;
                reported = received;
                lastReport = elapsed.elapsed();
            }
        }
        if (remaining && !receivedChunk)
            waitForEvents(8);
    }
    page.runJavaScript(R"JS(
        globalThis.lucidTransfers?.forEach(transfer => {
            if (!transfer.done) transfer.controller.abort();
        });
        globalThis.lucidTransfers = null;
    )JS", QWebEngineScript::ApplicationWorld);
    for (qsizetype i = 0; i < replies.size(); ++i)
        if (!completed[i])
            replies[i] = {{}, "Timed out while loading an image from Konachan."};
    return replies;
}

bool writeReply(const Reply &reply)
{
    if (!reply.error.isEmpty())
        std::cout << "ERR " << reply.error.toStdString() << '\n';
    else {
        std::cout << reply.bytes.size() << '\n';
        std::cout.write(reply.bytes.constData(), reply.bytes.size());
    }
    return bool(std::cout.flush());
}

void serve(QWebEngineProfile &profile)
{
    QWebEnginePage page(&profile);
    page.setBackgroundColor(Qt::transparent);
    page.settings()->setAttribute(QWebEngineSettings::JavascriptCanOpenWindows, false);
    QObject::connect(&page, &QWebEnginePage::navigationRequested, &page,
                     [](QWebEngineNavigationRequest &request) {
        if (request.isMainFrame() && requestType(request.url()) != Request::Posts)
            request.reject();
    });
    bool postsLoaded = false;
    char line[65536];
    while (std::cin.getline(line, sizeof(line))) {
        const QJsonDocument request = QJsonDocument::fromJson(line);
        const QJsonArray urls = request.isObject() ? request.object().value("urls").toArray() : request.array();
        const QString prefetch = request.object().value("prefetch").toString();
        Request type = urls.isEmpty() ? Request::Invalid
                                      : requestType(QUrl(urls.first().toString(), QUrl::StrictMode));
        bool valid = type != Request::Invalid && urls.size() <= 24 &&
                     (type == Request::Thumbnail || urls.size() == 1);
        for (const auto &value : urls)
            valid = valid && requestType(QUrl(value.toString(), QUrl::StrictMode)) == type;
        if (valid && request.isObject()) {
            const QUrl original(prefetch, QUrl::StrictMode);
            const QUrl sample(urls.first().toString(), QUrl::StrictMode);
            valid = valid && type == Request::Sample && requestType(original) == Request::Original &&
                    sample.path().section('/', 2, 2) == original.path().section('/', 2, 2);
        }
        if (!valid || (!postsLoaded && type != Request::Posts)) {
            writeReply({{}, "Invalid Konachan browser request."});
            return;
        }
        if (type == Request::Posts) {
            const Reply reply = search(page, QUrl(urls.first().toString(), QUrl::StrictMode));
            postsLoaded = reply.error.isEmpty();
            if (!writeReply(reply))
                return;
        } else {
            const auto replies = fetchMedia(page, urls, type, prefetch);
            for (const Reply &reply : replies)
                if (!writeReply(reply))
                    return;
        }
    }
}
} // namespace

int main(int argc, char **argv)
{
    if (argc != 2)
        return 2;
    const pid_t parent = getppid();
    if (prctl(PR_SET_PDEATHSIG, SIGTERM) != 0 || parent == 1 || getppid() != parent)
        return 2;
    std::signal(SIGPIPE, SIG_IGN);
    // Bound even a stalled Chromium startup. One command needs at most one
    // search (25 s), a short sample (6 s), and a media batch (60 s), plus
    // startup, browser callbacks and shutdown.
    alarm(120);
    const QString path = QString::fromLocal8Bit(argv[1]);
    QApplication app(argc, argv);
    QWebEngineProfile profile("konachan");
    profile.setPersistentStoragePath(path);
    profile.setCachePath(path + "/cache");
    profile.setHttpCacheType(QWebEngineProfile::NoCache);
    profile.setPersistentCookiesPolicy(QWebEngineProfile::AllowPersistentCookies);
    QObject::connect(&profile, &QWebEngineProfile::downloadRequested, &profile,
                     [](QWebEngineDownloadRequest *request) { request->cancel(); });
    serve(profile);
    return 0;
}
