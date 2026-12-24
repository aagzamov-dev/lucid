// stdout carries PROGRESS lines followed by the verified MP4 length and bytes.
// Browser downloads stay in a private directory owned by this invocation.
#include <QApplication>
#include <QDir>
#include <QElapsedTimer>
#include <QFile>
#include <QRegularExpression>
#include <QTemporaryDir>
#include <QTimer>
#include <QUrlQuery>
#include <QWebEngineDownloadRequest>
#include <QWebEngineNavigationRequest>
#include <QWebEngineNewWindowRequest>
#include <QWebEnginePage>
#include <QWebEngineProfile>
#include <QWebEngineScript>
#include <QWebEngineUrlRequestInfo>
#include <QWebEngineUrlRequestInterceptor>
#include <QtEndian>

#include <csignal>
#include <iostream>
#include <sys/prctl.h>
#include <unistd.h>

namespace {
constexpr qint64 MaxVideoBytes = 128 * 1024 * 1024;
constexpr auto DownloadFile = "wallpaper.mp4";
volatile std::sig_atomic_t canceled = 0;

void onTerminate(int)
{
    canceled = 1;
}

bool httpsHost(const QUrl &url, const QString &host)
{
    return url.isValid() && url.scheme() == "https" && url.host() == host &&
           url.port() == -1 && url.userInfo().isEmpty() && !url.hasFragment();
}

bool wallpaperPage(const QUrl &url)
{
    static const QRegularExpression path(
        R"(^/(abstract|animals|anime|fantasy|games|landscape|lifestyle|movies|others|pixel-art|sci-fi|vehicles)/[a-z0-9]+(?:-[a-z0-9]+)*-live-wallpaper-[0-9]+/$)");
    return httpsHost(url, "wallpaperwaifu.com") && !url.hasQuery() &&
           url.path().size() <= 300 && path.match(url.path(QUrl::FullyEncoded)).hasMatch();
}

bool downloadEndpoint(const QUrl &url)
{
    if (!httpsHost(url, "go.wallpaperwaifu.com") || url.path() != "/download.php")
        return false;
    const auto params = QUrlQuery(url).queryItems(QUrl::FullyDecoded);
    static const QRegularExpression token(R"(\A[A-Za-z0-9+/_=-]{1,2048}\z)");
    return params.size() == 1 && params.first().first == "video" &&
           token.match(params.first().second).hasMatch();
}

class RequestPolicy final : public QWebEngineUrlRequestInterceptor
{
public:
    explicit RequestPolicy(const QUrl &page) : page(page) {}

