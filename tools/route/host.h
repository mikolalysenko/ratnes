/* Host services for the native search, replay and training programs.
 * OpenCL kernels use only the machine and the layer, never this file. */
#ifndef ROUTE_HOST_H
#define ROUTE_HOST_H

#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <process.h>
/* Windows headers also use these identifiers from sense.c and reduce.c. */
#undef far
#undef near
#undef OUT

typedef SRWLOCK RtMutex;
typedef CONDITION_VARIABLE RtCond;
#define RT_MUTEX_INIT SRWLOCK_INIT
#define RT_COND_INIT CONDITION_VARIABLE_INIT
#define rt_lock AcquireSRWLockExclusive
#define rt_unlock ReleaseSRWLockExclusive
#define rt_broadcast WakeAllConditionVariable
#define rt_signal WakeConditionVariable
static inline void rt_wait(RtCond *c, RtMutex *m) { SleepConditionVariableSRW(c, m, INFINITE, 0); }

/* The caller keeps the thread record live until the join. */
typedef struct { HANDLE handle; void *(*work)(void *); void *arg; } RtThread;
static unsigned __stdcall rt_enter(void *at) {
    RtThread *t = at;
    t->work(t->arg);
    return 0;
}
static inline int rt_start(RtThread *t, void *(*work)(void *), void *arg) {
    t->work = work;
    t->arg = arg;
    t->handle = (HANDLE)_beginthreadex(0, 0, rt_enter, t, 0, 0);
    return !t->handle;
}
static inline void rt_join(RtThread t) {
    WaitForSingleObject(t.handle, INFINITE);
    CloseHandle(t.handle);
}
static inline long rt_processors(void) {
    SYSTEM_INFO s;
    GetSystemInfo(&s);
    return (long)s.dwNumberOfProcessors;
}
static inline double rt_seconds(void) {
    LARGE_INTEGER count, rate;
    QueryPerformanceFrequency(&rate);
    QueryPerformanceCounter(&count);
    return (double)count.QuadPart / (double)rate.QuadPart;
}
static inline double rt_file_time(FILETIME t) {
    return (double)(((uint64_t)t.dwHighDateTime << 32) | t.dwLowDateTime) * 1e-7;
}
static inline double rt_cpu_seconds(void) {
    FILETIME start, end, kernel, user;
    if (!GetProcessTimes(GetCurrentProcess(), &start, &end, &kernel, &user)) return 0;
    return rt_file_time(kernel) + rt_file_time(user);
}
static inline void *rt_pages(size_t bytes) {
    return VirtualAlloc(0, bytes, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
}
static inline const void *rt_map(const char *path, size_t *size) {
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
    if (file == INVALID_HANDLE_VALUE) return 0;
    LARGE_INTEGER length;
    HANDLE map = GetFileSizeEx(file, &length) ? CreateFileMappingA(file, 0, PAGE_READONLY, 0, 0, 0) : 0;
    CloseHandle(file);
    if (!map) return 0;
    const void *view = MapViewOfFile(map, FILE_MAP_READ, 0, 0, 0);
    CloseHandle(map);
    *size = (size_t)length.QuadPart;
    return view;
}
static inline void *rt_opencl(void) {
    return LoadLibraryExW(L"OpenCL.dll", 0, LOAD_LIBRARY_SEARCH_SYSTEM32);
}
#define rt_library(path) LoadLibraryA(path)
#define rt_symbol(lib, name) GetProcAddress((HMODULE)(lib), name)
#else
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
typedef pthread_mutex_t RtMutex;
typedef pthread_cond_t RtCond;
typedef pthread_t RtThread;
#define RT_MUTEX_INIT PTHREAD_MUTEX_INITIALIZER
#define RT_COND_INIT PTHREAD_COND_INITIALIZER
#define rt_lock pthread_mutex_lock
#define rt_unlock pthread_mutex_unlock
#define rt_broadcast pthread_cond_broadcast
#define rt_signal pthread_cond_signal
#define rt_wait pthread_cond_wait
static inline int rt_start(RtThread *t, void *(*work)(void *), void *arg) { return pthread_create(t, 0, work, arg); }
static inline void rt_join(RtThread t) { pthread_join(t, 0); }
static inline long rt_processors(void) { return sysconf(_SC_NPROCESSORS_ONLN); }
static inline double rt_time_on(clockid_t id) {
    struct timespec t;
    clock_gettime(id, &t);
    return (double)t.tv_sec + 1e-9 * (double)t.tv_nsec;
}
static inline double rt_seconds(void) { return rt_time_on(CLOCK_MONOTONIC); }
static inline double rt_cpu_seconds(void) { return rt_time_on(CLOCK_PROCESS_CPUTIME_ID); }
static inline void *rt_pages(size_t bytes) {
    void *p = mmap(0, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    return p == MAP_FAILED ? 0 : p;
}
static inline const void *rt_map(const char *path, size_t *size) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 0;
    off_t length = lseek(fd, 0, SEEK_END);
    const void *view = length <= 0 ? MAP_FAILED : mmap(0, (size_t)length, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    *size = (size_t)length;
    return view == MAP_FAILED ? 0 : view;
}
static inline void *rt_opencl(void) {
    void *lib = dlopen("libOpenCL.so.1", RTLD_NOW);
    return lib ? lib : dlopen("/System/Library/Frameworks/OpenCL.framework/OpenCL", RTLD_NOW);
}
#define rt_library(path) dlopen(path, RTLD_NOW)
#define rt_symbol dlsym
#endif
#endif
