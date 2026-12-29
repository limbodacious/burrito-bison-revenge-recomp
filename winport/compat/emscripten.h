// Stand-ins for the few browser timing calls the frame loop uses (win_platform.c).
#pragma once
double emscripten_get_now(void);
void emscripten_sleep(unsigned ms);
#define EMSCRIPTEN_KEEPALIVE
