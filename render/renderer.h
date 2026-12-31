/* Preload the complete sheet once. No file reads during presentation. */
#pragma once
#include <SDL3/SDL.h>
#include "../view/view.h"

typedef struct {
    SDL_Renderer *renderer;
    SDL_Texture *sheet;
    SDL_FRect tiles[PIC_COUNT][22];
} Painter;

bool prepare(Painter *p, SDL_Window *window);
bool present(const Painter *p, const View *v);
void release(Painter *p);
