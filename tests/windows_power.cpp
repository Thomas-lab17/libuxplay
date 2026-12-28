// Exercise power callbacks and local mirror disconnects without a render window.
extern "C" {
#include "../lib/raop_ntp.h"
#include "../lib/netutils.h"
#include "../lib/raop_rtp_mirror.h"
}
#include "../uxplay.cpp"

static void expect_requests(bool active) {
    for (auto type : {PowerRequestSystemRequired, PowerRequestDisplayRequired}) {
        // Probe only our own request. A second decrement must fail: no leaked references.
        bool held = PowerClearRequest(windows_power_request, type) != FALSE;
        if (held != active || PowerClearRequest(windows_power_request, type)) {
            fprintf(stderr, "Unexpected request count for type %d (expected %d)\n", type, active);
            exit(1);
        }
        if (held && !PowerSetRequest(windows_power_request, type)) exit(1);
    }
}

static void test_mirror_disconnect() {
    if (netutils_init()) exit(1);
    ntp_global_init();
    HANDLE changed = CreateEvent(nullptr, FALSE, FALSE, nullptr);
    raop_callbacks_t callbacks = {};
    callbacks.cls = changed;
    callbacks.mirror_video_running = [](void *event, bool active) {
        mirror_video_running(nullptr, active);
        SetEvent(event);
    };
    logger_t *logger = logger_init();
    logger_set_callback(logger, log_callback, nullptr);
    timing_protocol_t protocol = TP_NONE;
    auto *ntp = raop_ntp_init(logger, &callbacks, "127.0.0.1", 4, 0, &protocol);
    unsigned char key[16] = {};
    auto *mirror = raop_rtp_mirror_init(logger, &callbacks, ntp, "127.0.0.1", 4, key);
    unsigned short port = 0;
    raop_rtp_mirror_start(mirror, &port, 0);
    expect_requests(false);

    sockaddr_in address = {};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons(port);
    // Close during a partial header, then a partial report. Finally stop with the peer still open.
    for (int bytes : {1, 129, 2}) {
        SOCKET peer = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (connect(peer, (sockaddr *)&address, sizeof(address))) exit(1);
        if (WaitForSingleObject(changed, 2000) != WAIT_OBJECT_0) exit(1);
        expect_requests(true);
        const char report[129] = {16, 0, 0, 0, 5};
        if (send(peer, report, bytes, 0) != bytes) exit(1);
        if (bytes == 2) raop_rtp_mirror_stop(mirror);
        closesocket(peer);
        if (WaitForSingleObject(changed, 2000) != WAIT_OBJECT_0) exit(1);
        expect_requests(false);
    }
    raop_rtp_mirror_destroy(mirror);
    raop_ntp_destroy(ntp);
    logger_destroy(logger);
    CloseHandle(changed);
    netutils_cleanup();
}

int main() {
    if (!windows_screensaver_request_init()) return 1;
    expect_requests(false);
    test_mirror_disconnect();
    for (const char *sink : {"d3d11videosink", "d3d12videosink", "autovideosink"}) {
        videosink = sink;
        mirror_video_running(nullptr, true);
        mirror_video_running(nullptr, true);
        expect_requests(true);
        mirror_video_running(nullptr, false);
        expect_requests(false);
    }
    mirror_video_running(nullptr, true);
    audio_running(nullptr, true);
    mirror_video_running(nullptr, false);
    expect_requests(true);
    audio_running(nullptr, false);
    expect_requests(false);

    use_video = false;
    mirror_video_running(nullptr, true);
    expect_requests(false);
    audio_running(nullptr, true);
    expect_requests(true);
    audio_running(nullptr, false);
    expect_requests(false);
    use_video = true;
    audio_running(nullptr, true);
    mirror_video_running(nullptr, true);
    audio_running(nullptr, false);
    expect_requests(true);
    mirror_video_running(nullptr, false);
    expect_requests(false);
    windows_screensaver_request_destroy();

    char name[] = "uxplay", option[] = "-scrsv", value[] = "0";
    char *args[] = { name, option, value, nullptr };
    parse_arguments(3, args);
    if (!windows_screensaver_request_init()) return 1;
    mirror_video_running(nullptr, true);
    audio_running(nullptr, true);
    if (windows_power_request != INVALID_HANDLE_VALUE) return 1;
    windows_screensaver_request_destroy();

    value[0] = '2';
    parse_arguments(3, args);
    if (!windows_screensaver_request_init()) return 1;
    expect_requests(true);
    mirror_video_running(nullptr, false);
    audio_running(nullptr, false);
    expect_requests(true);
    windows_screensaver_request_destroy();

    value[0] = '1';
    parse_arguments(3, args);
    if (!windows_screensaver_request_init()) return 1;
    expect_requests(false);
    windows_stream_running(HLS, true);
    audio_running(nullptr, true);
    windows_stream_running(HLS, false);
    expect_requests(true);
    audio_running(nullptr, false);
    expect_requests(false);
    windows_screensaver_request_destroy();
    return 0;
}
