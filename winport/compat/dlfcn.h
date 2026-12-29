#pragma once
#define RTLD_DEFAULT ((void*) 0)
static inline void* dlsym(void* h, const char* n) { (void) h; (void) n; return 0; }
