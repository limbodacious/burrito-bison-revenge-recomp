// Included before every file of the Windows build.
#pragma once
#define _USE_MATH_DEFINES
#define SWF_WINDOW 1
#include <stdint.h>
#include <time.h>
// The runtime takes "now" from this macro. Tests pin it; the game gets the real clock.
long long swf_now_ms(void);
#define MOCK_DATE_TIME swf_now_ms()
// long is 32 bits on Windows, so the memory manager must count bits with the 64-bit version.
#define O1HEAP_CLZ __builtin_clzll
