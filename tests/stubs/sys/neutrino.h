/* Stub QNX Neutrino header — TEST ONLY.
 *
 * Lets the probe's syntax be checked with a Linux gcc. These declarations
 * mirror the real QNX headers' signatures but are NOT the QNX headers:
 * never ship them, never compile the probe against them for real.
 */
#ifndef STUB_SYS_NEUTRINO_H
#define STUB_SYS_NEUTRINO_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define _NTO_SIDE_CHANNEL 0x01

struct _msg_info {
    uint32_t nd;
    int32_t pid;
    int32_t tid;
    int32_t chid;
    int32_t scoid;
    int32_t coid;
    int32_t msglen;
    int32_t srcmsglen;
    int32_t dstmsglen;
    int32_t priority;
    int32_t flags;
    int32_t reserved;
};

int ChannelCreate(unsigned flags);
int ChannelDestroy(int chid);
int ConnectAttach(uint32_t nd, int pid, int chid, unsigned index, int flags);
int ConnectDetach(int coid);
int MsgSend(int coid, const void *smsg, int sbytes, void *rmsg, int rbytes);
int MsgReceive(int chid, void *msg, int bytes, struct _msg_info *info);
int MsgReply(int rcvid, int status, const void *msg, int bytes);
uint64_t ClockCycles(void);

#ifdef __cplusplus
}
#endif

#endif /* STUB_SYS_NEUTRINO_H */