    void interceptRequest(QWebEngineUrlRequestInfo &request) override
    {
        const QUrl url = request.requestUrl();
        const auto type = request.resourceType();
        const bool mainFrame = type == QWebEngineUrlRequestInfo::ResourceTypeMainFrame;
        const bool get = request.requestMethod() == "GET";
        const bool wallpaperAssets = get && !mainFrame && type != QWebEngineUrlRequestInfo::ResourceTypeMedia &&
                                     httpsHost(url, "wallpaperwaifu.com");
        const bool jquery = get && type == QWebEngineUrlRequestInfo::ResourceTypeScript &&
                            httpsHost(url, "cdnjs.cloudflare.com") &&
                            url.path() == "/ajax/libs/jquery/3.6.0/jquery.min.js";
        const bool verification = request.requestMethod() == "POST" &&
                                  type == QWebEngineUrlRequestInfo::ResourceTypeXhr &&
                                  httpsHost(url, "wallpaperwaifu.com") &&
                                  url.path().startsWith("/cdn-cgi/challenge-platform/");
        const bool approvedNavigation = get && mainFrame && (url == page || downloadEndpoint(url));
        if (!(approvedNavigation || wallpaperAssets || jquery || verification))
            request.block(true);
    }

private:
    const QUrl page;
};

bool validMp4Header(const QByteArray &header, qint64 total)
{
    if (header.size() < 16 || header.mid(4, 4) != "ftyp")
        return false;
    const quint32 size = qFromBigEndian<quint32>(header.constData());
    if (size < 16 || size % 4 || size > header.size() || size > total)
        return false;
    const QList<QByteArray> brands{"isom", "iso2", "iso4", "iso5", "iso6", "avc1", "mp41", "mp42", "mp71"};
    if (brands.contains(header.mid(8, 4)))
        return true;
    for (quint32 offset = 16; offset < size; offset += 4)
        if (brands.contains(header.mid(offset, 4)))
            return true;
    return false;
}

bool writeVideo(const QString &path, qint64 total)
{
    QFile video(path);
    if (!video.open(QIODevice::ReadOnly) || video.size() != total || !validMp4Header(video.peek(4096), total))
        return false;
    std::cout << total << '\n';
    qint64 remaining = total;
    while (remaining > 0 && !canceled && std::cout) {
        const auto bytes = video.read(qMin<qint64>(256 * 1024, remaining));
        if (bytes.isEmpty())
            return false;
        std::cout.write(bytes.constData(), bytes.size());
        remaining -= bytes.size();
    }
    return bool(std::cout.flush()) && remaining == 0;
}

int fail(const QString &message)
{
    std::cerr << "ERROR " << message.toStdString() << '\n';
    return 1;
}

int download(QApplication &app, const QUrl &pageUrl, const QTemporaryDir &directory)
{
    QUrl approved;
    bool clicked = false;
    bool accepted = false;
    qint64 total = 0;
    qint64 lastBytes = 0;
    QElapsedTimer progressInterval;
    QString error;

    const auto stop = [&](const QString &message) {
        if (error.isEmpty())
            error = message;
        app.quit();
    };

    RequestPolicy policy(pageUrl);
    QWebEngineProfile profile;
    profile.setHttpCacheType(QWebEngineProfile::NoCache);
    profile.setPersistentCookiesPolicy(QWebEngineProfile::NoPersistentCookies);
    profile.setUrlRequestInterceptor(&policy);
    QWebEnginePage page(&profile);
    QTimer cancellationTimer;
    QObject::connect(&cancellationTimer, &QTimer::timeout, &page, [&]() {
        if (canceled)
            stop("The WallpaperWaifu download was canceled.");
    });
    cancellationTimer.start(75);
    QTimer::singleShot(30'000, &page, [&]() {
        if (!accepted)
            stop("WallpaperWaifu did not offer a video download.");
    });
    QTimer::singleShot(120'000, &page, [&]() { stop("The WallpaperWaifu download timed out."); });

    QObject::connect(&page, &QWebEnginePage::navigationRequested, &page,
                     [&](QWebEngineNavigationRequest &request) {
        if (!request.isMainFrame() || (request.url() != pageUrl && request.url() != approved))
            request.reject();
    });
    QObject::connect(&page, &QWebEnginePage::loadFinished, &page, [&](bool loaded) {
        if (!loaded || page.url() != pageUrl || clicked)
            return;
        clicked = true;
        QTimer::singleShot(1000, &page, [&]() {
            if (page.url() != pageUrl)
                return;
            page.runJavaScript(R"JS(
                (() => {
                    const button = document.querySelector("#wf-download");
                    if (!button) return false;
                    button.click();
                    return true;
                })()
            )JS", QWebEngineScript::ApplicationWorld, [&](const QVariant &clickedButton) {
                if (!clickedButton.toBool())
                    stop("WallpaperWaifu's download button is unavailable.");
            });
        });
    });
    QObject::connect(&page, &QWebEnginePage::newWindowRequested, &page,
                     [&](QWebEngineNewWindowRequest &request) {
        const auto url = request.requestedUrl();
        if (clicked && approved.isEmpty() && downloadEndpoint(url)) {
            approved = url;
            request.openIn(&page);
        }
    });
    QObject::connect(&profile, &QWebEngineProfile::downloadRequested, &page,
                     [&](QWebEngineDownloadRequest *request) {
        if (approved.isEmpty() || request->url() != approved || accepted || request->isSavePageDownload()) {
            request->cancel();
            return;
        }
        total = request->totalBytes();
        const auto mimeType = request->mimeType();
        if ((mimeType != "video/mp4" && mimeType != "application/octet-stream") ||
            !request->suggestedFileName().endsWith(".mp4", Qt::CaseInsensitive) ||
            total <= 0 || total > MaxVideoBytes) {
            request->cancel();
            stop("WallpaperWaifu returned an invalid or oversized MP4 download.");
            return;
        }

        accepted = true;
        const auto advance = [&, request](bool finished) {
            const qint64 received = request->receivedBytes();
            if (request->totalBytes() != total || received > total) {
                stop("WallpaperWaifu returned a different video size.");
                request->cancel();
                return;
            }
            if (received > lastBytes && (finished || !progressInterval.isValid() || progressInterval.elapsed() >= 250)) {
                std::cout << "PROGRESS " << received << ' ' << total << '\n' << std::flush;
                lastBytes = received;
                progressInterval.start();
                if (!std::cout) {
                    stop("The WallpaperWaifu download was canceled.");
                    request->cancel();
                }
            }
        };
        QObject::connect(request, &QWebEngineDownloadRequest::receivedBytesChanged, &page,
                         [advance]() { advance(false); });
        QObject::connect(request, &QWebEngineDownloadRequest::isFinishedChanged, &page,
                         [&, request, advance]() {
            if (request->state() != QWebEngineDownloadRequest::DownloadCompleted || request->receivedBytes() != total) {
                if (error.isEmpty())
                    stop("The WallpaperWaifu video download was interrupted.");
                return;
            }
            advance(true);
            app.quit();
        });
        request->setDownloadDirectory(directory.path());
        request->setDownloadFileName(DownloadFile);
        request->accept();
    });

    page.load(pageUrl);
    app.exec();
    if (!error.isEmpty())
        return fail(error);
    if (total <= 0 || !writeVideo(directory.filePath(DownloadFile), total))
        return fail("Could not deliver a verified WallpaperWaifu MP4.");
    return 0;
}
} // namespace

int main(int argc, char **argv)
{
    if (argc != 2)
        return fail("Expected one WallpaperWaifu wallpaper page URL.");
    const QUrl url(QString::fromUtf8(argv[1]), QUrl::StrictMode);
    if (!wallpaperPage(url))
        return fail("Invalid WallpaperWaifu wallpaper page URL.");

    std::signal(SIGTERM, onTerminate);
    const pid_t parent = getppid();
    if (parent == 1 || prctl(PR_SET_PDEATHSIG, SIGTERM) != 0 || getppid() != parent)
        return fail("Could not link the browser helper to its caller.");
    std::signal(SIGPIPE, SIG_IGN);
    alarm(135);

    QTemporaryDir directory(QDir::tempPath() + "/lucid-waifu-XXXXXX");
    if (!directory.isValid())
        return fail("Could not create a temporary download folder.");
    qputenv("XDG_CACHE_HOME", directory.filePath("cache").toLocal8Bit());
    qputenv("XDG_CONFIG_HOME", directory.filePath("config").toLocal8Bit());
    qputenv("XDG_DATA_HOME", directory.filePath("data").toLocal8Bit());
    qputenv("QT_QPA_PLATFORM", "offscreen");
    qputenv("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu");
    qunsetenv("QTWEBENGINE_DISABLE_SANDBOX");
    qunsetenv("QTWEBENGINE_REMOTE_DEBUGGING");
    argc = 1;
    QApplication app(argc, argv);
    return download(app, url, directory);
}
