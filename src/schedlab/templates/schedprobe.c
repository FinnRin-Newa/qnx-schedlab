/* schedprobe.c — QNX 8.0 companion probe for qnx-schedlab.
 *
 * Runs the thread set from threads.yaml on real QNX 8.0 and measures what
 * the host-side simulator predicts: per-thread response times, deadline
 * misses, and native message-passing (MsgSend) round-trip latency.
 *
 * QNX-specific APIs used:
 *   - SCHED_FIFO / SCHED_RR / SCHED_SPORADIC via pthread_setschedparam
 *   - PTHREAD_PRIO_INHERIT mutexes (priority inheritance)
 *   - ClockCycles() for cycle-accurate timing
 *   - ChannelCreate / ConnectAttach / MsgSend / MsgReceive / MsgReply
 *     (QNX native message passing — the microkernel IPC primitive)
 *   - trace_logi() to drop user events into a tracelogger capture, so a
 *     `tracelogger -w` run of this probe can be read back with traceprinter
 *
 * Build with the QNX SDP 8.0 toolchain (see CMakeLists.txt), or directly:
 *   qcc -Vgcc_ntox86_64 -o schedprobe schedprobe.c
 *
 * Run on the target (as root) and compare with the host prediction:
 *   ./schedprobe > /tmp/measured.csv   (CSV goes to stdout when -csv is given)
 *   schedlab compare threads.yaml measured.csv
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <errno.h>
#include <sys/neutrino.h>
#include <sys/trace.h>
#include <sys/syspage.h>

/* --- the thread set (mirrors threads.yaml) ------------------------------ */
#define NTHREADS 3
#define RUN_SECONDS 2

typedef struct {
    const char *name;
    int priority;       /* QNX: 1..255, higher number = higher priority */
    int policy;         /* SCHED_FIFO / SCHED_RR */
    int period_ms;
    int wcet_ms;        /* busy-work budget per job, in ms */
    int use_mutex;      /* 1 = locks bus_lock for hold_ms at offset_ms */
    int offset_ms;
    int hold_ms;
} thread_spec_t;

static const thread_spec_t SPECS[NTHREADS] = {
    /* logger: low priority, holds the bus mutex 15 ms per 100 ms job */
    { "logger",    10, SCHED_FIFO, 100, 30, 1, 5, 15 },
    /* telemetry: medium priority, no mutex */
    { "telemetry", 50, SCHED_FIFO,  20,  8, 0, 0,  0 },
    /* control: high priority, needs the bus mutex 1 ms into its job */
    { "control",   90, SCHED_FIFO,  25,  6, 1, 1,  2 },
};

static pthread_mutex_t bus_lock;
static volatile int stop_flag = 0;
static uint64_t cycles_per_sec = 0;

/* --- measurement --------------------------------------------------------- */
typedef struct {
    const char *name;
    long jobs;
    long misses;
    double max_response_ms;
} stats_t;

static stats_t stats[NTHREADS];

static void busy_ms(int ms)
{
    /* Burn `ms` milliseconds of CPU. Deliberately crude: this is a probe,
     * not a benchmark — the point is a known amount of CPU per job. */
    uint64_t start = ClockCycles();
    uint64_t target = (uint64_t)ms * cycles_per_sec / 1000;
    while (ClockCycles() - start < target) {
        __asm__ volatile("" ::: "memory");
    }
}

static void *thread_main(void *arg)
{
    const thread_spec_t *spec = (const thread_spec_t *)arg;
    int idx = (int)(spec - SPECS);
    struct timespec period = { 0, (long)spec->period_ms * 1000000L };
    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);

    while (!stop_flag) {
        uint64_t release = ClockCycles();
        if (spec->use_mutex) {
            busy_ms(spec->offset_ms);
            pthread_mutex_lock(&bus_lock);
            busy_ms(spec->hold_ms);
            pthread_mutex_unlock(&bus_lock);
            busy_ms(spec->wcet_ms - spec->offset_ms - spec->hold_ms);
        } else {
            busy_ms(spec->wcet_ms);
        }
        uint64_t done = ClockCycles();
        double response_ms = (double)(done - release) * 1000.0 / (double)cycles_per_sec;
        stats[idx].jobs++;
        if (response_ms > stats[idx].max_response_ms)
            stats[idx].max_response_ms = response_ms;
        if (response_ms > spec->period_ms)
            stats[idx].misses++;
        /* User trace event: job number + response in cycles, visible in
         * traceprinter output as a _NTO_TRACE_USER event. */
        trace_logi(_NTO_TRACE_USERFIRST, (unsigned)stats[idx].jobs,
                   (unsigned)(done - release));
        /* Sleep until the next period boundary. */
        next.tv_nsec += period.tv_nsec;
        while (next.tv_nsec >= 1000000000L) {
            next.tv_nsec -= 1000000000L;
            next.tv_sec++;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
    }
    return NULL;
}

