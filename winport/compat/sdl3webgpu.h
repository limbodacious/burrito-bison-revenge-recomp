#pragma once
#include <SDL3/SDL.h>
#include <webgpu/webgpu.h>
WGPUSurface SDL_GetWGPUSurface(WGPUInstance instance, SDL_Window* window);
void win_fatal(const char* text);
