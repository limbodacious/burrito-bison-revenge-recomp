// Only rare text encodings go through iconv; the game uses UTF-8.
#pragma once
#include <stddef.h>
typedef void* iconv_t;
static inline iconv_t iconv_open(const char* to, const char* from) { (void) to; (void) from; return (iconv_t) -1; }
static inline size_t iconv(iconv_t c, char** i, size_t* in, char** o, size_t* on) { (void) c; (void) i; (void) in; (void) o; (void) on; return (size_t) -1; }
static inline int iconv_close(iconv_t c) { (void) c; return 0; }
