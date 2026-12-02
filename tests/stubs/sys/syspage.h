/* Stub QNX syspage header — TEST ONLY (see sys/neutrino.h note). */
#ifndef STUB_SYS_SYSPAGE_H
#define STUB_SYS_SYSPAGE_H

#include <stdint.h>

struct __stub_qtime {
    uint64_t cycles_per_sec;
};

struct __stub_syspage {
    struct __stub_qtime qtime;
};

extern struct __stub_syspage __stub_syspage_instance;

#define SYSPAGE_ENTRY(field) (&__stub_syspage_instance.field)

#endif /* STUB_SYS_SYSPAGE_H */
