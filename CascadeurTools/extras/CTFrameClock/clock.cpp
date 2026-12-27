// Optional Qt Quick frame clock for x64 Windows. No Python on the render thread.
#include <QtCore/qcompilerdetection.h>
#if defined(_MSC_VER) && _MSC_VER >= 1950
// Qt 6.5 references stdext iterators retired by VS 2026. Use Qt's portable form.
#undef QT_MAKE_CHECKED_ARRAY_ITERATOR
#undef QT_MAKE_UNCHECKED_ARRAY_ITERATOR
#define QT_MAKE_CHECKED_ARRAY_ITERATOR(x, n) (x)
#define QT_MAKE_UNCHECKED_ARRAY_ITERATOR(x) (x)
#endif
#include <QtQuick/QQuickWindow>
#include <QtCore/QThread>
#include <windows.h>
#include <atomic>
#include <memory>
#include <cstring>

namespace {
using Tick = long long;
Tick ticks() {
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    return t.QuadPart;
}
struct Clock {
    std::atomic<Tick> requested{0}, synced{0}, swapped{0};
    Tick current = 0, start = 0, sync = 0, rendered = 0;
    struct Sample { Tick start, sync, rendered, swap, thread; };
    static constexpr unsigned capacity = 128;
    Sample ring[capacity]{};
    QMetaObject::Connection links[4];
};
using Handle = std::shared_ptr<Clock>;
}
#define API extern "C" __declspec(dllexport)

API Tick ct_sync(Handle *h) { return (*h)->synced.load(); }
API int ct_version() { return QT_VERSION; }
API void *ct_start(QQuickWindow *w) {
    if (!w || w->thread()!=QThread::currentThread() || std::strcmp(qVersion(),QT_VERSION_STR))
        return nullptr;
    auto c = std::make_shared<Clock>();
    c->links[0] = QObject::connect(w,&QQuickWindow::beforeSynchronizing,w,[c] {
        c->current = c->requested.load();
        c->start = ticks();
        c->sync = c->rendered = 0;
    },Qt::DirectConnection);
    c->links[1] = QObject::connect(w,&QQuickWindow::afterSynchronizing,w,[c] {
        c->sync = ticks();
        c->synced.store(c->current);
    },Qt::DirectConnection);
    c->links[2] = QObject::connect(w,&QQuickWindow::afterRendering,w,[c] {
        c->rendered = ticks();
    },Qt::DirectConnection);
    c->links[3] = QObject::connect(w,&QQuickWindow::frameSwapped,w,[c] {
        const auto id = c->current;
        if (!c->sync || !c->rendered || id<=c->swapped.load()) return;
        c->ring[id % Clock::capacity] = {c->start,c->sync,c->rendered,ticks(),GetCurrentThreadId()};
        c->swapped.store(id);
    },Qt::DirectConnection);
    for (auto &link : c->links) {
        if (!link) {
            for (auto &x : c->links) QObject::disconnect(x);
            return nullptr;
        }
    }
    return new Handle(c);
}
API void ct_stop(Handle *handle) {
    for (auto &link : (*handle)->links) QObject::disconnect(link);
    delete handle;
}
API void ct_mark(Handle *h, Tick id) { (*h)->requested.store(id); }
API Tick ct_read(Handle *h, Tick id, Tick *row) {
    const auto &clock = **h;
    const auto n = clock.swapped.load();
    if (n>=id && id>0 && n-id<=1) {
        auto s = clock.ring[id % Clock::capacity];
        row[0]=s.start; row[1]=s.sync; row[2]=s.rendered; row[3]=s.swap; row[4]=s.thread;
    }
    return n;
}
