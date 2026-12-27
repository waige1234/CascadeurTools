// Optional, scoped TBB limit for a dedicated, idle Windows host.
#include <tbb/global_control.h>
#include <new>
#include <cstddef>
using Limit = tbb::global_control;
#define API extern "C" __declspec(dllexport)
API int ct_tbb_version() { return TBB_INTERFACE_VERSION; }
API int ct_parallelism() {
    try { return static_cast<int>(Limit::active_value(Limit::max_allowed_parallelism)); }
    catch (...) { return -1; }
}
API Limit *ct_limit(int n) {
    if (n<1 || n>ct_parallelism() || tbb::TBB_runtime_interface_version()!=TBB_INTERFACE_VERSION)
        return nullptr;
    try { return new Limit(Limit::max_allowed_parallelism,static_cast<size_t>(n)); }
    catch (...) { return nullptr; }
}
API void ct_release(Limit *p) { delete p; }
