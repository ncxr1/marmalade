# SPDX-License-Identifier: AGPL-3.0-or-later
"""A syscall filter for the code sandbox, written as raw kernel filter (BPF) instructions.

bubblewrap can load a compiled filter from a file descriptor. There is no seccomp library on
most machines, so this builds the few dozen instructions itself. It runs on x86-64 only; the
sandbox reports itself unavailable anywhere else rather than run without the filter.

What it does:
- a program from any other architecture (for example 32-bit calls) is killed;
- calls that load kernel code, mount, trace other programs, or open large kernel attack
  surfaces (bpf, io_uring, perf, new namespaces, key rings) fail with "operation not permitted";
- `clone3` fails with "not implemented", so the C library falls back to `clone`, whose flags the
  filter can read, and `clone` is refused when it asks for a new namespace.

Everything else is allowed, because Python needs a wide range of ordinary calls.
"""

import platform
import struct

X86_64_ARCH = 0xC000003E  # AUDIT_ARCH_X86_64
X32_BIT = 0x40000000

ALLOW = 0x7FFF0000
KILL_PROCESS = 0x80000000
EPERM = 1
ENOSYS = 38
ERRNO = 0x00050000

BPF_LD_W_ABS = 0x20
BPF_JEQ_K = 0x15
BPF_JSET_K = 0x45
BPF_RET_K = 0x06

OFFSET_NR = 0
OFFSET_ARCH = 4
OFFSET_ARG0 = 16  # low 32 bits of the first argument (little endian)

CLONE = 56
CLONE3 = 435

# clone flags that create a new namespace: mount, cgroup, uts, ipc, user, pid, net
NAMESPACE_FLAGS = (
    0x00020000 | 0x02000000 | 0x04000000 | 0x08000000 | 0x10000000 | 0x20000000 | 0x40000000
)

# x86-64 syscall numbers (asm/unistd_64.h)
DENIED: dict[str, int] = {
    "ptrace": 101,
    "syslog": 103,
    "mount": 165,
    "umount2": 166,
    "swapon": 167,
    "swapoff": 168,
    "reboot": 169,
    "init_module": 175,
    "delete_module": 176,
    "finit_module": 313,
    "kexec_load": 246,
    "kexec_file_load": 320,
    "iopl": 172,
    "ioperm": 173,
    "pivot_root": 155,
    "chroot": 161,
    "acct": 163,
    "settimeofday": 164,
    "clock_settime": 227,
    "adjtimex": 159,
    "clock_adjtime": 305,
    "sethostname": 170,
    "setdomainname": 171,
    "quotactl": 179,
    "perf_event_open": 298,
    "keyctl": 250,
    "add_key": 248,
    "request_key": 249,
    "setns": 308,
    "unshare": 272,
    "process_vm_readv": 310,
    "process_vm_writev": 311,
    "kcmp": 312,
    "bpf": 321,
    "userfaultfd": 323,
    "open_by_handle_at": 304,
    "name_to_handle_at": 303,
    "lookup_dcookie": 212,
    "personality": 135,
    "uselib": 134,
    "ustat": 136,
    "sysfs": 139,
    "vhangup": 153,
    "modify_ldt": 154,
    "_sysctl": 156,
    "io_uring_setup": 425,
    "io_uring_enter": 426,
    "io_uring_register": 427,
    "fanotify_init": 300,
    "open_tree": 428,
    "move_mount": 429,
    "fsopen": 430,
    "fsconfig": 431,
    "fsmount": 432,
    "fspick": 433,
    "mount_setattr": 442,
}


def supported() -> bool:
    return platform.machine() == "x86_64"


def _ins(code: int, jt: int, jf: int, k: int) -> bytes:
    return struct.pack("=HBBI", code, jt, jf, k)


def build_filter() -> bytes:
    """The filter program, as the bytes bubblewrap expects (an array of `sock_filter`)."""
    names = sorted(DENIED.values())
    # Instruction layout, so jump distances can be worked out by position.
    #   0 load arch; 1 jump if x86-64; 2 kill
    #   3 load nr; 4 jump to deny if the x32 bit is set
    #   5.. one compare per denied call; then clone, clone3, allow
    #   clone: load flags, deny if a namespace flag is set, else allow
    first = 5
    after_denied = first + len(names)
    clone_cmp = after_denied
    clone3_cmp = after_denied + 1
    allow = after_denied + 2
    clone_load = allow + 1
    clone_test = clone_load + 1
    clone_allow = clone_test + 1
    enosys = clone_allow + 1
    deny = enosys + 1

    def to(index: int, target: int) -> int:
        return target - index - 1

    program: list[bytes] = [
        _ins(BPF_LD_W_ABS, 0, 0, OFFSET_ARCH),
        _ins(BPF_JEQ_K, 1, 0, X86_64_ARCH),
        _ins(BPF_RET_K, 0, 0, KILL_PROCESS),
        _ins(BPF_LD_W_ABS, 0, 0, OFFSET_NR),
        _ins(BPF_JSET_K, to(4, deny), 0, X32_BIT),
    ]
    for offset, number in enumerate(names):
        program.append(_ins(BPF_JEQ_K, to(first + offset, deny), 0, number))
    program += [
        _ins(BPF_JEQ_K, to(clone_cmp, clone_load), 0, CLONE),
        _ins(BPF_JEQ_K, to(clone3_cmp, enosys), 0, CLONE3),
        _ins(BPF_RET_K, 0, 0, ALLOW),
        _ins(BPF_LD_W_ABS, 0, 0, OFFSET_ARG0),
        _ins(BPF_JSET_K, to(clone_test, deny), 0, NAMESPACE_FLAGS),
        _ins(BPF_RET_K, 0, 0, ALLOW),
        _ins(BPF_RET_K, 0, 0, ERRNO | ENOSYS),
        _ins(BPF_RET_K, 0, 0, ERRNO | EPERM),
    ]
    assert len(program) == deny + 1
    return b"".join(program)
