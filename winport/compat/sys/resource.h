// The stack is set at link time (build_win.py); report the usable part of it.
#pragma once
typedef unsigned long long rlim_t;
struct rlimit { rlim_t rlim_cur, rlim_max; };
#define RLIMIT_STACK 3
#define RLIM_INFINITY (~0ULL)
static inline int getrlimit(int what, struct rlimit* r) { (void) what; r->rlim_cur = r->rlim_max = 64ULL << 20; return 0; }