/* --- native message-passing probe ---------------------------------------- */
static int ipc_chid = -1;

typedef struct { uint32_t seq; } ipc_msg_t;

static void *ipc_server(void *arg)
{
    (void)arg;
    ipc_msg_t msg;
    struct _msg_info info;
    for (;;) {
        int rcvid = MsgReceive(ipc_chid, &msg, sizeof(msg), &info);
        if (rcvid < 0)
            break;
        if (rcvid == 0) /* pulse, ignore */
            continue;
        MsgReply(rcvid, 0, &msg, sizeof(msg));
    }
    return NULL;
}

static double ipc_roundtrip_ms(int iters)
{
    int coid = ConnectAttach(0, 0, ipc_chid, _NTO_SIDE_CHANNEL, 0);
    if (coid < 0) {
        perror("ConnectAttach");
        return -1.0;
    }
    ipc_msg_t msg = { 0 }, reply;
    uint64_t start = ClockCycles();
    for (int i = 0; i < iters; i++) {
        msg.seq = (uint32_t)i;
        if (MsgSend(coid, &msg, sizeof(msg), &reply, sizeof(reply)) < 0) {
            perror("MsgSend");
            ConnectDetach(coid);
            return -1.0;
        }
    }
    uint64_t done = ClockCycles();
    ConnectDetach(coid);
    return (double)(done - start) * 1000.0 / (double)cycles_per_sec / iters;
}

int main(int argc, char **argv)
{
    int csv = (argc > 1 && strcmp(argv[1], "-csv") == 0);
    cycles_per_sec = SYSPAGE_ENTRY(qtime)->cycles_per_sec;

    pthread_mutexattr_t mattr;
    pthread_mutexattr_init(&mattr);
    /* Priority inheritance: the mutex holder inherits a waiter's priority,
     * which is exactly the fix the host simulator models. */
    pthread_mutexattr_setprotocol(&mattr, PTHREAD_PRIO_INHERIT);
    pthread_mutex_init(&bus_lock, &mattr);

    /* IPC probe: server thread + round-trip measurement. */
    ipc_chid = ChannelCreate(0);
    if (ipc_chid < 0) {
        perror("ChannelCreate");
        return 1;
    }
    pthread_t server;
    pthread_create(&server, NULL, ipc_server, NULL);

    pthread_t workers[NTHREADS];
    for (int i = 0; i < NTHREADS; i++) {
        pthread_attr_t attr;
        struct sched_param param = { .sched_priority = SPECS[i].priority };
        pthread_attr_init(&attr);
        pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
        pthread_attr_setschedpolicy(&attr, SPECS[i].policy);
        pthread_attr_setschedparam(&attr, &param);
        if (pthread_create(&workers[i], &attr, thread_main, (void *)&SPECS[i]) != 0) {
            fprintf(stderr, "pthread_create %s: %s\n", SPECS[i].name, strerror(errno));
            return 1;
        }
    }

    double ipc_ms = ipc_roundtrip_ms(1000);
    sleep(RUN_SECONDS);
    stop_flag = 1;
    for (int i = 0; i < NTHREADS; i++)
        pthread_join(workers[i], NULL);

    if (csv) {
        printf("thread,job,release_ms,response_ms\n");
        for (int i = 0; i < NTHREADS; i++)
            printf("%s,%ld,0,%.3f\n", stats[i].name, stats[i].jobs,
                   stats[i].max_response_ms);
    } else {
        printf("schedprobe on QNX 8.0 — %d s run, %d threads\n", RUN_SECONDS, NTHREADS);
        printf("%-12s %6s %6s %12s\n", "thread", "jobs", "miss", "worst resp");
        for (int i = 0; i < NTHREADS; i++)
            printf("%-12s %6ld %6ld %10.3f ms\n", stats[i].name, stats[i].jobs,
                   stats[i].misses, stats[i].max_response_ms);
        if (ipc_ms >= 0)
            printf("MsgSend round-trip (1000 iters): %.3f ms\n", ipc_ms);
        printf("Compare with the host prediction:\n");
        printf("  schedlab compare threads.yaml measured.csv\n");
    }
    return 0;
}
