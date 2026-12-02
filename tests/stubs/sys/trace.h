/* Stub QNX trace header — TEST ONLY (see sys/neutrino.h note). */
#ifndef STUB_SYS_TRACE_H
#define STUB_SYS_TRACE_H

#define _NTO_TRACE_USERFIRST 1
#define _NTO_TRACE_USERLAST 1023

#ifdef __cplusplus
extern "C" {
#endif

int trace_logi(int code, unsigned d1, unsigned d2);

#ifdef __cplusplus
}
#endif

#endif /* STUB_SYS_TRACE_H */
